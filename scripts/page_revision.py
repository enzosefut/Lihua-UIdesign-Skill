#!/usr/bin/env python3
"""Register and verify a feedback round based on an entire Figma Page."""
import argparse
import json
import re
import shutil
import sys
from hashlib import sha256
from math import isfinite
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from approval_source import parse_timestamp, verify_user_event
from figma_actions import LIBRARY
from shared import digest, expect, lock, read_json, safe_id, write_json

NODE_ID = re.compile(r"\d+:\d+")
FILE_KEY = re.compile(r"[A-Za-z0-9_-]+")
SHA256 = re.compile(r"[a-f0-9]{64}")
LINK_KEYS = {"destinationId", "destinationID", "transitionNodeID", "nodeId", "prototypeStart"}
REF_KEYS = LINK_KEYS | {"id", "componentId", "componentID", "mainComponentId"}
PAGE_VERSION = re.compile(r"\s*[·・｜|—_–-]?\s*第([1-9][0-9]*|[一二三四五六七八九十]+)版$|"
                          r"[\s·・｜|—_–-]+[vV]([1-9][0-9]*)(?:\.[0-9]+)*$")


def _matches(pattern, value):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _word(value):
    return isinstance(value, str) and bool(value.strip())


def _hash(value):
    data = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return sha256(data.encode()).hexdigest()


def _task(task):
    path = Path(task).expanduser().resolve()
    return path.parent if path.name == "workflow.json" else path


def _dir(task):
    path = task / "page-revision"
    expect(not path.is_symlink(), "Page 返修记录目录不能重定向")
    return path


def _file(path, checksum=None):
    expect(not path.is_symlink() and path.is_file(), f"缺实际证据文件 {path}")
    if checksum is not None:
        expect(digest(path) == checksum, f"证据内容与摘要不符 {path}")
    return path


def _freeze(path, data):
    if path.exists() or path.is_symlink():
        expect(read_json(_file(path)) == data, f"已有不同的归档，保留旧证据 {path.name}")
    else:
        write_json(path, data)


def _state(task, state=None):
    return read_json(task / "workflow.json") if state is None else state


def _revision_task(state):
    return (type(state.get("visual_schema")) is int and state["visual_schema"] == 1 and
            state.get("renderer") == "hybrid" and state.get("page_revision_required") is True)


def _plan(task, state):
    expect(_revision_task(state), "先用 page_revision: true 初始化新版混合反馈任务")
    plan = read_json(_file(_dir(task) / "plan.json"))
    expect(plan["id"] == _hash({k: v for k, v in plan.items() if k != "id"}) and
           plan["task"] == str(task) and plan["library_file_key"] == state["figma"]["library_file_key"] and
           plan["file_key"] not in (plan["library_file_key"], LIBRARY), "Page 返修计划或指定源库已变化")
    expect(set(plan["affected"]) <= set(state["screens"]), "本轮受影响屏已移出需求清单")
    if plan["mode"] == "in_place":
        _verify_in_place(state, plan["authorization"])
    return plan


def _verify_in_place(state, authority):
    expect(isinstance(authority, dict) and _word(authority.get("quote")) and
           _word(authority.get("observation")), "原地修改须登记明确的用户原话及其适用范围")
    event = authority["event"]
    verify_user_event(state["approval_binding"], authority["quote"], event, from_chat_id=event["chat_id"])


def _old_delivery(task, version):
    folder = task / "deliveries" / safe_id(version)
    manifest_path = _file(folder / "manifest.json")
    manifest = read_json(manifest_path)
    final = read_json(_file(folder / "final-review.json"))
    submitted = read_json(_file(folder / "submitted.json"))
    manifest_sha = digest(manifest_path)
    expect(manifest["version"] == version and manifest["partial"] is False and
           final["manifest_sha256"] == manifest_sha and final["review"]["version"] == version and
           final["review"]["result"] == "pass" and submitted["version"] == version and
           submitted["status"] == "已交付" and _word(submitted.get("reference")), "须选已签审并登记提交的上一轮交付")
    old = _state(task)
    signed = {}
    for row in manifest["screens"]:
        screen, run_id = safe_id(row["screen"]), safe_id(row["run_id"])
        checked = old["runs"][run_id]
        frame = checked["figma"]
        expect(screen not in signed and checked["screen"] == screen and
               checked["page"] == row["page"] and row["sha256"] == checked["sha256"] == frame["image_sha256"] and
               run_id == frame["run_id"] and _matches(SHA256, frame["structure_sha256"]), "上轮交付与签审画板不一致")
        relative = Path(row["file"])
        expect(relative.parts == ("PNG", relative.name) and manifest["files"][row["file"]] == row["sha256"],
               "上轮 PNG 路径或摘要无效")
        png = _file(folder / relative, row["sha256"])
        signed[screen] = {**frame, "path": str(png), "sha256": row["sha256"], "screen": screen}
    expect(signed, "上一轮缺少已交付画板")
    if _revision_task(old):
        check_id = verify_delivery(task, manifest, final["review"], state=old)
        previous = _plan(task, old)
        registry = require_target(task, old["figma"], state=old)
        for screen, origin in previous["signed"].items():
            if screen in signed:
                continue
            expect(screen not in previous["affected"], "上一轮交付缺受影响屏")
            png = _file(_dir(task) / "png" / (origin["sha256"] + ".png"), origin["sha256"])
            origin_identity = origin.get("inherited_from") or {
                k: origin[k] for k in ("file_key", "page_id", "frame_id", "run_id")}
            signed[screen] = {**origin, "file_key": registry["file_key"], "page_id": registry["page_id"],
                              "frame_id": registry["frames"][screen], "path": str(png),
                              "inherited_from": origin_identity, "page_revision_check": check_id}
    return signed, manifest_sha


