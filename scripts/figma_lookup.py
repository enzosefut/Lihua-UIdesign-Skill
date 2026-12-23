"""Bind this run’s live Figma component metadata to original local or previously exported PNGs."""

from datetime import datetime, timezone
from hashlib import sha256
import importlib.util
import json
import math
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from zlib import crc32

from shared import expect, read_json


PROVIDER = "figma-mcp"
_NODE_ID = re.compile(r"[0-9]+:[0-9]+")


def library_key(task):
    """Return the configured source for a hybrid task, or None for a legacy one."""
    path = Path(task) / "workflow.json"
    if not path.is_file():
        return None
    workflow = read_json(path)
    if workflow.get("renderer") != "hybrid":
        return None
    key = (workflow.get("figma") or {}).get("library_file_key")
    expect(isinstance(key, str) and re.fullmatch(r"[A-Za-z0-9]+", key),
           "混合任务缺少指定的 Figma 组件源库标识")
    return key


def _text(value, label):
    expect(isinstance(value, str) and value.strip(), f"请填写{label}")
    return value


def _node_id(value):
    expect(isinstance(value, str) and _NODE_ID.fullmatch(value),
           f"需要准确的 Figma 源节点 ID：{value!r}")
    return value


def _time(value):
    raw = _text(value, "实际 Figma 查询时间")
    moment = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    expect(moment.tzinfo is not None, "Figma 时间须带时区")
    return moment


def _call(locator):
    expect(isinstance(locator, dict), "需要可回查的实际 Figma 工具调用定位")
    return _text(locator.get("chat"), "调用所在会话"), _text(locator.get("call_id"), "实际调用 ID")


def _stamp(data):
    payload = json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return sha256(payload.encode("utf-8")).hexdigest()


def _source(node_id, key):
    return f"https://www.figma.com/design/{key}/?node-id={node_id.replace(':', '-')}"


def _component(item):
    expect(isinstance(item, dict), "Figma 组件返回须是对象")
    component = dict(item)
    _node_id(item.get("id"))
    _node_id(item.get("family_id"))
    for name in ("key", "family", "variant"):
        _text(item.get(name), f"源组件的 {name}")
    size = item.get("logical_size")
    expect(isinstance(size, list) and len(size) == 2
           and all(type(value) in (int, float) and math.isfinite(value) and value > 0 for value in size),
           "需要组件实际逻辑宽高")
    expect(isinstance(item.get("properties"), dict)
           and all(isinstance(k, str) and isinstance(v, str) for k, v in item["properties"].items()),
           "需要 Figma 返回的真实变体属性，单组件可用空对象")
    expect(isinstance(item.get("text_slots"), list)
           and all(isinstance(slot, dict) for slot in item["text_slots"]),
           "需要查询实际文字槽，无文字时用空列表")
    attributes = item.get("attributes")
    expect(isinstance(attributes, dict) and attributes.get("type") == "COMPONENT"
           and attributes.get("id") == item["id"]
           and [attributes.get("width"), attributes.get("height")] == size,
           "属性快照与源组件的节点或宽高不一致")
    return component


def _read_component_part(result, pending):
    """Merge consecutive MCP responses without accepting truncated or mixed snapshots."""
    part, nodes = result["component_part"], result["node_ids"]
    expect(isinstance(part, dict) and len(nodes) == 1 and result.get("unresolved") == []
           and "components" not in result, "组件分批回读每次只允许一个真实节点")
    count, index = part.get("count"), part.get("index")
    expect(type(count) is int and type(index) is int and count > 1 and len(pending) == index < count
           and part["next_part"] == (index + 1 if index + 1 < count else None)
           and type(part.get("crc32")) is int and isinstance(part.get("data"), str) and part["data"],
           "组件分批回读不完整或顺序不符")
    if pending:
        first = pending[0]
        expect(nodes == first["node_ids"] and count == first["component_part"]["count"]
               and part["crc32"] == first["component_part"]["crc32"],
               "分批期间组件已变化，请重新读取")
    pending.append(result)
    if index + 1 < count:
        return None
    payload = "".join(item["component_part"]["data"] for item in pending)
    expect(crc32(payload.encode("utf-8")) == part["crc32"], "组件分批数据有缺失或变化")
    pending.clear()
    return [json.loads(payload)]


