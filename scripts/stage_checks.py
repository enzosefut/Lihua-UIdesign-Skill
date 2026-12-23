"""Check Lihua UI design stages using run, approval and delivery evidence."""
from pathlib import Path
from contextlib import nullcontext

import delivery
import image_actions
from route_manifest import load_route_manifest
from shared import digest, expect, lock, read_json, safe_id, write_json
import workflow


def _scope(state, page, screen):
    pages = [p for p in state["pages"] if page is None or p["id"] == page]
    expect(pages, "没有对应的页面")
    if screen is not None:
        safe_id(screen)
    return pages


def _image_evidence(task, state, stage, pages, screen):
    kind = {"refine": "base", "extend": "state", "explore": "candidate"}[stage]
    page_ids = {page["id"] for page in pages}
    if kind == "candidate":
        expect(any(workflow._active_exploration(state, p["id"]) for p in pages), "用户尚未指定本页探索其他方案")
    planned = {s for page in pages for s in page["screens"] if (s == page["base"]) == (kind == "base")}
    if kind != "candidate" and screen is not None:
        expect(screen in planned, "屏号不属于本阶段范围")
        planned = {screen}
    if kind == "state" and not planned:
        bases = {row["screen"]: row for row in workflow.current_images(task)}
        expect(all(p["base"] in bases for p in pages), "先完成本次范围的页面基准图")
        return {"screens": [], "bases": [bases[p["base"]]["run_id"] for p in pages]}

    runs = {}
    for item in image_actions._history(task):
        if item["kind"] != kind or item["page"] not in page_ids or (screen and screen != item["screen"]):
            continue
        if item["status"] == "accepted":
            recorded = workflow._run(state, item["id"])
            if recorded.get("figma_stale") or item["id"] in state.get("prototype_excluded_runs", ()):
                continue
            if kind == "state":
                page = workflow._page(state, item["page"])
                if item["context"]["base_run"] != state["current"].get(page["base"]):
                    continue  # A replaced base must not block preparation of its new states.
            if kind != "candidate" and state["current"].get(item["screen"]) != item["id"]:
                continue
            if kind == "candidate":
                branch = workflow._active_exploration(state, item["page"])
                if not branch or branch["id"] != item["context"]["branch"]:
                    continue
                if branch["status"] == "selected" and branch.get("selection") != item["id"]:
                    continue
            else:
                workflow._current_production(state, workflow._run(state, item["id"]))
                if kind == "state":
                    workflow.authorize(task, kind, item["page"], item["screen"])
            image_actions.verify_run(task, item)
        elif item["status"] in ("started", "finished"):
            context = workflow.authorize(task, kind, item["page"], item["screen"])
            if context != item["context"]:
                continue
            if item["status"] == "started":
                image_actions._verify_inputs(task, item)
            else:
                image_actions.verify_run(task, item)
        else:
            continue
        evidence = {"screen": item["screen"], "status": item["status"],
                    "record": digest(task / "runs" / item["id"] / "run.json")}
        if "constraint_sha256" in item:
            evidence["constraint_sha256"] = item["constraint_sha256"]
        runs[item["id"]] = evidence
    expect(runs, "缺少已核对输入的本轮正式调用。先按本屏完成两次查询、逐屏设计及 start。")
    if kind != "candidate":
        missing = planned - {item["screen"] for item in runs.values()}
        expect(not missing, "仍缺对应屏的调用准备：" + "、".join(sorted(missing)))
    return {"runs": runs}


def _gate(task, stage, page, screen):
    state = workflow._load(task)
    pages = _scope(state, page, screen)
    if stage in ("refine", "explore", "extend"):
        return _image_evidence(task, state, stage, pages, screen)
    if stage == "present":
        required = [p["base"] for p in pages if screen is None or p["base"] == screen]
        expect(required, "样板检查需要对应的基准屏")
        available = {r["screen"]: r for r in workflow.current_images(task)}
        expect(all(s in available for s in required), "当前范围的样板仍有待制作或待修的屏")
        for s in required:
            item = image_actions._load(task, available[s]["run_id"])
            image_actions.verify_run(task, item)
        return {"samples": [available[s]["run_id"] for s in required]}
    expect(stage == "deliver" and page is None and screen is None, "交付阶段必须核对整套")
    current = delivery.current_delivery(task)
    expect(current and current["stage"] in ("verified", "submitted"), "先组装交付包并完成真实整套终审")
    return {"version": current["version"], "review": digest(Path(current["directory"]) / "final-review.json")}


def check(task, stage, *, record=False, page=None, screen=None):
    task = workflow._task(task)
    expect(task.is_dir(), "找不到梨花 UI 设计任务目录")
    manifest = load_route_manifest()
    step = manifest.step_file(stage)
    with lock(task) if record else nullcontext():
        evidence = _gate(task, stage, page, screen)
        result = {"stage": stage, "step_file": step, "page": page, "screen": screen,
                  "evidence": evidence}
        key = delivery.fingerprint(result)
        receipt = task / ".workflow-checks" / (key + ".json")
        if record and not receipt.exists():
            write_json(receipt, result)
        return {**result, "fingerprint": key, "gate_recorded": receipt.exists() and read_json(receipt) == result}


def complete(task, stage, reference, *, run_ids=None, version=None):
    task = workflow._task(task)
    expect(task.is_dir(), "找不到梨花 UI 设计任务目录")
    with lock(task):
        if stage == "deliver":
            expect(not run_ids, "交付登记使用整套版本")
            current = delivery.current_delivery(task)
            version = version or (current or {}).get("version")
            expect(bool(version), "需要当前已终审的交付包版本")
            folder, certificate = delivery.verify_current(task, version)
            return delivery.record_submission(folder, certificate, reference)
        expect(stage == "present" and not version, "仅实际展示或提交后可以登记完成")
        state = workflow._load(task)
        if not run_ids:
            shown = {rid for event in state["presentations"] if event["kind"] == "sample" for rid in event["runs"]}
            valid = {r["run_id"] for r in workflow.current_images(task)}
            run_ids = [state["current"][p["base"]] for p in state["pages"]
                       if state["current"].get(p["base"]) in valid - shown]
            if not run_ids:
                prior = next((p for p in reversed(state["presentations"])
                              if p["reference"] == reference and set(p["runs"]) <= valid), None)
                expect(prior is not None, "没有尚待展示的样板；重复展示或展示候选时显式传 --run")
                return prior
        kinds = {workflow._run(state, rid)["kind"] for rid in run_ids}
        if kinds <= {"base", "state"}:
            kind = "sample" if kinds == {"base"} else "screens"
        else:
            expect(kinds in ({"candidate"}, {"preview"}), "请分别登记不同类型的展示")
            kind = next(iter(kinds))
        for prior in state["presentations"]:
            if prior["kind"] == kind and prior["reference"] == reference and prior["runs"] == run_ids:
                return prior
        result = workflow._present(state, kind, run_ids, reference)
        workflow._save(task, state)
        return result
