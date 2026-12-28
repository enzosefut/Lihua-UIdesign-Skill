#!/usr/bin/env python3
"""Prepare, record, and review one versioned whole-screen ImageGen call."""

import argparse
import json
import os
import struct
import sys
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4
from zlib import crc32

import figma_actions as figma
import lookup
import workflow
from prototype_sources import check_inputs
from shared import digest, expect, lock, read_json, safe_id, write_json

KINDS = ('base', 'state', 'candidate', 'preview')
LEGACY_CANDIDATE_KIND = 'a'
CHECKS = ('focus', 'readability', 'layout', 'components', 'consistency')
OPEN_STATUSES = ('prepared', 'started', 'finished')
RECORDED_STATUSES = ('finished', 'accepted', 'rejected')
LOOKUPS = {'gallery': 'gallery.json', 'design_system': 'ds.json'}
PNG_SIGNATURE = b'\x89PNG\r\n\x1a\n'
BUILTIN_TOOLS = ('image_gen', 'image_gen.imagegen', 'image_gen__imagegen')
CLI_TOOLS = ('image_gen_cli', 'imagegen-cli')
PROCESSING_FIELDS = ('operations', 'tool_reference', 'scope_basis')
EDIT_SOURCE_KINDS = ('app_screenshot', 'approved_design')
IMAGE_SOURCE_KINDS = (*EDIT_SOURCE_KINDS, 'business_asset', 'design_system')
EXTRA_SOURCE_KINDS = (*IMAGE_SOURCE_KINDS, 'reference_board')


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _lines(value, label, *, unique=True):
    expect(isinstance(value, list) and all(_text(item) for item in value),
           f'{label} must be a list of non-empty strings')
    expect(not unique or len(set(value)) == len(value), f'{label} has duplicate items')
    return value


def _directory(task, run_id):
    expect(safe_id(run_id), 'Invalid run ID')
    runs = task / 'runs'
    directory = runs / run_id
    expect(not runs.is_symlink() and not directory.is_symlink(), 'Run directories cannot be symlinks')
    return directory


def _image_kind(kind):
    return 'candidate' if kind == LEGACY_CANDIDATE_KIND else kind


def _load(task, run_id):
    run = read_json(_directory(task, run_id) / 'run.json')
    expect(isinstance(run, dict) and run.get('id') == run_id, 'Run ID does not match its record')
    # Read old journals without rewriting their frozen evidence.
    run['kind'] = _image_kind(run['kind'])
    return run


def _save(task, run):
    path = _directory(task, run['id']) / 'run.json'
    record = run
    if run['kind'] == 'candidate' and path.is_file() and read_json(path)['kind'] == LEGACY_CANDIDATE_KIND:
        # The original kind is part of the signed lookup identity.
        record = {**run, 'kind': LEGACY_CANDIDATE_KIND}
    write_json(path, record)
    return run


def _history(task):
    for entry in (task / 'runs').glob('*/run.json'):
        yield _load(task, entry.parent.name)


def _main_only(task):
    current = os.environ.get('CODEX_THREAD_ID')
    state = read_json(task / 'workflow.json')
    owner = state.get('active_chat') or (state.get('approval_binding') or {}).get('chat_id')
    expect(not (current and owner) or current == owner, 'The main agent must sign the review')


def open_run(task, kind, page, screen, *, revise=None):
    task = Path(task).resolve()
    kind = _image_kind(kind)
    expect(kind in KINDS and safe_id(page) and safe_id(screen), 'Invalid kind, page, or screen ID')
    with lock(task):
        context = workflow.authorize(task, kind, page, screen)
        scope_revision = context.get('scope_revision', 1)
        if kind in ('base', 'state'):
            matching = [item for item in _history(task)
                        if (item['kind'], item['page'], item['screen']) == (kind, page, screen)
                        and item.get('scope_revision', 1) == scope_revision]
            expect(not any(item['status'] in OPEN_STATUSES for item in matching),
                   'This screen already has an open run. Finish reviewing it or abandon it first.')
            rejected = [item for item in matching if item['status'] == 'rejected' and item['context'] == context]
            expect(revise or not rejected, 'Open a worker revision with --revise and the rejected run ID.')
            if rejected and rejected[0].get('visual_schema'):
                latest = max(rejected, key=lambda item: item['opened_at'])
                expect(revise == latest['id'], '须从本屏最新判退轮次接续，不能跳过未解决问题')
        if revise:
            parent = _load(task, revise)
            expect(parent.get('scope_revision', 1) == scope_revision,
                   'The previous run belongs to a retired scope. Open a new version of the current screen.')
            expect((parent['kind'], parent['page'], parent['screen']) == (kind, page, screen)
                   and parent['status'] in ('rejected', 'accepted'),
                   'A revision requires an earlier reviewed run of this same screen and kind')
            _verified_image(parent)
        run = {
            'id': uuid4().hex, 'kind': kind, 'page': page, 'screen': screen,
            'status': 'prepared', 'revise': revise, 'scope_revision': scope_revision,
            'actor': 'worker' if revise and kind in ('base', 'state') else 'main',
        }
        state = read_json(task / 'workflow.json')
        if state.get('renderer') == 'hybrid' and kind != 'preview':
            run.update(renderer='hybrid', opened_at=datetime.now(timezone.utc).isoformat())
            if state.get('visual_schema') == 1:
                run['visual_schema'] = 1
                if revise:
                    run['revision_sha256'] = figma.fingerprint(parent)
                if state.get('page_revision_required'):
                    from page_revision import source
                    run['page_source'] = source(task, figma.target(state['figma']), screen, state=state)
                    expect(run['page_source'], '未核实的 Page 副本不能开始制作')
        _directory(task, run['id']).mkdir(parents=True, exist_ok=False)
        return _save(task, run)