def _queries(directory, run, key, lookups):
    expect(isinstance(lookups, list) and lookups, "需要本轮 Figma 实际查询结果")
    opened_at = read_json(directory / "run.json").get("opened_at")
    started_at = read_json(directory / "run.json").get("started_at")
    candidates, requested, missing, locators = {}, [], [], set()
    times, sources, pending = [], {}, []
    for call in lookups:
        expect(isinstance(call, dict) and call.get("file_key") == key,
               "Figma 实际读取必须使用当前任务指定的组件源库")
        locator = _call(call.get("call_reference"))
        expect(locator not in locators, "Figma 查询调用定位重复")
        locators.add(locator)
        result = call.get("result")
        expect(isinstance(result, dict) and result.get("run_id") == run["id"],
               "Figma 查询结果来自其他轮次")
        expect(result.get("requested_file_key") == key and result.get("source_file_key") in (None, key),
               "Figma 返回的组件源库与任务不符")
        time = _time(result.get("read_at"))
        expect(not opened_at or time >= _time(opened_at), "Figma 查询早于本轮开单")
        expect(not started_at or time <= _time(started_at), "Figma 查询晚于本轮实际制作准备")
        expect(time <= datetime.now(timezone.utc), "Figma 查询时间晚于当前时间")
        times.append(time)
        node_ids = result.get("node_ids")
        expect(isinstance(node_ids, list) and node_ids, "记录本次实际查询的节点 ID")
        expected = {_node_id(value) for value in node_ids}
        expect(len(expected) == len(node_ids), "Figma 查询的节点 ID 有重复")
        sources[_source(node_ids[0], key) + f"&lookup={len(times)}"] = _stamp(result)
        if "component_part" in result:
            rows = _read_component_part(result, pending)
            if rows is None:
                continue
        else:
            expect(not pending, "请先完整回读当前组件的所有分批")
            rows = result.get("components")
        unresolved = result.get("unresolved")
        expect(isinstance(rows, list) and isinstance(unresolved, list),
               "请保留完整 MCP 返回的组件和未找到节点")
        absent = {_node_id(value) for value in unresolved}
        actual = set()
        for value in rows:
            row = _component(value)
            node_id = row["id"]
            expect(node_id not in actual and node_id not in candidates,
                   "同一 Figma 候选变体被重复登记")
            actual.add(node_id)
            candidates[node_id] = {
                **row, "source_file_key": key, "figma_url": _source(node_id, key),
            }
        expect(not actual.intersection(absent) and actual.union(absent) == expected
               and len(absent) == len(unresolved),
               "Figma 返回节点和本次实际查询的范围不一致")
        requested.extend(node_ids)
        missing.extend(unresolved)
    expect(not pending, "组件分批回读未完成")
    expect(candidates, "Figma 没有返回可用的梨花组件；请核对源库和节点")
    result = {
        "category": "design-system", "provider": PROVIDER,
        "root": f"https://www.figma.com/design/{key}/", "library_file_key": key,
        "query": {"node_ids": list(dict.fromkeys(requested)), "unresolved": missing},
        "sources": sources, "total_matches": len(candidates), "candidates": list(candidates.values()),
        "mcp_reads": lookups,
    }
    return result, candidates, max(times).isoformat(), locators


def _png(data):
    # Import here because image_actions also imports the lookup entry point.
    from image_actions import _png as validate_png
    return validate_png(data)


def _local_catalog(root):
    # Only the installed sibling supplies code. A user-specified --root supplies data alone.
    here = Path(__file__).resolve().parents[2] / "lihua-design-system"
    home = Path.home() / ".codex/skills/lihua-design-system"
    module = next((base / "scripts/lihua_catalog.py" for base in (here, home)
                   if (base / "scripts/lihua_catalog.py").is_file()), None)
    expect(module, "缺少配套的梨花设计系统查询脚本")
    spec = importlib.util.spec_from_file_location("lihua_catalog", module)
    library = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(library)
    return library.Catalog(root if root is not None else module.parents[1])


def _check_local(ref, live, key):
    expect(isinstance(ref, dict) and ref.get("source") == "local_snapshot"
           and ref.get("file_key") == key and ref.get("node_id") == live["id"]
           and ref.get("component_key") == live["key"] and ref.get("family_id") == live["family_id"]
           and ref.get("family") == live["family"] and ref.get("variant") == live["variant"]
           and ref.get("properties") == live["properties"]
           and (not live.get("family_key") or ref.get("family_key") == live["family_key"]),
           "本地快照与本轮实际组件不符")
    dims = ref.get("logical_size")
    expect(isinstance(dims, list) and len(dims) == 2 and
           all(math.isclose(a, b, rel_tol=0, abs_tol=0.001) for a, b in zip(dims, live["logical_size"])),
           "本地快照逻辑宽高与源库不符")
    for name in ("catalog_sha256", "tree_sha256", "sha256"):
        expect(re.fullmatch(r"[a-f0-9]{64}", ref.get(name, "")), "缺少本地组件源文件摘要")
    expect(_text(ref.get("snapshot_date"), "快照日期") and
           Path(ref["path"]).is_absolute() and Path(ref["path"]).name == live["id"].replace(":", "-") + ".png",
           "缺少组件实际来源路径")


