#!/usr/bin/env python3
"""Track reviewed screens and page exploration for a Lihua UI design task."""
import argparse
import json
import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import feedback
import figma_actions as figma
import prototype_sources
from approval_source import (
    current_binding,
    locate_user_event,
    parse_timestamp,
    verify_user_event,
)
from route_manifest import ROUTES, load_route_manifest, render_status_yaml
from shared import digest, expect, lock, read_json, safe_id, write_json

TYPE = "lihua-ui-v7"
KINDS = ("base", "state", "candidate", "preview")
DECISIONS = ("authorize-production", "confirm-sample", "reject-sample", "authorize-states",
             "explore-page", "select-design", "keep-current")
PRESENTATIONS = ("sample", "screens", "candidate", "preview")
_IMAGE_ALIASES = {"a": "candidate"}
_PRESENTATION_ALIASES = {"b": "screens", "a": "candidate"}
_DECISION_ALIASES = {"open-a": "explore-page", "choose-a": "select-design", "keep-b": "keep-current"}
IMAGE_EVIDENCE = {
    "base": ("production", "page_base"), "state": ("production", "page_state"),
    "candidate": ("page_exploration", "exploration_candidate"),
    "preview": ("page_exploration", "exploration_candidate"),
}
PRESENTATION_EVIDENCE = {
    "sample": ("production", "sample_presentation"), "screens": ("production", "sample_presentation"),
    "candidate": ("page_exploration", "exploration_candidate"),
    "preview": ("page_exploration", "exploration_candidate"),
}
DECISION_EVIDENCE = {
    "authorize-production": ("production", "state_permission"),
    "confirm-sample": ("production", "sample_presentation"), "reject-sample": ("production", "sample_presentation"),
    "authorize-states": ("production", "state_permission"),
    "explore-page": ("page_exploration", "exploration_request"),
    "select-design": ("page_exploration", "exploration_decision"),
    "keep-current": ("page_exploration", "exploration_decision"),
}


def image_kind(kind):
    return _IMAGE_ALIASES.get(kind, kind)


def _task(path):
    path = Path(path)
    return (path.parent if path.name == "workflow.json" else path).resolve()


def _now():
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _nonempty(value, label):
    expect(isinstance(value, str) and bool(value.strip()), f"{label} must be nonempty text")
    return value


def _text_list(value, label):
    expect(isinstance(value, list), f"{label} must be a list of strings")
    for line in value:
        _nonempty(line, label)
    return value


def _load(task):
    workflow = read_json(task / "workflow.json")
    expect(isinstance(workflow, dict) and workflow.get("type") == TYPE,
           "请提供梨花 UI 设计技能的任务目录，其中应包含兼容的 workflow.json")
    if 'renderer' in workflow or 'figma' in workflow:
        expect(workflow.get('renderer') == 'hybrid' and
               figma.target(workflow.get('figma'), optional=True) == workflow['figma'],
               '混合任务的制作方式或目标配置缺失')
    if "visual_schema" in workflow:
        expect(workflow["visual_schema"] == 1 and workflow.get("renderer") == "hybrid",
               "视觉审核策略不匹配，不能降级")
    # Keep historical replies, IDs, times, paths and hashes verbatim. Only the
    # workflow's vocabulary changes; render journals can contain frozen evidence.
    for run in workflow["runs"].values():
        run["kind"] = image_kind(run["kind"])
    for presentation in workflow["presentations"]:
        kind = presentation["kind"]
        presentation["kind"] = _PRESENTATION_ALIASES.get(kind, kind)
    for decision in workflow["decisions"]:
        action = decision["action"]
        decision["action"] = _DECISION_ALIASES.get(action, action)
    for branches in workflow["explorations"].values():
        for branch in branches:
            if branch["status"] == "kept-b":
                branch["status"] = "kept-current"
            for key in ("opened_by", "selected_by", "closed_by"):
                record = branch.get(key)
                if record is not None:
                    action = record["action"]
                    record["action"] = _DECISION_ALIASES.get(action, action)
    return workflow


def _save(task, workflow):
    write_json(task / "workflow.json", workflow)


def _current_reads(path, checksum=None):
    path = Path(path)
    expect(path.is_absolute() and path.suffix.lower() == ".png",
           f"Expected an absolute PNG path: {path}")
    expect(path.is_file(), f"Missing PNG: {path}")
    try:
        actual = digest(path)
    except OSError as exc:
        raise ValueError(f"Cannot read PNG: {path}") from exc
    if checksum is not None:
        expect(actual == checksum, f"PNG changed since it was recorded: {path}")
    return actual


def _plan(task, manifest):
    expect(isinstance(manifest, dict), "Manifest must be a JSON object")
    pages = manifest.get("pages")
    screens = manifest.get("screens")
    expect(isinstance(pages, list) and bool(pages), "Manifest requires one or more pages")
    expect(isinstance(screens, dict), "Manifest requires a screens object with exact copy for each screen")
    page_ids = set()
    screen_ids = set()
    bases = set()
    plan_pages = []
    for page in pages:
        expect(isinstance(page, dict), "Each page must be an object")
        page_id = safe_id(page.get("id"))
        base = safe_id(page.get("base"))
        planned = page.get("screens")
        expect(isinstance(planned, list) and bool(planned), f"Page {page_id} requires a list of screens")
        planned = [safe_id(screen) for screen in planned]
        expect(page_id not in page_ids, f"Duplicate page: {page_id}")
        expect(base in planned, f"Page {page_id} must include its base screen in screens")
        expect(len(set(planned)) == len(planned) and not screen_ids.intersection(planned),
               f"Screen IDs must be unique throughout the family: {page_id}")
        page_ids.add(page_id)
        screen_ids.update(planned)
        bases.add(base)
        plan_pages.append({"id": page_id, "base": base, "screens": planned})
    expect(set(screens) == screen_ids, "The screens object must exactly cover the page checklist")
    plan_screens = {}
    for screen_id, details in screens.items():
        expect(isinstance(details, dict), f"Screen {screen_id} must be an object")
        entry = {"copy": _text_list(details.get("copy"), f"{screen_id} copy"),
                 "protected": _text_list(details.get("protected", []), f"{screen_id} protected")}
        if details.get("source") is not None:
            expect(screen_id in bases, f"Only a page's base screen can set an existing source: {screen_id}")
            raw_path = _nonempty(details["source"], f"{screen_id} source")
            source = (task / raw_path).resolve()
            entry.update(source=str(source), source_sha256=_current_reads(source))
        if "source_kind" in details:
            expect("source" in entry and details["source_kind"] in ("app_screenshot", "approved_design"),
                   f"{screen_id}: 局部改版底稿须为有独立来源的真实 App 截图或已确认设计稿")
            entry["source_kind"] = details["source_kind"]
        plan_screens[screen_id] = entry
    prd = _nonempty(manifest["prd"], "PRD reference") if "prd" in manifest else None
    return plan_pages, plan_screens, prd