def _asset(path, role, reason):
    expect(isinstance(path, (str, Path)) and Path(path).is_absolute(), f'{role} needs an absolute path')
    path = Path(path).resolve()
    expect(path.is_file(), f'{role} input is missing: {path}')
    return {'role': role, 'path': str(path), 'sha256': digest(path), 'reason': reason}


def _query_inputs(task, run_id):
    selected = lookup.validate(task, run_id)
    inputs = []
    evidence = {}
    receipt_hashes = {}
    for key, name in LOOKUPS.items():
        receipt = _directory(task, run_id) / name
        items = read_json(receipt)['selected']
        expect(isinstance(items, list) and items and
               [item['path'] for item in items] == selected[key], f'{key} selection changed')
        for item in items:
            expect(_text(item.get('reason')), f'{key} selection needs its use on this screen')
            asset = _asset(item['path'], key, item['reason'])
            expect(asset['sha256'] == item['sha256'], f'{key} source changed before start')
            if key == 'gallery' and item.get('source_path'):
                asset['source_path'] = item['source_path']
            inputs.append(asset)
        evidence[key] = items
        receipt_hashes[key] = digest(receipt)
    return inputs, evidence, receipt_hashes


def _add(inputs, path, role, reason, *, source_kind=None):
    if path is not None:
        asset = _asset(path, role, reason)
        if asset['path'] not in [item['path'] for item in inputs]:
            if source_kind:
                asset['source_kind'] = source_kind
            inputs.append(asset)


def _add_source(task, inputs, context, design, role, reason):
    source = context.get('source')
    if source is None or context.get('source_run'):
        _add(inputs, source, role, reason)
        return
    context_kind = context.get('source_kind')
    plan_kind = design.get('source_kind')
    expect(context_kind is None or plan_kind is None or context_kind == plan_kind,
           'The external edit source kind conflicts with its workflow entry')
    source_kind = context_kind if context_kind is not None else plan_kind
    expect(source_kind in EDIT_SOURCE_KINDS,
           'An external edit source needs source_kind app_screenshot or approved_design')
    _add(inputs, source, role, reason, source_kind=source_kind)
    expect(task / 'runs' not in Path(source).resolve().parents,
           'An external edit source cannot use a run artifact. Use the workflow-designated reference.')


def _extra_file(task, item, kinds, role, reason):
    expect(isinstance(item, dict) and item.get('source_kind') in kinds,
           f'{role} needs source_kind from {", ".join(kinds)}')
    asset = _asset(item.get('path'), role, reason)
    expect(task / 'runs' not in Path(asset['path']).parents,
           f'{role} cannot use a run artifact. Use the workflow-designated reference.')
    asset['source_kind'] = item['source_kind']
    if 'source' in item:
        expect(_text(item['source']), f'{role} needs a concrete source description')
        asset['source'] = item['source']
    return asset


def _extra_input(task, item):
    expect(isinstance(item, dict) and _text(item.get('source')) and _text(item.get('reason')),
           'An extra input needs its actual source and use')
    asset = _extra_file(task, item, EXTRA_SOURCE_KINDS, 'extra', item['reason'])
    if asset['source_kind'] == 'reference_board':
        members = item.get('sources')
        expect(isinstance(members, list) and members, 'A reference_board needs non-empty sources for its images')
        asset['sources'] = []
        for member in members:
            expect(isinstance(member, dict) and 'sources' not in member,
                   'List individual image sources for a reference_board')
            entry = _extra_file(task, member, IMAGE_SOURCE_KINDS, 'reference_board member', item['reason'])
            asset['sources'].append(entry)
    else:
        expect('sources' not in item, 'Only a reference_board can have sources')
    return asset


