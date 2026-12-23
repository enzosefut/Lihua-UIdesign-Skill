#!/usr/bin/env python3
"""Evidence for one independent visual review per structurally valid Figma version."""
import argparse
import json
import sys
from pathlib import Path
from urllib.parse import unquote, urlparse

import approval_source
import figma_actions as figma
from shared import digest, expect, lock, read_json, safe_id

AXES = ('composition', 'hierarchy', 'layout', 'controls', 'finish', 'assets', 'highlights')
CHECKS = ('fidelity', 'quality', 'components', 'copy', 'consistency', 'gallery', 'spacing')
ROUTES = ('figma', 'asset', 'imagegen')
FILES = {'board': 'visual-board.json', 'review': 'visual-review.json', 'decision': 'visual-decision.json'}


def _observation(text):
    return isinstance(text, str) and text.strip().lower().strip('。.!！') not in (
        '', 'ok', 'pass', '通过', '正常', '符合', '无', '无问题', '一致', '已核对', '不适用')


def _details(item, fields):
    expect(isinstance(item, dict) and all(_observation(item.get(k)) for k in fields),
           '需按可见部位说明 ' + ', '.join(fields))


def validate_intent(plan):
    _details(plan.get('protect'), AXES)
    _details(plan, ('adjustments', 'relationships', 'highlights'))
    expect(len({plan['protect'][key].strip() for key in AXES}) >= 4,
           '分开记录构图、布局、控件与质感，不能重复一条评语')
    expect(isinstance(plan.get('adaptations'), list), '逐项列出受规范或需求约束的差异，无差异填 []')
    for item in plan['adaptations']:
        _details(item, ('location', 'basis', 'treatment'))


def _folder(task, run, capture):
    return figma._folder(task, run) / safe_id(capture['directory'])


def _version(run, index, directory):
    # Compare against the capture actually being replayed, never today's export.
    capture = run['captures'][index]
    return dict(run, captures=run['captures'][:index + 1], image=str(directory / 'figma.png'),
                sha256=capture['image_sha256'], size=read_json(directory / 'figma-calls.json')['output']['size'])


def _read(directory, capture, kind):
    path = directory / FILES[kind]
    checksum = capture.get('visual', {}).get(kind)
    expect(checksum, '缺少本次对照、独审或主审决定 ' + kind)
    figma._check_file(path, checksum)
    return read_json(path)


def _record(directory, capture, kind, data):
    checksum = figma._once(directory / FILES[kind], data)
    records = capture.setdefault('visual', {})
    expect(records.setdefault(kind, checksum) == checksum, '不可替换已有视觉审核证据')


def _producers(task, run):
    state = read_json(task / 'workflow.json')
    people = {state.get('active_chat'), state['approval_binding']['chat_id'], run['call']['call_reference']['chat']}
    for capture in run['captures']:
        receipt = read_json(_folder(task, run, capture) / 'figma-calls.json')
        people.update(c['call_reference']['chat'] for c in receipt['calls'] if c['operation'] == 'write')
    return people


def _read_verdict(chat, png_path, board_id):
    """Accept the reviewer's own final JSON only after an ImageView of this exact board."""
    path = approval_source._rollout_path(approval_source._chat_uuid(chat), None)
    viewed = None
    with path.open('rb') as stream:
        approval_source._verify_header(stream, chat)
        stream.seek(0)
        source = json.loads(stream.readline())['payload'].get('source')
        expect(isinstance(source, dict) and isinstance(source.get('subagent'), dict)
               and source['subagent'].get('thread_spawn', {}).get('parent_thread_id'),
               '独审须来自独立派发的 Agent 会话，不能使用普通会话代签')
        for line in stream:
            if not line.endswith(b'\n'):
                break
            row = json.loads(line)
            p = row.get('payload', {})
            if row.get('type') == 'event_msg' and p.get('type') == 'item_completed' and p.get('thread_id') == chat:
                item = p.get('item', {})
                if item.get('type') == 'ImageView':
                    name = item.get('path', '')
                    name = unquote(urlparse(name).path) if name.startswith('file://') else name
                    if Path(name).resolve() == png_path.resolve():
                        viewed = item['id']
            if not viewed or row.get('type') != 'response_item' or p.get('type') != 'message' or (
                p.get('role') != 'assistant' or p.get('phase') != 'final_answer'
            ):
                continue
            raw = '\n'.join(x.get('text', '') for x in p.get('content', []) if x.get('type') == 'output_text')
            raw = raw.strip().removeprefix('```json').removeprefix('```').removesuffix('```').strip()
            try:
                result = json.loads(raw)
            except ValueError:
                continue
            if isinstance(result, dict) and result.get('board_fingerprint') == board_id:
                return {**result, 'reviewer': chat, 'view_id': viewed,
                        'message_id': p['id'], 'time': row['timestamp']}
    raise ValueError('未找到独审会话打开本版对照 PNG 后返回的匹配 JSON，保持待审')