def _old_presentation(task, reference):
    """Resolve screens actually shown to the user before package submission."""
    old = _state(task)
    shown = [row for row in old.get("presentations", [])
             if row["kind"] in ("sample", "screens") and row["reference"] == reference]
    expect(_word(reference) and len(shown) == 1 and shown[0]["runs"], "需要唯一的真实样板或阶段展示定位")
    display = shown[0]
    timestamp = parse_timestamp(display["shown_at"])
    signed = {}
    for run_id in display["runs"]:
        run = old["runs"][safe_id(run_id)]
        screen = safe_id(run["screen"])
        frame = run["figma"]
        journal = read_json(_file(task / "runs" / run_id / "run.json"))
        expect(screen not in signed and run_id == frame["run_id"] and
               run["kind"] in ("base", "state") and not run.get("figma_stale") and
               (display["kind"] == "screens" or run["kind"] == "base") and
               timestamp >= parse_timestamp(run["reviewed_at"]) and
               run["sha256"] == frame["image_sha256"] and _matches(SHA256, frame["structure_sha256"]) and
               journal["status"] in ("accepted", "finished") and
               _hash({**journal, "status": "accepted"}) == run["journal_sha256"] and
               all(journal["captures"][-1].get(key) == value for key, value in frame.items()),
               f"真实展示记录与已签审画板不一致 {screen}")
        png = Path(run["image"])
        expect(png.is_absolute() and task in png.parents, "已展示 PNG 须来自旧任务真实归档")
        signed[screen] = {**frame, "path": str(_file(png, run["sha256"])), "sha256": run["sha256"],
                          "screen": screen}
    return signed, _hash(display)


def _ordinal(number):
    digits = "一二三四五六七八九"
    if number < 10:
        return digits[number - 1]
    if number >= 100:
        return str(number)
    tens, ones = divmod(number, 10)
    return (digits[tens - 1] if tens > 1 else "") + "十" + (digits[ones - 1] if ones else "")


def _page_title(plan, source_name):
    """Base the next title on the actual page and any previously registered ordinal."""
    expect(_word(source_name), "源 Page 缺少实际名称")
    source_name = source_name.strip()
    version = max(1, plan.get("source_page_version", 1))
    match = PAGE_VERSION.search(source_name)
    base_name = source_name
    if match:
        label = match.group(1) or match.group(2)
        number = int(label) if label.isascii() else next((i for i in range(1, 100) if _ordinal(i) == label), None)
        if number is not None:
            version = max(version, number)
            base_name = source_name[:match.start()].rstrip(" ·・｜|—_–-")
    if plan["mode"] == "in_place":
        return source_name, version
    version += 1
    title = f"第{_ordinal(version)}版"
    return plan.get("page_name") or (f"{base_name} · {title}" if base_name else title), version


