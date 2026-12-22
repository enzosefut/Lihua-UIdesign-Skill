#!/usr/bin/env python3
"""Keep verified human feedback alongside this request's workflow.json."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import tempfile
from uuid import uuid4

from approval_source import locate_user_message, parse_timestamp, verified_user_messages
from shared import expect, lock, read_json, safe_id


JOURNAL = "feedback.jsonl"
CATEGORIES = ("positive", "negative", "suggestion", "preference", "correction", "process", "other")
STATUSES = ("open", "resolved", "deferred")
OPINION_DECISIONS = {
    "confirm-sample": "positive", "reject-sample": "negative", "select-design": "preference",
    "keep-current": "preference", "choose-a": "preference", "keep-b": "preference",
}


def _task(path):
    path = Path(path).expanduser()
    return (path.parent if path.name == "workflow.json" else path).resolve()


def _state(task):
    state = read_json(task / "workflow.json")
    expect(isinstance(state, dict) and isinstance(state.get("approval_binding"), dict),
           "需要已初始化的梨花需求与消息来源。")
    return state


def _path(task):
    path = task / JOURNAL
    expect(not path.is_symlink() and (not path.exists() or path.is_file()), "反馈记录应为需求目录中的普通文件。")
    return path


def ensure(task):
    """Create an empty, private journal if absent. Safe under the workflow lock."""
    task = _task(task)
    _state(task)
    path = _path(task)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        _path(task)
    else:
        os.close(fd)
    return path


def _records(task):
    path = _path(task)
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as stream:
        try:
            rows = [json.loads(line) for line in stream]
        except ValueError as exc:
            raise ValueError("反馈记录无法解析，保留原文件并核对。") from exc
    ids, feedback_ids = set(), set()
    events = set()
    for row in rows:
        expect(isinstance(row, dict) and row.get("kind") in ("feedback", "resolution"),
               "反馈记录含未知条目。")
        identifier = safe_id(row.get("id"))
        expect(identifier not in ids, "反馈记录含重复条目。")
        ids.add(identifier)
        if row["kind"] == "feedback":
            key = _event_key(row.get("event"))
            expect(key not in events and isinstance(row.get("quote"), str) and row["quote"].strip(),
                   "反馈记录含重复消息或缺少原话。")
            expect(isinstance(row.get("supersedes"), list) and
                   {safe_id(item) for item in row["supersedes"]} <= feedback_ids,
                   "反馈更正须指向本需求的既有反馈。")
            events.add(key)
            feedback_ids.add(identifier)
        else:
            expect(safe_id(row.get("feedback_id")) in feedback_ids and row.get("status") in STATUSES,
                   "反馈处理须指向本需求的既有反馈。")
    return rows


def _event_key(event):
    expect(isinstance(event, dict) and all(isinstance(event.get(key), str) and event[key]
           for key in ("chat_id", "turn_id", "item_id", "timestamp")), "缺少原始用户消息定位。")
    return event["chat_id"], event["item_id"]


def _windows(state):
    # The initial task may predate feedback support. Such an unbounded window
    # accepts an explicitly chosen reply, never a whole-chat discovery scan.
    chat = state["approval_binding"]["chat_id"]
    start = state.get("feedback_started_at")
    windows = []
    for resume in state.get("resumptions", []):
        next_start = resume["event"]["timestamp"]
        windows.append((chat, start, next_start))
        chat, start = resume["active_chat"], next_start
    windows.append((chat, start, None))
    return windows


def _within(event, windows):
    timestamp = parse_timestamp(event["timestamp"])
    return any(chat == event["chat_id"] and (start is None or parse_timestamp(start) <= timestamp)
               and (end is None or timestamp < parse_timestamp(end)) for chat, start, end in windows)


def _append(task, record):
    # Atomic replacement preserves the logical append-only history when a
    # command is interrupted. The caller serializes writers via the task lock.
    path = _path(task)
    pending = None
    try:
        with tempfile.NamedTemporaryFile("wb", dir=task, prefix=".feedback-", delete=False) as stream:
            pending = Path(stream.name)
            if path.exists():
                previous = path.read_bytes()
                stream.write(previous)
                if previous and not previous.endswith(b"\n"):
                    stream.write(b"\n")
            stream.write((json.dumps(record, ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8"))
            stream.flush()
            os.fsync(stream.fileno())
        pending.replace(path)
    finally:
        if pending is not None:
            pending.unlink(missing_ok=True)


def _now():
    return datetime.now(timezone.utc).isoformat()


def _optional_text(value, label):
    expect(value is None or isinstance(value, str) and value.strip(), f"{label}需为非空文字。")
    return value


def _targets(task, state, targets):
    expect(isinstance(targets, list), "反馈对象需为列表。")
    resolved = []
    for target in targets:
        expect(isinstance(target, dict) and target and set(target) <= {"page", "screen", "run_id"},
               "反馈对象只填写页号、屏号和轮次。")
        for value in target.values():
            safe_id(value)
        page, screen, run_id = (target.get(key) for key in ("page", "screen", "run_id"))
        if run_id:
            run = state.get("runs", {}).get(run_id)
            if run is None:
                journal = task / "runs" / run_id / "run.json"
                expect(journal.is_file() and journal.resolve().is_relative_to(task),
                       "反馈轮次需来自本需求。")
                run = read_json(journal)
            expect(isinstance(run, dict) and (page is None or run.get("page") == page)
                   and (screen is None or run.get("screen") == screen), "反馈对象与本需求的轮次不一致。")
            target = {**target, **{key: run[key] for key in ("page", "screen") if key in run}}
        else:
            expect(any((page is None or planned["id"] == page)
                       and (screen is None or screen in planned["screens"]) for planned in state["pages"]),
                   "反馈对象需属于本需求。已移除的屏可关联本需求历史轮次。")
        resolved.append(target)
    return resolved


def _register(task, state, text, event, metadata):
    expect(_within(event, _windows(state)), "反馈须来自本需求绑定的聊天及执行时段。")
    expect(isinstance(metadata, dict) and set(metadata) <= {"category", "targets", "understanding", "supersedes"},
           "反馈说明仅使用 category、targets、understanding 和 supersedes。")
    rows = _records(task)
    key = _event_key(event)
    existing = next((row for row in rows if row["kind"] == "feedback" and _event_key(row["event"]) == key), None)
    if existing is not None:
        expect(existing["quote"] == text and existing["event"] == event, "该用户消息与已保存来源不一致。")
        return existing, False

    category = metadata.get("category", "other")
    expect(category in CATEGORIES, "未知反馈分类。")
    supersedes = metadata.get("supersedes", [])
    expect(isinstance(supersedes, list), "列出被更正的反馈 ID。")
    supersedes = [safe_id(item) for item in supersedes]
    prior = {row["id"]: row for row in rows if row["kind"] == "feedback"}
    expect(len(set(supersedes)) == len(supersedes) and set(supersedes) <= prior.keys(),
           "更正须指向本需求中已记录的不同反馈。")
    expect(all(parse_timestamp(prior[item]["event"]["timestamp"]) < parse_timestamp(event["timestamp"])
               for item in supersedes), "更正消息须晚于被更正的反馈。")
    record = {
        "kind": "feedback", "id": uuid4().hex, "quote": text, "event": event, "recorded_at": _now(),
        "category": category, "targets": _targets(task, state, metadata.get("targets", [])),
        "agent_understanding": _optional_text(metadata.get("understanding"), "Agent 的理解"),
        "supersedes": supersedes,
    }
    _append(task, record)
    return record, True


def add(task, quote, *, metadata=None, from_chat=None, item_id=None, sessions_dir=None):
    task = _task(task)
    _state(task)
    with lock(task):
        state = _state(task)
        chat = from_chat if from_chat is not None else state["active_chat"]
        expect(any(window[0] == chat for window in _windows(state)), "仅可补记本需求绑定的聊天。")
        text, event = locate_user_message(state["approval_binding"], quote, from_chat_id=chat, item_id=item_id,
                                          sessions_dir=sessions_dir)
        row, created = _register(task, state, text, event, {} if metadata is None else metadata)
        return {"created": created, "feedback": row}


def resolve(task, feedback_id, *, status, note, before=(), after=(), verification=None):
    task = _task(task)
    _state(task)
    expect(status in STATUSES and isinstance(note, str) and note.strip(), "需要处理状态和实际处理说明。")
    verification = _optional_text(verification, "核验结果")
    expect(status != "resolved" or verification, "标记已处理时请写明核验结果。")
    with lock(task):
        rows = _records(task)
        expect(any(row["kind"] == "feedback" and row["id"] == feedback_id for row in rows),
               "处理记录须关联本需求的反馈 ID。")
        result = {
            "kind": "resolution", "feedback_id": feedback_id, "status": status, "agent_note": note,
            "before": [_optional_text(value, "修改前证据") for value in before],
            "after": [_optional_text(value, "修改后证据") for value in after],
            "verification": verification,
        }
        prior = next((row for row in reversed(rows) if row.get("feedback_id") == feedback_id), None)
        if prior is not None and all(prior.get(key) == value for key, value in result.items()):
            return {"created": False, "resolution": prior}
        result.update(id=uuid4().hex, recorded_at=_now())
        _append(task, result)
        return {"created": True, "resolution": result}


def summary(task):
    """Read only task-local history. Never scan conversations or write status."""
    report = {"path": JOURNAL}
    try:
        rows = _records(_task(task))
        latest = {row["feedback_id"]: row["status"] for row in rows if row["kind"] == "resolution"}
        superseded = {previous for row in rows if row["kind"] == "feedback" for previous in row["supersedes"]}
        ids = {row["id"] for row in rows if row["kind"] == "feedback"}
        return {**report, "feedback_count": len(ids), "resolution_count": len(rows) - len(ids),
                "open_count": sum(latest.get(item, "open") == "open" for item in ids - superseded),
                "superseded_count": len(superseded)}
    except (OSError, ValueError, TypeError) as exc:
        return {**report, "error": str(exc)}


def pending(task, *, since=None, from_chat=None, sessions_dir=None):
    """List verified candidate messages within this task's bound time windows."""
    task = _task(task)
    state = _state(task)
    report = {"messages": [], "skipped": [], "unavailable": []}
    windows = _windows(state)
    expect(from_chat is None or any(chat == from_chat for chat, _, _ in windows),
           "只可核对本需求绑定的聊天。")
    earliest = parse_timestamp(since) if since is not None else None
    selected = {}
    for chat, start, end in windows:
        if from_chat is not None and chat != from_chat:
            continue
        if start is None and earliest is None:
            report["skipped"].append(chat)
            continue
        start = since if start is None else start
        if end is not None and earliest is not None and parse_timestamp(end) <= earliest:
            continue
        selected.setdefault(chat, []).append((chat, start, end))
    seen = {_event_key(row["event"]) for row in _records(task) if row["kind"] == "feedback"}
    for chat, bounds in selected.items():
        try:
            messages = verified_user_messages(state["approval_binding"], chat, sessions_dir=sessions_dir)
        except (OSError, ValueError) as exc:
            report["unavailable"].append({"chat_id": chat, "reason": str(exc)})
            continue
        for text, event in messages:
            key = _event_key(event)
            if key not in seen and _within(event, bounds) and (
                earliest is None or parse_timestamp(event["timestamp"]) >= earliest
            ):
                report["messages"].append({"quote": text, "event": event})
                seen.add(key)
    report["messages"].sort(key=lambda row: parse_timestamp(row["event"]["timestamp"]))
    return report


