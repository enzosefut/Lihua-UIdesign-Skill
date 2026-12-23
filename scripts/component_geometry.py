"""Check the actual Figma instance tree against the per-run source snapshot."""

from collections import defaultdict
from math import isclose, isfinite

from shared import expect

CORNERS = ("topLeftRadius", "topRightRadius", "bottomLeftRadius", "bottomRightRadius")
BUTTON = "38:9"
AVATAR = "97:953"
TAG = "861:899"
CAROUSEL = "97:760"
TEXT_SLOTS = {BUTTON, "864:995", "97:920", "110:484", "94:373"}
FLEX_ROWS = {"103:369", "101:534", "101:535", "642:742"}


def equal(a, b):
    if type(a) in (int, float) and type(b) in (int, float):
        return isfinite(a) and isfinite(b) and isclose(a, b, abs_tol=0.001, rel_tol=0)
    if isinstance(a, dict) and isinstance(b, dict):
        return set(a) == set(b) and all(equal(a[k], b[k]) for k in a)
    return type(a) is type(b) and a == b


def bound_keys(value, variables, path=""):
    if isinstance(value, list):
        return {
            k: v
            for i, child in enumerate(value)
            for k, v in bound_keys(child, variables, f"{path}[{i}]").items()
        }
    if not isinstance(value, dict):
        return {}
    if value.get("type") == "VARIABLE_ALIAS":
        info = variables.get(value.get("id")) or {}
        return {path: info.get("key")}
    return {
        k: v
        for name, child in value.items()
        for k, v in bound_keys(child, variables, f"{path}.{name}" if path else name).items()
    }


def _match(parent, node):
    """Match only inside the nearest real instance, never by layer name alone."""
    if not parent:
        return "", None
    kind = node["type"]
    suffix = node.get("source_node_id") or node["id"].rsplit(";", 1)[-1]
    candidates = [
        (path, c)
        for path, c in parent["children"].items()
        if c["owner"] == parent["path"] and c["type"] == kind
    ]
    direct = [(p, c) for p, c in candidates if p.rsplit(";", 1)[-1] == suffix]
    if len(direct) == 1:
        return direct[0]
    # Imported instances can have local descendant IDs. Require an unambiguous role.
    if kind == "INSTANCE":
        candidates = [(p, c) for p, c in candidates if c.get("key") == node.get("main_key")]
    elif kind == "TEXT":
        candidates = [(p, c) for p, c in candidates if c.get("visible")]
    else:
        candidates = [(p, c) for p, c in candidates if c.get("name") == node["name"]]
    if len(candidates) == 1:
        return candidates[0]
    return "", None


