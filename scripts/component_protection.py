"""Read-back checks for component placement and on-canvas geometry."""

from collections import defaultdict
from math import isclose, isfinite

from shared import expect


def _numbers(value, size):
    return isinstance(value, list) and len(value) == size and all(
        type(axis) in (int, float) and isfinite(axis) for axis in value
    )


def _rigid(matrix):
    a, b, c, d = matrix
    return all(isclose(value, target, rel_tol=0, abs_tol=0.002) for value, target in (
        (a * a + c * c, 1), (b * b + d * d, 1), (a * b + c * d, 0),
    ))


def _box(row):
    bounds = row.get("absolute_bounds")
    if _numbers(bounds, 4) and bounds[2] >= 0 and bounds[3] >= 0:
        return bounds
    return None


def _intersection(a, b):
    x = max(a[0], b[0])
    y = max(a[1], b[1])
    return [x, y, max(0, min(a[0] + a[2], b[0] + b[2]) - x),
            max(0, min(a[1] + a[3], b[1] + b[3]) - y)]


def _paints(row):
    return row.get("has_image") or row["type"] == "TEXT" or any(
        isinstance(paint, dict) and paint.get("visible", True) and paint.get("opacity", 1) > 0
        for paint in row.get("fills") or ()
    )


class ComponentProtection:
    def __init__(self, snapshot, registered, visible, issues, checks, manual):
        expect(type(snapshot.get("component_guard")) is int and snapshot["component_guard"] == 1,
               "新版正式画板须通过 component_guard 回读实际实例和父级几何")
        self.snapshot = snapshot
        self.registered = registered
        self.visible = visible
        self.issues = issues
        self.checks = checks
        self.manual = manual
        self.frame_id = snapshot["frame_id"]
        self.siblings = defaultdict(list)
        for row in snapshot["nodes"]:
            self.siblings[row["parent_id"]].append(row)
        self.transforms = set()
        self.matched = defaultdict(list)

    def _ancestors(self, node):
        while node["id"] != self.frame_id:
            parent_id = node["parent_id"]
            yield node, parent_id
            if parent_id == self.frame_id:
                break
            node = self.registered[parent_id]

    def _parent(self, parent_id):
        if parent_id == self.frame_id:
            return self.snapshot.get("frame_properties") or {}
        return self.registered[parent_id]

    def _transform(self, node_id, components):
        if node_id in self.transforms:
            return
        self.transforms.add(node_id)
        if not _numbers(components, 4):
            self.manual[f"transform:{node_id}"] = (
                f"通过实际 Figma 节点核实 {node_id} 及其继承的缩放。回读未提供有效矩阵，"
                "须明确记录相关父层、实际层级和逻辑尺寸。"
            )
            return
        passed = _rigid(components)
        self.checks.append({"id": node_id, "rule": "instance_ancestry_transform",
                            "actual": components, "passed": passed})
        if not passed:
            self.issues.append(f"{node_id} 的实际画布变换含缩放或斜切，须恢复实例和父级的原规格。")

    def geometry(self, node):
        """Check independent wrappers and transforms above the exported frame."""
        frame_props = self.snapshot.get("frame_properties") or {}
        self._transform(self.frame_id, frame_props.get("absolute_linear"))
        for record in self.snapshot.get("outer_transforms", []):
            self._transform(record["id"], record.get("absolute_linear"))
        for current, _ in self._ancestors(node):
            self._transform(current["id"], current.get("absolute_linear"))

    def eligible(self, node):
        """Exclude zero-area or entirely clipped placement from plan counts."""
        if node["width"] <= 0 or node["height"] <= 0:
            return False
        bounds = _box(node)
        if bounds is None:
            return True
        if not bounds[2] or not bounds[3]:
            return False
        scrollable = False
        for _, parent_id in self._ancestors(node):
            is_frame = parent_id == self.frame_id
            parent = self._parent(parent_id)
            scrollable |= parent.get("overflowDirection") not in (None, "NONE")
            clip = _box(parent)
            if clip is not None and (is_frame or parent.get("clipsContent")):
                bounds = _intersection(bounds, clip)
                if not bounds[2] or not bounds[3]:
                    if scrollable:
                        self.manual[f"scroll:{node['id']}"] = (
                            f"沿实际滚动容器定位实例 {node['id']}，记录滚动后它所在的位置和显示效果。"
                        )
                    return scrollable
        return True

    def placement(self, node, key):
        self.matched[key].append(node["id"])
        bounds = _box(node)
        if bounds is None or not bounds[2] or not bounds[3]:
            return
        covering = []
        for current, parent_id in self._ancestors(node):
            parent = self._parent(parent_id)
            rows = self.siblings[parent_id]
            index = rows.index(current)
            front = rows[:index] if parent.get("itemReverseZIndex") else rows[index + 1:]
            for row in front:
                box = _box(row)
                if (not self.visible[row["id"]] or box is None or row.get("isMask")
                        or not _paints(row)):
                    continue
                _, _, width, height = _intersection(box, bounds)
                if width * height >= bounds[2] * bounds[3] * 0.9:
                    covering.append(row["id"])
        if covering:
            self.manual[f"cover:{node['id']}"] = (
                f"实例 {node['id']} 与上层 {', '.join(covering)} 的边界大量重叠。"
                "在画布按实际图层显隐核对可见控件的来源，区分真组件、合理浮层与表面仿件。"
            )

    def review_plan(self, specifications, required, targets):
        planned = []
        for key in dict.fromkeys([*required, *targets.values()]):
            item = specifications[key]
            ids = ", ".join(self.matched[key]) or "无"
            planned.append(f"{item['family']} {item['variant']}（{ids}）")
        locations = "、".join(planned) or "本轮只作参考的选件及实际采用的控件"
        self.manual["component-placement"] = (
            f"在同版画板和导出核对 {locations}。记录这些实例实际显示在哪些业务位置，"
            "核实可见控件由真实实例或已登记的真实子件拼接呈现。检查遮罩、透明叠层、"
            "栅格和脱离的原生重绘，隐藏或覆盖的真实例不能替代实际画面上的控件。"
        )