def _select(directory, key, candidates, selections, locators, *, archive, root=None):
    expect(isinstance(selections, list) and selections, "在本轮选用并实看至少一张组件切图")
    selected, files = [], []
    catalog = None
    seen = set()
    for choice in selections:
        expect(isinstance(choice, dict), "需要本轮选图记录")
        node_id = _node_id(choice.get("id"))
        expect(node_id in candidates and node_id not in seen, "选中组件重复或未在本轮实际读取")
        seen.add(node_id)
        reason = _text(choice.get("reason"), "本轮组件用途").strip()
        use = choice.get("use", "instance")
        expect(use in ("instance", "reference"), "组件用途类型只能是 instance 或 reference")
        local = "export" not in choice
        if local:
            if archive:
                expect("local_reference" not in choice, "本地切图来源只可由索引解析，请只填写选择和用途")
                if catalog is None:
                    catalog = _local_catalog(root)
                expect(catalog.key == key, "本地切图库与任务指定的 Figma 源库不一致")
                reference, data = catalog.match(candidates[node_id])
            else:
                # Replays must not depend on the currently installed snapshot.
                reference = choice.get("local_reference")
            _check_local(reference, candidates[node_id], key)
            provenance = {"local_reference": reference}
        else:
            # Existing V1.1 receipts and explicit one-off exports retain all original checks.
            reference = choice["export"]
            expect("local_reference" not in choice and isinstance(reference, dict)
                   and reference.get("file_key") == key and reference.get("node_id") == node_id,
                   "Figma 导出必须对应同一已选中的源库与组件节点")
            locator = _call(reference.get("call_reference"))
            expect(locator not in locators, "本轮 Figma 查询或导出调用定位重复")
            locators.add(locator)
            provenance = {"export": reference}
        stamp = reference.get("sha256")
        expect(isinstance(stamp, str) and re.fullmatch(r"[a-f0-9]{64}", stamp), "需要原始 PNG 的 SHA-256")
        path = directory / "component-references" / (node_id.replace(":", "-") + "-" + stamp + ".png")
        expect(path == path.resolve(), "本轮组件图归档路径不能通过符号链接重定向")
        if not archive or not local:
            source = Path(_text(reference.get("path"), "组件 PNG 的绝对路径")) if archive else path
            expect(source.is_absolute() and source.is_file() and source.suffix.lower() == ".png",
                   "找不到本轮组件原图")
            data = source.read_bytes()
        expect(sha256(data).hexdigest() == stamp, "组件原图 SHA-256 已变化")
        size = _png(data)
        if local:
            expect(size == reference["png_size"] and size != [1, 1], "本地切图像素与索引不符或无可见内容")
        elif archive:
            expect(size != [1, 1], "不能使用透明占位导出作为组件参考")
        selected.append({
            **candidates[node_id], "path": str(path), "sha256": stamp,
            "png_size": size, "reason": reason, "use": use, **provenance,
        })
        files.append((path, data))
    return selected, files


def _previous_calls(task, directory, locators):
    for path in (task / "runs").glob("*/ds.json"):
        if path.parent == directory:
            continue
        try:
            record = read_json(path)
            result = record.get("result", {})
            if result.get("provider") != PROVIDER:
                continue
            evidence = [*result["mcp_reads"], *(row["export"] for row in record["selected"] if "export" in row)]
            used = {_call(event["call_reference"]) for event in evidence}
        except (KeyError, TypeError, ValueError):
            # A damaged historical receipt fails its own validation.
            continue
        expect(locators.isdisjoint(used), "本轮不能复用其他轮已登记的 Figma 工具调用")


def _archive(path, data):
    if path.is_file():
        expect(path.read_bytes() == data, "本轮原始 Figma 组件图归档已变化")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, prefix=".component-", delete=False) as stream:
        pending = Path(stream.name)
        try:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
            os.replace(pending, path)
        finally:
            pending.unlink(missing_ok=True)


def register(directory, run, key, draft, *, root=None):
    """Validate while prepared and freeze each used original image in this run."""
    expect(isinstance(draft, dict), "需要 Figma 查询和选图记录")
    result, candidates, moment, locators = _queries(directory, run, key, draft.get("lookups"))
    selected, files = _select(directory, key, candidates, draft.get("selected"), locators, archive=True, root=root)
    _previous_calls(Path(run["task"]), directory, locators)
    for path, data in files:
        _archive(path, data)
    return {"run": run, "queried_at": moment, "result": result, "selected": selected}


def validate(directory, run, key, record):
    """Check the archived MCP payload and per-node original images without writing."""
    result = record["result"]
    expect(result.get("provider") == PROVIDER, "混合任务需要本轮在线 Figma 组件查询，不能使用本地快照代替")
    rebuilt, candidates, moment, locators = _queries(directory, run, key, result.get("mcp_reads"))
    expect(rebuilt == result and moment == record.get("queried_at"), "归档的 Figma 查询证据已变化")
    selected, _ = _select(directory, key, candidates, record.get("selected"), locators, archive=False)
    expect(selected == record["selected"], "本轮 Figma 选图记录已变化")