def _input_files(inputs):
    return [file for item in inputs for file in (item, *item.get('sources', []))]


def _check_reference_inputs(task, run, inputs, *, outputs=()):
    if _image_kind(run['kind']) == 'preview':
        expect(not inputs, 'Direction previews must use text only')
    else:
        files = _input_files(inputs)
        _reject_previews(task, files)
    check_inputs(task, [*inputs, *outputs])


def _references(task, run, context, design, previous):
    extra = design.get('extra_inputs', [])
    expect(isinstance(extra, list), 'extra_inputs must be a list')
    if run['kind'] == 'preview':
        expect(not extra, 'Direction previews must use text only')
        return [], {}, {}

    inputs = []
    if run['kind'] == 'state':
        expect(bool(context['base']), 'The state must edit this page’s confirmed base')
        _add(inputs, context['base'], 'edit_target',
             '以首张页面基准图为底稿制作本页状态图，保留范围外的整屏内容。')
    elif run['kind'] == 'candidate' and context['base']:
        _add(inputs, context['base'], 'displayed_base',
             '以已展示的页面基准图为起点，沿用本页任务和范围外内容，探索已授权范围内的布局。')
    elif run['kind'] == 'base' and context['direction']:
        _add(inputs, context['direction'], 'direction',
             '按用户选定的方案制作页面基准图，沿用其布局与阅读顺序，并应用现行组件规范。')
        reason = '以这张现有页面对照清单所列的保护项。'
        if context['base']:
            _add(inputs, context['base'], 'protected_source', reason)
        else:
            _add_source(task, inputs, context, design, 'protected_source', reason)
    elif context.get('source'):
        _add_source(task, inputs, context, design, 'edit_target', '已有页面是本轮局部编辑的底稿，保留范围外的内容。')
    elif not previous and run['kind'] == 'base':
        _add(inputs, context['base'], 'edit_target', '以现有页面基准图为底稿，保留这次需求之外的内容。')
    if run.get('page_source') and not any(i['sha256'] == run['page_source']['sha256'] for i in inputs):
        _add(inputs, run['page_source']['path'], 'previous' if inputs else 'edit_target',
             '对照本次反馈定位的旧版，保留未授权变更的区域。')
    if previous:
        role = 'previous' if inputs else 'edit_target'
        _add(inputs, previous['image'], role, '依据本轮的修改项和上一轮审图问题检查待修旧图。')
    required, evidence, receipt_hashes = _query_inputs(task, run['id'])
    inputs.extend(required)
    inputs.extend(_extra_input(task, item) for item in extra)
    _check_reference_inputs(task, run, inputs)
    return inputs, evidence, receipt_hashes


def _reject_previews(task, inputs):
    preview_hashes = set()
    preview_paths = set()
    for previous in _history(task):
        if previous['kind'] != 'preview':
            continue
        raw = _directory(task, previous['id']) / 'raw.png'
        preview_paths.add(str(raw))
        if raw.is_file():
            preview_hashes.add(digest(raw))
        if previous.get('sha256'):
            preview_hashes.add(previous['sha256'])
        if previous.get('call'):
            preview_paths.add(previous['call']['output']['path'])
    expect(not any(item['sha256'] in preview_hashes or item['path'] in preview_paths
                   or item.get('source_path') in preview_paths for item in inputs),
           'Direction previews, including any exact copy, cannot be formal image inputs')


def _design(plan, context, run):
    expect(isinstance(plan, dict), 'Expected a screen design JSON object')
    for field in ('task', 'layout', 'typography', 'primary_action'):
        expect(_text(plan.get(field)), f'Screen design needs {field}')
    preserve = _lines(plan.get('preserve'), 'preserve')
    for required in _lines(context.get('protected'), 'workflow protected items'):
        expect(required in preserve, f'The design plan omits a protected item: {required}')
    changes = _lines(plan.get('changes'), 'changes')
    if run['kind'] in ('base', 'candidate') and (context.get('source') or context.get('base')):
        expect(bool(changes) and bool(preserve), 'Local designs need their specific changes and protected items')
    if run.get('page_source', {}).get('read_only'):
        expect(not changes and preserve, '只读基准的 changes 应为空，保留实际保护范围')
    elif run['kind'] == 'state' or run['revise'] or run.get('page_source'):
        expect(bool(changes) and bool(preserve), 'An edit needs its specific changes and protected items')
    size = plan.get('required_size')
    expect(size is None or (isinstance(size, list) and len(size) == 2 and
           all(type(value) is int and 0 < value <= 2**31 - 1 for value in size)),
           'required_size must be [width, height] in positive pixels')
    if 'format' in plan:
        expect(_text(plan['format']), 'format must describe the intended page canvas')
    return plan