def capture_decisions(task, state, *, sessions_dir=None):
    """Backfill explicit task opinions. Caller holds the task lock."""
    task = _task(task)
    report = {"recorded": 0, "issues": []}
    decisions = [item for item in state["decisions"] if item["action"] in OPINION_DECISIONS]
    try:
        recorded = {_event_key(row["event"]) for row in _records(task) if row["kind"] == "feedback"}
    except (OSError, ValueError, TypeError) as exc:
        return {**report, "issues": [str(exc)]}
    for decision in decisions:
        event = decision["event"]
        if _event_key(event) in recorded or not _within(event, _windows(state)):
            continue
        subject = decision["subject"]
        targets = [{"run_id": run} for run in subject.get("runs", [])]
        if subject.get("run"):
            targets.append({"run_id": subject["run"]})
        elif not targets and subject.get("page"):
            targets.append({"page": subject["page"]})
        try:
            exact_quote, verified = locate_user_message(
                state["approval_binding"], decision["quote"], from_chat_id=event["chat_id"],
                item_id=event["item_id"], sessions_dir=sessions_dir,
            )
            expect(verified == event, "反馈消息与已登记决定的来源不一致。")
            _, created = _register(task, state, exact_quote, verified,
                                   {"category": OPINION_DECISIONS[decision["action"]], "targets": targets})
        except (OSError, ValueError) as exc:
            report["issues"].append(str(exc))
        else:
            report["recorded"] += int(created)
            recorded.add(_event_key(event))
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("add", "resolve", "pending", "summary", "sync-decisions"):
        commands.add_parser(name).add_argument("task", type=Path)
    record = commands.choices["add"]
    source = record.add_mutually_exclusive_group(required=True)
    source.add_argument("--quote")
    source.add_argument("--quote-stdin", action="store_true")
    record.add_argument("--item-id")
    record.add_argument("--metadata", type=Path)
    record.add_argument("--from-chat")
    inspect = commands.choices["pending"]
    inspect.add_argument("--since")
    inspect.add_argument("--from-chat")
    outcome = commands.choices["resolve"]
    outcome.add_argument("feedback_id")
    outcome.add_argument("--status", required=True, choices=STATUSES)
    outcome.add_argument("--note", required=True)
    outcome.add_argument("--before", action="append", default=[])
    outcome.add_argument("--after", action="append", default=[])
    outcome.add_argument("--verification")
    args = parser.parse_args(argv)
    if args.command == "add":
        quote = sys.stdin.buffer.read().decode("utf-8") if args.quote_stdin else args.quote
        result = add(args.task, quote, metadata=read_json(args.metadata) if args.metadata else None,
                     from_chat=args.from_chat, item_id=args.item_id)
    elif args.command == "resolve":
        result = resolve(args.task, args.feedback_id, status=args.status, note=args.note, before=args.before,
                         after=args.after, verification=args.verification)
    elif args.command == "pending":
        result = pending(args.task, since=args.since, from_chat=args.from_chat)
    elif args.command == "sync-decisions":
        task = _task(args.task)
        _state(task)
        with lock(task):
            result = capture_decisions(task, _state(task))
    else:
        result = summary(args.task)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError) as exc:
        print(f"BLOCKED: {exc}", file=sys.stderr)
        sys.exit(1)
