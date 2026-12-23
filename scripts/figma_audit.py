"""Check the recorded Figma structure for a hybrid screen."""
import argparse
import json
import sys
from collections import Counter
from math import isclose, isfinite
from pathlib import Path

from shared import expect, read_json

BUTTON_FAMILY = "03 Control 控制类/Button 按钮"
BUTTON_HEIGHTS = {"large": 48, "medium": 40, "small": 32}
EDITABLE_NODES = {"RECTANGLE", "ELLIPSE", "VECTOR", "LINE", "POLYGON", "STAR", "BOOLEAN_OPERATION"}
PAGE_FIELDS = {"offset", "total", "next_offset"}
IDENTITY_FIELDS = ("file_key", "page_id", "frame_id", "width", "height")


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _number(value):
    return type(value) in (float, int) and isfinite(value)


def _variant(value):
    if not isinstance(value, str):
        return value
    parts = value.split(",")
    if not all("=" in part for part in parts):
        return value.strip()
    return dict(tuple(s.strip() for s in part.split("=", 1)) for part in parts)


def _button_size(family, variant):
    return variant.get("size") if family == BUTTON_FAMILY and isinstance(variant, dict) else None


def _same(actual, expected):
    return isclose(actual, expected, rel_tol=0, abs_tol=0.001)


def _signature(page):
    return {key: value for key, value in page.items() if key not in PAGE_FIELDS | {"nodes"}}


def merge_pages(pages):
    """Assemble sequential readbacks and reject missing or incompatible pages."""
    expect(isinstance(pages, list) and bool(pages), "缺少 Figma 节点读回")
    header = None
    nodes = []
    total = None
    for page in pages:
        expect(isinstance(page, dict) and isinstance(page.get("nodes"), list), "Figma 读回页缺少节点")
        expect(type(page.get("offset")) is int and page["offset"] == len(nodes), "Figma 读回页缺失或重复")
        expect(type(page.get("total")) is int and page["total"] >= 0, "Figma 读回页缺少节点总数")
        signature = _signature(page)
        if header is None:
            header = signature
            total = page["total"]
        expect(header == signature and total == page["total"], "分页期间画板身份或结构已变化")
        nodes.extend(page["nodes"])
        expect(len(nodes) <= total and (page["nodes"] or total == 0), "Figma 读回分页节点数不一致")
        next_offset = len(nodes) if len(nodes) < total else None
        expect("next_offset" in page and page["next_offset"] == next_offset, "Figma 读回分页位置不一致")
    expect(len(nodes) == total, "先补齐所有 Figma 读回页")
    return {**header, "nodes": nodes}


def _nodes(snapshot):
    frame_id = snapshot["frame_id"]
    rows = snapshot.get("nodes")
    expect(isinstance(rows, list) and bool(rows), "画板没有节点读回")
    if "node_ids" in snapshot:
        expect(snapshot["node_ids"] == [row.get("id") for row in rows if isinstance(row, dict)],
               "画板节点清单和读回不一致")
    registered = {frame_id: snapshot}
    visible = {frame_id: True}
    for node in rows:
        expect(isinstance(node, dict), "画板节点记录无效")
        node_id = node.get("id")
        expect(_text(node_id) and node_id not in registered, "画板节点缺少 ID 或 ID 重复")
        parent_id = node.get("parent_id")
        expect(isinstance(parent_id, str) and parent_id in registered, f"{node_id} 父节点缺失或未按层级顺序读回")
        expect(_text(node.get("type")) and isinstance(node.get("name"), str), f"{node_id} 节点类型或名称缺失")
        expect(type(node.get("visible")) is bool, f"{node_id} 缺少可见性记录")
        expect(all(_number(node.get(k)) for k in ("x", "y", "width", "height")) and
               node["width"] >= 0 and node["height"] >= 0, f"{node_id} 缺少有效几何")
        opacity = node.get("opacity", 1)
        expect(_number(opacity) and 0 <= opacity <= 1, f"{node_id} 透明度无效")
        visible[node_id] = visible[parent_id] and node["visible"] and opacity > 0
        registered[node_id] = node
    return rows, registered, visible