def _prototype_policy(task, manifest, screens, prd, existing=()):
    records = prototype_sources.register(task, existing, manifest.get("prototype_images", []), prd)
    forbidden, affected = prototype_sources.exclusions(task, records)
    sources = [{"path": s["source"], "sha256": s["source_sha256"]} for s in screens.values() if "source" in s]
    prototype_sources.reject_matches(forbidden, sources)
    return records, affected


def initialize(task, family, manifest, chat_id=None, *, first_quote=None, first_item=None):
    """Initialize from the PRD checklist. Caller holds the task lock."""
    task = _task(task)
    load_route_manifest()
    _nonempty(family, "Family")
    expect(not (task / "workflow.json").exists(), "Already initialized; use status to resume")
    pages, screens, prd = _plan(task, manifest)
    prototypes, _ = _prototype_policy(task, manifest, screens, prd)
    binding = current_binding(chat_id)
    workflow = {
        "type": TYPE,
        "feedback_started_at": _now(),
        "family": family,
        "pages": pages,
        "screens": screens,
        "prd": prd,
        "prototype_images": prototypes,
        "approval_binding": binding,
        "active_chat": binding["chat_id"],
        "resumptions": [],
        "runs": {},
        "current": {},
        "presentations": [],
        "decisions": [],
        "explorations": {},
        "screen_revisions": {screen: 1 for screen in screens},
        "invalidated": {},
        "amendments": [],
    }
    if first_quote is not None:
        first = locate_user_event(binding, first_quote, item_id=first_item)
        workflow.update(feedback_started_at=first["timestamp"], first_message=first)
    else:
        expect(not first_item, "需要起始消息原话以核实消息 ID")
    # Historical clients send the original checklist without a figma section.
    # The visual policy is bound here, never selected by individual screen authors.
    if "page_revision" in manifest:
        expect("figma" in manifest and type(manifest["page_revision"]) is bool,
               "整页反馈迭代需要混合任务和布尔 page_revision")
    if "figma" in manifest:
        workflow.update(renderer="hybrid", visual_schema=1,
                        figma=figma.target(manifest["figma"], optional=True))
        if manifest.get("page_revision"):
            expect('page_id' not in workflow['figma'], '先登记来源及整页副本，再绑定反馈轮目标')
            workflow["page_revision_required"] = True
    _save(task, workflow)
    feedback.ensure(task)
    return workflow


def _page(workflow, page_id):
    for page in workflow["pages"]:
        if page["id"] == page_id:
            return page
    raise ValueError(f"Page is outside the checklist: {page_id}")


def _active_exploration(workflow, page_id):
    branches = workflow["explorations"].get(page_id, [])
    if branches and branches[-1]["status"] in ("open", "selected", "stale"):
        return branches[-1]
    return None


def _scope_revision(workflow, screen):
    return workflow.get("scope_revisions", {}).get(screen, 1)


def scope_revision(task, screen):
    """Return a screen's scope generation. Older task files are generation 1."""
    return _scope_revision(_load(_task(task)), safe_id(screen))


def _check_scope_permission(workflow, screen, timestamp):
    if _scope_revision(workflow, screen) > 1:
        latest = next((item for item in reversed(workflow["amendments"]) if screen in item.get("removed", [])), None)
        expect(latest is not None, f"Missing the original scope reduction for {screen}")
        expect(timestamp > parse_timestamp(latest["scope_decision"]["event"]["timestamp"]),
               f"State {screen} returned to scope and needs a new production permission")


def _amend(task, workflow, manifest, reference, *, quote=None, item_id=None):
    _nonempty(reference, "Source of the current PRD update")
    pages, screens, prd = _plan(task, manifest)
    next_pages = {page["id"]: page for page in pages}
    before_owners = {screen: page["id"] for page in workflow["pages"] for screen in page["screens"]}
    after_owners = {screen: page["id"] for page in pages for screen in page["screens"]}
    for previous in workflow["pages"]:
        page = next_pages.get(previous["id"])
        expect(page is None or page["base"] == previous["base"],
               f"Keep the base ID of each retained page: {previous['id']}")
    expect(all(before_owners[screen] == after_owners[screen] for screen in before_owners.keys() & after_owners.keys()),
           "Keep retained screens on their existing pages")
    prior = workflow["screens"]
    changed = {screen: {"before": prior[screen], "after": screens[screen]}
               for screen in prior if screen in screens and prior[screen] != screens[screen]}
    added = sorted(set(screens) - set(prior))
    removed = sorted(set(prior) - set(screens))
    removed_pages = [page["id"] for page in workflow["pages"] if page["id"] not in next_pages]
    prd = workflow["prd"] if prd is None else prd
    old_registry = workflow.get("prototype_images", [])
    prototypes, excluded_runs = _prototype_policy(task, manifest, screens, prd, old_registry)
    new_prototypes = [record for record in prototypes if record not in old_registry]
    expect(changed or added or removed or new_prototypes or pages != workflow["pages"] or prd != workflow["prd"],
           "This checklist already matches the current plan")
    scope_decision = None
    if removed:
        _nonempty(quote, "Exact user reply explicitly removing the affected screens or pages (--quote or --quote-stdin)")
        event = locate_user_event(workflow["approval_binding"], quote,
                                  from_chat_id=workflow["active_chat"], item_id=item_id)
        if workflow["resumptions"]:
            joined = workflow["resumptions"][-1]["event"]
            expect(parse_timestamp(event["timestamp"]) >= parse_timestamp(joined["timestamp"]),
                   "User reply predates the continuation of this task in the current chat")
        expect(all(record.get("scope_decision", {}).get("event") != event for record in workflow["amendments"]),
               "This user reply was already used for a scope reduction")
        scope_decision = {"quote": quote, "event": event}
    affected = dict.fromkeys(changed, "Screen requirements changed")
    for screen, run_id in workflow["current"].items():
        if screen in screens and run_id in excluded_runs:
            affected[screen] = "本版使用了仅供理解需求的原型图，请从真实规范重做"
    changed_sources = set()
    for page in pages:
        active = _active_exploration(workflow, page["id"])
        if active and any(active.get(key) in excluded_runs for key in ("selection", "base_run", "seen_run")):
            active.update(status="superseded", invalidated_by=reference)
        if page["base"] in changed:
            base_id = page["base"]
            before, after = prior[base_id], screens[base_id]
            if (before.get("source"), before.get("source_sha256")) != (after.get("source"), after.get("source_sha256")):
                changed_sources.add(base_id)
            for screen in page["screens"]:
                if screen not in affected and screen in prior:
                    affected[screen] = "The page's base requirements changed"
            branch = _active_exploration(workflow, page["id"])
            if branch is not None:
                same_direction_scope = {key: value for key, value in before.items() if key != "copy"} == {
                    key: value for key, value in after.items() if key != "copy"}
                if branch["status"] != "selected" or not same_direction_scope:
                    branch.update(status="stale", invalidated_by=reference)
    invalidated = {}
    for screen, reason in affected.items():
        workflow["screen_revisions"][screen] += 1
        run_id = workflow["current"].pop(screen, None)
        if run_id is not None:
            invalidated[screen] = {"run_id": run_id, "reason": reason}
        elif screen in workflow["invalidated"]:
            invalidated[screen] = {**workflow["invalidated"][screen], "reason": reason}
        if screen in invalidated and screen in changed_sources:
            invalidated[screen]["prefer_planned_source"] = "source" in screens[screen]
        if screen in invalidated and invalidated[screen]["run_id"] in excluded_runs:
            invalidated[screen]["prefer_planned_source"] = True
    workflow["invalidated"].update(invalidated)
    for prior_run in workflow["invalidated"].values():
        if prior_run["run_id"] in excluded_runs:
            prior_run["prefer_planned_source"] = True
    for screen in added:
        workflow["screen_revisions"].setdefault(screen, 1)
    record = {"reference": reference, "recorded_at": _now(), "before_prd": workflow["prd"],
              "prd": prd, "changed": changed, "added": added, "invalidated": invalidated}
    if new_prototypes:
        record["added_prototype_images"] = new_prototypes
    if excluded_runs:
        workflow["prototype_excluded_runs"] = sorted(set(workflow.get("prototype_excluded_runs", [])) | excluded_runs)
    if removed:
        retired = {}
        scopes = workflow.setdefault("scope_revisions", {})
        for screen in removed:
            historical = workflow["invalidated"].pop(screen, {})
            run_id = workflow["current"].pop(screen, historical.get("run_id"))
            retired[screen] = {"page": before_owners[screen], "requirements": prior[screen], "run_id": run_id}
            workflow["screen_revisions"][screen] += 1
            scopes[screen] = _scope_revision(workflow, screen) + 1
        for page_id in removed_pages:
            branch = _active_exploration(workflow, page_id)
            if branch is not None:
                branch.update(status="retired", invalidated_by=reference)
        record.update(removed=removed, removed_pages=removed_pages, retired=retired, scope_decision=scope_decision)
    workflow["amendments"].append(record)
    workflow.update(pages=pages, screens=screens, prd=prd, prototype_images=prototypes)
    return record


