"""Approved Lihua component rules that depend on content or layout context."""

import re
from collections import defaultdict
from math import isclose

from shared import expect

LIST = "110:481"
INPUT = "101:361"
MENU = "86:709"
MENU_ITEMS = {"86:417", "646:788"}
DIALOG = "58:137"
SHEET = "62:325"
BANNER = "245:681"
BADGE = "97:920"
MEDIA_CARD = "139:1138"
MEDIA_PLAIN = "139:1139"
MEDIA_ITEMS = {"139:1074", "139:1153"}
SUBTAB = "56:455"
SUBTAB_ITEMS = {"56:325", "130:402"}
CAROUSEL = "97:760"
PROGRESS = "107:382"
BUTTON = "38:9"
BUTTON_GROUP = "58:308"
TITLEBAR = "92:466"
LIMITED_ADJUSTMENTS = {
    "list_height": (LIST, "03"),
    "input_height": (INPUT, "08"),
    "menu_width": (MENU, "09"),
    "full_text": ({MEDIA_CARD, MEDIA_PLAIN, *MEDIA_ITEMS}, "10"),
    "banner_height": (BANNER, "11"),
}
MEDIA_TEXT = {
    "137:871": "标题",
    "139:1067": "标题",
    "132:606": "标题",
    "139:1149": "标题",
    "137:872": "描述",
    "132:607": "描述",
}
INPUT_COUNTER = {"101:332", "101:348", "101:448", "101:427"}
SHEET_CONTENT = {"62:250", "122:953", "122:983", "121:575", "122:1013", "122:1043"}
MENU_PRESS = {"86:499", "107:387", "646:796", "132:628"}
PROGRESS_TRACKS = {
    "106:336": ("106:337", "106:341"),
    "107:344": ("107:345", None),
    "107:348": ("107:349", "107:350"),
}


def _allowed(action, source):
    family = source.get("family_id")
    properties = source.get("properties", {})
    families, _ = LIMITED_ADJUSTMENTS[action]
    if isinstance(families, set):
        if family not in families:
            return False
    elif family != families:
        return False
    if action == "input_height":
        return properties.get("style") == "multiple"
    if action == "banner_height":
        return str(properties.get("style", "")).startswith("atmosphere")
    return True


def validate_adjustments(design, selected, contract):
    """Bind exceptions to an actual selected variant and a concrete reason."""
    viewport = design.get("viewport_size")
    if viewport is not None and (
        not isinstance(viewport, list)
        or len(viewport) != 2
        or any(type(value) is not int or value <= 0 for value in viewport)
    ):
        raise ValueError("viewport_size 须提供正整数逻辑屏宽和屏高")
    adjustments = design.get("component_adjustments", [])
    expect(isinstance(adjustments, list), "component_adjustments 须为列表")
    selected_keys = {item["key"] for item in selected if item.get("use") != "reference"}
    seen = defaultdict(set)
    for entry in adjustments:
        if not isinstance(entry, dict) or set(entry) - {"key", "action", "reason", "node_id"}:
            raise ValueError("组件调整须登记 key、action、reason 及可选 node_id")
        key, action, reason = (entry.get(field) for field in ("key", "action", "reason"))
        if not isinstance(key, str) or key not in selected_keys:
            raise ValueError("组件调整须对应本轮用于实例的真实变体 key")
        if not isinstance(action, str) or action not in LIMITED_ADJUSTMENTS:
            raise ValueError("组件调整须采用已确认的例外类型")
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("组件调整须写明真实需求和适用理由")
        if not _allowed(action, contract["components"].get(key, {})):
            raise ValueError(f"{action} 不适用于该组件或变体")
        node_id = entry.get("node_id")
        if "node_id" in entry and (not isinstance(node_id, str) or not node_id.strip()):
            raise ValueError("指定组件调整节点时须填写实际节点 ID")
        targets = seen[key, action]
        if node_id in targets or None in targets or (targets and node_id is None):
            raise ValueError("同一变体的同类调整范围不得重叠")
        targets.add(node_id)


def _source_id(node):
    # An Figma instance descendant can be prefixed by multiple instance IDs.
    return node.get("source_node_id") or node["id"].rsplit(";", 1)[-1]


