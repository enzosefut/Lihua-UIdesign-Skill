#!/usr/bin/env python3
"""Find an exact user reply in the bound Codex chat's local rollout."""
import argparse
from collections import Counter
from datetime import datetime
import json
import os
from pathlib import Path
import re
import sys
from uuid import UUID


SOURCE_KIND = 'codex_rollout'
SOURCE_HELP = ('Use a Codex desktop or CLI chat with its original local rollout available. '
               'Outside the chat process, initialize with the exact UUID of that chat. '
               'A copied quote or a choice without a recorded user message cannot be verified; '
               'for that case, ask for an ordinary reply in the bound chat.')
READ_ERROR = 'Could not read the selected local Codex rollout. ' + SOURCE_HELP
TIMESTAMP_FORMAT = re.compile(
    r'(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.(\d{1,9}))?(Z|[+-]\d{2}:\d{2})'
)


class ApprovalSourceError(ValueError):
    """The chat or reply could not be verified against the local Codex record."""


def _chat_uuid(value):
    try:
        if isinstance(value, str) and str(UUID(value)) == value:
            return value
    except ValueError:
        pass
    raise ApprovalSourceError('Expected the complete canonical Codex chat UUID')


def _identifier(value):
    return isinstance(value, str) and bool(value) and len(value) <= 200 and all(
        char.isascii() and (char.isalnum() or char in '-_') for char in value
    )


def parse_timestamp(value):
    """Parse an RFC3339 event timestamp with an explicit timezone into an aware datetime."""
    match = TIMESTAMP_FORMAT.fullmatch(value) if isinstance(value, str) else None
    if match:
        seconds, fraction, offset = match.groups()
        microseconds = (fraction or '').ljust(6, '0')[:6]
        try:
            return datetime.fromisoformat(f'{seconds}.{microseconds}{"+00:00" if offset == "Z" else offset}')
        except ValueError:
            pass
    raise ApprovalSourceError('Invalid timestamp in Codex approval evidence')


def _bound_chat_id(binding):
    if not isinstance(binding, dict) or binding.get('kind') != SOURCE_KIND:
        raise ApprovalSourceError('Missing or invalid approval_binding. ' + SOURCE_HELP)
    return _chat_uuid(binding.get('chat_id'))


def _rollout_path(chat_id, sessions_dir):
    sessions = Path(sessions_dir) if sessions_dir is not None else Path.home() / '.codex' / 'sessions'
    pattern = f'rollout-*-{chat_id}.jsonl'
    locations = (
        (sessions, f'*/*/*/{pattern}'),
        (sessions.parent / 'archived_sessions', pattern),
    )
    paths = [path for root, glob in locations for path in root.glob(glob)
             if path.is_file() and not path.is_symlink() and root.resolve() in path.resolve().parents]
    if len(paths) != 1:
        raise ApprovalSourceError(
            'Expected one original local Codex rollout for the selected chat. ' + SOURCE_HELP
        )
    return paths[0]


def _record(line):
    value = json.loads(line)
    if not isinstance(value, dict) or not isinstance(value.get('payload'), dict):
        raise ApprovalSourceError('Unsupported Codex rollout record. ' + SOURCE_HELP)
    return value


def _verify_header(stream, chat_id):
    header = _record(stream.readline())
    if header.get('type') != 'session_meta' or header['payload'].get('id') != chat_id:
        raise ApprovalSourceError('Codex rollout header does not match the selected chat UUID')


def current_binding(chat_id=None, *, sessions_dir=None):
    """Pin the active root chat, or an explicit chat UUID when the shell has no active chat."""
    active_chat = os.environ.get('CODEX_SESSION_ID')
    if chat_id is not None and active_chat and chat_id != active_chat:
        raise ApprovalSourceError('Explicit approval source must match the active Codex chat')
    if not (chat_id or active_chat):
        raise ApprovalSourceError('The current Codex chat is unavailable. ' + SOURCE_HELP)
    chat_id = _chat_uuid(chat_id if chat_id is not None else active_chat)
    path = _rollout_path(chat_id, sessions_dir)
    try:
        with path.open('rb') as stream:
            _verify_header(stream, chat_id)
    except (OSError, UnicodeError, json.JSONDecodeError):
        # JSON and OS exceptions can include unrelated lines or private paths.
        raise ApprovalSourceError(READ_ERROR) from None
    return {'kind': SOURCE_KIND, 'chat_id': chat_id}


def _full_text(content, text_type):
    if not isinstance(content, list) or any(not isinstance(part, dict) for part in content):
        return None
    parts = [part.get('text') for part in content if part.get('type') == text_type]
    if parts and all(isinstance(part, str) for part in parts):
        return '\n'.join(parts)
    return None


def _matches_quote(text, quote):
    # Codex Desktop can append one line break to the submitted reply.
    return text in (quote, quote + '\n', quote + '\r\n')


def _response_key(payload, quote=None):
    if payload.get('type') != 'message' or payload.get('role') != 'user':
        return None
    content = payload.get('content')
    text = _full_text(content, 'input_text')
    if not isinstance(text, str) or not text.strip() or (quote is not None and not _matches_quote(text, quote)):
        return None
    metadata = payload.get('internal_chat_message_metadata_passthrough')
    if not isinstance(metadata, dict) or not _identifier(metadata.get('turn_id')):
        return None
    origins = metadata.get('content_item_metadata')
    kinds = metadata.get('content_item_kinds')
    if not isinstance(origins, list) or not isinstance(kinds, list) or len(origins) != len(content) or len(kinds) != len(content):
        return None
    for part, origin, kind in zip(content, origins, kinds):
        if part.get('type') != 'input_text':
            continue
        if kind != 'user.text' or not isinstance(origin, dict) or origin.get('provenance') != {'type': 'user'}:
            return None
    return metadata['turn_id'], text