def _resume(workflow, chat_id, quote, item_id):
    binding = current_binding(chat_id)
    event = locate_user_event(binding, quote, item_id=item_id)
    previous = workflow["resumptions"][-1] if workflow["resumptions"] else None
    if previous is not None and previous["event"] == event:
        return previous
    if previous is not None:
        expect(parse_timestamp(event["timestamp"]) >= parse_timestamp(previous["event"]["timestamp"]),
               "The continuation reply predates the current conversation")
    record = {"previous_chat": workflow["active_chat"], "active_chat": binding["chat_id"],
              "quote": quote, "event": event}
    workflow["active_chat"] = binding["chat_id"]
    workflow["resumptions"].append(record)
    return record


def _run(workflow, run_id):
    safe_id(run_id)
    record = workflow["runs"].get(run_id)
    expect(record is not None, f"No reviewed image for run {run_id}")
    return record


def _current_run(workflow, screen):
    run_id = workflow["current"].get(screen)
    return _run(workflow, run_id) if run_id is not None else None


def _image(run):
    if run is None:
        return None
    if "figma" in run:
        figma.check_signed(run)
    _current_reads(run["image"], run["sha256"])
    return run["image"]


def _sample_decision(workflow, run_id, checked=None):
    for decision in reversed(workflow["decisions"]):
        if decision["action"] in ("confirm-sample", "reject-sample") and run_id in decision["subject"]["runs"]:
            _verify_decision(workflow, decision, checked if checked is not None else set())
            shown = _shown(workflow, run_id, ("sample",))
            expect(parse_timestamp(decision["event"]["timestamp"]) >= shown,
                   "User reply predates this decision's displayed version")
            return decision["action"]
    return None


def _verify_decision(workflow, decision, checked):
    locator = decision["event"]
    key = locator["chat_id"], locator["item_id"], decision["quote"]
    if key not in checked:
        verify_user_event(workflow["approval_binding"], decision["quote"], locator,
                          from_chat_id=locator["chat_id"])
        checked.add(key)


def _state_permission(workflow, screen, base_run, checked=None):
    if checked is None:
        checked = set()
    last_error = None
    for decision in reversed(workflow["decisions"]):
        subject = decision["subject"]
        allowed = decision["action"] == "authorize-production" or (
            decision["action"] == "authorize-states" and base_run in subject["runs"])
        previous_scope = subject.get("scope_revisions", {}).get(screen, 1)
        if allowed and screen in subject["screens"] and previous_scope == _scope_revision(workflow, screen):
            try:
                _verify_decision(workflow, decision, checked)
                timestamp = parse_timestamp(decision["event"]["timestamp"])
                _check_scope_permission(workflow, screen, timestamp)
                if decision["action"] == "authorize-states":
                    expect(timestamp >= _shown(workflow, base_run, ("sample",)),
                           "User reply predates this permission's displayed version")
            except ValueError as exc:
                last_error = exc
            else:
                return True
    if last_error is not None:
        raise last_error
    return False