def _prompt(run, context, design, inputs, evidence, previous, *, constraint_lines=()):
    purpose = {
        'preview': '方向示意，仅供选方向讨论',
        'candidate': '梨花 App 正式整屏候选方案图',
    }.get(run['kind'], '梨花 App 正式整屏 UI 效果图')
    lines = [
        f'生成一张{purpose}。页面 {run["page"]}，屏幕 {run["screen"]}。',
        '输出独立 PNG，正视整屏，无设备外框和展示底板。',
        f'用户在本屏的任务：{design["task"]}',
        f'布局和阅读顺序：{design["layout"]}',
        f'排字和文字层级：{design["typography"]}',
        f'主要动作：{design["primary_action"]}',
    ]
    if design.get('format'):
        lines.append(f'画布要求：{design["format"]}')
    if design.get('required_size'):
        width, height = design['required_size']
        lines.append(f'原始输出尺寸须为 {width}×{height} 像素。')
    if context.get('brief'):
        lines.append(f'方向与范围：\n{context["brief"]}')
    if design['changes']:
        lines += ['本屏获准的改动：', *design['changes']]
    if design['preserve']:
        lines += ['逐项保护：', *design['preserve']]
    if previous and previous['review']['issues']:
        lines += ['上一轮实看发现的问题：', *previous['review']['issues']]
    for index, item in enumerate(inputs, 1):
        lines.append(f'输入图 {index}（{item["role"]}）：{item["reason"]}')
    if run.get('visual_schema') and 'reuse_gallery' in design:
        reuse = design['reuse_gallery']
        available = {item['id'] for item in evidence['gallery']}
        expect(isinstance(reuse, dict) and reuse and set(reuse) <= available
               and all(_text(detail) for detail in reuse.values()), '指定复用须引用本轮已选的 App 页面图库截图 ID 和实际部位')
        lines.extend(f'按 App 现有设计复用 {key} 中的 {value}，保留结构与状态表达。' for key, value in reuse.items())
    components = evidence.get('design_system', [])
    if components:
        lines.append('组件与排字按本次查到的真实变体执行：')
        for item in components:
            variant = json.dumps(item.get('variant', {}), ensure_ascii=False)
            lines.append(f'{item.get("family", item["id"])} {variant}，逻辑尺寸 {item.get("logical_size")}')
            slots = [slot for slot in item.get('text_slots', []) if slot.get('visible') is not False]
            if slots:
                lines.append(json.dumps(slots, ensure_ascii=False))

    if constraint_lines:
        lines.extend(constraint_lines)
    if run.get('visual_schema'):
        lines.append('保留清单文字和必要教学、风险提示。禁止加入引导点击、滑动或重复解释按钮的说明，交互备注不进画面。')
        lines.append('沿用指定 App 设计。固定组件高度、比例、状态和绑定优先，冲突时改外围布局或延长页面。')

    copy = _lines(context.get('copy'), 'workflow screen copy', unique=False)
    if copy:
        lines += ['逐字使用以下清单文案。保留原有文字和标点，避免添加清单外的界面文案：', *copy]
    else:
        lines.append('本屏的已登记文案为空，保持画面无界面文字。')
    return '\n'.join(lines)