def _same(actual, expected):
    return isclose(actual, expected, rel_tol=0, abs_tol=0.001)


def _variant(source, field, default=None):
    return source.get("properties", {}).get(field, default)


def _line_count(node):
    # Figma does not expose a reliable line count for an arbitrary fixed text box.
    content = node.get("text")
    if not isinstance(content, str):
        return None
    if not content.strip():
        return 0
    if node.get("text_auto_resize") not in {"HEIGHT", "WIDTH_AND_HEIGHT"}:
        return None
    ranges = node.get("text_ranges", [])
    if not isinstance(ranges, list) or not all(isinstance(part, dict) for part in ranges):
        return None
    line_heights = [part.get("lineHeight") for part in ranges]
    if not line_heights or not all(isinstance(line, dict) for line in line_heights):
        return None
    height = line_heights[0].get("value")
    if (
        type(height) not in (int, float)
        or height <= 0
        or any(line.get("unit") != "PIXELS" or line.get("value") != height for line in line_heights)
    ):
        return None
    count = round(node["height"] / height)
    return count if count >= 1 and abs(node["height"] - count * height) <= 0.5 else None


def _elapsed(text):
    if not isinstance(text, str) or not re.fullmatch(r"[0-9]+(?::[0-5][0-9]){1,2}", text.strip()):
        return None
    seconds = 0
    for part in text.strip().split(":"):
        seconds = seconds * 60 + int(part)
    return seconds