def _check_verdict(verdict, board, pending, reuse=None):
    figma.required(verdict, 'view_id', 'reviewer', 'message_id', 'time')
    expect(verdict['board_fingerprint'] == board['fingerprint'], '独审对应的对照图已变化')
    _details(verdict.get('checks'), CHECKS)
    expect(len({verdict['checks'][k].strip() for k in CHECKS}) == len(CHECKS), '逐项给出不同的实看结果')
    issues, resolved = verdict.get('issues'), verdict.get('resolved')
    expect(isinstance(issues, list) and isinstance(resolved, list), 'issues 和 resolved 必须为列表')
    current = {}
    for item in issues:
        key = safe_id(item['id'])
        _details(item, ('location', 'impact', 'fix', 'protect'))
        expect(key not in current and item.get('severity') in ('P0', 'P1', 'P2')
               and item.get('route') in ROUTES, '问题 ID 重复或缺少等级、修改方式')
        expect(key not in pending or item['severity'] <= pending[key]['severity'], '不可降低未解决问题等级')
        current[key] = item
    if reuse:
        recorded = verdict.get('reuse')
        expect(isinstance(recorded, dict) and set(recorded) == set(reuse), '逐一核对指定复用的图库来源和控件')
        for part in recorded.values():
            _details(part, ('reference', 'actual'))
            expect(type(part.get('matches')) is bool, '需要明确记录是否沿用已有结构')
            if not part['matches']:
                key = part.get('issue')
                expect(key in current and current[key]['severity'] in ('P0', 'P1'),
                       '指定复用关系未落实，须关联实际 P0/P1 问题')
    closed = set()
    for item in resolved:
        key = safe_id(item['id'])
        _details(item, ('observation',))
        expect(key in pending and key not in closed and key not in current, '复审的已解决问题 ID 无效')
        closed.add(key)
    expect(pending.keys() <= current.keys() | closed, '上版未解问题须逐项复审，不可漏记')
    return current


def _check_decision(run, capture, decision, issues, streak):
    expect(decision['review_sha256'] == capture['visual']['review'], '主审决定须对应本版独审')
    _details(decision, ('reason', 'scope'))
    action = decision.get('action')
    expect(action in ('pass', *ROUTES, 'blocked'), '请选择通过、返修方式或阻塞')
    optional = {k for k, issue in issues.items() if issue['severity'] == 'P2'}
    rationale = decision.get('p2', {})
    expect(isinstance(rationale, dict) and set(rationale) == optional and all(map(_observation, rationale.values())),
           '逐条写明 P2 的处理决定及理由')
    if action == 'pass':
        expect(capture['passed'] and set(issues) <= optional, 'P0/P1 或组件审计不通过，禁止放行')
    if action in ROUTES:
        expect(not run.get('page_source', {}).get('read_only'), '本轮基准仅可复核，有问题需重新核实影响范围')
        _details(decision, ('repair', 'protect'))
        if any(n >= 3 for n in streak.values()):
            _details(decision, ('cause', 'new_strategy'))
    return {} if action == 'pass' else issues


def _inherited(task, run, seen):
    rid = run.get('revise')
    if not rid:
        return {}, {}
    from image_actions import _load
    expect(rid not in seen, '返修来源循环')
    parent = _load(task, rid)
    expect(run.get('revision_sha256') == figma.fingerprint(parent), '前版判退意见已变动')
    if parent.get('status') == 'rejected' and parent.get('visual_schema'):
        return verify(task, parent, seen=seen | {rid})
    return {}, {}