def _selection(selected):
    expect(isinstance(selected, list) and bool(selected), "缺少来自当轮设计系统查询的实际选件")
    specifications = {}
    required = Counter()
    for item in selected:
        expect(isinstance(item, dict), "设计系统选件记录无效")
        key = item.get("key")
        expect(_text(key) and key not in specifications and _text(item.get("family")) and _text(item.get("variant")),
               "设计系统选件缺 key、组件族或变体，或 key 重复")
        use = item.get("use", "instance")
        expect(use in ("instance", "reference"), f"{key} 使用方式无效")
        if use == "reference":
            expect(_text(item.get("reason")), f"{key} 只作参考时需记录用途")
        else:
            required[key] = 1
        specifications[key] = item
    return specifications, required


def _placement_obligations(expected, specifications, required):
    targets = {}
    seen = set()
    if expected is None:
        return targets
    expect(isinstance(expected, list), "实际实例计划必须是列表")
    for entry in expected:
        expect(isinstance(entry, dict), "实际实例计划无效")
        key = entry.get("key")
        expect(isinstance(key, str) and key in specifications, "实际实例计划不属于当轮选件")
        expect(specifications[key].get("use", "instance") == "instance", "只作参考的选件不能列为必需实例")
        node_id = entry.get("node_id")
        count = entry.get("count", 1)
        expect(type(count) is int and count > 0, f"{key} 的实际实例数量无效")
        if node_id is not None:
            expect(_text(node_id) and node_id not in targets and count == 1, "实际实例节点 ID 无效或重复")
            targets[node_id] = key
        else:
            expect(key not in seen, f"{key} 的实际实例数量重复")
            seen.add(key)
            required[key] = count
    return targets


def _check_text(node, issues):
    node_id = node["id"]
    if not isinstance(node.get("text"), str):
        issues.append(f"{node_id} 缺少实际文字")
        return False
    if not node["text"].strip():
        return False
    ranges = node.get("text_ranges")
    valid = isinstance(ranges, list) and bool(ranges) and all(
        isinstance(part, dict) and _number(part.get("fontSize")) and part["fontSize"] > 0 and
        isinstance(part.get("lineHeight"), dict) and part["lineHeight"].get("unit") in ("AUTO", "PIXELS", "PERCENT")
        and (part["lineHeight"]["unit"] == "AUTO" or
             (_number(part["lineHeight"].get("value")) and part["lineHeight"]["value"] >= 0))
        for part in ranges
    )
    if not valid:
        issues.append(f"{node_id} 缺少实际字号或行高")
    return True


def _check_button(node, variant, family, checks, issues):
    size = _button_size(family, variant)
    if size not in BUTTON_HEIGHTS:
        return
    expected = BUTTON_HEIGHTS[size]
    scale = node.get("scale_factor")
    passed = _same(node["height"], expected) and _number(scale) and _same(scale, 1)
    checks.append({
        "id": node["id"], "rule": "button_height", "expected": expected,
        "actual": node["height"], "scale_factor": scale, "passed": passed,
    })
    if not passed:
        issues.append(f"{node['id']} {size} 按钮须保持高度 {expected} 且实例缩放为 1，"
                      f"实测高度 {node['height']}，缩放 {scale}")