def start(task, run_id, plan):
    task = Path(task).resolve()
    with lock(task):
        run = _load(task, run_id)
        expect(run['status'] == 'prepared', 'Only a prepared run can start. A retry needs a new run ID.')
        context = workflow.authorize(task, run['kind'], run['page'], run['screen'])
        expect(context.get('scope_revision', 1) == run.get('scope_revision', 1),
               'The prepared run belongs to a retired scope. Open a new run.')
        design = _design(plan, context, run)
        hybrid = figma.hybrid(task, run)
        if hybrid:
            run['target'] = figma.target(read_json(task / 'workflow.json')['figma'])
            size = design.get('logical_size', [375, 812])
            expect(isinstance(size, list) and len(size) == 2 and all(type(x) is int and x > 0 for x in size),
                   'logical_size 应为画板逻辑宽高')
        previous = _load(task, run['revise']) if run['revise'] else None
        if previous:
            _verified_image(previous)
        inputs, evidence, receipt_hashes = _references(task, run, context, design, previous)
        run.update(context=context, design=design, inputs=inputs, lookup=evidence, lookup_receipts=receipt_hashes)
        constraint_lines = ()
        if hybrid:
            from component_contract import prepare
            run['constraint_schema'] = 1
            run['constraint_sha256'], constraint_lines = prepare(task, run, design, evidence)
            _lines(constraint_lines, '本轮组件约束提示', unique=False)
        prompt = _prompt(run, context, design, inputs, evidence, previous, constraint_lines=constraint_lines)
        arguments = {'prompt': prompt, 'transparent_background': False}
        if inputs:
            arguments['referenced_image_paths'] = [item['path'] for item in inputs]
        run.update(status='started', started_at=datetime.now(timezone.utc).isoformat(), imagegen_args=arguments)
        if hybrid:
            figma.load_constraints(task, run)
            run["plan_sha256"] = figma.plan_hash(run)
        return _save(task, run)


def _png(data):
    expect(data.startswith(PNG_SIGNATURE), 'The original image must be PNG')
    offset = len(PNG_SIGNATURE)
    size = None
    idat = False
    while offset + 12 <= len(data):
        length, kind = struct.unpack_from('>I4s', data, offset)
        payload = offset + 8
        end = payload + length
        expect(end + 4 <= len(data), 'PNG chunk is truncated')
        expected_crc, = struct.unpack_from('>I', data, end)
        expect(crc32(data[offset + 4:end]) == expected_crc, 'PNG chunk checksum is invalid')
        if size is None:
            expect(kind == b'IHDR' and length == 13, 'PNG IHDR is invalid')
            size = list(struct.unpack_from('>II', data, payload))
            expect(all(0 < value <= 2**31 - 1 for value in size), 'PNG IHDR has invalid dimensions')
        if kind == b'IDAT':
            idat = idat or length > 0
        if kind == b'IEND':
            expect(length == 0 and idat and end + 4 == len(data), 'PNG has an invalid ending')
            return size
        offset = end + 4
    raise ValueError('PNG is incomplete')


def _verified_image(run):
    if run.get('art'):
        formal = Path(run['image'])
        expect(formal.is_file() and not formal.is_symlink() and digest(formal) == run['sha256'],
               'Figma 正式导出已变化')
        run = {**run, **run['art']}
    path = Path(run['image'])
    expect(path.is_file() and not path.is_symlink() and digest(path) == run['sha256'],
           'The run’s selected PNG is missing or changed')
    output = run['call']['output']
    processing = run.get('processing')
    if processing is None:
        expect(run['sha256'] == output['sha256'] and run['size'] == output['size'],
               'The original PNG differs from its tool receipt')
        return
    raw = path.parent / 'raw.png'
    expect(processing['source'] == str(raw) and raw.is_file() and not raw.is_symlink() and
           digest(raw) == processing['source_sha256'] == output['sha256'] and
           processing['source_size'] == output['size'],
           'The original PNG behind the processed result is missing or changed')
    expect(processing['image'] == str(path) and processing['sha256'] == run['sha256'] and
           processing['size'] == run['size'], 'The selected PNG differs from its processing record')


def _verify_input_files(task, run, *, check_constraints=True):
    if figma.hybrid(task, run):
        expect(run.get("plan_sha256") == figma.plan_hash(run) and set(run["lookup_receipts"]) == set(LOOKUPS),
               "本轮设计计划、输入顺序、组件约束或制作目标已变化")
        if check_constraints:
            figma.load_constraints(task, run)
    for key, checksum in run['lookup_receipts'].items():
        receipt = _directory(task, run['id']) / LOOKUPS[key]
        expect(receipt.is_file() and not receipt.is_symlink() and digest(receipt) == checksum,
               f'The run’s recorded query was changed: {receipt.name}')
        if run.get('renderer') == 'hybrid':
            expect(read_json(receipt)['selected'] == run['lookup'][key], '本轮选件与查询记录不符')
    for item in _input_files(run['inputs']):
        file = Path(item['path'])
        expect(file.is_file() and digest(file) == item['sha256'], f'Input changed: {file}')


