#!/usr/bin/env python3
"""Bind ImageGen art, editable Figma captures and the signed screen to one run."""
import argparse
import json
import re
import sys
from hashlib import sha256
from pathlib import Path

from prototype_sources import check_inputs
from shared import digest, expect, lock, read_json, safe_id, write_json

LIBRARY = '05gUNwjkjMts6RdEfBaWs8'
REVIEWS = ('visual_match', 'editability', 'source_verified')


def required(row, *keys):
    expect(isinstance(row, dict) and all(isinstance(row.get(k), str) and row[k].strip() for k in keys),
           '需要填写 ' + ', '.join(keys))


def fingerprint(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                             separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def plan_hash(run):
    keys = ('id', 'kind', 'page', 'screen', 'actor', 'revise', 'target', 'context',
            'design', 'inputs', 'lookup_receipts', 'imagegen_args', 'started_at')
    if 'constraint_sha256' in run:
        keys += ('constraint_sha256',)
    if 'constraint_schema' in run:
        keys += ('constraint_schema',)
    if 'visual_schema' in run:
        keys += ('visual_schema',)
        keys += tuple(k for k in ('page_source', 'revision_sha256') if k in run)
    return fingerprint({k: run[k] for k in keys})


def target(config, *, optional=False):
    expect(isinstance(config, dict), 'figma 需要是对象')
    source = config.get('library_file_key', LIBRARY)
    expect(isinstance(source, str) and re.fullmatch(r'[A-Za-z0-9]+', source), '缺少真实组件库文件标识')
    result = {'library_file_key': source}
    if optional and not ('file_key' in config or 'page_id' in config):
        return result
    required(config, 'file_key', 'page_id')
    expect(re.fullmatch(r'[A-Za-z0-9_-]+', config['file_key']) and
           re.fullmatch(r'\d+:\d+', config['page_id']), '用实际 Figma 文件 key 和页面 ID 绑定目标')
    expect(config['file_key'] not in (source, LIBRARY), '制作文件和只读组件库必须分开')
    return dict(result, file_key=config['file_key'], page_id=config['page_id'])


def hybrid(task, run):
    state = read_json(task / 'workflow.json')
    enabled = state.get('renderer') == 'hybrid' and run['kind'] != 'preview'
    expect(enabled == (run.get('renderer') == 'hybrid'), '任务和单屏的制作方式不一致')
    if enabled:
        expect(state.get('visual_schema') in (None, 1) and run.get('visual_schema') == state.get('visual_schema') and
               bool(run.get('page_source')) == bool(state.get('page_revision_required')),
               '本屏与任务的视觉审核或页面继承要求不符')
        if run.get('page_source'):
            from page_revision import source
            expect(source(task, target(state['figma']), run['screen'], state=state) == run['page_source'],
                   '上一版来源与本轮登记不符')
    if enabled and 'target' in run:
        expect(run['target'] == target(state.get('figma')), '本轮指定库或目标页面发生变化')
    return enabled


def _ref(call):
    required(call, 'chat', 'call_id')
    return call['chat'], call['call_id']


def _check_file(path, checksum):
    expect(not path.is_symlink() and path.is_file() and digest(path) == checksum,
           '归档文件缺失或已变化 ' + str(path))


def _once(path, data):
    if not path.exists():
        expect(not path.is_symlink(), '归档文件不能重定向')
        write_json(path, data)
    expect(not path.is_symlink() and read_json(path) == data, '不能覆盖已冻结的文件 ' + path.name)
    return digest(path)


def _folder(task, run):
    from image_actions import _directory
    return _directory(task, run['id'])


def load_constraints(task, run):
    """Read the frozen rules, retaining compatibility with rounds started before this upgrade."""
    if 'constraint_sha256' not in run:
        path = _folder(task, run) / 'component-constraints.json'
        expect('constraint_schema' not in run and not path.exists() and not path.is_symlink(),
               '本轮有组件约束要求但缺少绑定摘要')
        return None
    expect(run.get('constraint_schema') == 1, '本轮组件约束格式不匹配')
    required(run, 'constraint_sha256')
    expect(re.fullmatch(r'[a-f0-9]{64}', run['constraint_sha256']), '组件约束摘要格式无效')
    from component_contract import load
    constraints = load(task, run)
    expect(isinstance(constraints, dict) and constraints, '缺少本轮组件约束证据')
    return constraints


def _active(task, run_id):
    import image_actions as images
    import workflow
    run = images._load(task, run_id)
    expect(hybrid(task, run) and run['status'] == 'finished' and 'review' not in run,
           '仅可制作本轮已收原稿、尚未签审的正式画板')
    constraints, _ = images.verify_run(task, run)
    expect(workflow.authorize(task, run['kind'], run['page'], run['screen']) == run['context'],
           '制作范围、基准或许可已变化，重新开轮')
    return run, constraints


def intent(task, run_id, plan):
    """Main author explicitly reviews the art before any Figma write."""
    import image_actions as images
    with lock(task):
        images._main_only(task)
        run, constraints = _active(task, run_id)
        required(plan, 'image_sha256', 'highlights', 'relationships', 'adjustments')
        if run.get('visual_schema'):
            from visual_review import validate_intent
            validate_intent(plan)
        checksum = run.get('constraint_sha256')
        expect(plan.get('constraint_sha256', checksum) == checksum, '设计意图与本轮冻结组件约束不一致')
        if constraints is not None:
            plan = {**plan, 'constraint_sha256': checksum}
        expect(plan['image_sha256'] == run.get('art', run)['sha256'], '设计意图须对应本轮实看的原稿')
        expected = run['design'].get('expected_instances')
        if expected is not None:
            expect(isinstance(expected, list), '请按当轮实例计划列出需要核对的变体')
        assets = plan.get('assets')
        expect(isinstance(assets, list), '请登记独立素材，无素材填空列表')
        for item in assets:
            required(item, 'source', 'path', 'sha256', 'usage')
            path = Path(item['path'])
            expect(path.is_absolute() and item['sha256'] != plan['image_sha256'], '素材需独立，禁止用整屏底图')
            _check_file(path, item['sha256'])
        images._reject_previews(task, assets)
        check_inputs(task, assets)
        run['intent_sha256'] = _once(_folder(task, run) / 'design-intent.json', plan)
        return images._save(task, run)


def frame_script(task, run_id):
    """Prepare one native Frame or one clone. Execution stays with the authorized MCP agent."""
    run, _ = _active(task, run_id)
    expect(run.get('intent_sha256') and not run.get('captures'), '先冻结设计意图；已有画板请在原版本继续')
    parent = run['context'].get('base_frame') if run['kind'] == 'state' else None
    if run['kind'] == 'state':
        expect(parent, '状态须有来源画板')
        require_parent_check(task, run)
    plan = {**run['target'], 'run_id': run_id, 'copied_from': parent,
            'name': ' / '.join((run['page'], run['screen'], run_id)),
            'logical_size': run['design'].get('logical_size', [375, 812])}
    if run.get('page_source'):
        from page_revision import require_frame
        plan['read_only'] = run['page_source'].get('read_only', False)
        plan['existing_frame'] = require_frame(task, run['target'], run['screen'], read_only=plan['read_only'])
    if 'constraint_sha256' in run:
        plan['constraint_sha256'] = run['constraint_sha256']
    template = Path(__file__).with_name('figma_frame.js').read_text(encoding='utf-8')
    return template.replace('const plan = null', 'const plan = ' + json.dumps(plan, ensure_ascii=False), 1)


def require_parent_check(task, run):
    from approval_source import parse_timestamp
    parent = run['context']['base_frame']
    state = read_json(task / 'workflow.json')
    latest = next((r for r in reversed(state.get('frame_checks', []))
                   if r['run_id'] == parent['run_id']), None)
    expect(latest and latest['matches'] and latest['structure_sha256'] == parent['structure_sha256'] and
           latest['image_sha256'] == parent['image_sha256'] and
           parse_timestamp(latest['checked_at']) >= parse_timestamp(run['opened_at']),
           '本轮复制前须重新回读已审基准，确认同版画板和 PNG')
    _check_file(task / 'runs' / parent['run_id'] / 'rechecks' / (latest['id'] + '.json'),
                latest['record_sha256'])
    return latest['id']


def _verify_intent(task, run):
    import image_actions as images
    path = _folder(task, run) / 'design-intent.json'
    _check_file(path, run['intent_sha256'])
    plan = read_json(path)
    expect(plan['image_sha256'] == run.get('art', run)['sha256'], '设计意图原稿不匹配')
    expect(plan.get('constraint_sha256') == run.get('constraint_sha256'), '设计意图的组件约束摘要已变化')
    if run.get('visual_schema'):
        from visual_review import validate_intent
        validate_intent(plan)
    for asset in plan['assets']:
        _check_file(Path(asset['path']), asset['sha256'])
    check_inputs(task, plan['assets'])
    images._reject_previews(task, plan['assets'])
    return plan


def _identity(run, record):
    required(record, 'file_key', 'page_id', 'frame_id')
    expect(all(record[k] == run['target'][k] for k in ('file_key', 'page_id')) and
           re.fullmatch(r'\d+:\d+', record['frame_id']), '目标文件、页或画板 ID 不匹配')
    return {k: record[k] for k in ('file_key', 'page_id', 'frame_id')}


def _references(calls):
    return [_ref(c['call_reference']) for c in calls]


def _other_calls(task, run, identity):
    import image_actions as images
    refs = {_ref(run['call']['call_reference'])}
    for older in images._history(task):
        if older.get('call'):
            refs.add(_ref(older['call']['call_reference']))
        ds = _folder(task, older) / 'ds.json'
        if ds.is_file():
            lookup = read_json(ds)
            reads = lookup['result'].get('mcp_reads', [])
            refs.update(_references(reads))
            refs.update(_ref(item['export']['call_reference']) for item in lookup['selected'] if 'export' in item)
        for capture in older.get('captures', []):
            if older['id'] != run['id']:
                # A rejected art revision can stay in the registered Page copy. Never reuse a signed frame.
                revising_copy = (run.get('page_source') and older.get('page_source') == run['page_source']
                                 and older.get('status') == 'rejected' and run.get('revise'))
                expect(revising_copy or (identity['file_key'], identity['frame_id']) !=
                       (capture['file_key'], capture['frame_id']), '禁止跨轮复用或覆盖画板')
            path = _folder(task, older) / capture['directory'] / 'figma-calls.json'
            refs.update(_references(read_json(path)['calls']))
    return refs


def _check_calls(run, receipt, nodes, identity):
    expect(receipt.get('actor') == run['actor'] and receipt.get('run_id') == run['id'] and
           receipt.get('intent_sha256') == run['intent_sha256'], '执行者、设计意图或轮次不一致')
    calls = receipt.get('calls')
    read_only = run.get('page_source', {}).get('read_only', False)
    expect(isinstance(calls, list) and len(calls) >= (2 if read_only else 3), '需要本版真实制作及回读导出凭证')
    known = {n['id'] for n in nodes['nodes']} | {identity['frame_id']}
    retired = {}
    for item in receipt.get('removed_nodes', []):
        required(item, 'id', 'frame_id', 'reason')
        expect(item['frame_id'] == identity['frame_id'] and item['id'] not in known,
               '只可登记本版内已移除的临时节点')
        retired[item['id']] = (_ref(item['created_by']), _ref(item['removed_by']))
    writes = []
    provenance = {}
    for i, call in enumerate(calls):
        required(call, 'tool', 'operation', 'file_key')
        expect(call['file_key'] == identity['file_key'], '制作操作不属于目标文件')
        op = call['operation']
        permitted = {'write': ('use_figma', 'upload_assets'), 'read': ('use_figma',),
                     'export': ('download_assets', 'get_screenshot')}
        expect(call['tool'] in permitted.get(op, ()), '调用类型与操作不匹配')
        if op == 'write':
            required(call, 'summary')
            changed = call.get('node_ids')
            expect(isinstance(changed, list) and changed and set(changed) <= known | set(retired),
                   '写入须限本轮画板及实际节点，并记录节点 ID')
            writes.extend(changed)
            for nid in changed:
                provenance[nid, _ref(call['call_reference'])] = i
        else:
            expect(call.get('frame_id') == identity['frame_id'], '读取或导出画板不匹配')
    for node, (created, removed) in retired.items():
        expect(0 <= provenance.get((node, created), -1) < provenance.get((node, removed), -1),
               '移除节点须提供同轮创建和删除的两次真实写入')
    if read_only:
        expect(run.get('reused_art') and not writes and all(c['operation'] == 'read' for c in calls[:-1])
               and receipt['output']['sha256'] == run['page_source']['sha256'],
               '只读基准不得改动，须沿用原稿并保持旧版导出')
    expect((writes or read_only) and [c['operation'] for c in calls[-2:]] == ['read', 'export'],
           '最后一次写入后必须重新回读并导出')
    if not run.get('captures') and not run.get('page_source'):
        expect(identity['frame_id'] in writes, '首次制作须记录新画板 ID')
    parent = run['context'].get('base_frame') if run['kind'] == 'state' else None
    if run.get('page_source'):
        expect(receipt.get('page_source') == run['page_source'] and receipt.get('base_reference') == parent
               and 'copied_from' not in receipt, '整页副本须登记原画板和当前基准，不得把副本谎报成新克隆')
    else:
        expect(receipt.get('copied_from') == parent and (run['kind'] != 'state' or parent),
               '状态须从本页当前已审画板复制，并登记原画板版本')
    refs = _references(calls)
    expect(len(refs) == len(set(refs)), '同一调用不能重复登记')
    return refs


def _snapshot(snapshot, identity):
    expect(isinstance(snapshot, dict) and all(snapshot.get(k) == v for k, v in identity.items()),
           '回读节点与实际画板不匹配')
    expect(snapshot.get('frame_type') == 'FRAME' and isinstance(snapshot.get('nodes'), list)
           and snapshot['nodes'], '需要实际画板和非空节点快照')
    return fingerprint(snapshot)


def _png_data(output, archived=None):
    import image_actions as images
    required(output, 'path', 'sha256')
    source = Path(output['path'])
    expect(source.is_absolute() and not source.is_symlink(), '导出需使用实际 PNG 的绝对路径')
    data = (archived if archived and archived.is_file() else source).read_bytes()
    expect(sha256(data).hexdigest() == output['sha256'] and images._png(data) == output.get('size'),
           '导出 PNG 的尺寸或哈希与凭证不符')
    return data


def _audit_capture(run, snapshot, output, constraints):
    from figma_audit import audit

    design = run['design']
    args = (snapshot, run['lookup']['design_system'], design.get('expected_instances'))
    if constraints is None:
        result = audit(*args)
    else:
        options = {'strict': True} if run.get('visual_schema') == 1 else {}
        result = audit(*args, constraints=constraints, design=design, **options)
        result['constraint_sha256'] = run['constraint_sha256']
        if run.get('visual_schema') and result['passed']:
            # Flag possible extra operating instructions without automatically deleting
            # business, teaching or risk information required by the approved brief.
            from figma_audit import _nodes
            rows, _, visible = _nodes(snapshot)
            approved = ''.join(''.join(s.split()) for s in run['context']['copy'])
            for row in rows:
                if row['type'] != 'TEXT' or not visible[row['id']]:
                    continue
                text = ''.join(row.get('text', '').split())
                if text and text not in approved and re.search(
                    r'点击|点按|轻触|按住|长按|滑动|滑查看更多|点此|触摸|双击|拖动|下方按钮|上方按钮', text
                ):
                    result['manual_checks']['copy:' + row['id']] = (
                        f"{row['id']} 出现清单外的操作文字「{text[:60]}」。核对需求依据。"
                        "重复按钮含义或解释显然操作的文字应删除后重新导出。")
        checks = result.get('manual_checks')
        expect(isinstance(checks, dict) and all(
            isinstance(check_id, str) and check_id.strip()
            and isinstance(description, str) and description.strip()
            for check_id, description in checks.items()
        ), '缺少本版需要逐条复核的组件约束清单')
    expected = design.get('logical_size', [375, 812])
    if [snapshot['width'], snapshot['height']] != expected:
        result['issues'].append('画板逻辑尺寸与本轮计划不符')
    w, h = output['size']
    if abs(w * expected[1] - h * expected[0]) > max(expected) / 2:
        result['issues'].append('导出图比例与目标画板不一致')
    if design.get('required_size', [w, h]) != [w, h]:
        result['issues'].append('导出像素不符合本轮 required_size')
    if result['issues']:
        result['passed'] = False
    return result


def capture(task, run_id, receipt):
    """Archive every attempt, including failed audits. Never replace raw.png."""
    import image_actions as images
    with lock(task):
        run, constraints = _active(task, run_id)
        expect(run.get('intent_sha256'), '先实看 ImageGen 原稿并登记设计意图')
        identity = _identity(run, receipt)
        root = _folder(task, run)
        records = run.setdefault('captures', [])
        if records:
            expect(_identity(run, records[-1]) == identity, '同轮纠偏必须使用同一工作画板')
            if records[-1]['receipt_sha256'] == fingerprint(receipt):
                previous = records[-1]
                return dict(previous, audit=read_json(root / previous['directory'] / 'component-audit.json'))
        if run.get('page_source'):
            from page_revision import require_frame
            require_frame(task, run['target'], run['screen'], identity['frame_id'],
                          read_only=run['page_source']['read_only'])
        if run.get('visual_schema'):
            from visual_review import check_repair
            check_repair(task, run, receipt)
        if run['kind'] == 'state' and not records:
            run['parent_recheck'] = require_parent_check(task, run)
        snapshot = receipt['snapshot']
        structure = _snapshot(snapshot, identity)
        refs = _check_calls(run, receipt, snapshot, identity)
        used = _other_calls(task, run, identity)
        for event in read_json(task / 'workflow.json').get('frame_checks', []):
            used.update(_references(event['calls']))
        expect(not used.intersection(refs), 'MCP 调用已用于其他记录')
        output = receipt['output']
        source = Path(output['path']).resolve()
        protected = {Path(run['call']['output']['path']).resolve()}
        protected.update(Path(item['path']).resolve() for item in run['inputs'])
        expect(task / 'runs' not in source.parents and source not in protected, '画板须独立导出，不能覆盖原稿或输入')
        expect(output['sha256'] != run.get('art', run)['sha256'], '禁止拿同一份 ImageGen 原稿冒充可编辑画板导出')
        name = f'figma-{len(records) + 1:03d}'
        directory = root / name
        expect(not directory.is_symlink(), '版本目录不能重定向')
        directory.mkdir(exist_ok=True)
        png = directory / 'figma.png'
        data = _png_data(output, png)
        check_inputs(task, [output])
        images._reject_previews(task, [output])
        result = _audit_capture(run, snapshot, output, constraints)
        images._archive(png, data, output['sha256'])
        files = {'figma.png': output['sha256']}
        for filename, obj in [('figma-nodes.json', snapshot), ('component-audit.json', result),
                              ('figma-calls.json', {k: v for k, v in receipt.items() if k != 'snapshot'})]:
            files[filename] = _once(directory / filename, obj)
        version = {**identity, 'run_id': run_id, 'structure_sha256': structure,
                   'image_sha256': output['sha256'], 'receipt_sha256': fingerprint(receipt),
                   'directory': name, 'files': files, 'passed': result['passed'],
                   'url': 'https://www.figma.com/design/{}/?node-id={}'.format(
                       identity['file_key'], identity['frame_id'].replace(':', '-'))}
        if constraints is not None:
            version['constraint_sha256'] = run['constraint_sha256']
        records.append(version)
        if 'art' not in run:
            run['art'] = {key: run[key] for key in ('image', 'sha256', 'size')}
        run.update(image=str(png), sha256=output['sha256'], size=output['size'])
        images._save(task, run)
        return dict(version, audit=result)


def verify(task, run):
    constraints = load_constraints(task, run)
    if run.get('visual_schema'):
        expect(constraints, 'V1.2 正式轮次必须有已冻结的组件约束')
    if 'intent_sha256' in run:
        _verify_intent(task, run)
    if not run.get('captures'):
        expect('art' not in run, '缺少画板记录')
        expect(constraints is None or run['status'] != 'accepted', '已审轮次缺少通过组件约束的画板')
        return constraints, None
    expect('intent_sha256' in run and 'art' in run, '设计意图或原稿缺失')
    for i, record in enumerate(run['captures'], 1):
        expect(record['directory'] == f'figma-{i:03d}' and record['run_id'] == run['id'],
               '画板轮次或顺序不一致')
        directory = _folder(task, run) / record['directory']
        expect(not directory.is_symlink() and set(record['files']) ==
               {'figma-calls.json', 'figma-nodes.json', 'component-audit.json', 'figma.png'}, '缺少画板证据')
        for name, checksum in record['files'].items():
            _check_file(directory / name, checksum)
        nodes = read_json(directory / 'figma-nodes.json')
        calls = read_json(directory / 'figma-calls.json')
        result = read_json(directory / 'component-audit.json')
        expect(record['structure_sha256'] == _snapshot(nodes, _identity(run, record)) and
               record['receipt_sha256'] == fingerprint(dict(calls, snapshot=nodes)) and
               record.get('constraint_sha256') == run.get('constraint_sha256') and
               record['passed'] is result['passed'] and
               record['image_sha256'] == record['files']['figma.png'] == calls['output']['sha256'],
               '画板回执、检查结果或导出图已变动')
        if run.get('visual_schema'):
            from visual_review import check_repair
            check_repair(task, dict(run, captures=run['captures'][:i-1]), calls)
            if run.get('page_source'):
                from page_revision import require_frame
                require_frame(task, run['target'], run['screen'], record['frame_id'],
                              read_only=run['page_source']['read_only'])
        if constraints is not None:
            from image_actions import _png
            expect(_png((directory / 'figma.png').read_bytes()) == calls['output']['size'],
                   '归档 PNG 像素尺寸与本版画板回执不符')
            expect(_audit_capture(run, nodes, calls['output'], constraints) == result,
                   '本版画板的组件约束审计与实际节点复算结果不符')
    expect(run['image'] == str(directory / 'figma.png') and run['sha256'] == record['image_sha256'] and
           run['size'] == calls['output']['size'], '正式图必须是当前画板的同版导出')
    if run['kind'] == 'state':
        parent = run['context']['base_frame']
        path = task / 'runs' / parent['run_id'] / 'rechecks' / (safe_id(run['parent_recheck']) + '.json')
        expect(not path.is_symlink() and path.is_file() and fingerprint(read_json(path)) == run['parent_recheck'],
               '状态引用的基准回读证据缺失或已变化')
    if run.get('review'):
        expect(run['review']['figma_receipt_sha256'] == record['receipt_sha256'], '画板与签审版本不一致')
    if constraints is not None and (run['status'] == 'accepted' or
                                    run['status'] == 'finished' and 'review' in run):
        expect(run.get('review') and assess(run, run['review'], constraint_audit=result),
               '已审轮次缺少通过的组件约束复核')
    if run.get('visual_schema'):
        import visual_review
        visual_review.verify(task, run)
    return constraints, result if constraints is not None else None


def assess(run, report, *, constraint_audit=None):
    if not run.get('captures') and report.get('reject_art') is True and report.get('issues'):
        return False
    expect(run.get('captures'), '仅凭 ImageGen 原图不能签审正式稿')
    end = run['captures'][-1]
    expect(report.get('figma_receipt_sha256') == end['receipt_sha256'] and
           report.get('art_sha256') == run['art']['sha256'], '主审必须同时核对原稿与本版画板')
    from image_actions import _observations
    observations = _observations(report.get('figma_checks'), REVIEWS, 'figma_checks')
    constraint_passed = True
    if 'constraint_sha256' in run:
        expect(isinstance(constraint_audit, dict) and
               constraint_audit.get('constraint_sha256') == run['constraint_sha256'],
               '主审缺少与本轮绑定的组件约束审计')
        expected = constraint_audit['manual_checks']
        observed = report.get('constraint_review', {})
        constraint_passed = _observations(observed, expected, 'constraint_review')
        placeholders = {'通过', '已核对', '无问题', '正常', '合格', 'ok', 'pass', 'n/a', '不适用', '符合规范'}
        for check_id, item in observed.items():
            detail = item['observation'].strip().strip('。.!！').casefold()
            expect(detail not in placeholders and detail != expected[check_id].strip().casefold(),
                   f'组件约束 {check_id} 需要实际节点或可见结果，不能只写通过或重复要求')
    return end['passed'] and observations and constraint_passed


def signed_fields(task, details):
    """Verify at workflow.accept, including recovery after saving a review."""
    import image_actions as images
    run = images._load(task, details['run_id'])
    expect(hybrid(task, run) and run['status'] in ('finished', 'accepted') and run.get('review') and
           all(details[k] == run[k] for k in ('image', 'sha256', 'kind', 'page', 'screen', 'context')),
           '签审缺失或与本轮不一致')
    _, audit = images.verify_run(task, run)
    expect(images._review_result(run, run['review'], constraint_audit=audit), '签审未通过')
    frame = run['captures'][-1]
    fields = ('file_key', 'page_id', 'frame_id', 'url', 'run_id',
              'image_sha256', 'structure_sha256', 'receipt_sha256')
    if 'constraint_sha256' in run:
        fields += ('constraint_sha256',)
    return {'figma': {k: frame[k] for k in fields}, 'journal_sha256': fingerprint(dict(run, status='accepted'))}


def check_signed(entry):
    """Check the recorded revision locally. Remote freshness requires a new MCP read."""
    expect(not entry.get('figma_stale'), '已审画板发生变化，请复查该版')
    folder = Path(entry['image']).parent.parent
    record = read_json(folder / 'run.json')
    expect(entry.get('journal_sha256') == fingerprint(dict(record, status='accepted')) and
           record.get('status') in ('accepted', 'finished') and record['id'] == entry['run_id'] and
           all(record['captures'][-1].get(k) == value for k, value in entry['figma'].items()),
           '本地画板记录与已审核版本不一致')
    from image_actions import verify_run
    verify_run(folder.parent.parent, record)


def recheck(task, run_id, receipt):
    """Compare an independent MCP capture to the signed one, preserving drift evidence."""
    import image_actions as images
    import workflow
    with lock(task):
        images._main_only(task)
        state = workflow._load(task)
        row = workflow._run(state, run_id)
        run = images._load(task, run_id)
        expect(hybrid(task, run) and run['status'] == 'accepted' and receipt.get('run_id') == run_id,
               '只能复核本轮已签审的正式稿')
        check_signed({**row, 'figma_stale': False})
        actual = _identity(run, receipt)
        frame = row['figma']
        expect(actual == _identity(run, frame), '请回读原画板')
        calls = receipt.get('calls')
        failure = receipt.get('failure')
        if failure is not None:
            expect(failure in ('not_found', 'wrong_page', 'empty', 'unreadable'), '未知的画板回读故障')
            required(receipt, 'observation')
        expect(isinstance(calls, list) and len(calls) >= (1 if failure else 2), '请记录新回读与导出')
        for i, call in enumerate(calls):
            export = not failure and i == len(calls) - 1
            expect(call.get('file_key') == actual['file_key'] and call.get('frame_id') == actual['frame_id']
                   and call.get('operation') == ('export' if export else 'read')
                   and (call.get('tool') in ('get_screenshot', 'download_assets') if export
                        else call.get('tool') == 'use_figma'), '只能使用同一画板的回读与导出凭证')
        refs = _references(calls)
        expect(len(set(refs)) == len(refs) and not _other_calls(task, run, actual).intersection(refs),
               '复查需要新读取，不能沿用制作回执')
        if failure:
            structure, image_hash, match = None, None, False
        else:
            structure = _snapshot(receipt['snapshot'], actual)
            output = receipt['output']
            _png_data(output)
            expect(task / 'runs' not in Path(output['path']).resolve().parents, '请使用新导出')
            image_hash = output['sha256']
            match = structure == frame['structure_sha256'] and image_hash == frame['image_sha256']
        key = fingerprint(receipt)
        history = state.setdefault('frame_checks', [])
        if history and history[-1]['id'] == key:
            return history[-1]
        prior = {ref for event in history for ref in _references(event['calls'])}
        expect(not prior.intersection(refs), '不可复用历史回读')
        folder = _folder(task, run) / 'rechecks'
        expect(not folder.is_symlink(), '回读记录禁止重定向')
        entry = {'id': key, **actual, 'run_id': run_id, 'calls': calls, 'checked_at': workflow._now(),
                 'matches': match, 'structure_sha256': structure, 'image_sha256': image_hash,
                 'failure': failure,
                 'record_sha256': _once(folder / (key + '.json'), receipt)}
        history.append(entry)
        row['figma_stale'] = not match
        branch = workflow._active_exploration(state, row['page'])
        if not match and branch and run_id in (branch.get('base_run'), branch.get('selection')):
            branch['status'] = 'stale'
        workflow._save(task, state)
        return entry


def verify_delivery(task, certificate, report):
    state = read_json(task / 'workflow.json')
    if state.get('renderer') != 'hybrid':
        return
    if state.get('visual_schema'):
        if state.get('page_revision_required'):
            from page_revision import verify_delivery
            verify_delivery(task, certificate, report, state=state)
        from visual_review import verify_final
        verify_final(task, state, certificate, report)
    checks = report.get('figma_checks')
    expect(isinstance(checks, dict) and set(checks) == {r['screen'] for r in certificate['screens']},
           '终审需要每屏最新 Figma 回读 ID')
    for row in certificate['screens']:
        run_id = row['run_id']
        # Identical repeat reads preserve the sign-off. A later mismatch always invalidates it.
        reviewed = state['runs'][run_id]['figma']
        valid = {}
        for actual in state.get('frame_checks', []):
            if actual['run_id'] != run_id:
                continue
            if not actual['matches']:
                valid.clear()
            elif all(actual.get(k) == reviewed[k] for k in ('file_key', 'page_id', 'frame_id',
                                                            'structure_sha256', 'image_sha256')):
                valid[actual['id']] = actual
        active = valid.get(checks[row['screen']])
        expect(active, '缺少本版画板复核或复核已失效 ' + row['screen'])
        path = task / 'runs' / run_id / 'rechecks' / (active['id'] + '.json')
        _check_file(path, active['record_sha256'])
        expect(fingerprint(read_json(path)) == active['id'], '画板终审回读记录不符')


def bind(task, file_key, page_id):
    import workflow
    with lock(task):
        state = workflow._load(task)
        expect(state.get('renderer') == 'hybrid', '只绑定混合任务')
        config = target(dict(state['figma'], file_key=file_key, page_id=page_id))
        expect('file_key' not in state['figma'] or config == state['figma'], '已绑定的制作文件和页面不可静默替换')
        if state.get('page_revision_required'):
            from page_revision import require_target
            require_target(task, config, state=state)
        state['figma'] = config
        workflow._save(task, state)
        return config


def main(argv=None):
    import workflow
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest='action', required=True)
    dest = sub.add_parser('bind')
    dest.add_argument('task')
    dest.add_argument('file_key')
    dest.add_argument('page_id')
    frame = sub.add_parser('frame', help='输出绑定本轮目标的起稿脚本，供官方 Figma MCP 执行')
    frame.add_argument('task')
    frame.add_argument('run')
    commands = {'intent': intent, 'capture': capture, 'recheck': recheck}
    for name in commands:
        cmd = sub.add_parser(name)
        cmd.add_argument('task')
        cmd.add_argument('run')
        cmd.add_argument('receipt')
    args = cli.parse_args(argv)
    task = workflow._task(args.task)
    if args.action == 'frame':
        return frame_script(task, args.run)
    if args.action == 'bind':
        return bind(task, args.file_key, args.page_id)
    result = commands[args.action](task, args.run, read_json(args.receipt))
    if args.action == 'intent':
        return {k: result[k] for k in ('id', 'target', 'intent_sha256', 'constraint_sha256') if k in result}
    return result


if __name__ == '__main__':
    try:
        result = main()
        if isinstance(result, str):
            print(result)
            sys.exit(0)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        if result.get('passed') is False or result.get('matches') is False:
            sys.exit(1)
    except (ValueError, OSError, TypeError, KeyError) as exc:
        sys.exit(f'BLOCKED: {exc}')