def _native_item(record, chat_id, quote=None):
    payload = record['payload']
    if payload.get('type') != 'item_completed' or payload.get('thread_id') != chat_id:
        return None
    item = payload.get('item')
    turn_id = payload.get('turn_id')
    if (not isinstance(item, dict) or item.get('type') != 'UserMessage' or
            not _identifier(turn_id) or not _identifier(item.get('id'))):
        return None
    text = _full_text(item.get('content'), 'text')
    if not isinstance(text, str) or not text.strip() or (quote is not None and not _matches_quote(text, quote)):
        return None
    timestamp = record.get('timestamp')
    parse_timestamp(timestamp)
    locator = {'chat_id': chat_id, 'turn_id': turn_id, 'item_id': item['id'], 'timestamp': timestamp}
    return (turn_id, text), locator


def _verified_events(path, chat_id, quote=None):
    matches = []
    responses = Counter()
    try:
        with path.open('rb') as stream:
            _verify_header(stream, chat_id)
            for line in stream:
                # The app can be appending a final record while this command runs.
                if not line.endswith(b'\n'):
                    break
                record = _record(line)
                payload = record['payload']
                if record.get('type') == 'response_item':
                    key = _response_key(payload, quote)
                    if key is not None:
                        responses[key] += 1
                elif record.get('type') == 'event_msg':
                    item = _native_item(record, chat_id, quote)
                    if item is None:
                        continue
                    key, locator = item
                    if responses[key]:
                        responses[key] -= 1
                        matches.append((key[1], locator))
    except (OSError, UnicodeError, json.JSONDecodeError):
        raise ApprovalSourceError(READ_ERROR) from None
    return matches


def verified_user_messages(binding, chat_id, *, sessions_dir=None):
    """Return full user text and locators for one caller-selected, bound chat."""
    _bound_chat_id(binding)
    chat_id = _chat_uuid(chat_id)
    return _verified_events(_rollout_path(chat_id, sessions_dir), chat_id)


def locate_user_message(binding, quote, *, from_chat_id=None, item_id=None, sessions_dir=None):
    """Resolve a reply to its exact native text and event locator in the selected chat."""
    bound_chat = _bound_chat_id(binding)
    chat_id = _chat_uuid(from_chat_id) if from_chat_id is not None else bound_chat
    if not isinstance(quote, str) or not quote.strip():
        raise ApprovalSourceError('Pass the full, exact text of the user reply')
    if item_id is not None and not _identifier(item_id):
        raise ApprovalSourceError('Invalid user event item ID')
    matches = _verified_events(_rollout_path(chat_id, sessions_dir), chat_id, quote)
    if item_id is not None:
        matches = [match for match in matches if match[1]['item_id'] == item_id]
    if not matches:
        raise ApprovalSourceError('No verified user event matches the complete reply in the selected chat. ' + SOURCE_HELP)
    if len(matches) != 1:
        raise ApprovalSourceError('The complete reply is repeated. Identify the intended turn and supply its exact item ID. '
                                  'Matching locators: ' + json.dumps([event for _, event in matches], ensure_ascii=False))
    return matches[0]


def locate_user_event(binding, quote, *, from_chat_id=None, item_id=None, sessions_dir=None):
    """Resolve the complete text to a unique native user event in one selected chat."""
    _, event = locate_user_message(binding, quote, from_chat_id=from_chat_id,
                                   item_id=item_id, sessions_dir=sessions_dir)
    return event


def verify_user_event(binding, quote, user_event, *, from_chat_id=None, sessions_dir=None):
    """Re-read and compare the event locator and exact original reply."""
    if not isinstance(user_event, dict) or not _identifier(user_event.get('item_id')):
        raise ApprovalSourceError('Missing or invalid approval user_event locator')
    event = locate_user_event(binding, quote, from_chat_id=from_chat_id,
                              item_id=user_event['item_id'], sessions_dir=sessions_dir)
    if event != user_event:
        raise ApprovalSourceError('Approval user_event locator does not match the selected chat, turn, item, and time')
    return event


def main(*, sessions_dir=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('state', type=Path, help='Existing workflow.json with approval_binding')
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--quote', help='Complete, exact text of a user reply')
    source.add_argument('--quote-stdin', action='store_true', help='Read exact UTF-8 reply text without trimming')
    parser.add_argument('--from-chat', help='Exact UUID of a historical chat explicitly cited by the user')
    parser.add_argument('--item-id', help='Native user event ID when the same text appears in multiple turns')
    args = parser.parse_args()
    state = json.loads(args.state.read_text(encoding='utf-8'))
    if not isinstance(state, dict):
        raise ApprovalSourceError('Expected workflow.json with approval_binding')
    quote = sys.stdin.buffer.read().decode('utf-8') if args.quote_stdin else args.quote
    event = locate_user_event(state.get('approval_binding'), quote, from_chat_id=args.from_chat,
                              item_id=args.item_id, sessions_dir=sessions_dir)
    print(json.dumps(event, ensure_ascii=False))


if __name__ == '__main__':
    try:
        main()
    except ApprovalSourceError as exc:
        print(f'BLOCKED: {exc}', file=sys.stderr)
        sys.exit(1)
    except (OSError, ValueError):
        print('BLOCKED: Could not read workflow state or quote', file=sys.stderr)
        sys.exit(1)
