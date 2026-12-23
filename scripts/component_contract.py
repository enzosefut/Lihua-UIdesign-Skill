"""Resolve a per-round design-system contract before generation and verify frozen copies."""

import importlib.util
import json
import math
from hashlib import sha256
from pathlib import Path

import figma_lookup
from shared import expect, read_json, safe_id

FILENAME = "component-constraints.json"


def _compiler():
    # As in figma_lookup, never execute scripts under a caller-supplied --root.
    for base in (Path(__file__).resolve().parents[2], Path.home() / ".codex/skills"):
        path = base / "lihua-design-system/scripts/lihua_constraints.py"
        if path.is_file():
            spec = importlib.util.spec_from_file_location("lihua_constraints", path)
            engine = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(engine)
            return engine
    raise ValueError("缺少梨花设计系统规则引擎，请检查配套技能")


def compile_selected(selected):
    expect(selected, "缺少当轮选件")
    roots = {
        str(Path(row["local_reference"]["path"]).parents[2])
        for row in selected
        if "local_reference" in row
    }
    expect(len(roots) <= 1, "同轮切图只能取自同一版本的本地库")
    catalog = figma_lookup._local_catalog(next(iter(roots), None))
    engine = _compiler()
    if catalog.key != selected[0]["source_file_key"]:
        expect(not roots, "本轮源库与本地快照不符")
        return engine.external(selected)
    return engine.derive(catalog, selected)


def _identity(run):
    return {k: run[k] for k in ("id", "page", "screen", "kind", "target", "lookup_receipts")}


def preview(contract, selected):
    """Short form for source selection and the maker. Keep evidence out of the prompt."""
    result = {
        k: contract[k]
        for k in (
            "schema",
            "file_key",
            "snapshot_date",
            "catalog_sha256",
            "policy_sha256",
            "facts_sha256",
        )
        if k in contract
    }
    result["selected"] = []
    for row in selected:
        spec = contract["components"][row["key"]]
        fields = ("id", "family", "variant", "width", "height", "fixed_values", "bounds", "rules")
        rule = contract["families"][spec["family_id"]]
        result["selected"].append(
            {
                "key": row["key"],
                "use": row.get("use", "instance"),
                **{k: spec[k] for k in fields},
                **{k: rule[k] for k in ("fixed", "editable", "review")},
            }
        )
    return result


def _preflight(design, selected, contract):
    from component_checks import validate_adjustments
    from figma_audit import _placement_obligations, _selection

    validate_adjustments(design, selected, contract)
    specs, counts = _selection(selected)
    expected = design.get("expected_instances")
    _placement_obligations(expected, specs, counts)
    for item in expected or []:
        key = item["key"]
        spec = contract["components"][key]
        # Optional targets are checked in addition to the real readback, never instead of it.
        for field in ("width", "height", "scale_factor"):
            if field not in item:
                continue
            value = item[field]
            expect(
                type(value) in (int, float) and math.isfinite(value) and value > 0,
                f"实例计划 {field} 需要正数",
            )
            fixed = spec["fixed_values"].get(field)
            if field == "scale_factor":
                fixed = 1
            if fixed is not None:
                expect(
                    math.isclose(value, fixed, abs_tol=0.001, rel_tol=0),
                    f"{spec['family']} 的 {field} 须保持 {fixed}，计划为 {value}",
                )
            exception = {
                ("110:481", "height"): "list_height",
                ("101:361", "height"): "input_height",
                ("86:709", "width"): "menu_width",
            }.get((spec["family_id"], field))
            if (
                spec["family_id"] == "245:681"
                and spec["properties"].get("style", "").startswith("atmosphere")
                and field == "height"
            ):
                exception = "banner_height"
            if exception:
                base = spec["logical_size"][int(field == "height")]
                if value != base:
                    expect(
                        value > base
                        and any(
                            a["key"] == key
                            and a["action"] == exception
                            and a.get("node_id") == item.get("node_id")
                            for a in design.get("component_adjustments", [])
                        ),
                        f"{spec['family']} 此项需按需求登记 {exception}",
                    )