def prepare(task, spec):
    """Freeze the previous signed delivery and explicitly reviewed impact scope."""
    task = _task(task)
    with lock(task):
        state = _state(task)
        expect(_revision_task(state) and "page_id" not in state["figma"] and not state["runs"],
               "先初始化带 page_revision 的独立任务，再冻结范围和绑定目标")
        sources = spec.get("sources")
        if sources is None:
            sources = [{"task": spec["source_task"], "delivery": spec["source_delivery"]}]
        expect(isinstance(sources, list) and sources, "列出同一源 Page 各组已交付或已展示的版本")
        signed, origins, versions = {}, [], set()
        for entry in sources:
            old = _task(entry["task"])
            expect(task != old, "反馈轮与上一轮须使用不同任务目录")
            expect(("delivery" in entry) != ("presentation" in entry), "每组来源须选定交付版本或真实展示定位")
            if "delivery" in entry:
                group, proof = _old_delivery(old, entry["delivery"])
                identity = {"delivery": entry["delivery"], "manifest_sha256": proof}
            else:
                group, proof = _old_presentation(old, entry["presentation"])
                identity = {"presentation": entry["presentation"], "presentation_sha256": proof}
            aliases = entry.get("aliases", {})
            expect(isinstance(aliases, dict) and set(aliases) <= set(group), "来源的屏号映射无效")
            for screen, frame in group.items():
                screen_id = safe_id(aliases.get(screen, screen))
                expect(screen_id not in signed or signed[screen_id] == frame,
                       f"来源中有不同画板共用屏号 {screen_id}，请指定其屏号映射")
                signed[screen_id] = frame
            origins.append({"task": str(old), **identity, "aliases": aliases})
            earlier = _state(old)
            if _revision_task(earlier):
                previous = require_target(old, earlier["figma"], state=earlier)
                if "page_version" in previous:
                    versions.add(previous["page_version"])
        identities = {(row["file_key"], row["page_id"]) for row in signed.values()}
        expect(len(identities) == 1 and len({row["frame_id"] for row in signed.values()}) == len(signed),
               "选择同一 Figma Page 的上轮制作稿，每屏使用不同实际画板")
        file_key, source_page_id = identities.pop()
        library = state["figma"]["library_file_key"]
        expect(_matches(FILE_KEY, file_key) and file_key not in (library, LIBRARY) and
               _matches(NODE_ID, source_page_id) and
               all(_matches(NODE_ID, row["frame_id"]) for row in signed.values()), "旧稿必须位于实际制作文件")
        affected, assessments = spec["affected"], spec["same_kind"]
        expect(isinstance(affected, dict) and affected and
               set(affected) <= set(signed) & set(state["screens"]) and all(map(_word, affected.values())),
               "列出本轮要改的已交付或已展示屏和各自原因")
        expect(isinstance(assessments, dict) and set(affected) <= set(assessments) <= set(signed),
               "记录受影响屏和同类屏的影响判断")
        for screen, observation in assessments.items():
            expect(isinstance(observation, dict) and observation.get("change") is (screen in affected) and
                   _word(observation.get("reason")), f"核对同类范围的改动决定及原因 {screen}")
        mode = spec.get("mode", "clone")
        expect(mode in ("clone", "in_place"), "Page 模式须为 clone 或 in_place")
        plan = {"schema": 1, "task": str(task), "mode": mode, "file_key": file_key, "library_file_key": library,
                "source_page_id": source_page_id, "sources": origins,
                "signed": signed, "affected": affected, "same_kind": assessments}
        bases = {p['base'] for p in state.get('pages', []) if set(p['screens']) & set(affected)}
        read_only = bases - set(affected)
        if read_only:
            expect(read_only <= set(signed) and read_only <= set(assessments),
                   '只改状态时也要登记同页已审基准，标记 change=false，仅用于复核')
            plan['protected_bases'] = sorted(read_only)
        expect(len(versions) <= 1, "同一源 Page 的历史版本序号有冲突")
        if versions:
            plan["source_page_version"] = versions.pop()
        if "page_name" in spec:
            expect(mode == "clone" and _word(spec["page_name"]), "副本名称须填写非空文字")
            plan["page_name"] = spec["page_name"].strip()
        if mode == "in_place":
            _verify_in_place(state, spec["authorization"])
            plan["authorization"] = spec["authorization"]
        plan["id"] = _hash(plan)
        _freeze(_dir(task) / "plan.json", plan)
        return plan


def _ref(item):
    ref = item.get("call_reference")
    expect(isinstance(ref, dict) and _word(ref.get("chat")) and _word(ref.get("call_id")),
           "保存实际 Figma MCP 调用定位")
    return ref["chat"], ref["call_id"]


def _distinct(refs):
    expect(len(refs) == len(set(refs)), "Page 回读、复制和导出须分别保留各次实际调用")


def _capture_tag(text):
    # This lightweight check detects mixed pagination. The archived evidence
    # and source version are separately bound with SHA-256.
    tag = 2166136261
    for character in text:
        tag = ((tag ^ ord(character)) * 16777619) & 0xffffffff
    return tag


def _read(plan, capture, page_id):
    refs, chunks = [], []
    offset, total, tag = 0, None, None
    for call in capture["reads"]:
        expect(call.get("tool") == "use_figma", "整页回读须来自官方 use_figma")
        refs.append(_ref(call))
        part = call["result"]
        text = part["payload"]
        if total is None:
            total, tag = part["total"], part["capture_tag"]
        expect(part["file_key"] == plan["file_key"] and part["page_id"] == page_id and
               offset is not None and part["offset"] == offset and part["total"] == total and
               part["capture_tag"] == tag and
               isinstance(text, str) and bool(text) and type(total) is int and offset + len(text) <= total,
               "Page 快照缺页、版本有变化或来自其他文件")
        offset += len(text)
        expect(part["next_offset"] == (offset if offset < total else None), "Page 快照分页位置异常")
        offset = part["next_offset"]
        chunks.append(text)
    expect(chunks and offset is None, "须回读完整 Page，直到 next_offset 为空")
    payload = "".join(chunks)
    expect(type(tag) is int and _capture_tag(payload) == tag, "Page 快照分页中途有变化")
    document = json.loads(payload)
    expect(document["file_key"] == plan["file_key"] and document["page_id"] == page_id and
           page_id in document["page_ids"], "实际 Page 身份不符")
    rows, ids, next_children = {}, set(), {}
    for row in document["nodes"]:
        node_id, path = row["id"], row["path"]
        expect(isinstance(node_id, str) and node_id not in ids and path not in rows and
               isinstance(row["data"], dict), "发现无效或重复 Page 节点")
        if path:
            parent, _, child = path.rpartition("/")
            expect(parent in rows and child == str(next_children.get(parent, 0)) and
                   row["parent_id"] == rows[parent]["id"] and row["type"] != "PAGE", "Page 结构次序或父子关系不一致")
            next_children[parent] = int(child) + 1
        else:
            expect(not rows and node_id == page_id and row["type"] == "PAGE" and
                   row["parent_id"] is None, "Page 根节点缺失")
        ids.add(node_id)
        rows[path] = row
    expect(len(rows) > 1, "不可用空白页冒充原页或副本")
    return document, rows, refs