def verify(task, run, *, seen=None):
    """Recheck the frozen artifacts. Verification never creates files or queries remote services."""
    import visual_board
    pending, streak = _inherited(task, run, seen or {run['id']})
    people = None
    captures = run.get('captures', [])
    for i, cap in enumerate(captures):
        directory = _folder(task, run, cap)
        marks = cap.get('visual', {})
        last = i == len(captures) - 1
        if not cap['passed']:
            expect(not marks, '组件违规的版本不能用视觉意见放行')
            continue
        expect(last or 'decision' in marks, '跳过了上一版的视觉审核或处理决定')
        if not marks:
            continue
        _read(directory, cap, 'board')
        board = visual_board.verify(task, _version(run, i, directory))
        if 'review' not in marks:
            expect('decision' not in marks, '缺少独审结论')
            continue
        verdict = _read(directory, cap, 'review')
        if people is None:
            people = _producers(task, run)
        expect(verdict['reviewer'] not in people, '该屏制作者或主审不能负责独审')
        pending = _check_verdict(verdict, board, pending, run['design'].get('reuse_gallery'))
        streak = {k: streak.get(k, 0) + 1 for k in pending}
        if 'decision' in marks:
            decision = _read(directory, cap, 'decision')
            expect(marks.get('action') == decision['action'] and
                   decision['board_fingerprint'] == board['fingerprint'], '审批决定与对照图不一致')
            pending = _check_decision(run, cap, decision, pending, streak)
            expect(last or decision['action'] in ('figma', 'asset'), '仅局部纠偏可在本轮续作')
    if captures and run.get('review'):
        require_signoff(task, run, run['review'], run['status'] != 'rejected')
    return pending, streak


def require_signoff(task, run, report, passed):
    if not run.get('visual_schema') or not run.get('captures'):
        return
    cap = run['captures'][-1]
    if not cap['passed'] and not passed:
        return
    folder = _folder(task, run, cap)
    decision = _read(folder, cap, 'decision')
    if 'review' not in run:
        # Reconnect the evidence once at signing. Later reads use the frozen journal.
        verdict = _read(folder, cap, 'review')
        expect(_read_verdict(verdict['reviewer'], folder / 'visual-board.png', verdict['board_fingerprint'])
               == verdict, '独审原消息与本轮已登记意见不一致')
    expect(report.get('visual_decision_sha256') == cap['visual']['decision'], '主审须绑定本版视觉决定')
    expect(decision['action'] == ('pass' if passed else 'imagegen'), '请按审核决定执行返修或重新设计')
    if passed:
        _details(report.get('figma_checks', {}).get('visual_match'), ('observation',))


def _assets(task, run, items):
    import image_actions
    from prototype_sources import check_inputs
    expect(isinstance(items, list) and items, '素材返修需记录新素材来源及替换部位')
    for item in items:
        _details(item, ('source', 'usage'))
        figma.required(item, 'path', 'sha256')
        path = Path(item['path'])
        forbidden = {run['art']['sha256'], *(c['image_sha256'] for c in run['captures'])}
        expect(path.is_absolute() and item['sha256'] not in forbidden, '禁止用整页图替代素材')
        figma._check_file(path, item['sha256'])
    image_actions._reject_previews(task, items)
    check_inputs(task, items)


def check_repair(task, run, receipt):
    if not run.get('visual_schema'):
        return
    last_pass = next((c for c in reversed(run.get('captures', [])) if c['passed']), None)
    if last_pass:
        decision = _read(_folder(task, run, last_pass), last_pass, 'decision')
        expect(decision['action'] in ('figma', 'asset'), '未完成局部派修决定，不能覆盖或重做已审画板')
        expect(receipt.get('repair_of') == last_pass['visual']['decision'], '返修需关联上一次主审决定')
        if decision['action'] == 'asset':
            _assets(task, run, receipt.get('repair_assets'))
        else:
            expect(not receipt.get('repair_assets'), '素材变更请走素材返修')
    else:
        expect(not receipt.get('repair_assets') and not receipt.get('repair_of'), '首版素材须在 intent 登记')