def _authorize(workflow, kind, page_id, screen, route=None):
    kind = image_kind(kind)
    expect(kind in KINDS, f"Unknown image kind: {kind}")
    route = load_route_manifest() if route is None else route
    route.stage_for(*IMAGE_EVIDENCE[kind])
    safe_id(screen)
    page = _page(workflow, page_id)
    if kind == "base":
        expect(screen == page["base"], f"Expected the base screen for page {page_id}")
    elif kind == "state":
        expect(screen in page["screens"] and screen != page["base"], f"No such state for page {page_id}")
    else:
        expect(screen == page["base"] or screen not in workflow["screens"],
               "Use this page's base ID or a separate candidate ID")
    base = _current_run(workflow, page["base"])
    branch = _active_exploration(workflow, page_id)
    if kind == "base" and base and base.get("figma_stale"):
        # A stale remote Frame cannot be cloned. Retain the approved local export
        # for side-by-side comparison while preparing a fresh independent version.
        base = None
    selected = None
    direction = None
    source = None
    source_run = None
    source_hash = None
    checked = set()
    if kind == "state":
        expect(base is not None, f"Review the page's base image before producing {screen}")
        expect(_sample_decision(workflow, base["run_id"], checked) != "reject-sample",
               f"The current base for {page_id} was rejected")
        expect(_state_permission(workflow, screen, base["run_id"], checked), f"No production permission for {screen}")
    elif kind in ("candidate", "preview"):
        expect(branch is not None and branch["status"] == "open", f"No open page exploration for {page_id}")
        expect(base is not None and branch["base_run"] == base["run_id"], f"The page exploration for {page_id} is stale")
        _verify_decision(workflow, branch["opened_by"], checked)
        selected = branch
    elif branch is not None and branch["status"] == "selected":
        route.stage_for("production", "apply_selected_design")
        _verify_decision(workflow, branch["opened_by"], checked)
        decision = branch["selected_by"]
        _verify_decision(workflow, decision, checked)
        selected = branch
        direction = _run(workflow, branch["selection"])
        expect(decision["action"] == "select-design" and decision["subject"] == {
            "page": page_id, "branch": branch["id"], "run": direction["run_id"]
        } and direction["kind"] == "candidate" and direction["page"] == page_id
               and direction["context"]["branch"] == branch["id"],
               "Selected direction differs from the reviewed and shown candidate")
        expect(parse_timestamp(decision["event"]["timestamp"]) >= _shown(workflow, direction["run_id"], ("candidate",)),
               "User reply predates this decision's displayed version")
    planned_screen = page["base"] if kind in ("candidate", "preview") else screen
    details = workflow["screens"][planned_screen]
    if kind == "base" and base is None:
        retired = workflow["invalidated"].get(screen)
        if retired is not None and not retired.get("prefer_planned_source"):
            previous = _run(workflow, retired["run_id"])
            try:
                source = _image(previous)
            except ValueError:
                pass
            else:
                source_run, source_hash = previous["run_id"], previous["sha256"]
        if source is None and "source" in details:
            source = details["source"]
            source_hash = _current_reads(source, details["source_sha256"])
    context = {
        "base": _image(base),
        "base_run": base["run_id"] if base is not None else None,
        "base_sha256": base["sha256"] if base is not None else None,
        "direction": _image(direction),
        "direction_run": direction["run_id"] if direction is not None else None,
        "direction_sha256": direction["sha256"] if direction is not None else None,
        "copy": details["copy"],
        "protected": details["protected"],
        "source": source,
        "source_run": source_run,
        "source_sha256": source_hash,
        "screen_revision": workflow["screen_revisions"][planned_screen],
        "previous_run": workflow["current"].get(screen) if kind in ("base", "state") else None,
        "branch": selected["id"] if selected is not None else None,
        "brief": selected["brief"] if selected is not None else None,
    }
    if workflow.get("renderer") == "hybrid" and kind != "preview":
        for field, parent in (("base_frame", base), ("direction_frame", direction),
                              ("source_frame", _run(workflow, source_run) if source_run else None)):
            if parent:
                context[field] = parent["figma"]
    scope_revision = _scope_revision(workflow, planned_screen)
    if source and source_run is None and "source_kind" in details:
        context["source_kind"] = details["source_kind"]
    if scope_revision > 1:
        context["scope_revision"] = scope_revision
    return context


def authorize(task, kind, page, screen):
    """Return the live image context for render start. Caller coordinates task locking."""
    return _authorize(_load(_task(task)), kind, page, screen)


def accept(task, kind, page, screen, run_id, image, image_hash, context):
    """Register the final reviewed version of a run. Caller holds the task lock."""
    task = _task(task)
    workflow = _load(task)
    kind = image_kind(kind)
    safe_id(run_id)
    expect(isinstance(image_hash, str), "The reviewed PNG requires a SHA-256 digest")
    _current_reads(image, image_hash)
    image = str(Path(image).resolve())
    details = {
        "kind": kind, "page": page, "screen": screen, "run_id": run_id,
        "image": image, "sha256": image_hash, "context": context,
    }
    if workflow.get("renderer") == "hybrid" and kind != "preview":
        details.update(figma.signed_fields(task, details))
    previous = workflow["runs"].get(run_id)
    if previous is not None:
        expect(all(previous[key] == value for key, value in details.items()),
               f"Run {run_id} is already bound to different evidence")
        return previous
    expect(context == _authorize(workflow, kind, page, screen), f"Stale rendering context for run {run_id}")
    expect(all(run["image"] != image for run in workflow["runs"].values()),
           "Use a fresh path for each reviewed run to preserve the previous PNG")
    details["reviewed_at"] = _now()
    workflow["runs"][run_id] = details
    if kind in ("base", "state"):
        workflow["current"][screen] = run_id
        workflow["invalidated"].pop(screen, None)
    if kind == "base":
        branch = _active_exploration(workflow, page)
        if branch is not None and branch["status"] == "selected":
            branch.update(status="applied", applied_run=run_id)
        elif branch is not None and branch["status"] == "open":
            branch.update(status="stale", invalidated_by=run_id)
    _save(task, workflow)
    return details


def _current_production(workflow, run):
    expect(run["run_id"] not in workflow.get("prototype_excluded_runs", ()), "此历史成图使用过需求原型，请重做")
    page = _page(workflow, run["page"])
    screen = run["screen"]
    kind = "base" if screen == page["base"] else "state"
    expect(screen in page["screens"] and run["kind"] == kind,
           f"Run {run['run_id']} does not match a planned screen")
    current = _current_run(workflow, run["screen"])
    expect(current is not None and current["run_id"] == run["run_id"],
           f"Run {run['run_id']} is no longer current")
    if run["kind"] == "state":
        base = _current_run(workflow, page["base"])
        context = run["context"]
        expect(base is not None and
               (context["base_run"], context["base"], context["base_sha256"]) ==
               (base["run_id"], base["image"], base["sha256"]),
               f"State {run['screen']} must be refreshed from its current base image")
        _image(base)
    _image(run)
    return run


def _candidate(workflow, run, kind):
    expect(run["run_id"] not in workflow.get("prototype_excluded_runs", ()), "此历史候选使用过需求原型，请重做")
    branch = _active_exploration(workflow, run["page"])
    expect(branch is not None and branch["status"] == "open" and run["context"]["branch"] == branch["id"],
           f"Run {run['run_id']} is outside the current page exploration")
    current = _current_run(workflow, _page(workflow, run["page"])["base"])
    expect(current is not None and current["run_id"] == branch["base_run"],
           f"The page exploration for {run['page']} is stale")
    expect(run["kind"] == kind, f"Run {run['run_id']} is not a reviewed {kind} result")
    _image(current)
    _image(run)
    return branch


def _present(workflow, kind, run_ids, reference, shown_at=None):
    allowed = {
        "sample": ("base",), "screens": ("base", "state"),
        "candidate": ("candidate",), "preview": ("preview",),
    }
    kind = _PRESENTATION_ALIASES.get(kind, kind)
    expect(kind in allowed, f"Unknown presentation kind: {kind}")
    load_route_manifest().stage_for(*PRESENTATION_EVIDENCE[kind])
    _nonempty(reference, "Actual presentation reference")
    expect(run_ids and len(set(run_ids)) == len(run_ids), "Provide distinct reviewed run IDs to present")
    shown_at = shown_at or _now()
    timestamp = parse_timestamp(shown_at)
    expect(timestamp <= parse_timestamp(_now()), "The presentation cannot be in the future")
    for run_id in run_ids:
        run = _run(workflow, run_id)
        expect(run["kind"] in allowed[kind], f"Run {run_id} cannot be presented as {kind}")
        if kind in ("sample", "screens"):
            _current_production(workflow, run)
        else:
            _candidate(workflow, run, kind)
        expect(timestamp >= parse_timestamp(run["reviewed_at"]),
               f"Presentation cannot predate approval of run {run_id}")
    record = {"kind": kind, "runs": run_ids, "reference": reference, "shown_at": shown_at}
    workflow["presentations"].append(record)
    return record