def _verify_inputs(task, run):
    if run['status'] == 'started':
        context = run['context']
        source = context.get('source')
        external = Path(source).resolve() if source and not context.get('source_run') else None
        for item in run['inputs']:
            if item['role'] == 'extra':
                expect(item.get('source_kind') in EXTRA_SOURCE_KINDS,
                       'A prepared extra input lacks a supported source_kind. Abandon and prepare a new run.')
            if item['role'] in ('edit_target', 'protected_source') and Path(item['path']) == external:
                expect(item.get('source_kind') in EDIT_SOURCE_KINDS,
                       'A prepared external edit source lacks a supported source_kind. Abandon and prepare a new run.')
    _check_reference_inputs(task, run, run['inputs'])
    _verify_input_files(task, run)


def _check_image_arguments(arguments, paths):
    if isinstance(arguments, dict):
        expect('num_last_images_to_include' not in arguments,
               'Omit num_last_images_to_include; ImageGen must not attach images from the conversation')
        if 'referenced_image_paths' in arguments:
            expect(arguments['referenced_image_paths'] == paths,
                   'Declared ImageGen image paths or order differ from start')
        for value in arguments.values():
            _check_image_arguments(value, paths)
    elif isinstance(arguments, list):
        for value in arguments:
            _check_image_arguments(value, paths)


def _actual_call(run, receipt):
    expect(isinstance(receipt, dict), 'Expected the actual ImageGen call record')
    tool = receipt.get('tool')
    expect(tool in (*BUILTIN_TOOLS, *CLI_TOOLS), 'Record the actual ImageGen tool')
    if tool in CLI_TOOLS:
        expect(_text(receipt.get('cli_approval')), 'Record the user’s explicit CLI use approval and locator')
    locator = receipt.get('call_reference')
    expect(isinstance(locator, dict) and _text(locator.get('chat')) and _text(locator.get('call_id')),
           'Record a recoverable chat and tool call ID')
    expect(receipt.get('actor') == run['actor'], f'The actual ImageGen caller must be {run["actor"]}')
    expect(receipt.get('prompt') == run['imagegen_args']['prompt'], 'Actual ImageGen prompt differs from start')
    expected_inputs = [{key: item[key] for key in ('path', 'sha256')} for item in run['inputs']]
    expect(receipt.get('inputs') == expected_inputs, 'Actual image paths, order, or hashes differ from start')
    expected_paths = [item['path'] for item in expected_inputs]
    expect(run['imagegen_args'].get('referenced_image_paths', []) == expected_paths,
           'The recorded ImageGen arguments differ from the prepared inputs')
    _check_image_arguments(run['imagegen_args'], expected_paths)
    _check_image_arguments(receipt, expected_paths)
    output = receipt.get('output')
    expect(isinstance(output, dict) and _text(output.get('path')) and Path(output['path']).is_absolute() and
           isinstance(output.get('size'), list) and isinstance(output.get('sha256'), str),
           'Record the original tool image’s absolute path, size, and SHA-256')
    return locator, output


def _verify_recorded_call(task, run):
    _verified_image(run)
    if figma.hybrid(task, run):
        constraints, audit = figma.verify(task, run)
    else:
        constraints, audit = None, None
    if 'reused_art' in run:
        from visual_review import check_reuse
        output = check_reuse(task, run)
    else:
        _, output = _actual_call(run, run['call'])
    images = [output, {'path': run['image'], 'sha256': run['sha256']}]
    if processing := run.get('processing'):
        images.extend([{'path': processing['source'], 'sha256': processing['source_sha256']},
                       {'path': processing['output'], 'sha256': processing['sha256']}])
    if run.get('art'):
        images.append(run['art'])
    _check_reference_inputs(task, run, run['inputs'], outputs=images)
    return constraints, audit


def verify_run(task, run):
    """Recheck the selected PNG and return its verified constraints and latest audit."""
    task = Path(task).resolve()
    verified = _verify_recorded_call(task, run)
    _verify_input_files(task, run, check_constraints=False)
    return verified


def _archive(path, data, image_hash):
    if not path.exists():
        with NamedTemporaryFile(dir=path.parent) as temporary:
            temporary.write(data)
            temporary.flush()
            os.fsync(temporary.fileno())
            os.link(temporary.name, path)
    expect(not path.is_symlink() and digest(path) == image_hash,
           'The reserved original image already contains different bytes')