def progress(capture):
    marks = capture.get('visual', {})
    if 'board' not in marks:
        return 'needs_board'
    if 'review' not in marks:
        return 'needs_independent_review'
    if 'decision' not in marks:
        return 'blocked_visual' if capture.get('holds') else 'needs_decision'
    return {'pass': 'needs_review', 'figma': 'repair_figma', 'asset': 'repair_asset',
            'imagegen': 'reject_for_revision', 'blocked': 'blocked_visual'}[marks['action']]


def _brief(task, run, board, pending):
    from workflow import _load
    state = _load(task)
    return {
        'screen': run['screen'], 'board_fingerprint': board['fingerprint'],
        'png': str(task / board['png']['path']), 'html': str(task / board['html']['path']),
        'copy': run['context']['copy'], 'protected': run['context']['protected'],
        'task': run['design']['task'], 'changes': run['design']['changes'],
        'focus': run['design']['primary_action'], 'preserve': run['design']['preserve'],
        'gallery': [item['id'] for item in run['lookup']['gallery']],
        'reuse_gallery': run['design'].get('reuse_gallery', {}),
        'siblings': next(p['screens'] for p in state['pages'] if p['id'] == run['page']),
        'previous_issues': list(pending.values()),
        'checks': CHECKS, 'constraints': str(figma._folder(task, run) / 'component-constraints.json'),
        'rules': str(Path(__file__).resolve().parents[1] / 'references/visual-review.md'),
        'instructions': '先用 view_image 逐屏打开对照 PNG。真实组件约束优先，按获准变化判断还原度。'
                        '按 visual-review.md 返回本版 JSON。不得修改文件、画布或代签主审。',
    }


def execute(task, run_id, command, arg=None):
    import image_actions as images
    import visual_board
    with lock(task):
        images._main_only(task)
        run, _ = figma._active(task, run_id)
        expect(run.get('visual_schema') == 1 and run.get('captures') and run['captures'][-1]['passed'],
               '仅 V1.2 组件检查通过的本轮画板可进入独审')
        cap = run['captures'][-1]
        folder = _folder(task, run, cap)
        marks = cap.get('visual', {})
        if command == 'prepare' and 'board' not in marks:
            board = visual_board.build(task, run)
            expect(board.get('png'), '需生成可独审的同宽 PNG。请检查 Pillow 和原始证据')
            _record(folder, cap, 'board', board)
            images._save(task, run)
        board = visual_board.verify(task, run)
        pending, streak = verify(task, run)
        if command == 'prepare':
            return _brief(task, run, board, pending)
        if command == 'independent':
            expect(arg not in _producers(task, run), '请委派未参与该屏制作的独立 Agent')
            if 'review' in marks:
                result = _read(folder, cap, 'review')
                expect(result['reviewer'] == arg, '独审结论已冻结')
                return result
            result = _read_verdict(arg, task / board['png']['path'], board['fingerprint'])
            _check_verdict(result, board, pending, run['design'].get('reuse_gallery'))
            _record(folder, cap, 'review', result)
            images._save(task, run)
            visual_board.report(task)
            return result
        _read(folder, cap, 'review')
        data = read_json(arg)
        decision = dict(data, review_sha256=marks['review'])
        expect(data.get('board_fingerprint') == board['fingerprint'], '主审决定未绑定本版对照图')
        _check_decision(run, cap, decision, pending, streak)
        if decision['action'] == 'blocked':
            expect('decision' not in marks, '已有主审决定')
            holds = cap.setdefault('holds', [])
            if not holds or holds[-1] != decision:
                holds.append(decision)
            images._save(task, run)
            visual_board.report(task)
            return {'blocked': decision['reason']}
        if cap.get('holds'):
            _details(decision, ('new_strategy',))
        _record(folder, cap, 'decision', decision)
        cap['visual']['action'] = decision['action']
        images._save(task, run)
        visual_board.report(task)
        return {'visual_decision_sha256': cap['visual']['decision'], 'action': decision['action']}