def _shown(workflow, run_id, allowed):
    run = _run(workflow, run_id)
    reviewed = parse_timestamp(run["reviewed_at"])
    matching = []
    for item in workflow["presentations"]:
        if item["kind"] in allowed and run_id in item["runs"]:
            _nonempty(item.get("reference"), "Actual presentation reference")
            shown = parse_timestamp(item["shown_at"])
            expect(shown >= reviewed, f"Presentation cannot predate approval of run {run_id}")
            matching.append(shown)
    expect(matching, f"Present reviewed run {run_id} before recording a decision about it")
    return min(matching)


def _planned_states(workflow):
    return [screen for page in workflow["pages"] for screen in page["screens"] if screen != page["base"]]


def _state_ids(workflow, requested):
    planned = _planned_states(workflow)
    expect(requested and len(set(requested)) == len(requested) and set(requested).issubset(planned),
           "State permissions must list distinct planned state screens")
    return [screen for screen in planned if screen in requested]


def _decision(workflow, args, quote):
    action = _DECISION_ALIASES.get(args.action, args.action)
    load_route_manifest().stage_for(*DECISION_EVIDENCE[action])
    source = args.from_chat
    event = locate_user_event(workflow["approval_binding"], quote,
                              from_chat_id=source or workflow["active_chat"], item_id=args.item_id)
    timestamp = parse_timestamp(event["timestamp"])
    if source is None and workflow["resumptions"]:
        joined = workflow["resumptions"][-1]["event"]
        expect(timestamp >= parse_timestamp(joined["timestamp"]),
               "User reply predates the continuation of this task in the current chat")
    subject = {}
    earliest = []
    run_ids = args.run or []
    page_id = args.page
    branch = None
    expect(len(set(run_ids)) == len(run_ids), "Provide distinct run IDs")
    request = {"runs": sorted(run_ids), "screens": sorted(args.screen or []),
               "all_states": args.all_states, "page": page_id, "brief": args.brief}
    if action in ("authorize-production", "authorize-states"):
        requested = _planned_states(workflow) if args.all_states else args.screen or []
        scope_revisions = {screen: _scope_revision(workflow, screen) for screen in requested
                           if _scope_revision(workflow, screen) > 1}
        if scope_revisions:
            request["scope_revisions"] = scope_revisions
    for previous in workflow["decisions"]:
        if previous["action"] == action and previous["event"] == event:
            expect(previous["request"] == request, "This user reply was already used for another version or scope")
            return previous
    if action == "authorize-production":
        expect(page_id is None and not run_ids, "Pre-authorize a scope using --screen or --all-states")
        requested = args.screen
        if args.all_states:
            expect(not requested, "Use --screen or --all-states")
            requested = _planned_states(workflow)
        subject["screens"] = _state_ids(workflow, requested)
    elif action in ("confirm-sample", "reject-sample", "authorize-states"):
        expect(page_id is None and bool(run_ids), "Provide the displayed base-image run IDs")
        expect(not args.all_states, "Give the exact approved screens using --screen")
        subjects = [_current_production(workflow, _run(workflow, run_id)) for run_id in run_ids]
        expect(all(run["kind"] == "base" for run in subjects), "Use reviewed base images as samples")
        earliest.extend(_shown(workflow, run_id, ("sample",)) for run_id in run_ids)
        subject["runs"] = sorted(run_ids)
        if action == "authorize-states":
            subject["screens"] = _state_ids(workflow, args.screen)
            covered_pages = {run["page"] for run in subjects}
            expect(all(page["id"] in covered_pages or not set(page["screens"]).intersection(subject["screens"])
                       for page in workflow["pages"]), "State scope extends to a page with no listed sample")
        else:
            expect(not args.screen, "Sample decisions take only their reviewed run IDs")
    else:
        expect(page_id is not None and not args.screen and not args.all_states, "Provide the target page with --page")
        page = _page(workflow, page_id)
        branch = _active_exploration(workflow, page_id)
        subject["page"] = page_id
        if action == "explore-page":
            expect((branch is None or branch["status"] == "stale") and len(run_ids) == 1,
                   "Provide one displayed screen for a page without an unfinished exploration")
            seen = _current_production(workflow, _run(workflow, run_ids[0]))
            expect(seen["page"] == page_id and seen["kind"] in ("base", "state"),
                   "Open exploration from a reviewed and displayed screen of the target page")
            earliest.append(_shown(workflow, seen["run_id"], ("sample", "screens")))
            reviewed = _collect_images(workflow, complete=False, include_rejected=True)
            total = len(workflow["screens"])
            expect(len(reviewed) == total,
                   f"Review every planned screen before opening page exploration ({len(reviewed)}/{total})")
            expect(all(timestamp >= parse_timestamp(_run(workflow, row["run_id"])["reviewed_at"]) for row in reviewed),
                   "The exploration request predates completion of the planned screen reviews")
            base = _current_run(workflow, page["base"])
            _image(base)
            subject.update(base_run=base["run_id"], seen_run=seen["run_id"],
                           brief=_nonempty(args.brief, "Page exploration brief"))
        elif action == "select-design":
            expect(branch is not None and len(run_ids) == 1, "Provide one reviewed and displayed candidate from the open page exploration")
            run = _run(workflow, run_ids[0])
            expect(run["page"] == page_id, "Choose a candidate from the target page")
            _candidate(workflow, run, "candidate")
            _verify_decision(workflow, branch["opened_by"], set())
            earliest.append(_shown(workflow, run["run_id"], ("candidate",)))
            subject.update(branch=branch["id"], run=run["run_id"])
        else:
            expect(branch is not None and not run_ids, "Keep the current design for a page with an unfinished exploration")
            previous = branch.get("selected_by", branch["opened_by"])
            earliest.append(parse_timestamp(previous["event"]["timestamp"]))
            subject["branch"] = branch["id"]
    expect(action == "explore-page" or args.brief is None, "--brief is only used to open page exploration")
    if "scope_revisions" in request:
        current_scopes = {screen: revision for screen, revision in request["scope_revisions"].items()
                          if screen in subject["screens"]}
        for screen in current_scopes:
            _check_scope_permission(workflow, screen, timestamp)
        if current_scopes:
            subject["scope_revisions"] = current_scopes
    expect(not earliest or timestamp >= max(earliest), "User reply predates this decision's displayed version")
    record = {"action": action, "subject": subject, "quote": quote, "event": event, "from_chat": source,
              "request": request}
    workflow["decisions"].append(record)
    if action == "explore-page":
        branches = workflow["explorations"].setdefault(page_id, [])
        if branch is not None:
            branch.update(status="superseded", superseded_by=len(branches) + 1)
        branches.append({"id": len(branches) + 1, "status": "open", "base_run": subject["base_run"],
                         "seen_run": subject["seen_run"], "brief": subject["brief"], "opened_by": record})
    elif action == "select-design":
        branch.update(status="selected", selection=subject["run"], selected_by=record)
    elif action == "keep-current":
        branch.update(status="kept-current", closed_by=record)
    return record