def _warn_layout(node, snapshot, warnings):
    node_id = node["id"]
    x, y, width, height = (node[k] for k in ("x", "y", "width", "height"))
    screen_width, screen_height = snapshot["width"], snapshot["height"]
    if node.get("has_image"):
        image_width = max(0, min(x + width, screen_width) - max(x, 0))
        image_height = max(0, min(y + height, screen_height) - max(y, 0))
        if image_width * image_height >= 0.9 * screen_width * screen_height:
            warnings.append(f"{node_id} 图片覆盖近整屏。核实独立素材来源、前后层级和文字可编辑性")
    if node["type"] in ("TEXT", "INSTANCE") and (
        x < -0.1 or y < -0.1 or x + width > screen_width + 0.1 or y + height > screen_height + 0.1
    ):
        warnings.append(f"{node_id} 超出画板边界。实看本版滚动、遮罩、安全区和内容裁切")
    if node.get("text_truncation") == "ENDING":
        warnings.append(f"{node_id} 启用了省略。实看本版是否符合文案与状态要求")


def _attributes_for(node, node_id):
    if not isinstance(node, dict):
        return {}
    if node.get("id") == node_id:
        return node
    for child in node.get("children", []):
        match = _attributes_for(child, node_id)
        if match:
            return match
    return {}


def _binding_keys(bindings, variables, path=""):
    if isinstance(bindings, list):
        return {k: v for i, item in enumerate(bindings)
                for k, v in _binding_keys(item, variables, f"{path}[{i}]").items()}
    if not isinstance(bindings, dict):
        return {}
    if bindings.get("type") == "VARIABLE_ALIAS":
        info = variables.get(bindings.get("id"))
        return {path: info.get("key") if isinstance(info, dict) else None}
    return {key: value for field, item in bindings.items()
            for key, value in _binding_keys(item, variables, f"{path}.{field}" if path else field).items()}


def _check_text_bindings(item, expected, node, ranges, warnings, checks):
    source_node = _attributes_for(item.get("attributes"), expected.get("id")) if expected.get("id") else {}
    bindings = _binding_keys(expected.get("boundVariables"), source_node.get("variables") or {})
    if not bindings:
        return
    variables = node.get("variables") or {}
    fallback = _binding_keys(node.get("bound_variables"), variables)
    observed = [{**fallback, **_binding_keys(part.get("boundVariables"), variables)} for part in ranges]
    for path, target in bindings.items():
        actual = [part.get(path) for part in observed]
        matched = bool(target) and all(value == target for value in actual)
        checks.append({"id": node["id"], "rule": "text_variable_reference", "field": path,
                       "expected": target, "actual": actual, "matched": matched})
        if not matched:
            warnings.append(f"{node['id']} 文字槽 {path} 的变量来源缺失或与源组件不同，需核实实际绑定")


def _check_design_tokens(specifications, instance_text, warnings, checks):
    for instance_id, (key, text_nodes) in instance_text.items():
        item = specifications.get(key)
        if not item:
            continue
        slots = item.get("text_slots", [])
        if not isinstance(slots, list) or not all(isinstance(s, dict) for s in slots):
            continue
        slots = [s for s in slots if s.get("visible") is not False]
        if len(slots) != 1:
            continue
        if len(text_nodes) != 1:
            warnings.append(f"{instance_id} 未定位到所选变体的唯一可见文字槽，需按实际画板查证")
            continue
        expected, node = slots[0], text_nodes[0]
        ranges = node.get("text_ranges")
        if not isinstance(ranges, list) or not ranges or not all(isinstance(part, dict) for part in ranges):
            continue
        reads = {
            "fontSize": [part.get("fontSize") for part in ranges],
            "lineHeight": [part.get("lineHeight") for part in ranges],
            "textStyleId": [part.get("textStyleId") or node.get("text_style_id") for part in ranges],
        }
        field_labels = {"fontSize": "字号", "lineHeight": "行高", "textStyleId": "文字样式"}
        for field, actual in reads.items():
            target = expected.get(field)
            if field == "textStyleId":
                style = expected.get("style")
                source_key = style.get("key") if isinstance(style, dict) else None
                target_key = source_key or expected.get("style_key") or expected.get("textStyleKey")
                if target_key:
                    target = target_key
                    actual = [part.get("styleKey") or node.get("text_style_key") for part in ranges]
            if target:
                matched = all(value == target for value in actual)
                checks.append({"id": node["id"], "rule": "text_reference", "field": field,
                               "expected": target, "actual": actual, "matched": matched})
                if not matched:
                    warnings.append(f"{node['id']} {field_labels[field]}与所选源文字槽不同，需查明实际规范或适配依据")
        _check_text_bindings(item, expected, node, ranges, warnings, checks)