def verify_final(task, state, certificate, report):
    """Require a cross-screen reading of the actual final selection, not an old group."""
    observations = report.get('group_review')
    selected = {row['screen']: row['run_id'] for row in certificate['screens']}
    groups = {page['id']: [s for s in page['screens'] if s in selected] for page in state['pages']}
    expect(isinstance(observations, dict) and set(observations) == {p for p in groups if groups[p]},
           '终审需对每组页面核对共用控件、状态差异和同类问题')
    for page, entry in observations.items():
        _details(entry, ('observation',))
        expect(entry.get('runs') == {s: selected[s] for s in groups[page]}, '同组复核不对应最终画板 ' + page)
    path = task / '视觉审核' / '审核报告.html'
    expect(path.is_file() and not path.is_symlink(), '请先刷新任务目录的审核报告')


def _previous_journal(task, run, journal):
    """Match a signed original to the exact frame inherited from a feedback Page."""
    import image_actions as images
    expect(run.get('visual_schema') and run.get('page_source') and not run.get('revise')
           and run['kind'] in ('base', 'state'), '仅已登记的反馈副本可复用原稿')
    old = run['page_source']
    prior_task = journal.parent.parent.parent
    expect(journal.name == 'run.json' and prior_task != task and journal ==
           images._directory(prior_task, old['run_id']) / 'run.json', '需要已交付上一版的真实轮次记录')
    prior = images._load(prior_task, old['run_id'])
    sign = read_json(prior_task / 'workflow.json')['runs'][old['run_id']]
    # No new generation is claimed. Keep the real original call and validate its lineage.
    origin = old.get('inherited_from') or old
    expect(prior['status'] == 'accepted' and sign['journal_sha256'] == figma.fingerprint(prior)
           and prior['screen'] == old['screen'] and prior['sha256'] == old['sha256']
           and sign['figma']['structure_sha256'] == old['structure_sha256']
           and all(sign['figma'][k] == origin[k] for k in ('file_key', 'page_id', 'frame_id', 'run_id')),
           '旧稿与 Page 所见的已签审交付不符')
    images._verified_image(prior)
    return prior


def check_reuse(task, run):
    reused = run['reused_art']
    journal = Path(reused['journal'])
    figma._check_file(journal, reused['journal_sha256'])
    prior = _previous_journal(task, run, journal)
    expect(run['call'] == prior['call'] and run['plan_sha256'] == reused['plan_sha256'],
           '复用必须保留原调用和当前约束，不能登记虚构调用')
    return prior['call']['output']


def reuse_art(task, run_id, journal):
    """After start, reattach the existing art to a Figma-only human feedback round."""
    import image_actions as images
    import workflow
    with lock(task):
        images._main_only(task)
        run = images._load(task, run_id)
        expect(run['status'] == 'started' and workflow.authorize(task, run['kind'], run['page'], run['screen'])
               == run['context'], '反馈轮先完成双查询和制作计划')
        images._verify_inputs(task, run)
        prior = _previous_journal(task, run, journal)
        output = prior['call']['output']
        archive = images._directory(task, run_id) / 'raw.png'
        data = (journal.parent / 'raw.png').read_bytes()
        expect(images._png(data) == output['size'], '上一版原图尺寸已变化')
        images._archive(archive, data, output['sha256'])
        run.update(status='finished', call=prior['call'], image=str(archive), size=output['size'],
                   sha256=output['sha256'], reused_art={'journal': str(journal), 'journal_sha256': digest(journal),
                                                      'plan_sha256': run['plan_sha256']})
        images.verify_run(task, run)
        return images._save(task, run)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(dest='command', required=True)
    for command in ('prepare', 'independent', 'decide'):
        sub = commands.add_parser(command)
        sub.add_argument('task', type=Path)
        sub.add_argument('run')
        if command != 'prepare':
            sub.add_argument('arg', metavar='REVIEWER_CHAT' if command == 'independent' else 'DECISION_JSON')
    args = cli.parse_args()
    return execute(args.task.resolve(), args.run, args.command, getattr(args, 'arg', None))


if __name__ == '__main__':
    try:
        print(json.dumps(main(), ensure_ascii=False, indent=2))
    except (OSError, TypeError, KeyError, ValueError) as error:
        sys.exit(f'BLOCKED: {error}')