def _collect_images(workflow, complete, *, include_rejected=False):
    rows = []
    checked = set()
    for page in workflow["pages"]:
        branch = _active_exploration(workflow, page["id"])
        if complete:
            if branch is not None and branch["status"] == "selected":
                raise ValueError(f"Page {page['id']} is waiting for the base image made from the selected design")
            expect(branch is None, f"Page {page['id']} still has an unfinished page exploration")
        try:
            base = _current_run(workflow, page["base"])
            expect(base is not None, f"Missing reviewed base image for {page['id']}")
            if not include_rejected:
                expect(_sample_decision(workflow, base["run_id"], checked) != "reject-sample",
                       f"The current base for {page['id']} was rejected")
            _current_production(workflow, base)
        except ValueError:
            if complete:
                raise
            continue
        for screen in page["screens"]:
            try:
                run = _current_run(workflow, screen)
                expect(run is not None, f"Missing reviewed screen for {screen}")
                expect((run["page"], run["screen"]) == (page["id"], screen),
                       f"Run {run['run_id']} was recorded for a different screen than {screen}")
                if screen != page["base"]:
                    _current_production(workflow, run)
                    expect(_state_permission(workflow, screen, base["run_id"], checked),
                           f"No production permission for {screen}")
            except ValueError:
                if complete:
                    raise
                continue
            rows.append({key: run[key] for key in ("page", "screen", "run_id", "image", "sha256")})
    return rows


def current_images(task):
    """List the usable reviewed production screens so far, excluding stale or unauthorized screens."""
    load_route_manifest().stage_for("production", "sample_presentation")
    return _collect_images(_load(_task(task)), complete=False)


def deliverables(task):
    """List the complete, current reviewed production screens or raise ValueError."""
    load_route_manifest().stage_for("production", "delivery_package")
    return _collect_images(_load(_task(task)), complete=True)


def _production_progress(workflow):
    # Design review establishes completion. User sample decisions separately
    # control whether the reviewed version can be extended or delivered.
    reviewed = _collect_images(workflow, complete=False, include_rejected=True)
    displayed = {run_id for item in workflow["presentations"] if item["kind"] in ("sample", "screens")
                 for run_id in item["runs"]}
    seen = []
    for row in reviewed:
        run_id = row["run_id"]
        if run_id in displayed:
            try:
                _shown(workflow, run_id, ("sample", "screens"))
            except ValueError:
                pass
            else:
                seen.append(row)
    total = len(workflow["screens"])
    return {"reviewed": len(reviewed), "total": total, "displayed": len(seen),
            "all_reviewed": len(reviewed) == total,
            "displayed_pages": sorted({run["page"] for run in seen})}


def _status(task, workflow=None):
    workflow = _load(task) if workflow is None else workflow
    pages = []
    checked = set()
    progress = _production_progress(workflow)
    for page in workflow["pages"]:
        base = _current_run(workflow, page["base"])
        base_id = base["run_id"] if base is not None else None
        entries = []
        for screen in page["screens"]:
            run = _current_run(workflow, screen)
            entry = {"screen": screen, "kind": "base" if screen == page["base"] else "state"}
            entry["status"] = "pending"
            if run is not None:
                entry.update(status="reviewed", run_id=run["run_id"], image=run["image"])
                try:
                    _current_production(workflow, run)
                except (ValueError, OSError) as exc:
                    entry.update(status="stale", reason=str(exc))
            elif screen in workflow["invalidated"]:
                entry.update(status="stale", **workflow["invalidated"][screen])
            if entry["kind"] == "state":
                try:
                    entry["production_authorized"] = _state_permission(workflow, screen, base_id, checked)
                except ValueError as exc:
                    entry.update(production_authorized=False, permission_issue=str(exc))
            entries.append(entry)
        shown = [record for record in workflow["presentations"] if base_id in record["runs"]]
        page_state = {"id": page["id"], "base": page["base"], "screens": entries,
                      "base_presentations": shown, "sample_decision": None}
        try:
            page_state["sample_decision"] = _sample_decision(workflow, base_id, checked)
        except ValueError as exc:
            page_state["sample_decision_issue"] = str(exc)
        branch = _active_exploration(workflow, page["id"])
        page_state["exploration_available"] = (
            (branch is None or branch["status"] == "stale")
            and progress["all_reviewed"] and page["id"] in progress["displayed_pages"]
        )
        if branch is not None:
            candidates = [{"run_id": run["run_id"], "image": run["image"], "kind": run["kind"]}
                          for run in workflow["runs"].values() if run["page"] == page["id"]
                          and run["kind"] in ("candidate", "preview") and run["context"]["branch"] == branch["id"]]
            page_state["exploration"] = {**branch, "candidates": candidates}
        pages.append(page_state)
    result = {"type": TYPE, "family": workflow["family"], "active_chat": workflow["active_chat"],
              "renderer": workflow.get("renderer", "imagegen"), "figma": workflow.get("figma"),
              "feedback": feedback.summary(task),
              "production_progress": progress, "pages": pages}
    if workflow.get('visual_schema'):
        result.update(visual_schema=1, page_revision_required=workflow.get('page_revision_required', False))
    try:
        images = _collect_images(workflow, complete=True)
    except (ValueError, OSError) as exc:
        result.update(delivery_ready=False, delivery_pending=str(exc))
    else:
        result.update(delivery_ready=True, delivery_screen_count=len(images))
    return result


def _page_findings(workflow, route, page):
    page_id = page["id"]
    base = next(entry for entry in page["screens"] if entry["kind"] == "base")
    base_id = base.get("run_id")
    branch = page.get("exploration")
    base_scope = {"page": page_id, "screen": base["screen"]}
    selected = branch is not None and branch["status"] == "selected"
    rejected = page["sample_decision"] == "reject-sample"
    revise_rejected = rejected and (branch is None or branch["status"] != "open")
    if selected or base["status"] != "reviewed" or revise_rejected or "sample_decision_issue" in page:
        evidence = "apply_selected_design" if selected else "page_base"
        action = "refine_selected_design" if selected else (
            "revise_sample" if rejected or base["status"] == "stale" else "generate_or_record_sample")
        try:
            _authorize(workflow, "base", page_id, base["screen"], route)
            expect("sample_decision_issue" not in page, page.get("sample_decision_issue"))
        except (ValueError, OSError) as error:
            yield evidence, "prepare", "prepare_base_evidence", str(error), base_scope
        else:
            yield evidence, "ready", action, "Review the next version of this page's base", base_scope
    if base["status"] == "reviewed" and not rejected and "sample_decision_issue" not in page:
        try:
            _shown(workflow, base_id, ("sample",))
        except ValueError:
            sample_shown = False
        else:
            sample_shown = True
        for entry in page["screens"]:
            if entry["kind"] != "state":
                continue
            scope = {"page": page_id, "screen": entry["screen"], "base_run": base_id}
            if not entry["production_authorized"] and not sample_shown:
                yield "sample_presentation", "ready", "present_sample", "Show this reviewed sample", base_scope | {"run_id": base_id}
            elif not entry["production_authorized"]:
                yield "state_permission", "waiting_for_user", "await_state_permission", entry.get(
                    "permission_issue", "No current production permission for this state"), scope
            elif entry["status"] != "reviewed":
                yield "page_state", "ready", "generate_or_record_extensions", "This state needs a reviewed image", scope
    if branch is not None and not selected:
        yield _exploration_finding(workflow, route, page, branch, base_scope)