def audit(snapshot, selected, expected=None, *, constraints=None, design=None, strict=False):
    """Check the saved readback without mutating or claiming a fresh live read."""
    issues, warnings, checks, manual = [], [], [], {}
    counts = Counter()
    coverage = {"editable_nodes": 0, "text_nodes": 0, "styled_text_nodes": 0, "nodes_with_bindings": 0,
                "instances": 0, "instance_expectations": 0}
    try:
        expect(isinstance(snapshot, dict) and not set(snapshot) & PAGE_FIELDS, "须提交已汇总的 Figma 画板读回")
        expect(all(_text(snapshot.get(key)) for key in IDENTITY_FIELDS[:3]), "Figma 读回缺少文件、页面或画板身份")
        expect(snapshot.get("frame_type", "FRAME") == "FRAME", "正式画板须为 Figma Frame")
        expect(snapshot.get("frame_visible", True) is True, "正式画板或其上层已隐藏")
        expect(all(_number(snapshot.get(k)) and snapshot[k] > 0 for k in ("width", "height")),
               "Figma 读回缺少有效画板尺寸")
        rows, registered, visible = _nodes(snapshot)
        protection = None
        if strict:
            from component_protection import ComponentProtection

            expect(isinstance(constraints, dict) and constraints.get("components"),
                   "新版正式画板缺少冻结的组件约束")
            protection = ComponentProtection(snapshot, registered, visible, issues, checks, manual)
            # A hidden or off-canvas definition is still a master, not editable screen content.
            for node in [*rows, *snapshot.get("outer_transforms", [])]:
                if node.get("type") in ("COMPONENT", "COMPONENT_SET"):
                    issues.append(f"{node['id']} 主组件或组件集不得进入正式画板的修改范围")
        specifications, required = _selection(selected)
        targets = _placement_obligations(expected, specifications, required)
        coverage["instance_expectations"] = sum(required.values())

        if not required:
            warnings.append("当轮所选组件均只作参考，未登记作实例复用的选件")

        frame_style = snapshot.get("frame_properties")
        if isinstance(frame_style, dict) and frame_style.get("has_image"):
            warnings.append(f"{snapshot['frame_id']} 画板根使用图片填充。核实独立背景素材和实际可编辑层")
        nearest_instance, instance_text = {}, {}
        for node in rows:
            node_id = node["id"]
            kind = node["type"]
            nearest = nearest_instance.get(node["parent_id"])
            nearest_instance[node_id] = node_id if kind == "INSTANCE" else nearest
            if not visible[node_id]:
                continue
            _warn_layout(node, snapshot, warnings)
            if node.get("bound_variables"):
                coverage["nodes_with_bindings"] += 1
            if kind == "TEXT" and _check_text(node, issues):
                coverage["text_nodes"] += 1
                if nearest in instance_text:
                    instance_text[nearest][1].append(node)
                ranges = node.get("text_ranges")
                if node.get("text_style_id") or (isinstance(ranges, list) and any(
                    isinstance(part, dict) and part.get("textStyleId") for part in ranges
                )):
                    coverage["styled_text_nodes"] += 1
            if kind in EDITABLE_NODES and not node.get("has_image"):
                coverage["editable_nodes"] += 1
            if kind != "INSTANCE":
                continue
            main_key = node.get("main_key")
            if not _text(main_key) or not _text(node.get("variant")):
                issues.append(f"{node_id} 缺少实例实际母版 key 或变体")
                continue
            coverage["instances"] += 1
            instance_text[node_id] = (main_key, [])
            if protection and main_key in constraints["components"]:
                protection.geometry(node)
            selected_item = specifications.get(main_key)
            actual_variant = _variant(node.get("variant"))
            if selected_item:
                intended_variant = _variant(selected_item["variant"])
                if actual_variant != intended_variant:
                    issues.append(f"{node_id} 实际变体 {node['variant']} 与当轮所选 {selected_item['variant']} 不同")
                elif not protection or protection.eligible(node):
                    counts[main_key] += 1
                    if protection and selected_item.get("use", "instance") == "instance":
                        protection.placement(node, main_key)
                _check_button(node, intended_variant, selected_item["family"], checks, issues)
            else:
                # An inherited button can sit inside a selected list, dialog or sheet.
                family = node.get("main_family") or node["name"]
                _check_button(node, actual_variant, family, checks, issues)
        for key, minimum in required.items():
            if counts[key] < minimum:
                item = specifications[key]
                issues.append(f"{item['family']} {item['variant']} 需 {minimum} 个真实可见实例，"
                              f"实际有 {counts[key]} 个匹配 key {key}")
        for node_id, key in targets.items():
            row = registered.get(node_id, {})
            if not (visible.get(node_id) and row.get("type") == "INSTANCE" and row.get("main_key") == key
                    and (not protection or protection.eligible(row))):
                issues.append(f"{node_id} 须保留选件 {key} 的真实可见实例")
        if protection:
            protection.review_plan(specifications, required, targets)
        if constraints is not None:
            from component_geometry import audit_contract
            audit_contract(snapshot, registered, visible, constraints, design or {},
                           issues, warnings, checks, manual, strict=strict)
        else:
            _check_design_tokens(specifications, instance_text, warnings, checks)
        if not sum(coverage[k] for k in ("editable_nodes", "text_nodes", "instances")):
            issues.append("画板缺少实际可见的原生文字、结构或组件实例")
    except (ValueError, KeyError, TypeError, IndexError, AttributeError, ArithmeticError) as error:
        issues.append(str(error))

    return {"passed": not issues, "issues": issues, "warnings": warnings, "checks": checks,
            "coverage": coverage, "instances_by_key": dict(counts), "manual_checks": manual}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    subcommands = parser.add_subparsers(dest="command", required=True)
    merge = subcommands.add_parser("merge", help="Merge sequential MCP capture pages")
    merge.add_argument("pages", nargs="+")
    check = subcommands.add_parser("check", help="Check the merged capture against the round's components")
    check.add_argument("snapshot")
    check.add_argument("lookup", help="The current round's ds.json")
    args = parser.parse_args(argv)
    try:
        if args.command == "merge":
            result = merge_pages([read_json(path) for path in args.pages])
        else:
            import component_contract
            folder = Path(args.lookup).resolve().parent
            lookup = read_json(args.lookup)
            selected = lookup.get("selected")
            run = read_json(folder / "run.json") if (folder / "run.json").is_file() else {}
            if "constraint_sha256" in run or (folder/component_contract.FILENAME).exists():
                from figma_actions import load_constraints, plan_hash
                expect(run.get("plan_sha256") == plan_hash(run) and run["lookup"]["design_system"] == selected,
                       "当前查库与制作计划不一致")
                contract = load_constraints(folder.parent.parent, run)
                design = run["design"]
            else:
                contract = component_contract.compile_selected(selected) if lookup.get("result", {}).get("provider") == "figma-mcp" and run.get("status") in (None, "prepared") else None
                design = {}
            result = audit(read_json(args.snapshot), selected, design.get("expected_instances"),
                           constraints=contract, design=design, strict=run.get("visual_schema") == 1)
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
        return 0 if result.get("passed", True) else 1
    except (OSError, ValueError) as error:
        print(str(error), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