def _brief(contract, selected, design):
    brief = [
        "按组件在页面中的实际用途执行。保持固定规格，空间不足先调整外层。嵌套时沿用父组件该位置的已有覆盖。"
    ]
    seen = set()
    for row in selected:
        comp = contract["components"][row["key"]]
        rule = contract["families"][comp["family_id"]]
        name = comp["family"].split("/")[-1]
        if comp["family_id"] not in seen:
            brief.append(f"{name}。{rule['fixed']} {rule['editable']}")
            seen.add(comp["family_id"])
        dims = "，".join(
            f"{label} {comp['fixed_values'][k]} px"
            for k, label in (("width", "宽"), ("height", "高"))
            if k in comp["fixed_values"]
        )
        if dims:
            brief.append(f"{name} {row['variant']} 保持{dims}。")
    for adj in design.get("component_adjustments", []):
        comp = contract["components"][adj["key"]]
        brief.append(f"{comp['family']} {comp['variant']} 的本轮调整依据为“{adj['reason']}”。")
    return brief


def prepare(task, run, design, evidence):
    selected = evidence["design_system"]
    contract = compile_selected(selected)
    expect(contract["file_key"] == run["target"]["library_file_key"], "约束库与本轮实际源库不一致")
    receipt = Path(task) / "runs" / safe_id(run["id"]) / "ds.json"
    if receipt.is_file():
        observed = read_json(receipt).get("constraint_basis")
        expect(
            observed is None or observed == preview(contract, selected),
            "组件查询后约束已更新，请在制作前重查并复核本轮计划",
        )
    _preflight(design, selected, contract)
    brief = _brief(contract, selected, design)
    contract.update(
        round=_identity(run),
        selected=[row["key"] for row in selected],
        adjustments=design.get("component_adjustments", []),
        brief=brief,
    )
    payload = (
        json.dumps(contract, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
        + "\n"
    ).encode("utf-8")
    stamp = sha256(payload).hexdigest()
    path = Path(task) / "runs" / safe_id(run["id"]) / FILENAME
    expect(not path.is_symlink(), "本轮约束文件不能重定向")
    from image_actions import _archive

    _archive(path, payload, stamp)
    return stamp, brief


def load(task, run):
    path = Path(task) / "runs" / safe_id(run["id"]) / FILENAME
    expect(path.is_file() and not path.is_symlink(), "缺少当轮组件约束快照")
    raw = path.read_bytes()
    expect(sha256(raw).hexdigest() == run.get("constraint_sha256"), "组件约束快照已变化")
    frozen = json.loads(raw)
    selected = run["lookup"]["design_system"]
    expect(
        frozen.get("schema") == 1
        and frozen["round"] == _identity(run)
        and frozen["file_key"] == run["target"]["library_file_key"]
        and frozen.get("selected") == [item["key"] for item in selected]
        and frozen["adjustments"] == run["design"].get("component_adjustments", []),
        "约束与轮次、制作目标或选件不一致",
    )
    for item in selected:
        spec = frozen["components"].get(item["key"], {})
        expect(
            spec.get("live")
            and spec.get("source_family_id", spec.get("family_id")) == item["family_id"]
            and all(
                spec.get(field) == item.get(field)
                for field in ("id", "family", "variant", "properties", "logical_size")
            ),
            "冻结选件来源不一致",
        )
    return frozen


def main():
    import argparse

    import figma_actions

    parser = argparse.ArgumentParser(description="读取当轮选件、固定属性和允许调整的范围")
    parser.add_argument("task", type=Path)
    parser.add_argument("run")
    args = parser.parse_args()
    task = args.task.expanduser().resolve()
    if task.name == "workflow.json":
        task = task.parent
    folder = task / "runs" / safe_id(args.run)
    expect(folder.resolve() == folder, "轮次路径不能重定向")
    run = read_json(folder / "run.json")
    expect(run["id"] == args.run and run.get("renderer") == "hybrid", "缺少混合正式轮次")
    if run["status"] == "prepared":
        import lookup

        _, identity = lookup._run(task, args.run)
        record = lookup._load(folder, identity, "design-system")
        summary = record.get("constraint_basis") or preview(
            compile_selected(record["selected"]), record["selected"]
        )
    else:
        expect(run.get("plan_sha256") == figma_actions.plan_hash(run), "本轮制作计划已变动")
        contract = load(task, run)
        summary = preview(contract, run["lookup"]["design_system"])
        summary.update(constraint_sha256=run["constraint_sha256"], adjustments=contract["adjustments"])
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (OSError, TypeError, ValueError, KeyError) as error:
        raise SystemExit(f"BLOCKED: {error}")