def _exploration_finding(workflow, route, page, branch, scope):
    try:
        _authorize(workflow, "candidate", page["id"], page["base"], route)
    except (ValueError, OSError) as error:
        return "exploration_request", "waiting_for_user", "resolve_exploration", str(error), scope
    reviewed = []
    shown = []
    for item in branch["candidates"]:
        if item["kind"] != "candidate":
            continue
        run_id = item["run_id"]
        try:
            _candidate(workflow, _run(workflow, run_id), "candidate")
        except (ValueError, OSError):
            continue
        reviewed.append(run_id)
        try:
            _shown(workflow, run_id, ("candidate",))
        except ValueError:
            continue
        shown.append(run_id)
    if not reviewed:
        return "exploration_candidate", "ready", "generate_or_record_exploration", "No reviewed formal candidate", scope
    unshown = [run_id for run_id in reviewed if run_id not in shown]
    if unshown:
        return ("exploration_candidate", "ready", "present_exploration", "Show these reviewed candidates",
                scope | {"run_ids": unshown})
    return ("exploration_decision", "waiting_for_user", "await_direction_choice", "The user must choose a shown design or keep the current design",
            scope | {"run_ids": shown})


def _delivery_finding(task):
    from delivery import current_delivery

    receipt = current_delivery(task)
    if receipt is None:
        return "delivery_package", "ready", "build_delivery", "Build the current delivery package", {}
    scope = {"version": receipt["version"]}
    if receipt["stage"] == "built":
        return "delivery_review", "ready", "review_delivery", "Review the assembled current package", scope
    if receipt["stage"] == "verified":
        return "delivery_submission", "ready", "submit_delivery", None, scope
    return "delivery_submission", "complete", "finished", None, scope


def _next_step(task, workflow, status, route):
    findings = {}
    for page in status["pages"]:
        for evidence, state, action, reason, scope in _page_findings(workflow, route, page):
            item = (evidence, state, action, reason, scope)
            if item not in findings.setdefault(evidence, []):
                findings[evidence].append(item)
    if status["delivery_ready"]:
        item = _delivery_finding(task)
        findings[item[0]] = [item]
    available = []
    for mode in route.modes:
        for stage, evidence_names in route.stages(mode).items():
            for name in evidence_names:
                for evidence, state, action, reason, scope in findings.get(name, []):
                    available.append({"mode": mode, "stage": stage, "step_file": route.step_file(stage),
                                      "next_action": action, "status": state, **scope,
                                      "gate_recorded": state in {"ready", "complete"},
                                      "execution_completed": state == "complete",
                                      "blocker": {"evidence": evidence, "reason": reason} if reason else None})
    expect(available, status.get("delivery_pending", "No supported work in this route"))
    screens = {entry["screen"]: {"status": entry["status"]} for page in status["pages"] for entry in page["screens"]}
    # A route can be ready before the two per-run lookups or the real tool call exist.
    # Use the run journal to distinguish starting work from resuming an existing call.
    runs = {}
    rejected = {}
    for path in (task / "runs").glob("*/run.json"):
        run = read_json(path)
        if run.get("status") == "rejected" and run.get("visual_schema"):
            key = run["page"], run["kind"], run["screen"]
            if run.get("opened_at", "") > rejected.get(key, {}).get("opened_at", ""):
                rejected[key] = run
        if run.get("status") not in {"prepared", "started", "finished"}:
            continue
        try:
            page = _page(workflow, run["page"])
        except ValueError:
            continue
        kind = image_kind(run["kind"])
        exploration = kind in {"candidate", "preview"}
        owner = page["base"] if exploration else run["screen"]
        if owner not in workflow["screens"] or run.get("scope_revision", 1) != _scope_revision(workflow, owner):
            continue
        if exploration:
            branch = _active_exploration(workflow, page["id"])
            if branch is None or branch["status"] != "open":
                continue
            context = run.get("context", {})
            if run["status"] != "prepared" and (
                context.get("branch"), context.get("base_run")
            ) != (branch["id"], branch["base_run"]):
                continue
        progress = {"prepared": "needs_start", "started": "started", "finished": "needs_review"}[run["status"]]
        if progress == "needs_review" and run.get("renderer") == "hybrid" and "review" not in run:
            if not run.get("intent_sha256"):
                progress = "needs_intent"
            elif not run.get("captures"):
                progress = "needs_figma"
            elif not run["captures"][-1]["passed"]:
                progress = "needs_correction"
            elif run.get("visual_schema"):
                from visual_review import progress as visual_progress
                progress = visual_progress(run["captures"][-1])
        if progress == "started" and (path.parent / "raw.png").is_file():
            progress = "needs_finish"
        info = {"run_id": run["id"], "run_progress": progress, "kind": kind}
        screens.setdefault(run["screen"], {"status": "pending"}).setdefault("attempts", []).append(info)
        runs.setdefault((run["page"], kind), []).append((run["screen"], info))
    generation_actions = {"generate_or_record_sample": "base", "revise_sample": "base",
                          "refine_selected_design": "base", "generate_or_record_extensions": "state",
                          "generate_or_record_exploration": "candidate"}
    resume_actions = {"needs_board": "prepare_visual_comparison",
                      "needs_independent_review": "independent_visual_review", "needs_decision": "decide_visual_review",
                      "repair_figma": "repair_and_recapture_figma", "repair_asset": "replace_asset_and_recapture",
                      "reject_for_revision": "reject_and_revise_art", "blocked_visual": "resolve_visual_blocker",
                      "needs_intent": "review_art_and_record_intent", "needs_figma": "capture_figma",
                      "needs_correction": "correct_or_reject_figma", "needs_start": "prepare_run_inputs", "started": "check_actual_image_call",
                      "needs_finish": "finish_existing_run", "needs_review": "review_existing_run"}
    for item in available:
        kind = generation_actions.get(item["next_action"])
        if kind is None:
            continue
        item["gate_recorded"] = False
        for screen_id, info in runs.get((item["page"], kind), []):
            if kind != "candidate" and screen_id != item["screen"]:
                continue
            item.update(info)
            item["next_action"] = resume_actions[info["run_progress"]]
            item["gate_recorded"] = info["run_progress"] != "needs_start"
            item["blocker"] = None
            if info["run_progress"] == "blocked_visual":
                item.update(status="blocked", gate_recorded=False,
                            blocker={"evidence": "visual_review", "reason": "同一问题未解决，补充新策略"})
            break
        else:
            previous = rejected.get((item["page"], kind, item.get("screen")))
            if previous and kind in ("base", "state"):
                try:
                    context = _authorize(workflow, kind, item["page"], item["screen"])
                except (ValueError, OSError):
                    continue
                if context == previous.get("context"):
                    item.update(next_action="open_revision", revise=previous["id"],
                                issues=previous["review"]["issues"])
    next_item = next((item for item in available if item["status"] == "ready"), available[0])
    return {**next_item, "available": available, "screens": screens,
            "renderer": status["renderer"], "figma": status["figma"], "feedback": status["feedback"]}