def _boards(rows, delivered):
    boards = {}
    unseen = set(delivered)
    for path, row in rows.items():
        if row["type"] != "FRAME":
            continue
        node_id = row["id"]
        parent, _, _ = path.rpartition("/")
        inside_frame = False
        while parent:
            if rows[parent]["type"] == "FRAME":
                inside_frame = True
                break
            parent = parent.rpartition("/")[0]
        if not inside_frame or node_id in unseen:
            boards[path] = node_id
        unseen.discard(node_id)
    expect(not unseen, "整页内缺少上一轮实际已交付画板")
    return boards


def _png(task, checksum, alternate):
    directory = _dir(task) / "png"
    expect(not directory.is_symlink(), "Page 导出归档不能重定向")
    archived = directory / (checksum + ".png")
    if archived.exists() or archived.is_symlink():
        path = _file(archived, checksum)
    else:
        path = _file(alternate, checksum)
    with path.open("rb") as stream:
        header = stream.read(24)
    expect(header.startswith(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR") and
           len(header) == 24 and int.from_bytes(header[16:20], "big") and
           int.from_bytes(header[20:24], "big"), "须登记实际导出的 PNG")
    return path


def _capture(task, plan, capture, page_id, delivered):
    doc, rows, refs = _read(plan, capture, page_id)
    boards = _boards(rows, delivered)
    outputs = capture["exports"]
    expect(isinstance(outputs, dict) and set(outputs) == set(boards.values()), "每个画板均须登记实际同尺度 PNG")
    pngs, files, export_refs = {}, {}, {}
    for path, node_id in boards.items():
        item = outputs[node_id]
        ref = _ref(item)
        expect(ref not in export_refs or item.get("tool") == export_refs[ref] == "download_assets",
               "仅同一次批量下载可为多个画板登记同一调用")
        export_refs[ref] = item.get("tool")
        checksum = item["sha256"]
        source_path = Path(item["path"])
        expect(item["file_key"] == plan["file_key"] and item["page_id"] == page_id and
               item["frame_id"] == node_id and item["tool"] in ("download_assets", "get_screenshot", "use_figma") and
               _matches(SHA256, checksum) and source_path.is_absolute(), "PNG 与实际文件、Page 或画板不符")
        files[checksum] = _png(task, checksum, source_path)
        pngs[path] = checksum
    refs.extend(export_refs)
    _distinct(refs)
    return {"document": doc, "rows": rows, "pngs": pngs, "files": files, "refs": refs}


def _normalized(value, ids, key=None):
    if isinstance(value, dict):
        return {k: _normalized(v, ids, k) for k, v in value.items()}
    if isinstance(value, list):
        return [_normalized(v, ids, key) for v in value]
    if key in REF_KEYS and isinstance(value, str) and value in ids:
        return {"page_path": ids[value]}
    return value


def _normalize(rows, *, source=False):
    # Page.clone keeps the source local masters and inserts instances on the new Page.
    # Compare the real original IDs and keys, never replace an unrelated component.
    ids = {row["id"]: path for path, row in rows.items() if row["type"] != "COMPONENT"}
    normalized = {}
    for path, row in rows.items():
        kind = "INSTANCE" if source and row["type"] == "COMPONENT" else row["type"]
        normalized[path] = (kind, row["name"] if path else "", _normalized(row["data"], ids))
    return normalized


def _check_links(data, old_ids, file_key):
    if isinstance(data, list):
        for value in data:
            _check_links(value, old_ids, file_key)
    if isinstance(data, dict):
        for key, value in data.items():
            if key in LINK_KEYS and isinstance(value, str):
                expect(value not in old_ids, f"原型连线指回旧页节点 {value}")
            if key == "url" and isinstance(value, str):
                url = urlsplit(value)
                if url.hostname in ("figma.com", "www.figma.com") and file_key in url.path.split("/"):
                    links = parse_qs(url.query).get("node-id", [])
                    expect(not any(link.replace("-", ":") in old_ids for link in links),
                           "原型 URL 指回旧 Page")
            _check_links(value, old_ids, file_key)


def _verify_source(plan, original):
    signed = {row["frame_id"]: row["sha256"] for row in plan["signed"].values()}
    expect(all(original["pngs"][path] == signed[node["id"]] for path, node in original["rows"].items()
               if node["id"] in signed), "原画板的重新导出与上一轮已交付 PNG 不同，先核对导出与版本")
    protected = {plan["signed"][s]["frame_id"] for s in plan["affected"]}
    edited = {p for p, row in original["rows"].items() if row["id"] in protected}
    for path, row in original["rows"].items():
        if row["type"] not in ("COMPONENT", "COMPONENT_SET"):
            continue
        expect(not any(_under(path, p) or _under(p, path) for p in edited),
               "修改范围与页内主组件重叠，不能改主组件或其子层")
        if plan["mode"] == "clone":
            data = row["data"]
            expect(row["type"] == "COMPONENT" and data.get("mainComponentId") == row["id"]
                   and _word(data.get("mainComponentKey")), "无法核实页内主组件，已停止复制")
    return {row["id"]: path for path, row in original["rows"].items()}


def _archive(task, *captures):
    directory = _dir(task) / "png"
    expect(not directory.is_symlink(), "Page 导出归档不能重定向")
    directory.mkdir(exist_ok=True)
    for capture in captures:
        for checksum, path in capture["files"].items():
            dest = directory / (checksum + ".png")
            if path != dest and not dest.exists():
                pending = dest.with_suffix(".tmp")
                expect(not pending.is_symlink(), "PNG 临时文件不能重定向")
                try:
                    shutil.copyfile(path, pending)
                    _file(pending, checksum)
                    pending.replace(dest)
                finally:
                    pending.unlink(missing_ok=True)


def register(task, evidence):
    """Record the original and its independently read, untouched whole-Page copy."""
    task = _task(task)
    with lock(task):
        state = _state(task)
        plan = _plan(task, state)
        original_id = plan["source_page_id"]
        original = _capture(task, plan, evidence["source"], original_id,
                            [row["frame_id"] for row in plan["signed"].values()])
        source_ids = _verify_source(plan, original)
        source_name = original["rows"][""]["name"]
        page_name, page_version = _page_title(plan, source_name)
        screens = {screen: source_ids[row["frame_id"]] for screen, row in plan["signed"].items()}
        refs = list(original["refs"])
        if plan["mode"] == "clone":
            clone = evidence["clone"]
            result = clone["result"]
            page_id = result["page_id"]
            expect(clone.get("tool") == "use_figma" and
                   result["status"] in ("created", "existing") and _matches(NODE_ID, page_id) and
                   result["file_key"] == plan["file_key"] and result["source_page_id"] == original_id and
                   page_id != original_id and page_id not in original["document"]["page_ids"] and
                   result["plan_id"] == plan["id"] and
                   result["source_sha256"] == _hash(original["document"]), "原生 Page 复制回执与本轮源 Page 不符")
            refs.append(_ref(clone))
            if result["status"] == "created":
                expect(result["createdNodeIds"] == result["mutatedNodeIds"] == [page_id],
                       "整页复制只能写入返回的新 Page")
            else:
                refs.append(_ref(clone["original_attempt"]))
                expect(result["createdNodeIds"] == result["mutatedNodeIds"] == [],
                       "重试只能返回已登记的同一副本")
            # First read only the whole-page topology to resolve the delivered counterpart IDs by path.
            _, rows, _ = _read(plan, evidence["target"], page_id)
            expect(set(screens.values()) <= set(rows), "Page 副本缺少上一轮交付画板")
            expect(rows[""]["name"] == result.get("page_name") == page_name,
                   f"实际副本页名与本轮登记不符，预期 {page_name}")
            target = _capture(task, plan, evidence["target"], page_id, [rows[p]["id"] for p in screens.values()])
            expect(target["document"]["marker"] == plan["id"] and
                   set(source_ids).isdisjoint(row["id"] for row in target["rows"].values()),
                   "Page 副本与原页须拥有独立的实际节点 ID 和本轮复制标记")
            for row in target["rows"].values():
                _check_links(row["data"], source_ids, plan["file_key"])
            expect(_normalize(original["rows"], source=True) == _normalize(target["rows"]) and
                   original["pngs"] == target["pngs"], "副本缺图层、布局、绑定、连线或画板 PNG 与原页不同")
            refs.extend(target["refs"])
        else:
            expect("clone" not in evidence and "target" not in evidence, "用户明确选择了原地修改")
            page_id, target = original_id, original
        _distinct(refs)
        _archive(task, original, target)
        root = _dir(task)
        _freeze(root / "baseline.json", evidence)
        record = {"plan_id": plan["id"], "file_key": plan["file_key"], "page_id": page_id,
                  "library_file_key": plan["library_file_key"], "mode": plan["mode"],
                  "frames": {screen: target["rows"][path]["id"] for screen, path in screens.items()},
                  "paths": screens, "page_name": target["rows"][""]["name"], "page_version": page_version,
                  "baseline_sha256": digest(root / "baseline.json")}
        _freeze(root / "registration.json", record)
        return record


def require_target(task, target, *, state=None):
    """Read-only bind / write guard. Return the registration or None for ordinary tasks."""
    task = _task(task)
    state = _state(task, state)
    if not _revision_task(state):
        return None
    plan = _plan(task, state)
    root = _dir(task)
    record = read_json(_file(root / "registration.json"))
    baseline = read_json(_file(root / "baseline.json", record["baseline_sha256"]))
    expect(record["plan_id"] == plan["id"] and record["mode"] == plan["mode"] and
           record["file_key"] == plan["file_key"] and record["library_file_key"] == plan["library_file_key"] and
           record["file_key"] != record["library_file_key"] and
           (record["page_id"] == plan["source_page_id"]) == (plan["mode"] == "in_place") and
           all(target.get(k) == record[k] for k in ("file_key", "page_id", "library_file_key")),
           "本轮只能绑定获准的实际 Page，不能覆盖旧页或写入源库")
    stage = "target" if plan["mode"] == "clone" else "source"
    doc, rows, _ = _read(plan, baseline[stage], record["page_id"])
    expect((stage != "target" or doc["marker"] == plan["id"]) and
           rows[""]["name"] == record.get("page_name", rows[""]["name"]) and
           set(record["paths"]) == set(record["frames"]) == set(plan["signed"]) and
           all(rows.get(path, {}).get("id") == record["frames"][screen]
               for screen, path in record["paths"].items()), "登记画板与实际副本回读不符")
    return record


def require_frame(task, target, screen, frame_id=None, *, state=None, read_only=False):
    """Return the affected screen's existing counterpart ID; assert a supplied ID."""
    record = require_target(task, target, state=state)
    if record is None:
        return None
    plan = _plan(_task(task), _state(_task(task), state))
    scope = plan.get('protected_bases', []) if read_only else plan["affected"]
    expect(screen in scope and screen in record["frames"], f"屏 {screen} 不在本轮反馈范围")
    expected = record["frames"][screen]
    expect(_matches(NODE_ID, expected) and (frame_id is None or frame_id == expected),
           f"只能在 {screen} 的已登记 Page 节点 {expected} 原位置修订")
    return expected


def source(task, target, screen, *, state=None):
    """Return the real exported PNG of the previous signed frame as a frozen revision input."""
    task = _task(task)
    record = require_target(task, target, state=state)
    if record is None:
        return None
    plan = _plan(task, _state(task, state))
    protected = screen in plan.get('protected_bases', [])
    expect(protected or screen in plan["affected"], f"屏 {screen} 不在本轮反馈范围")
    row = plan["signed"][screen]
    path = _file(_dir(task) / "png" / (row["sha256"] + ".png"), row["sha256"])
    return {**row, "path": str(path), "read_only": protected}


def _under(path, ancestor):
    return path == ancestor or path.startswith(ancestor + "/")


def _signed_now(plan, registry, state):
    signed = {}
    for screen in plan["affected"]:
        run_id = state["current"].get(screen)
        expect(run_id in state["runs"], f"缺本轮已签审的受影响屏 {screen}")
        run = state["runs"][run_id]
        frame = run.get("figma", {})
        expect(run["screen"] == screen and not run.get("figma_stale") and
               run_id == frame.get("run_id") and run.get("sha256") == frame.get("image_sha256") and
               _matches(SHA256, frame.get("structure_sha256")) and _matches(SHA256, frame.get("image_sha256")) and
               (frame.get("file_key"), frame.get("page_id"), frame.get("frame_id")) ==
               (registry["file_key"], registry["page_id"], registry["frames"][screen]),
               f"受影响屏 {screen} 的签审未绑定实际 Page 画板")
        signed[screen] = {key: frame[key] for key in ("run_id", "frame_id", "image_sha256", "structure_sha256")}
    return signed


def _frame_position(row):
    data = row["data"]
    position = data.get("page_revision_position")
    transform = data.get("relativeTransform")
    if position is None and isinstance(transform, list) and len(transform) == 2 and all(
        isinstance(axis, list) and len(axis) == 3 for axis in transform
    ):
        position = [transform[0][2], transform[1][2]]
    expect(isinstance(position, list) and len(position) == 2 and
           all(type(value) in (int, float) and isfinite(value) for value in position),
           f"缺少根画板实际 x/y {row['id']}")
    return position


def _final(task, state, plan, registry, baseline, evidence):
    signed = _signed_now(plan, registry, state)
    paths = registry["paths"]
    affected_paths = {paths[screen] for screen in signed}
    expect(not any(a != b and _under(a, b) for a in paths.values() for b in affected_paths),
           "受影响画板内包含另一交付画板，请把范围拆为可独立修订的 Page")
    original_id = plan["source_page_id"]
    original_ids = [row["frame_id"] for row in plan["signed"].values()]
    before_source = _capture(task, plan, baseline["source"], original_id, original_ids)
    before_target = before_source
    used = list(before_source["refs"])
    if plan["mode"] == "clone":
        before_target = _capture(task, plan, baseline["target"], registry["page_id"], registry["frames"].values())
        used.extend(before_target["refs"])
        used.append(_ref(baseline["clone"]))
        if "original_attempt" in baseline["clone"]:
            used.append(_ref(baseline["clone"]["original_attempt"]))
    now = _capture(task, plan, evidence["target"], registry["page_id"], registry["frames"].values())
    refs = list(now["refs"])
    expect(now["rows"][""]["name"] == before_target["rows"][""]["name"],
           "实际目标 Page 已改名，须恢复登记的页名")
    expect(now["document"]["marker"] == before_target["document"]["marker"],
           "目标 Page 的本轮复制标记已变化")
    if plan["mode"] == "clone":
        original = _capture(task, plan, evidence["source"], original_id, original_ids)
        refs.extend(original["refs"])
        expect(original["document"]["marker"] == before_source["document"]["marker"] and
               original["rows"] == before_source["rows"] and original["pngs"] == before_source["pngs"],
               "原 Page 自本轮基线后已发生变化")
        old_ids = {row["id"] for row in original["rows"].values()}
        for row in now["rows"].values():
            _check_links(row["data"], old_ids, plan["file_key"])
    _distinct(used + refs)
    for path, row in now["rows"].items():
        if row["type"] in ("COMPONENT", "COMPONENT_SET"):
            expect(not any(_under(path, root) for root in affected_paths),
                   "禁止在反馈改稿范围内创建或替换主组件")
    for path in affected_paths:
        before, after = before_target["rows"][path], now["rows"].get(path)
        expect(after and all(after[k] == before[k] for k in ("id", "parent_id", "type")),
               f"已登记的目标画板被移动、移除或替换 {before['id']}")
        expect(_frame_position(before) == _frame_position(after), f"根画板 x/y 发生变化 {before['id']}")
    def protected(rows):
        return {path: row for path, row in rows.items()
                if not any(_under(path, editable) for editable in affected_paths)}
    expect(protected(before_target["rows"]) == protected(now["rows"]) and
           protected(before_target["pngs"]) == protected(now["pngs"]),
           "范围外图层结构或未改画板 PNG 发生变化")
    for screen, frame in signed.items():
        expect(now["pngs"][paths[screen]] == frame["image_sha256"], f"终审 PNG 与当前签审版本不一致 {screen}")
    _archive(task, now)
    return signed, refs


def recheck(task, evidence):
    """Save an append-only whole-Page check and invalidate older checks on drift."""
    task = _task(task)
    with lock(task):
        state = _state(task)
        plan = _plan(task, state)
        registry = require_target(task, state["figma"], state=state)
        root = _dir(task)
        baseline = read_json(_file(root / "baseline.json", registry["baseline_sha256"]))
        latest_path = root / "latest.json"
        if latest_path.exists():
            previous_id = read_json(_file(latest_path))["id"]
            expect(_matches(SHA256, previous_id), "终审回读标识无效")
            previous = read_json(_file(root / "checks" / (previous_id + ".json")))
            expect(_hash(previous) == previous_id, "终审回读证据已变化")
            if (previous["evidence"] == evidence and previous["passed"] and
                    previous["signed"] == _signed_now(plan, registry, state)):
                return {"page_revision_check": previous_id, "passed": True}
        record = {"plan_id": plan["id"], "registration_sha256": digest(root / "registration.json"),
                  "evidence": evidence}
        try:
            signed, refs = _final(task, state, plan, registry, baseline, evidence)
            for path in (root / "checks").glob("*.json"):
                previous = read_json(_file(path))
                expect(not (set(map(tuple, previous.get("refs", []))) & set(refs)), "不能重放以前的终审调用")
            record.update(signed=signed, refs=[list(ref) for ref in refs], passed=True)
        except (ValueError, KeyError, TypeError, OSError) as exc:
            record.update(passed=False, issue=str(exc))
        check_id = _hash(record)
        _freeze(root / "checks" / (check_id + ".json"), record)
        write_json(root / "latest.json", {"id": check_id})
        return {"page_revision_check": check_id, "passed": record["passed"],
                **({"issue": record["issue"]} if not record["passed"] else {})}


def verify_delivery(task, certificate, report, *, state=None):
    """Read-only guard for final signing and submission. Never grant production or approval."""
    task = _task(task)
    state = _state(task, state)
    record = require_target(task, state.get("figma"), state=state)
    if record is None:
        return None
    root = _dir(task)
    plan = _plan(task, state)
    requested = report.get("page_revision_check")
    latest = read_json(_file(root / "latest.json"))["id"]
    expect(_matches(SHA256, requested) and requested == latest, "终审须关联最新通过的全 Page 回读")
    actual = read_json(_file(root / "checks" / (requested + ".json")))
    current = _signed_now(plan, record, state)
    expect(_hash(actual) == requested and actual["passed"] is True and actual["plan_id"] == plan["id"] and
           actual["registration_sha256"] == digest(root / "registration.json") and actual["signed"] == current,
           "全 Page 回读已失效，重新核对当前受影响稿和未改画板")
    screens = {r["screen"]: r for r in certificate["screens"]}
    expect(len(screens) == len(certificate["screens"]) and set(current) <= set(screens) and
           all((screens[screen]["run_id"], screens[screen]["sha256"]) ==
               (frame["run_id"], frame["image_sha256"]) for screen, frame in current.items()),
           "交付清单未覆盖所有受影响屏当前已签审版本")
    baseline = read_json(_file(root / "baseline.json", record["baseline_sha256"]))
    png_hashes = {item["sha256"] for receipt in (baseline, actual["evidence"])
                  for side in ("source", "target") for item in receipt.get(side, {}).get("exports", {}).values()}
    for checksum in png_hashes:
        expect(_matches(SHA256, checksum), "Page 回读中有无效 PNG 摘要")
        _file(root / "png" / (checksum + ".png"), checksum)
    return requested


def script(task, action, *, page=None, offset=0, source_evidence=None):
    """Prepare self-contained plain JavaScript; network and editing stay with MCP."""
    task = _task(task)
    plan = _plan(task, _state(task))
    params = {key: plan[key] for key in ("file_key", "library_file_key")}
    params["action"] = action
    if action == "read":
        expect(_matches(NODE_ID, page), "指定要实际回读的 Page ID")
        params.update(page_id=page, offset=offset)
    else:
        expect(action == "clone" and plan["mode"] == "clone" and source_evidence is not None,
               "生成整页复制代码前须完成源 Page 回读")
        expect(not (_dir(task) / "registration.json").exists(), "本轮 Page 已登记，无需再执行整页复制")
        original_id = plan["source_page_id"]
        original = _capture(task, plan, source_evidence, original_id,
                            [row["frame_id"] for row in plan["signed"].values()])
        _verify_source(plan, original)
        source_name = original["rows"][""]["name"]
        page_name, _ = _page_title(plan, source_name)
        expect(page_name != source_name, "副本页名须与源 Page 不同")
        params.update(page_id=original_id, plan_id=plan["id"], name=page_name, source_name=source_name,
                      source_sha256=_hash(original["document"]), page_ids=original["document"]["page_ids"],
                      roots=[n["id"] for n in original["rows"].values() if n["parent_id"] == original_id],
                      node_count=len(original["rows"]))
    template = Path(__file__).with_suffix(".js").read_text(encoding="utf-8")
    return template.replace("const plan = null", "const plan = " + json.dumps(params, ensure_ascii=False), 1)


def boards(task, page_id, evidence, *, source_evidence=None):
    """List exactly which real frame IDs need an export for this readback."""
    task = _task(task)
    plan = _plan(task, _state(task))
    _, rows, _ = _read(plan, evidence, page_id)
    delivered = [row["frame_id"] for row in plan["signed"].values()]
    if page_id != plan["source_page_id"]:
        root = _dir(task)
        if (root / "registration.json").exists():
            registered = read_json(_file(root / "registration.json"))
            expect(page_id == registered["page_id"], "须导出已登记副本的画板")
            delivered = list(registered["frames"].values())
        else:
            expect(source_evidence is not None, "登记前用源 Page 快照核对对应画板位置")
            _, original, _ = _read(plan, source_evidence, plan["source_page_id"])
            positions = {row["id"]: path for path, row in original.items()}
            expect(all(positions.get(node_id) in rows for node_id in delivered), "Page 副本未覆盖交付画板")
            delivered = [rows[positions[node_id]]["id"] for node_id in delivered]
    return [{"frame_id": node_id, "name": rows[path]["name"]}
            for path, node_id in _boards(rows, delivered).items()]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("prepare", "register", "recheck"):
        command = commands.add_parser(name)
        command.add_argument("task", type=Path)
        command.add_argument("json", type=Path)
    reader = commands.add_parser("read-script")
    reader.add_argument("task", type=Path)
    reader.add_argument("page")
    reader.add_argument("--offset", type=int, default=0)
    list_boards = commands.add_parser("boards")
    list_boards.add_argument("task", type=Path)
    list_boards.add_argument("page")
    list_boards.add_argument("json", type=Path)
    list_boards.add_argument("--source", type=Path)
    copier = commands.add_parser("clone-script")
    copier.add_argument("task", type=Path)
    copier.add_argument("source", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "read-script":
            print(script(args.task, "read", page=args.page, offset=args.offset), end="")
            return 0
        if args.command == "clone-script":
            print(script(args.task, "clone", source_evidence=read_json(args.source)), end="")
            return 0
        if args.command == "boards":
            source_rows = read_json(args.source) if args.source else None
            result = boards(args.task, args.page, read_json(args.json), source_evidence=source_rows)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        action = {"prepare": prepare, "register": register, "recheck": recheck}[args.command]
        result = action(args.task, read_json(args.json))
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result.get("passed", True) else 1
    except (KeyError, ValueError, TypeError, OSError) as err:
        print(str(err), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