def finish(task, run_id, receipt):
    task = Path(task).resolve()
    with lock(task):
        run = _load(task, run_id)
        if run['status'] in RECORDED_STATUSES:
            expect(run['call'] == receipt, 'This run already has a different completed call')
            _verify_recorded_call(task, run)
            return run
        expect(not run.get('page_source', {}).get('read_only'), '复核未改基准须用 reuse-art')
        expect(run['status'] == 'started', 'Only a started run can finish')
        locator, output = _actual_call(run, receipt)
        _verify_inputs(task, run)
        source = Path(output['path']).resolve()
        expect(task / 'runs' not in source.parents,
               'The returned original file must be outside the version archive')
        expect(source not in {Path(item['path']) for item in _input_files(run['inputs'])},
               'The tool output must not replace one of its inputs')
        archive = _directory(task, run_id) / 'raw.png'
        expect(not archive.is_symlink() and (archive.is_file() or source.is_file()),
               'The returned original PNG is missing')
        data = (archive if archive.is_file() else source).read_bytes()
        actual_size = _png(data)
        image_hash = sha256(data).hexdigest()
        expect(actual_size == output['size'] and image_hash == output['sha256'],
               'Original PNG size or bytes differ from the tool result')
        check_inputs(task, [output, {'path': str(archive), 'sha256': image_hash}])
        for earlier in _history(task):
            if 'call' not in earlier:
                continue
            prior = earlier['call']['call_reference']
            expect((locator['chat'], locator['call_id']) != (prior['chat'], prior['call_id']),
                   'This tool call was already used by another run')
        _archive(archive, data, image_hash)
        run.update(status='finished', call=receipt, image=str(archive), sha256=image_hash, size=actual_size)
        return _save(task, run)


def process(task, run_id, receipt):
    """Register a separately produced PNG after user-authorized size processing."""
    task = Path(task).resolve()
    expect(isinstance(receipt, dict) and
           all(_text(receipt.get(key)) for key in ('source', 'output', *PROCESSING_FIELDS)),
           'Record the original source, processed output, operations, tool reference and user scope basis')
    with lock(task):
        _main_only(task)
        run = _load(task, run_id)
        directory = _directory(task, run_id)
        expect(not run.get('intent_sha256') and not run.get('captures') and
               not (run.get('renderer') == 'hybrid' and run.get('review')),
               '请在登记设计意图前处理原稿尺寸，正式修订需开新版')
        raw = directory / 'raw.png'
        source = (task / receipt['source']).resolve()
        output = (task / receipt['output']).resolve()
        expect(source == raw and output != raw, 'Processing must use this run’s archived original and a separate PNG')
        record = {'source': str(source), 'output': str(output),
                  **{key: receipt[key] for key in PROCESSING_FIELDS}}
        previous = run.get('processing')
        if (previous is not None and all(previous[key] == value for key, value in record.items())
                and (not output.exists() or digest(output) == previous['sha256'])):
            _verify_recorded_call(task, run)
            return run
        expect(run['status'] in ('finished', 'rejected') and
               (run['status'] == 'rejected' or 'review' not in run),
               'Register size processing after finish and before the final PNG is accepted')
        if run['status'] == 'rejected' and run['kind'] in ('base', 'state'):
            expect(not any(
                item['id'] != run_id and item['status'] in OPEN_STATUSES and
                (item['kind'], item['page'], item['screen']) == (run['kind'], run['page'], run['screen'])
                for item in _history(task)
            ), 'This screen already has an open run; resolve it before processing an earlier result')
        verify_run(task, run)
        data = output.read_bytes()
        size = _png(data)
        image_hash = sha256(data).hexdigest()
        archive = directory / f'processed-{image_hash}.png'
        images = [{'path': str(output), 'sha256': image_hash}, {'path': str(archive), 'sha256': image_hash}]
        if run['kind'] != 'preview':
            _reject_previews(task, images)
        check_inputs(task, images)
        _archive(archive, data, image_hash)
        if previous is not None or 'review' in run:
            run.setdefault('processing_history', []).append({
                'image': run['image'], 'sha256': run['sha256'], 'size': run['size'],
                'processing': previous, 'review': run.pop('review', None),
            })
        raw_output = run['call']['output']
        record.update(source_sha256=raw_output['sha256'], source_size=raw_output['size'],
                      image=str(archive), sha256=image_hash, size=size)
        run.update(status='finished', processing=record, image=str(archive), sha256=image_hash, size=size)
        return _save(task, run)


def _observations(records, fields, label):
    expect(isinstance(records, dict) and set(records) == set(fields), f'{label} must cover every required item')
    for name, item in records.items():
        expect(isinstance(item, dict) and type(item.get('pass')) is bool and _text(item.get('observation')),
               f'{label} requires a pass result and a concrete observation for {name}')
    return all(item['pass'] for item in records.values())