def _write_status(task, family, result):
    # Replace the derived view atomically, including when an old view is a symlink.
    handle, name = tempfile.mkstemp(prefix=".workflow-status-", dir=task)
    pending = Path(name)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(render_status_yaml(family, result))
        pending.replace(task / "workflow-status.yaml")
    finally:
        pending.unlink(missing_ok=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("init", "amend", "resume", "status", "next", "present", "decide", "check", "complete"):
        command = commands.add_parser(name)
        command.add_argument("task", type=Path, help="Task directory or its workflow.json path")
    init, amend, resume, present, decide = (
        commands.choices[name] for name in ("init", "amend", "resume", "present", "decide"))
    check = commands.choices["check"]
    check.add_argument("stage", choices=(*ROUTES["production"], *ROUTES["page_exploration"]))
    check.add_argument("--record", action="store_true")
    check.add_argument("--page")
    check.add_argument("--screen")
    complete = commands.choices["complete"]
    complete.add_argument("stage", choices=("present", "deliver"))
    complete.add_argument("--reference", required=True)
    complete.add_argument("--run", action="append")
    complete.add_argument("--version")
    init.add_argument("--first-quote-file", type=Path, help="核实本需求起始消息的完整原话，覆盖开单前主动反馈")
    init.add_argument("--first-item-id", help="有重复原话时指定起始用户事件")
    init.add_argument("--hybrid", action="store_true", help="V1.2 正式制作，使用 ImageGen 与 Figma MCP")
    init.add_argument("--family", required=True)
    init.add_argument("--manifest", type=Path, required=True, help="JSON checklist from the PRD")
    init.add_argument("--chat-id", help="Exact Codex chat UUID when no active chat is provided")
    amend.add_argument("--manifest", type=Path, required=True, help="Complete updated PRD checklist")
    amend.add_argument("--reference", required=True, help="Source of this PRD update")
    resume.add_argument("--chat-id", help="Exact Codex chat UUID when no active chat is provided")
    present.add_argument("kind", type=lambda kind: _PRESENTATION_ALIASES.get(kind, kind), choices=PRESENTATIONS)
    present.add_argument("--run", action="append", required=True, help="Reviewed run ID; repeat for multiple images")
    present.add_argument("--reference", required=True, help="Where the actual images were shown")
    present.add_argument("--shown-at", help="Actual UTC or offset timestamp when recording an earlier presentation")
    decide.add_argument("action", type=lambda action: _DECISION_ALIASES.get(action, action), choices=DECISIONS)
    decide.add_argument("--run", action="append", help="Reviewed run ID; repeat for multiple samples")
    decide.add_argument("--screen", action="append", help="State screen ID; repeat for exact permission scope")
    decide.add_argument("--all-states", action="store_true", help="Permission explicitly covers every planned state")
    decide.add_argument("--page", help="Target page of page exploration")
    decide.add_argument("--brief", help="Concrete design brief for exploring the target page")
    for command in (decide, resume, amend):
        source = command.add_mutually_exclusive_group(required=command is not amend)
        source.add_argument("--quote", help="Complete and exact user reply")
        source.add_argument("--quote-stdin", action="store_true", help="Read exact UTF-8 reply from standard input")
        command.add_argument("--item-id", help="Native item ID if several user replies have the same text")
    decide.add_argument("--from-chat", help="Exact historical Codex chat UUID explicitly referenced by the user")
    args = parser.parse_args(argv)
    task = _task(args.task)
    if args.command in ("next", "status"):
        route = load_route_manifest()
        if args.command == "next":
            workflow = _load(task)
            result = _next_step(task, workflow, _status(task, workflow), route)
        else:
            with lock(task):
                workflow = _load(task)
                sync = feedback.capture_decisions(task, workflow)
                status = _status(task, workflow)
                if sync["issues"]:
                    status["feedback"]["issues"] = sync["issues"]
                next_step = _next_step(task, workflow, status, route)
                _write_status(task, status["family"], next_step)
                result = {**status, **next_step}
    elif args.command in ("check", "complete"):
        import stage_checks

        if args.command == "check":
            result = stage_checks.check(task, args.stage, record=args.record, page=args.page, screen=args.screen)
        else:
            result = stage_checks.complete(task, args.stage, args.reference, run_ids=args.run, version=args.version)
    else:
        quote = None
        if args.command in ("decide", "resume", "amend"):
            quote = sys.stdin.buffer.read().decode("utf-8") if args.quote_stdin else args.quote
        with lock(task):
            if args.command == "init":
                manifest = read_json(args.manifest)
                if args.hybrid:
                    expect(isinstance(manifest, dict), "Manifest must be a JSON object")
                    manifest.setdefault("figma", {})
                first_quote = args.first_quote_file.read_text(encoding="utf-8") if args.first_quote_file else None
                state = initialize(task, args.family, manifest, args.chat_id,
                                   first_quote=first_quote, first_item=args.first_item_id)
                result = {key: state[key] for key in ("type", "family", "pages", "approval_binding", "active_chat")}
                result.update(renderer=state.get("renderer", "imagegen"), figma=state.get("figma"))
                if state.get("visual_schema"):
                    result.update(visual_schema=1, page_revision_required=state.get("page_revision_required", False))
            else:
                load_route_manifest()
                workflow = _load(task)
                if args.command == "amend":
                    result = _amend(task, workflow, read_json(args.manifest), args.reference,
                                    quote=quote, item_id=args.item_id)
                elif args.command == "resume":
                    result = _resume(workflow, args.chat_id, quote, args.item_id)
                elif args.command == "present":
                    result = _present(workflow, args.kind, args.run, args.reference, args.shown_at)
                else:
                    result = _decision(workflow, args, quote)
                _save(task, workflow)
                if args.command in ("decide", "resume"):
                    sync = feedback.capture_decisions(task, workflow)
                    if sync["issues"]:
                        result = {**result, "feedback_issues": sync["issues"]}
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError) as error:
        print(f"BLOCKED: {error}", file=sys.stderr)
        sys.exit(1)