class Geometry:
    def __init__(self, contract, checks, issues, manual, *, strict=False):
        self.contract = contract
        self.strict = strict
        self.components = contract["components"]
        self.checks = checks
        self.issues = issues
        self.manual = manual
        self.by_family = {spec["family"]: spec["family_id"] for spec in self.components.values()}
        self.family_keys = {spec["family_key"] for spec in self.components.values() if spec.get("family_key")}
        self.context = {}
        self.texts = defaultdict(int)
        self.found = defaultdict(set)

    def review(self, node, detail):
        key = "source:" + node["id"]
        text = self.manual.get(key, "")
        if detail not in text:
            self.manual[key] = (text + " " + detail).strip()

    def guard(self, node, field, expected, actual, ok=None, rule="protected_field"):
        if ok is None:
            ok = equal(expected, actual)
        self.checks.append(
            {
                "id": node["id"],
                "rule": rule,
                "field": field,
                "expected": expected,
                "actual": actual,
                "passed": ok,
            }
        )
        if not ok:
            self.issues.append(
                f"{node['id']} {node['name'][:26]} 的 {field} 应为 {expected}，实际 {actual}"
            )

    def values(self, node, fields):
        for field, wanted in sorted(fields.items()):
            observed = node.get(field)
            if field == "cornerRadius" and observed is None:
                for side in CORNERS:
                    self.guard(node, side, wanted, node.get(side))
            else:
                self.guard(node, field, wanted, observed)
                if field == "cornerRadius":
                    for side in CORNERS:
                        if side in node and not equal(node[side], wanted):
                            self.guard(node, side, wanted, node[side])

    def bindings(self, node, expected, role):
        if not expected:
            return
        observed = bound_keys(node.get("bound_variables", {}), node.get("variables", {}))
        for field, wanted in sorted(expected.items()):
            if self.strict:
                self.binding(node, field, wanted, observed, role)
                continue
            # Business-state and monochrome icon colors can change their semantic token.
            if field.startswith("fills") and (role == CAROUSEL or role.startswith("Icon/")):
                self.guard(
                    node, field, "语义变量", observed.get(field), bool(observed.get(field)), "binding"
                )
            elif wanted is None:
                self.review(node, f"源库未解析 {field} 的变量，回到真实绑定核实该字段。")
            else:
                self.guard(node, field, wanted, observed.get(field), rule="binding")

    def binding(self, node, field, wanted, observed, role, *, label=None):
        actual = observed.get(field)
        label = label or field
        if field not in observed:
            self.guard(node, label, wanted or "保留源变量绑定", None, False, "binding")
        elif not (wanted and actual):
            self.review(node, f"核实 {label} 的绑定。源库或产出中的变量 key 无法解析，"
                              "读取真实变量的 key、所属库及语义用途。")
        else:
            semantic = field.startswith("fills") and (role == CAROUSEL or role.startswith("Icon/"))
            if semantic and wanted != actual:
                self.review(node, f"核对 {label} 换用的实际变量 {actual} 与图标或状态的语义是否一致。")
            self.guard(node, label, wanted, actual, semantic or equal(wanted, actual), "binding")

    def text_fill_bindings(self, node, bindings, ranges, role, *, mixed):
        for i, part in enumerate(ranges):
            for field, wanted in bindings.items():
                if not (field.startswith("fills[") and field.endswith("]")):
                    continue
                label = f"text[{i}].{field}"
                segment_paints = part.get("fills")
                if not isinstance(segment_paints, list):
                    self.review(node, f"回读 {label} 对应文字段的实际颜色变量，确认内容覆盖后仍保持源绑定。")
                    continue
                observed = {}
                for j, paint in enumerate(segment_paints):
                    alias = (paint.get("boundVariables") or {}).get("color")
                    if alias:
                        observed.update(bound_keys(alias, node.get("variables", {}), f"fills[{j}]"))
                # A mixed source can assign different variables to separate text roles.
                if mixed and field in observed and observed[field]:
                    continue
                self.binding(node, field, wanted, observed, role, label=label)

    def text(self, node, entry, parent):
        if not node.get("text", "").strip():
            return
        self.texts[parent["id"]] += 1
        if entry is None or not entry.get("styles"):
            self.review(node, "核对该文字在实际父组件中的角色、字号、行高及文字样式。")
            return
        styles = entry["styles"]
        self.bindings(node, entry.get("bindings"), parent["family"])
        ranges = node.get("text_ranges") or []
        if self.strict and entry.get("bindings"):
            self.text_fill_bindings(node, entry["bindings"], ranges, parent["family"], mixed=len(styles) > 1)
        for i, segment in enumerate(ranges):
            # A mixed slot may split into more segments as content changes.
            # Every segment must use a source style and preserve its full metrics.
            if not isinstance(segment, dict):
                continue
            actual = {**segment, "styleKey": segment.get("styleKey") or node.get("text_style_key")}
            if self.strict and "textStyleId" in segment:
                actual["styleKey"] = segment.get("styleKey")
            style = min(
                styles, key=lambda s: sum(not equal(value, actual.get(k)) for k, value in s.items())
            )
            for field, wanted in sorted(style.items()):
                segment_style_id = segment.get("textStyleId", node.get("text_style_id"))
                if self.strict and field == "styleKey" and segment_style_id and not actual.get(field):
                    self.review(node, f"核实第 {i + 1} 段的实际文字样式 {segment_style_id}，"
                                      f"确认其来自源库样式 {wanted}。")
                else:
                    self.guard(node, f"text[{i}].{field}", wanted, actual.get(field), rule="text_style")
        if len(styles) > 1:
            self.review(node, "按实际文案逐段核对混排层级与样式位置。")

    def dimensions(self, node, spec, slot, parent):
        fid = spec["family_id"]
        locked = dict(spec["fixed_values"])
        keys = spec["bindings"]
        scale = 1
        if slot:
            # Use this exact parent's actual overrides. A layout override never
            # turns a content/parent-sized axis into an absolute dimension.
            for k in list(locked):
                if k in slot["values"]:
                    locked[k] = slot["values"][k]
            keys = slot.get("bindings", {})
            scale = slot.get("scale")
        if parent and fid in FLEX_ROWS:
            locked.pop("height", None)
        # A parent can resize a button horizontally. Its size class and scale remain mandatory.
        if fid == BUTTON:
            size = spec["properties"].get("size")
            if size in ("large", "medium", "small"):
                locked["height"] = {"large": 48, "medium": 40, "small": 32}[size]
            scale = 1
        if fid == AVATAR:
            edge = int(spec["properties"]["size"])
            self.guard(
                node,
                "头像规格",
                "16/20/24/32/48/56/64/80",
                edge,
                edge in (16, 20, 24, 32, 48, 56, 64, 80),
            )
            locked.update(width=edge, height=edge)
        if fid == "920:947" and spec["properties"].get("交互") == "可关闭":
            locked.update(width=48, height=48)
        if fid == "97:920":
            locked["height"] = spec["logical_size"][1]
        if fid == "137:634":
            ratio = spec["properties"].get("ratio")
            if ratio != "custom" and ratio:
                a, b = map(int, ratio.split(":"))
                self.guard(
                    node,
                    "图片比例",
                    ratio,
                    [node["width"], node["height"]],
                    abs(node["height"] - node["width"] * b / a) <= 0.501,
                )
            else:
                self.review(node, "核对自定义图片比例、素材焦点和实际裁切。")
        if fid == "238:694":
            self.guard(node, "插图比例", node["width"], node["height"])
        if scale is None:
            self.review(node, "未能核实原父组件的缩放值，需复查该位置的实际来源。")
        else:
            self.guard(node, "scale_factor", scale, node.get("scale_factor"))
        self.values(node, locked)
        self.bindings(
            node, keys, spec["family"] if spec["family"].startswith("Icon/") and fid != "266:714" else fid
        )
        for k, bound in sorted(spec.get("bounds", {}).items()):
            actual = node[k[3:].lower()]
            self.guard(
                node,
                k,
                bound,
                actual,
                actual >= bound - 0.001 if k.startswith("min") else actual <= bound + 0.001,
            )
        if fid == AVATAR:
            fills = node.get("fills", [])
            good = any(
                p.get("type") == "IMAGE"
                and p.get("visible", True)
                and p.get("scaleMode") in ("FILL", "CROP")
                for p in fills
            )
            self.guard(node, "头像图片", "等比填充或裁切", [p.get("scaleMode") for p in fills], good)
            self.review(node, "核对真实头像等比、面部清晰，未拉伸，人物在圆形裁切范围内。")

    def instance(self, node, parent, path, entry):
        key = node.get("main_key")
        spec = self.components.get(key)
        same_slot = entry and key and entry.get("key") == key
        if not spec:
            if same_slot:
                # Some nested text/slot helpers live off the public component page.
                self.guard(node, "scale_factor", entry.get("scale"), node.get("scale_factor"))
                self.context[node["id"]] = dict(parent, id=node["id"], path=path)
                return
            if (node.get("main_family") in self.by_family or node.get("name") in self.by_family
                    or self.strict and node.get("family_key") in self.family_keys):
                self.guard(node, "main_key", "当前源库组件", key, False)
            else:
                self.review(node, "核实该实例的独立素材来源或当前库未收录的构件，不可用同名异库替代。")
            self.context[node["id"]] = None
            return
        fid = spec["family_id"]
        if node.get("family_key") and spec.get("family_key"):
            self.guard(node, "family_key", spec["family_key"], node["family_key"])
        self.guard(node, "variant", spec["variant"], node.get("variant"))
        if self.contract.get("external"):
            self.review(node, "按本轮单独指定的源库核对可调字段、样式和实例绑定。")
        effective = entry if same_slot else None
        if parent and entry and not same_slot:
            original = self.components.get(entry.get("key"), {})
            if fid in (BUTTON, AVATAR) and fid == original.get("family_id"):
                self.guard(
                    node, "嵌套规格", original["properties"].get("size"), spec["properties"].get("size")
                )
                if fid == BUTTON:
                    # A state change changes color/opacity, not the parent slot's padding.
                    padding = {k: v for k, v in entry["values"].items() if k.startswith("padding")}
                    binds = {
                        **spec["bindings"],
                        **{k: v for k, v in entry.get("bindings", {}).items() if k in padding},
                    }
                    effective = {"values": padding, "bindings": binds, "scale": 1}
            if spec["family"].startswith("Icon/") and original.get("family", "").startswith("Icon/"):
                # A real icon swapped into a 56 px loading slot retains its slot size.
                effective = {
                    "values": {k: entry["values"][k] for k in ("width", "height")},
                    "bindings": spec["bindings"],
                    "scale": entry.get("scale"),
                }
            if not spec["family"].startswith("Icon/"):
                self.review(node, "核对嵌套实例替换符合该父件的实际槽位及状态。")
        self.dimensions(node, spec, effective, parent)
        if same_slot:
            children = parent["children"]
        else:
            children = spec["children"]
            path = ""
        self.context[node["id"]] = {"children": children, "path": path, "family": fid, "id": node["id"]}

    def inner(self, node, entry, parent):
        if not entry:
            return
        fid = parent["family"]
        self.bindings(node, entry.get("bindings"), fid)
        # Preserve the internal spacing of layout frames, even when their outer
        # size is flexible. Decorative vectors and image positions are not frozen.
        if node["type"] in ("FRAME", "SLOT", "RECTANGLE", "ELLIPSE"):
            self.values(node, entry.get("values", {}))
        if fid == "119:403" and node["type"] in ("VECTOR", "LINE"):
            self.guard(node, "height", 0.5, node["height"])
        if fid == "94:433" and node["type"] == "FRAME":
            self.guard(node, "height", 48, node["height"])
        if fid == "94:317" and node["type"] == "ELLIPSE":
            self.guard(node, "滑块", [24, 24], [node["width"], node["height"]])
        if fid == "107:382" and entry.get("name") == "track":
            self.guard(node, "轨道高度", entry["size"][1], node["height"])
        if fid == BUTTON and node["type"] == "RECTANGLE" and "opacity" in entry["values"]:
            self.guard(
                node,
                "按压反馈范围",
                True,
                [node["width"], node["height"]],
                equal(node["width"], self.frames[parent["id"]]["width"])
                and equal(node["height"], self.frames[parent["id"]]["height"]),
            )

    def apply(self, rows, registered, visible):
        self.frames = registered
        for node in rows:
            parent = self.context.get(node["parent_id"])
            self.context[node["id"]] = parent
            if not visible[node["id"]]:
                continue
            if node.get("detached"):
                self.guard(node, "实例关联", "未解除", "已解除", False)
            path, entry = _match(parent, node)
            if entry:
                self.found[parent["id"]].add(path)
            if node["type"] == "INSTANCE":
                self.instance(node, parent, path, entry)
            elif parent:
                if node["type"] == "TEXT":
                    self.text(node, entry, parent)
                else:
                    self.inner(node, entry, parent)
        for node in rows:
            context = self.context.get(node["id"])
            if not context or node["type"] != "INSTANCE" or not visible[node["id"]]:
                continue
            if context["family"] in TEXT_SLOTS:
                slots = [
                    c
                    for c in context["children"].values()
                    if c["type"] == "TEXT" and c["owner"] == context["path"] and c["visible"]
                ]
                if slots and not self.texts[node["id"]]:
                    self.guard(node, "可见文字", "源变体的可见文字层", "缺失", False)
            family = context["family"]
            if family in (BUTTON, TAG, "94:317", "119:403", "94:433", "292:711", "110:481"):
                for path, child in context["children"].items():
                    if (
                        child["owner"] != context["path"]
                        or not child["visible"]
                        or path in self.found[node["id"]]
                    ):
                        continue
                    required = child["type"] == "INSTANCE" or (family, child["type"]) in {
                        (BUTTON, "RECTANGLE"),
                        ("94:317", "ELLIPSE"),
                        ("119:403", "VECTOR"),
                        ("94:433", "FRAME"),
                    }
                    if required:
                        self.guard(
                            node, "原组件内部结构", child.get("name", path), "缺失或无法匹配", False
                        )


def audit_contract(snapshot, registered, visible, contract, design, issues, warnings, checks, manual, *, strict=False):
    from component_checks import audit_semantics

    expect(contract.get("schema") == 1 and contract.get("components"), "缺少有效的组件约束")
    Geometry(contract, checks, issues, manual, strict=strict).apply(snapshot["nodes"], registered, visible)
    audit_semantics(snapshot, registered, visible, contract, design, issues, warnings, checks, manual)
    for entry in design.get("expected_instances", []):
        for n in snapshot["nodes"]:
            if (
                visible[n["id"]]
                and n.get("main_key") == entry["key"]
                and entry.get("node_id", n["id"]) == n["id"]
            ):
                for field in ("width", "height", "scale_factor"):
                    if field in entry and not equal(n.get(field), entry[field]):
                        issues.append(f"{n['id']} 的 {field} 与制作计划的 {entry[field]} 不符。")
