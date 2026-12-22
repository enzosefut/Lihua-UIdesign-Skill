"""Validate one run's recorded Figma component reads and original image exports."""

from datetime import datetime, timezone
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import re
import struct
from tempfile import NamedTemporaryFile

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


def _queries(directory, run, key, lookups):
    expect(isinstance(lookups, list) and lookups, "需要本轮 Figma 实际查询结果")
    opened_at = read_json(directory / "run.json").get("opened_at")
    started_at = read_json(directory / "run.json").get("started_at")
    candidates, requested, missing, locators = {}, [], [], set()
    times, sources = [], {}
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
        rows, unresolved = result.get("components"), result.get("unresolved")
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
        sources[_source(node_ids[0], key) + f"&lookup={len(times)}"] = _stamp(result)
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
    expect(len(data) >= 45 and data.startswith(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR")
           and data.endswith(b"\x00\x00\x00\x00IEND\xaeB`\x82"),
           "需要完整的 Figma 原始 PNG 导出")
    width, height = struct.unpack(">II", data[16:24])
    expect(width > 0 and height > 0, "Figma 导出图尺寸无效")
    return [width, height]


def _select(directory, key, candidates, selections, locators, *, archive):
    expect(isinstance(selections, list) and selections, "在本轮选用并实看至少一个组件导出图")
    selected, files = [], []
    seen = set()
    for choice in selections:
        expect(isinstance(choice, dict), "需要本轮选图记录")
        node_id = _node_id(choice.get("id"))
        expect(node_id in candidates and node_id not in seen, "选中组件重复或未在本轮实际读取")
        seen.add(node_id)
        reason = _text(choice.get("reason"), "本轮组件用途").strip()
        use = choice.get("use", "instance")
        expect(use in ("instance", "reference"), "组件用途类型只能是 instance 或 reference")
        export = choice.get("export")
        expect(isinstance(export, dict) and export.get("file_key") == key
               and export.get("node_id") == node_id,
               "Figma 导出必须对应同一已选中的源库与组件节点")
        locator = _call(export.get("call_reference"))
        expect(locator not in locators, "本轮 Figma 查询或导出调用定位重复")
        locators.add(locator)
        stamp = export.get("sha256")
        expect(isinstance(stamp, str) and re.fullmatch(r"[a-f0-9]{64}", stamp), "需要原始导出 PNG 的 SHA-256")
        path = directory / "component-references" / (node_id.replace(":", "-") + "-" + stamp + ".png")
        expect(path == path.resolve(), "本轮组件图归档路径不能通过符号链接重定向")
        source = Path(_text(export.get("path"), "原始导出 PNG 的绝对路径")) if archive else path
        expect(source.is_absolute() and source.is_file() and source.suffix.lower() == ".png",
               "找不到实际 Figma 导出的 PNG")
        data = source.read_bytes()
        expect(sha256(data).hexdigest() == stamp, "Figma 导出图 SHA-256 已变化")
        size = _png(data)
        selected.append({
            **candidates[node_id], "path": str(path), "sha256": stamp,
            "png_size": size, "reason": reason, "use": use, "export": export,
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
            evidence = [*result["mcp_reads"], *(row["export"] for row in record["selected"])]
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


def register(directory, run, key, draft):
    """Validate while prepared and freeze each used original image in this run."""
    expect(isinstance(draft, dict), "需要 Figma 查询和选图记录")
    result, candidates, moment, locators = _queries(directory, run, key, draft.get("lookups"))
    selected, files = _select(directory, key, candidates, draft.get("selected"), locators, archive=True)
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