def _review_result(run, report, *, constraint_audit=None):
    expect(isinstance(report, dict) and report.get('reviewer') == 'main', 'The main agent signs the visual review')
    expect(report.get('image_sha256') == run['sha256'], 'The review must bind to the selected PNG’s SHA-256')
    expect(report.get('call_reference') == run['call']['call_reference'],
           'The main agent must verify and cite the actual ImageGen call')
    checks = _observations(report.get('checks'), CHECKS, 'checks')
    changes = _observations(report.get('changes'), run['design']['changes'], 'changes')
    protected = _observations(report.get('protected'), run['design']['preserve'], 'protected')
    issues = _lines(report.get('issues'), 'issues')
    required_size = run['design'].get('required_size')
    passed = checks and changes and protected and not issues and (not required_size or required_size == run['size'])
    if run.get('renderer') == 'hybrid':
        passed = figma.assess(run, report, constraint_audit=constraint_audit) and passed
    expect(passed or bool(issues), 'Record concrete problems before requesting a new revision')
    return passed


def review(task, run_id, report):
    task = Path(task).resolve()
    with lock(task):
        _main_only(task)
        run = _load(task, run_id)
        expect(run['status'] in RECORDED_STATUSES, 'Review the selected PNG after recording the actual call')
        _, audit = _verify_recorded_call(task, run)
        if run['status'] in ('accepted', 'rejected'):
            expect(run['review'] == report, 'The screen already has an immutable review')
            return run
        passed = _review_result(run, report, constraint_audit=audit)
        if run.get('visual_schema'):
            from visual_review import require_signoff
            require_signoff(task, run, report, passed)
        if 'review' in run:
            expect(run['review'] == report, 'Retry the pending registration using the same review')
            registered = read_json(task / 'workflow.json').get('runs', {})
            if run_id not in registered:
                _verify_input_files(task, run, check_constraints=False)
        else:
            _verify_input_files(task, run, check_constraints=False)
            context = workflow.authorize(task, run['kind'], run['page'], run['screen'])
            expect(context == run['context'], 'Page authorization or reference selection changed since start')
            run['review'] = report
            if not passed:
                run['status'] = 'rejected'
                return _save(task, run)
            _save(task, run)
        workflow.accept(task, run['kind'], run['page'], run['screen'], run_id,
                        run['image'], run['sha256'], run['context'])
        run['status'] = 'accepted'
        return _save(task, run)


def abandon(task, run_id, reason):
    task = Path(task).resolve()
    expect(_text(reason), 'Record why this run could not continue')
    with lock(task):
        run = _load(task, run_id)
        if run['status'] == 'abandoned':
            expect(run['abandon_reason'] == reason, 'The previous abandon reason is immutable')
            return run
        expect(run['status'] in OPEN_STATUSES, 'Only an unfinished run can be abandoned')
        if run.get('visual_schema') and run.get('captures'):
            expect(not any(c.get('visual', {}).get('review') for c in run['captures']),
                   '已独审的轮次须完成派修或正式判退，不能丢弃意见')
        if 'review' in run:
            state = read_json(task / 'workflow.json')
            expect(run_id not in state.get('runs', {}) or run_id in state.get('prototype_excluded_runs', []),
                   'The workflow already accepted this run. Retry review to finish registration.')
        run.update(status='abandoned', abandon_reason=reason)
        return _save(task, run)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    opening = sub.add_parser('open')
    opening.add_argument('task')
    opening.add_argument('kind', type=_image_kind, choices=KINDS)
    opening.add_argument('page')
    opening.add_argument('screen')
    opening.add_argument('--revise')
    for name in ('start', 'finish', 'process', 'review', 'reuse-art'):
        command = sub.add_parser(name)
        command.add_argument('task')
        command.add_argument('run')
        command.add_argument('file', help=f'{name} JSON input')
    cancelling = sub.add_parser('abandon')
    cancelling.add_argument('task')
    cancelling.add_argument('run')
    cancelling.add_argument('reason')
    args = parser.parse_args()
    if args.command == 'open':
        result = open_run(args.task, args.kind, args.page, args.screen, revise=args.revise)
    elif args.command == 'reuse-art':
        from visual_review import reuse_art
        result = reuse_art(Path(args.task).resolve(), args.run, Path(args.file).resolve())
    elif args.command == 'abandon':
        result = abandon(args.task, args.run, args.reason)
    else:
        handlers = {'start': start, 'finish': finish, 'process': process, 'review': review}
        result = handlers[args.command](args.task, args.run, read_json(Path(args.file)))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f'BLOCKED: {error}', file=sys.stderr)
        sys.exit(1)