class _Audit:
    def __init__(self, snapshot, registered, visible, contract, design, issues, checks, manual_checks):
        self.snapshot = snapshot
        self.components = contract["components"]
        self.registered = registered
        self.rows = [row for row in snapshot["nodes"] if visible[row["id"]]]
        self.children = defaultdict(list)
        for row in self.rows:
            self.children[row["parent_id"]].append(row)
        self.adjustments = design.get("component_adjustments", [])
        self.viewport = design.get("viewport_size") or [snapshot["width"], snapshot["height"]]
        self.issues = issues
        self.families = {entry["family_id"] for entry in self.components.values()}
        self.checks = checks
        self.manual = manual_checks

    def source(self, row):
        return self.components.get(row.get("main_key"), {}) if row.get("type") == "INSTANCE" else {}

    def family(self, row):
        # A node ID is scoped to its source file. Only the frozen component key
        # establishes which family applies to an instance in another file.
        return self.source(row).get("family_id")

    def descendants(self, row):
        for child in self.children.get(row["id"], []):
            yield child
            yield from self.descendants(child)

    def enclosing(self, row, families):
        parent = self.registered.get(row.get("parent_id"))
        while parent and parent is not self.snapshot:
            if self.family(parent) in families:
                return parent
            parent = self.registered.get(parent.get("parent_id"))
        return None

    def instances(self, row, families):
        return [item for item in self.descendants(row) if self.family(item) in families]

    def source_child(self, row, ids):
        return next((item for item in self.descendants(row) if _source_id(item) in ids), None)

    def check(self, row, rule, expected, actual, passed, message):
        self.checks.append(
            {"id": row["id"], "rule": rule, "expected": expected, "actual": actual, "passed": passed}
        )
        if not passed:
            self.issues.append(f"{row['id']} {message}")

    def review(self, row, rule, detail):
        key = f"{rule}:{row['id']}"
        if key not in self.manual:
            self.manual[key] = detail
        elif detail not in self.manual[key]:
            self.manual[key] += " " + detail

    def adjustment(self, row, action):
        return next(
            (
                entry
                for entry in self.adjustments
                if (
                    entry["action"] == action
                    and entry["key"] == row.get("main_key")
                    and entry.get("node_id", row["id"]) == row["id"]
                )
            ),
            None,
        )

    def height_with_exception(self, row, source, action, label, review):
        standard = source["logical_size"][1]
        actual = row["height"]
        if _same(actual, standard):
            return
        entry = self.adjustment(row, action)
        _, rule = LIMITED_ADJUSTMENTS[action]
        passed = bool(entry and actual > standard)
        self.check(
            row,
            action,
            standard,
            actual,
            passed,
            f"{label}默认高 {standard} px。仅可按制作计划中的具体需求增高。",
        )
        if passed:
            self.review(row, rule, review + " 登记依据为“" + entry["reason"].strip() + "”。")

    def limit_lines(self, owner, text, limit, label, complete=None, rule="10"):
        measured = _line_count(text)
        if complete:
            permitted = text.get("text_truncation") != "ENDING"
            self.check(
                text,
                "full_text",
                "完整展示",
                text.get("text_truncation"),
                permitted,
                f"{label}要求完整展示，须关闭末尾省略。",
            )
            self.review(
                owner,
                rule,
                "对照需求原文和导出图核对已登记的完整文案是否全部显示，无裁切。"
                + " 登记依据为“"
                + complete["reason"].strip()
                + "”。",
            )
            return
        if measured is None:
            self.review(owner, rule, f"核对图层 {text['id']} 的{label}最多 {limit} 行，超长时末尾省略。")
            return
        max_lines = text.get("max_lines")
        configured = (
            text.get("text_truncation") != "ENDING"
            or max_lines is None
            or (isinstance(max_lines, int) and 0 < max_lines <= limit)
        )
        self.check(
            text,
            "visible_line_limit",
            limit,
            measured,
            measured <= limit and configured,
            f"{label}最多显示 {limit} 行，超长时末尾省略。",
        )

    def menu(self, row, source):
        rows = self.instances(row, MENU_ITEMS)
        self.menu_structure(row, rows, source)
        baseline = source["logical_size"][0]
        if _same(row["width"], baseline):
            return
        if not self.adjustment(row, "menu_width") or row["width"] <= baseline:
            self.check(
                row,
                "menu_width",
                baseline,
                row["width"],
                False,
                "菜单按源宽使用，确需完整展示操作含义时登记加宽。",
            )
            return
        self.check(
            row,
            "menu_viewport_width",
            self.viewport[0],
            row["width"],
            row["width"] <= self.viewport[0],
            "加宽后的菜单不得超过屏幕宽度。",
        )
        self.widened_menu(row, rows)
        self.review(
            row,
            "09",
            "查看加宽后的真实导出或交互预览。核对文案确需完整展示，菜单项、分割线、按压区及屏内位置同步适配。",
        )

    def menu_structure(self, row, rows, source=None):
        ordered = sorted(rows, key=lambda item: (item["y"], item["x"]))
        styles = {self.family(item) for item in ordered}
        if source is not None:
            expected_family = "86:417" if _variant(source, "style") == "action" else "646:788"
            nominal = int(_variant(source, "count"))
            matches = len(ordered) == nominal or (nominal == 5 and len(ordered) > nominal)
            self.check(
                row,
                "menu_count",
                nominal,
                len(ordered),
                matches and styles == {expected_family},
                "菜单应保留所选数量和同类型真实菜单项。超过五项时从五项配置追加。",
            )
        else:
            self.check(
                row,
                "menu_item_family",
                "同一类型",
                sorted(styles),
                len(styles) == 1,
                "拼接菜单须统一动作菜单项或选择菜单项。",
            )
        for item in ordered[:-1]:
            if _variant(self.source(item), "style") == "warning":
                self.check(item, "menu_warning_last", True, False, False, "危险操作须置于菜单末项。")

    def widened_menu(self, row, rows):
        for item in rows:
            self.check(
                item,
                "menu_row_width",
                row["width"],
                item["width"],
                _same(item["width"], row["width"]),
                "菜单项未随加宽后的外框填满。",
            )
            for line in self.instances(item, {"119:403"}):
                self.check(
                    line,
                    "menu_divider_width",
                    item["width"],
                    line["width"],
                    _same(line["width"], item["width"]),
                    "菜单分割线未随菜单项同步加宽。",
                )
            if _variant(self.source(item), "state") == "press":
                layer = self.source_child(item, MENU_PRESS)
                width = layer["width"] if layer else None
                self.check(
                    item,
                    "menu_press_width",
                    item["width"] - 8,
                    width,
                    width is not None and _same(width, item["width"] - 8),
                    "按压层须随菜单宽度调整并保留两侧各 4 px。",
                )

    def dialog(self, row, source):
        style = _variant(source, "style")
        actions = self.instances(row, {BUTTON_GROUP})
        expected = int(style != "Image only")
        self.check(
            row,
            "dialog_action_count",
            expected,
            len(actions),
            len(actions) == expected,
            "纯图片弹窗保留源关闭入口，其他样式保留真实按钮组合。",
        )
        if style == "Image only":
            close = self.source_child(row, {"94:448"})
            size = [close["width"], close["height"]] if close else None
            self.check(
                row,
                "image_dialog_close",
                [40, 40],
                size,
                bool(size and all(_same(value, 40) for value in size)),
                "纯图片弹窗须保留源关闭入口的 40 × 40 px 容器。",
            )
        if style in {"with image", "Image only"}:
            role_ids = {"85:195"} if style == "with image" else {"94:439"}
            area = self.source_child(row, role_ids)
            self.check(
                row,
                "dialog_image_area",
                "独立图片区",
                area["id"] if area else None,
                bool(area and min(area["width"], area["height"]) > 0),
                "图片型弹窗缺少源变体的独立图片区。",
            )
            self.review(
                row,
                "04",
                "对照实际素材比例和导出图，核对图片区域及裁切。检查标题、操作和关闭入口未被遮挡。",
            )
        elif not _same(row["height"], source["logical_size"][1]):
            self.review(row, "02", "核对弹窗按实际文案撑开，标题、正文和操作区没有裁切或重叠。")

    def sheet(self, row, source):
        mode = _variant(source, "height")
        height = self.viewport[1]
        if mode == "50%":
            self.check(
                row,
                "sheet_half_height",
                height * 0.5,
                row["height"],
                abs(row["height"] - height * 0.5) <= 0.5,
                "半屏底部弹窗须按逻辑屏高的 50% 布局。",
            )
        self.check(
            row,
            "sheet_max_height",
            height * 0.9,
            row["height"],
            0 < row["height"] <= height * 0.9 + 0.5,
            "底部弹窗高度不得超过逻辑屏高的 90%。",
        )
        if mode in {"50%", "full"}:
            slot = next(
                (
                    item
                    for item in self.children[row["id"]]
                    if item["type"] == "SLOT" or _source_id(item) in SHEET_CONTENT
                ),
                None,
            )
            overflow = slot.get("overflowDirection") if slot else None
            self.check(
                row,
                "sheet_content_scroll",
                "VERTICAL",
                overflow,
                overflow in {"VERTICAL", "HORIZONTAL_AND_VERTICAL"},
                "半屏和全屏底部弹窗的长内容须在内容区内部纵向滚动。",
            )
        self.review(
            row, "02", "核对底部对齐、安全区与内容区。结合实际内容检查滚动范围和操作区是否遮挡内容。"
        )

    def media_text(self, owner, source):
        plain = source.get("family_id") in {MEDIA_PLAIN, "139:1153"}
        columns = _variant(source, "列数")
        complete = self.adjustment(owner, "full_text")
        found_roles = False
        for text in self.descendants(owner):
            if text["type"] != "TEXT":
                continue
            role = MEDIA_TEXT.get(_source_id(text))
            if role is None:
                if _source_id(text) not in {"662:735", "662:736"} and not self.enclosing(text, {BUTTON}):
                    self.review(
                        owner, "10", f"识别图层 {text['id']} 的标题、描述或其他文案角色并核对对应行数。"
                    )
                continue
            found_roles = True
            item = self.enclosing(text, MEDIA_ITEMS)
            exception = self.adjustment(item, "full_text") if item else None
            exception = exception or complete
            if columns == "4" and role == "描述" and text.get("text", "").strip() and not exception:
                self.check(
                    text,
                    "media_four_column_description",
                    "隐藏",
                    "可见",
                    False,
                    "四列平铺默认隐藏描述。确需完整展示时须在制作计划中登记。",
                )
                continue
            self.limit_lines(owner, text, 1 if plain and role == "描述" else 2, role, complete=exception)
        if not found_roles:
            self.review(owner, "10", "根据真实布局核对标题与描述的行数上限，四列默认隐藏描述。")

    def banner(self, row, source):
        style = _variant(source, "style", "")
        atmosphere = str(style).startswith("atmosphere")
        if atmosphere:
            self.height_with_exception(
                row, source, "banner_height", "氛围型通知浮窗", "确认氛围背景同步拉高，裁切无明显损失。"
            )
            background = self.source_child(row, {"245:663"})
            if background is None:
                background = next(
                    (
                        child
                        for child in self.children[row["id"]]
                        if self.family(child) == "137:634"
                        and child.get("layoutPositioning") == "ABSOLUTE"
                    ),
                    None,
                )
            size = [background["width"], background["height"]] if background else None
            passed = bool(
                background
                and all(_same(background[axis], row[axis]) for axis in ("width", "height"))
                and all(_same(background[axis], row[axis]) for axis in ("x", "y"))
            )
            self.check(
                row,
                "banner_background_coverage",
                [row["width"], row["height"]],
                size,
                passed,
                "氛围型浮窗背景须完整覆盖调整后的外框。",
            )
            if not _same(row["width"], source["logical_size"][0]):
                self.review(row, "11", "核对改宽后氛围背景的实际裁切与正文可读性。")
        extended = (
            atmosphere
            and self.adjustment(row, "banner_height")
            and row["height"] > source["logical_size"][1]
        )
        if extended:
            self.review(row, "11", "核对氛围型增高后的实际文案完整可读，背景与操作区保持对齐。")
            return
        found = set()
        for text in self.descendants(row):
            role = _source_id(text)
            if text["type"] == "TEXT" and role in {"103:350", "103:351"}:
                found.add(role)
                limit = 1 if atmosphere or role == "103:350" else 2
                self.limit_lines(
                    row, text, limit, "浮窗标题" if role == "103:350" else "浮窗描述", rule="11"
                )
        if "103:350" not in found:
            self.review(row, "11", "核对实际标题可见且保持一行。")

    def badge(self, row, source):
        if _variant(source, "style") == "dot only":
            return
        count_labels = [child for child in self.children[row["id"]] if child["type"] == "TEXT"]
        value = count_labels[0].get("text") if len(count_labels) == 1 else None
        passed = isinstance(value, str) and bool(re.fullmatch(r"[1-9][0-9]?|99\+", value))
        self.check(
            row,
            "badge_count_display",
            "1–99 或 99+，0 时隐藏",
            value,
            passed,
            "数字红点只能显示 1–99 或 99+，0 时隐藏。",
        )
        self.check(row, "badge_min_width", 24, row["width"], row["width"] >= 24, "数字红点至少宽 24 px。")
        if count_labels:
            text = count_labels[0]
            self.check(
                text,
                "badge_label_space",
                row["width"] - 12,
                text["width"],
                text["width"] <= row["width"] - 12 + 0.001,
                "数字红点文字须留出两侧各 6 px。",
            )
        self.review(
            row, "12", "核对实际未读数与显示值一致，超过 99 显示 99+。多位数字在导出图中须完整可见。"
        )

    def tabs(self, row, source, item_families):
        items = self.instances(row, item_families)
        if item_families == SUBTAB_ITEMS and source is not None:
            family = "56:325" if _variant(source, "style") == "pill" else "130:402"
            count = int(_variant(source, "count"))
            valid = len(items) == count or (count == 5 and len(items) > count)
            self.check(
                row,
                "subtab_count",
                count,
                len(items),
                valid and {self.family(item) for item in items} == {family},
                "子页签按所选数量放置同款真实页签项。超过五项时从五项配置追加。",
            )
        elif item_families == {"94:373"}:
            count = int(_variant(source, "count"))
            self.check(
                row,
                "segmented_count",
                count,
                len(items),
                len(items) == count,
                "分段仅支持 2 或 3 项。较多选项使用子页签。",
            )
        elif item_families == {"92:863"}:
            self.check(
                row, "bottom_tab_count", 5, len(items), len(items) == 5, "底部页签保留固定的五个入口。"
            )
        if item_families == SUBTAB_ITEMS and len(items) > 5:
            self.check(
                row,
                "subtab_scroll",
                "HORIZONTAL",
                row.get("overflowDirection"),
                row.get("overflowDirection") in {"HORIZONTAL", "HORIZONTAL_AND_VERTICAL"},
                "追加的子页签须置于同一横向滚动容器。",
            )
        if items:
            states = [_variant(self.source(item), "state") for item in items]
            self.check(
                row,
                "single_selected_item",
                1,
                states.count("selected"),
                states.count("selected") == 1,
                "同一组选项实例须只高亮当前项。",
            )

    def titlebar(self, row, source):
        if _variant(source, "style") != "tabs":
            return
        groups = self.instances(row, {"838:944", "838:957"})
        self.check(
            row,
            "titlebar_tab_group",
            "双页签或三页签",
            len(groups),
            len(groups) == 1,
            "同级标题栏保留一个真实双页签或三页签组合。",
        )
        if len(groups) == 1 and self.family(groups[0]) == "838:957" and self.viewport[0] <= 320:
            actions = self.instances(row, {"92:402"})
            if actions:
                count = int(_variant(self.source(actions[0]), "count 操作数量", "1"))
                self.check(
                    row,
                    "titlebar_narrow_action_count",
                    2,
                    count,
                    count <= 2,
                    "320 px 窄屏含三个标题栏页签时，右侧最多保留两个操作。",
                )

    def button_group(self, row):
        buttons = [btn for btn in self.instances(row, {BUTTON}) if self.enclosing(btn, {BUTTON}) is None]
        vertical = row.get("layoutMode") == "VERTICAL"
        buttons.sort(key=lambda item: (item["y"], item["x"]) if vertical else (item["x"], item["y"]))
        styles = [_variant(self.source(btn), "style") for btn in buttons]
        if vertical:
            combinations = [["level 1", "level 3"]]
        else:
            combinations = [
                ["level 1"],
                ["level 2"],
                ["level 3"],
                ["level 3", "level 1"],
                ["level 3", "level 2"],
                ["level 3", "warning"],
            ]
        self.check(
            row,
            "dialog_button_combination",
            combinations,
            styles,
            styles in combinations,
            "弹窗操作区须使用已列出的按钮层级和顺序。",
        )
        if vertical and styles in combinations:
            self.review(row, "13", "核对三级加一级横排在精简文案后仍放不下，且竖排时一级在上。")

    def carousel(self, row, source):
        style, count = _variant(source, "style"), int(_variant(source, "count"))
        blocks = [item for item in self.children[row["id"]] if item["type"] == "RECTANGLE"]
        self.check(
            row,
            "carousel_count",
            count,
            len(blocks),
            len(blocks) == count,
            "轮播指示器只用对应数量的 2–5 项样式。",
        )
        if style == "dot":
            widened = sum(_same(item["width"], 16) for item in blocks)
            self.check(
                row,
                "carousel_dot_highlight",
                1,
                widened,
                widened == 1
                and all(
                    _same(item["height"], 8) and (_same(item["width"], 8) or _same(item["width"], 16))
                    for item in blocks
                ),
                "点式轮播只放宽当前项至 16 px，其他项保持 8 px。",
            )
        self.review(row, "14", "按真实轮播状态核对当前项及其颜色绑定。点式同步交换当前项和普通项的宽度。")

    def _progress_times(self, row):
        combined = self.source_child(row, {"107:351"})
        if combined:
            content = combined.get("text")
            return [_elapsed(part) for part in content.split("/")] if isinstance(content, str) else []
        elapsed = self.source_child(row, {"107:368"})
        total = self.source_child(row, {"107:369"})
        if elapsed and total:
            return [_elapsed(label.get("text")) for label in (elapsed, total)]
        return []

    def progress(self, row):
        outer = self.enclosing(row, {PROGRESS})
        times = self._progress_times(row) if not outer else []
        ratio = None
        if times:
            valid = (
                len(times) == 2
                and all(value is not None for value in times)
                and 0 <= times[0] <= times[1]
            )
            self.check(
                row,
                "progress_time_range",
                "0 ≤ 当前时间 ≤ 总时长",
                times,
                valid,
                "进度条的当前时间和总时长须使用有效格式且顺序正确。",
            )
            if valid and times[1]:
                ratio = times[0] / times[1]
        for track in self.descendants(row):
            spec = PROGRESS_TRACKS.get(_source_id(track))
            if not spec:
                continue
            fill_id, thumb_id = spec
            fill = self.source_child(track, {fill_id})
            width = fill["width"] if fill else 0
            if not outer:
                self.check(
                    row,
                    "progress_fill_bounds",
                    [0, track["width"]],
                    width,
                    0 <= width <= track["width"] + 0.001,
                    "已播放长度须在实际轨道范围内。",
                )
            if ratio is not None:
                expected = ratio * track["width"]
                self.check(
                    row,
                    "progress_time_ratio",
                    expected,
                    width,
                    abs(expected - width) <= 1,
                    "已播放长度须按当前时间与总时间的比例同步。",
                )
            if thumb_id and not outer:
                thumb = self.source_child(track, {thumb_id})
                center = thumb["x"] + thumb["width"] / 2 - track["x"] if thumb else None
                self.check(
                    row,
                    "progress_thumb_position",
                    width,
                    center,
                    center is not None and abs(center - width) <= 1,
                    "进度滑块的中心位置须和已播放长度一致。",
                )
        if not outer:
            self.review(row, "14", "核对当前和总时长、轨道已播放比例、滑块位置与业务状态一致。")

    def input_field(self, row, source):
        if _variant(source, "style") == "multiple":
            self.height_with_exception(
                row,
                source,
                "input_height",
                "多行输入框",
                "核对需求确实要求完整展示，导出无裁切，计数区和原有样式保留。",
            )
            counter = self.source_child(row, INPUT_COUNTER)
            info = (
                f"可见字数计数为“{counter['text']}”。"
                if counter and "text" in counter
                else "本版未显示字数计数。"
            )
            self.review(
                row,
                "14",
                info + "对照需求确认仅在有字数上限时显示计数，并核对长内容按预期滚动或完整显示。",
            )
        else:
            required = source["logical_size"][1]
            self.check(
                row,
                "single_input_height",
                required,
                row["height"],
                _same(row["height"], required),
                "单行输入框使用该变体的固定高度。",
            )

    def review_overrides(self, row):
        # Overrides can be inherited from a kit or added in the target. The
        # source-aware audit separately verifies protected styles and dimensions.
        fields = {
            field
            for override in row.get("overrides") or []
            if isinstance(override, dict) and isinstance(override.get("overriddenFields"), list)
            for field in override["overriddenFields"]
            if isinstance(field, str)
        }
        concern = fields & {
            "fills",
            "strokes",
            "visible",
            "mainComponent",
            "componentId",
            "componentProperties",
            "paddingLeft",
            "paddingRight",
            "paddingTop",
            "paddingBottom",
            "cornerRadius",
            "opacity",
            "itemSpacing",
        }
        specific = {CAROUSEL, PROGRESS, INPUT}
        if concern and self.family(row) not in specific and not self.enclosing(row, self.families):
            self.review(
                row,
                "14",
                "核对实例覆盖涉及的 "
                + "、".join(sorted(concern))
                + "。只允许父件既有覆盖、公开属性或业务内容和状态所必需的调整。",
            )

    def run(self):
        masks = [row for row in self.rows if self.family(row) == "119:414"]
        if len(masks) > 1:
            self.check(
                masks[0], "single_screen_mask", 1, len(masks), False, "同一屏的页面蒙层只叠加一层。"
            )
        for row in self.rows:
            source = self.source(row)
            if not source:
                continue
            family = source["family_id"]
            if family == "119:414" or (
                family == "264:1928" and _variant(source, "style", "").startswith("overlay")
            ):
                # A long page may use a device viewport rather than its entire content height.
                w, h = self.viewport
                coverage = [row["x"], row["y"], row["width"], row["height"]]
                self.check(
                    row,
                    "viewport_coverage",
                    [w, h],
                    coverage,
                    row["x"] <= 0.001
                    and row["y"] <= 0.001
                    and row["x"] + row["width"] >= w - 0.001
                    and row["y"] + row["height"] >= h - 0.001,
                    "蒙层或覆盖加载须覆盖整个当前视口。",
                )
                if family == "264:1928":
                    self.check(
                        row,
                        "overlay_mask",
                        1,
                        len(self.instances(row, {"119:414"})),
                        len(self.instances(row, {"119:414"})) == 1,
                        "覆盖加载需保留原页面蒙层。",
                    )
            if family == "920:947" and _variant(source, "交互") == "弱引导":
                labels = [
                    c.get("text", "").strip() for c in self.children[row["id"]] if c["type"] == "TEXT"
                ]
                self.check(
                    row,
                    "notice_action_label",
                    "2–4 字",
                    labels,
                    len(labels) == 1 and 2 <= len(labels[0]) <= 4,
                    "弱引导操作文案须用 2 至 4 字。",
                )
            if family == "906:1018":
                self.review(
                    row,
                    "14",
                    "核对通告栏在标题栏下方，内容已下移。正文超过两行时复核文案和详细说明的位置。",
                )
            if family == LIST:
                parent = self.registered[row["parent_id"]]
                if self.family(parent) == BANNER:
                    # The kit places a content-hugging 56 px list in the 88 px banner.
                    # A second line in the guide raises the same slot to 82 px.
                    self.check(
                        row,
                        "banner_content_height",
                        parent["height"] - 32,
                        row["height"],
                        _same(row["height"], parent["height"] - 32),
                        "通知浮窗中的列表随内容适配，保留上下各 16 px。",
                    )
                else:
                    self.height_with_exception(
                        row,
                        source,
                        "list_height",
                        "列表",
                        "核对特例确有需求，原文字样式、头像规格与左右内容间距得到保留。",
                    )
            elif family == INPUT:
                self.input_field(row, source)
            elif family == MENU:
                self.menu(row, source)
            elif family == DIALOG:
                self.dialog(row, source)
            elif family == SHEET:
                self.sheet(row, source)
            elif family == BANNER:
                self.banner(row, source)
            elif family == BADGE:
                self.badge(row, source)
            elif family in {MEDIA_CARD, MEDIA_PLAIN} or (
                family in MEDIA_ITEMS and not self.enclosing(row, {MEDIA_CARD, MEDIA_PLAIN})
            ):
                self.media_text(row, source)
            elif family == SUBTAB:
                self.tabs(row, source, SUBTAB_ITEMS)
            elif family == "92:907":
                self.tabs(row, source, {"92:863"})
            elif family == "94:433":
                self.tabs(row, source, {"94:373"})
            elif family == TITLEBAR:
                self.titlebar(row, source)
            elif family == CAROUSEL:
                self.carousel(row, source)
            elif family == PROGRESS:
                self.progress(row)
            elif family == BUTTON_GROUP:
                self.button_group(row)
            elif family == "264:1928" and "可取消" in str(_variant(source, "style")):
                self.review(row, "14", "确认该请求可以安全中止，取消会结束当前加载。")
            elif family == "86:361":
                self.check(
                    row,
                    "icon_placeholder",
                    "真实业务图标",
                    "图标占位",
                    False,
                    "可见图标占位须换成真实图标，或关闭未使用的图标位。",
                )
            self.review_overrides(row)
        # When the kit has no writable slot, an appended menu or subtab may be
        # composed from independent library child instances inside an outer frame.
        for parent_id, children in self.children.items():
            if parent_id == self.snapshot["frame_id"]:
                continue
            parent = self.registered[parent_id]
            for families, built_in in ((MENU_ITEMS, MENU), (SUBTAB_ITEMS, SUBTAB)):
                items = [item for item in children if self.family(item) in families]
                if (
                    len(items) <= 5
                    or self.family(parent) == built_in
                    or self.enclosing(parent, {built_in})
                ):
                    continue
                if built_in == MENU:
                    self.menu_structure(parent, items)
                    self.review(parent, "13", "核对追加菜单项与现有项的连续顺序、分割线和按压区域。")
                else:
                    self.tabs(parent, None, SUBTAB_ITEMS)


def audit_semantics(
    snapshot, registered, visible, contract, design, issues, warnings, checks, manual_checks
):
    """Apply content rules to the actual readback, with evidence for manual checks."""
    _Audit(snapshot, registered, visible, contract, design, issues, checks, manual_checks).run()
