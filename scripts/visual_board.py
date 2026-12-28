#!/usr/bin/env python3
"""Produce and verify local same-width evidence for a formal Figma export."""
import argparse
import base64
import json
import os
import re
import sys
from collections import Counter
from hashlib import sha256
from html import escape
from io import BytesIO
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import quote

from figma_actions import fingerprint
from image_actions import _directory, _input_files, _png, _reject_previews
from prototype_sources import check_inputs
from shared import digest, expect, read_json

SCHEMA = 1
CAPTURE_FILES = {'figma.png', 'figma-calls.json', 'figma-nodes.json', 'component-audit.json'}
ROUTES = {'pass': '通过', 'figma': 'Figma 纠偏', 'asset': '素材修订',
          'imagegen': '开启新版生图', 'blocked': '受阻'}
STATUSES = {'accepted': '已签审', 'finished': '待签审', 'rejected': '已判退',
            'abandoned': '已结束', 'started': '制作中', 'prepared': '待制作'}
KINDS = {'base': '基准', 'state': '状态', 'candidate': '候选', 'a': '候选'}
CSS = """
:root{color-scheme:light;font:16px/1.55 system-ui,sans-serif;color:#25221e;background:#f6f4f0}
*{box-sizing:border-box}body{margin:0}main{width:min(100%,1500px);margin:auto;padding:24px}
h1,h2,h3,p{margin:0 0 .65rem}h1{font-size:1.85rem}h2{font-size:1.3rem}h3{font-size:1rem}
a{color:#794716;text-underline-offset:.16em}a:focus-visible,summary:focus-visible{outline:2px solid #794716}
nav{display:flex;flex-wrap:wrap;gap:8px 16px;margin:.75rem 0 1.5rem}
section.screen{border-top:1px solid #d9d1c4;padding:20px 0}
details.version{padding:10px 14px;margin:.6rem 0;border:1px solid #ddd6cb;border-radius:8px;background:#fff}
summary{cursor:pointer;font-weight:600}details[open]>summary{margin-bottom:12px}
figure{margin:0}figcaption{margin:0 0 .4rem;font-weight:600}
.comparison{display:grid;grid-auto-flow:column;grid-auto-columns:calc(var(--width) * var(--zoom,1));
gap:14px;overflow-x:auto;align-items:start;padding:12px 0}
figure img{width:100%;height:auto;display:block;background:#fff}
.preview{overflow-x:auto;margin:8px 0 14px}.preview img{display:block;height:auto}
#zoom-fit:checked~.comparison{grid-auto-columns:min(var(--width),calc((100% - 14px) / 2))}
#zoom-half:checked~.comparison{--zoom:.5}#zoom-large:checked~.comparison{--zoom:1.5}
label{margin-right:.8rem}.secondary{color:#645c51;font-size:.9rem}
code,.wrap{overflow-wrap:anywhere}ol,ul{padding-left:1.5rem}li+li{margin-top:.5rem}
@media(max-width:650px){main{padding:16px}}
"""


def _task(path):
    path = Path(path).expanduser()
    return (path.parent if path.name == 'workflow.json' else path).resolve()


def _archive_path(path):
    expect(path.is_absolute() and path.resolve() == path and path.is_file(),
           f'证据缺失或路径被重定向：{path.name}')
    return path


def _checksum(value):
    expect(isinstance(value, str) and re.fullmatch('[a-f0-9]{64}', value), '缺少证据的 SHA-256')
    return value


def _bytes(path, checksum):
    data = _archive_path(path).read_bytes()
    expect(sha256(data).hexdigest() == _checksum(checksum), f'证据文件已变化：{path.name}')
    return data


def _file_record(task, path):
    return {'path': str(path.relative_to(task)), 'sha256': digest(_archive_path(path))}


def _journal(task, run, captures):
    root = _directory(task, run['id'])
    saved = read_json(_archive_path(root / 'run.json'))
    fields = ('id', 'kind', 'page', 'screen', 'call', 'art', 'design', 'context', 'inputs',
              'lookup_receipts', 'revise', 'page_source')
    def immutable(records):
        return [{key: value for key, value in record.items() if key != 'visual'} for record in records]

    expect(all(saved.get(key) == run.get(key) for key in fields) and
           immutable(captures) == immutable(saved.get('captures', [])[:len(captures)]),
           '对照来源须来自本轮归档，旧版须按捕获顺序截取')
    return root


def _original(root, run):
    output = run['call']['output']
    path = root / 'raw.png'
    data = _bytes(path, output['sha256'])
    expect(_png(data) == output['size'], 'ImageGen 原稿像素尺寸与调用记录不符')
    return path, output['sha256'], data


def _capture(root, records, index):
    record = records[index]
    name = f'figma-{index + 1:03d}'
    expect(record['directory'] == name and record['run_id'] == root.name and
           set(record['files']) == CAPTURE_FILES,
           'Figma 捕获顺序、轮次或归档不完整')
    directory = root / name
    for filename in sorted(CAPTURE_FILES - {'figma.png'}):
        path = directory / filename
        expect(digest(_archive_path(path)) == _checksum(record['files'][filename]),
               f'画板证据已变化：{filename}')
    path = directory / 'figma.png'
    checksum = record['image_sha256']
    expect(checksum == record['files']['figma.png'], '画板的导出摘要不一致')
    return path, checksum, _bytes(path, checksum)


def _recorded_image(item):
    expect(isinstance(item, dict) and isinstance(item.get('path'), str), '缺少冻结图片路径')
    path = Path(item['path'])
    return path, item.get('sha256'), _bytes(path, item.get('sha256'))


def _panel(task, image, role, label):
    path, checksum, data = image
    relative = path.is_relative_to(task)
    return {'role': role, 'label': label, 'path': str(path.relative_to(task) if relative else path),
            'sha256': checksum, 'size': _png(data)}, data


def _gallery(root, run):
    entries = [item for item in run.get('inputs', []) if item['role'] == 'gallery']
    if not entries:
        return []
    receipt = _bytes(root / 'gallery.json', run.get('lookup_receipts', {}).get('gallery'))
    selected = [(item['path'], item['sha256']) for item in json.loads(receipt)['selected']]
    expect([(item['path'], item['sha256']) for item in entries] == selected,
           'App 页面图库输入与本轮归档的选图不一致')
    return entries


def _approved_sources(task, run, images):
    sources = [{'path': str(path), 'sha256': checksum} for path, checksum, _ in images]
    # A prototype can also reach the output through a recorded input or reference board.
    inputs = [*run.get('inputs', []), *sources]
    check_inputs(task, inputs)
    _reject_previews(task, _input_files(inputs))


def _description(task, run):
    captures = run.get('captures')
    expect(run.get('kind') in KINDS and isinstance(captures, list) and captures,
           '仅正式轮次的 Figma 捕获可生成对照')
    root = _journal(task, run, captures)
    last = captures[-1]
    original = _original(root, run)
    current = _capture(root, captures, len(captures) - 1)
    expect(original[1] != current[1], '原稿不能同时作为 Figma 导出')
    images = [(original, 'imagegen', 'ImageGen 原稿'), (current, 'figma', '本版 Figma 导出')]

    context = run.get('context', {})
    if run['kind'] == 'state':
        base = {'path': context.get('base'), 'sha256': context.get('base_sha256')}
        first = (run.get('inputs') or [{}])[0]
        expect(first.get('role') == 'edit_target' and
               all(first.get(key) == value for key, value in base.items()) and
               context.get('base_frame', {}).get('image_sha256') == base['sha256'],
               '状态底稿与冻结的第一输入不一致')
        images.append((_recorded_image(base), 'state_base', '状态底稿'))
    if run['kind'] in ('candidate', 'a') and context.get('base'):
        base = {'path': context['base'], 'sha256': context['base_sha256']}
        images.append((_recorded_image(base), 'displayed_base', '已展示基准'))
    if context.get('direction'):
        choice = {'path': context['direction'], 'sha256': context['direction_sha256']}
        images.append((_recorded_image(choice), 'direction', '已选方案'))
    if run.get('page_source'):
        images.append((_recorded_image(run['page_source']), 'page_source', '本页旧稿'))
    elif context.get('source') and context.get('source_sha256'):
        images.append((_recorded_image({'path': context['source'], 'sha256': context['source_sha256']}),
                       'page_source', '本页旧稿'))
    if len(captures) > 1:
        previous = _capture(root, captures, len(captures) - 2)
        images.append((previous, 'previous_capture', '上次 Figma 导出'))
    old_id = run.get('revise') or context.get('previous_run')
    if old_id:
        old_root = _directory(task, old_id)
        old = read_json(_archive_path(old_root / 'run.json'))
        expect(old['id'] == old_root.name != run['id'] and old['status'] in ('accepted', 'rejected') and
               all(old[key] == run[key] for key in ('kind', 'page', 'screen')),
               '返修旧版须对应同一正式屏')
        old_captures = old.get('captures', [])
        previous = (_capture(old_root, old_captures, len(old_captures) - 1)
                    if old_captures else _original(old_root, old))
        images.append((previous, 'previous_run', '返修前旧版'))
    for index, entry in enumerate(_gallery(root, run), 1):
        images.append((_recorded_image(entry), 'gallery', f'App 图库原图 {index}'))
    _approved_sources(task, run, [image for image, _, _ in images])

    size = run.get('design', {}).get('logical_size', [375, 812])
    expect(isinstance(size, list) and len(size) == 2 and
           all(type(value) is int and value > 0 for value in size), '需要本轮画板逻辑尺寸')
    panels = [_panel(task, image, role, title) for image, role, title in images]
    manifest = {
        'schema': SCHEMA, 'run_id': run['id'], 'screen': run['screen'],
        'capture_directory': last['directory'], 'capture_receipt_sha256': _checksum(last['receipt_sha256']),
        'capture_structure_sha256': _checksum(last['structure_sha256']), 'logical_width': size[0],
        'sources': [row for row, _ in panels],
    }
    return current[0].parent, manifest, panels


def _html(title, body):
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src 'self' file: data:; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>{escape(title)}</title><style>{CSS}</style></head><body><main>{body}</main></body></html>
""".encode()


def _url(task, directory, task_relative):
    return quote(os.path.relpath(task / task_relative, directory), safe='/')


def _display_label(row):
    # Existing signed manifests include the original label. Change only what new boards display.
    if row['role'] == 'gallery':
        return row['label'].replace('App 图库原图', 'App 页面图库原图')
    return row['label']


def _comparison_html(task, directory, manifest, panels):
    figures = []
    for row, data in panels:
        path = Path(row['path'])
        src = ('data:image/png;base64,' + base64.b64encode(data).decode('ascii')
               if path.is_absolute() else _url(task, directory, path))
        label = escape(_display_label(row))
        size = ' × '.join(map(str, row['size']))
        image = f'<img src="{src}" alt="{label}" width="{row["size"][0]}" height="{row["size"][1]}">'
        if not path.is_absolute():
            image = f'<a href="{src}">{image}</a>'
        figures.append(f'<figure><figcaption>{label}</figcaption>{image}'
                       f'<details class="secondary"><summary>{size} · SHA-256</summary>'
                       f'<code>{row["sha256"]}</code></details></figure>')
    title = f'{manifest["screen"]} · {manifest["capture_directory"]}'
    body = (f'<h1>{escape(title)}</h1><p>每列逻辑宽 {manifest["logical_width"]} px '
            '<a href="visual-board.png">打开同宽 PNG</a></p>')
    for key, shown in (('fit', '适应宽度'), ('half', '50%'), ('normal', '100%'), ('large', '150%')):
        checked = ' checked' if key == 'fit' else ''
        body += (f'<input name="zoom" type="radio" id="zoom-{key}"{checked}> '
                 f'<label for="zoom-{key}">{shown}</label>')
    body += (f'<div class="comparison" style="--width:{manifest["logical_width"]}px">'
             + ''.join(figures) + '</div>')
    return _html(title, body)


def _comparison_png(panels, width):
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError as exc:
        raise ValueError('生成同宽 PNG 需要 Pillow，请用已启用 Pillow 的 Python 3 运行。') from exc
    gap, pad, heading = 14, 14, 34
    heights = [max(1, (row['size'][1] * width + row['size'][0] // 2) // row['size'][0])
               for row, _ in panels]
    columns = len(panels)
    canvas = Image.new('RGB', (pad * 2 + width * columns + gap * (columns - 1),
                              heading + max(heights) + pad), '#f6f4f0')
    font_path = Path('/System/Library/Fonts/STHeiti Medium.ttc')
    font = ImageFont.truetype(str(font_path), 15) if font_path.is_file() else ImageFont.load_default()
    drawing = ImageDraw.Draw(canvas)
    for index, ((row, data), height) in enumerate(zip(panels, heights)):
        left = pad + index * (width + gap)
        label = _display_label(row) if font_path.is_file() else row['role']
        drawing.text((left, 8), label, fill='#25221e', font=font)
        with Image.open(BytesIO(data)) as original:
            resized = original.convert('RGBA').resize((width, height), getattr(Image, "Resampling", Image).LANCZOS)
            background = Image.new('RGB', (width, height), '#ffffff')
            background.paste(resized, mask=resized.getchannel('A'))
            canvas.paste(background, (left, heading))
    buffer = BytesIO()
    canvas.save(buffer, format='PNG')
    return buffer.getvalue()


def _write(path, data, *, replace=False):
    expect(not path.is_symlink(), f'输出不能重定向：{path.name}')
    temporary = None
    try:
        with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        if replace:
            os.replace(temporary, path)
        else:
            try:
                os.link(temporary, path)
            except FileExistsError:
                _bytes(path, sha256(data).hexdigest())
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _manifest_path(directory):
    return directory / 'visual-board.json'


def _manifest_bytes(manifest):
    return json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True).encode('utf-8') + b'\n'


def _verified(task, directory, description):
    path = _manifest_path(directory)
    stored = _archive_path(path).read_bytes()
    actual = dict(description)
    for key in ('html', 'png'):
        actual[key] = _file_record(task, directory / f'visual-board.{key}')
    actual['fingerprint'] = fingerprint(actual)
    expect(stored == _manifest_bytes(actual), '对照清单、证据来源或生成文件变化，须核对归档')
    return actual


def build(task, run):
    """Freeze comparison files for the last listed capture, or check the existing ones."""
    task = _task(task)
    directory, description, panels = _description(task, run)
    path = _manifest_path(directory)
    if path.exists() or path.is_symlink():
        return _verified(task, directory, description)
    png = _comparison_png(panels, description['logical_width'])
    _write(directory / 'visual-board.png', png)
    _write(directory / 'visual-board.html', _comparison_html(task, directory, description, panels))
    manifest = dict(description, png=_file_record(task, directory / 'visual-board.png'),
                    html=_file_record(task, directory / 'visual-board.html'))
    manifest['fingerprint'] = fingerprint(manifest)
    # A concurrent build can only publish the same manifest.
    _write(path, _manifest_bytes(manifest))
    return _verified(task, directory, description)


def verify(task, run):
    """Recompute the source and file identities without writing any artifacts."""
    task = _task(task)
    directory, description, _ = _description(task, run)
    return _verified(task, directory, description)


def _feedback_filter(task):
    """Only use saved quotations to keep them out of the exported report."""
    path = task / 'feedback.jsonl'
    quotes = set()
    suppress = False
    if path.exists() or path.is_symlink():
        try:
            with _archive_path(path).open(encoding='utf-8') as stream:
                for line in stream:
                    row = json.loads(line)
                    if row.get('kind') == 'feedback' and isinstance(row.get('quote'), str):
                        quotes.add(' '.join(row['quote'].split()))
        except (OSError, ValueError, AttributeError):
            suppress = True
    quotes.discard('')

    def show(value):
        value = str(value)
        normalized = ' '.join(value.split())
        if suppress or any(quote in normalized for quote in quotes):
            return '说明保留在任务记录中'
        return escape(value)

    return show


def _optional_json(path):
    if not path.exists() and not path.is_symlink():
        return None, None
    data = _archive_path(path).read_bytes()
    value = json.loads(data)
    expect(isinstance(value, dict), '审核记录格式有误')
    return value, sha256(data).hexdigest()


def _text_fields(row, fields):
    return isinstance(row, dict) and all(isinstance(row.get(key), str) and row[key].strip() for key in fields)


def _review_record(directory, board):
    review, checksum = _optional_json(directory / 'visual-review.json')
    if review is None:
        return None, None
    expect(review.get('board_fingerprint') == board['fingerprint'], '独审记录未对应当前对照')
    issues, resolved = review.get('issues'), review.get('resolved')
    expect(_text_fields(review, ['reviewer']) and isinstance(review.get('checks'), dict) and
           isinstance(issues, list) and isinstance(resolved, list) and
           all(_text_fields(item, ['id', 'severity', 'location', 'impact', 'fix', 'route', 'protect']) and
               item['severity'] in ('P0', 'P1', 'P2') and item['route'] in ('figma', 'asset', 'imagegen')
               for item in issues) and all(_text_fields(item, ['id', 'observation']) for item in resolved),
           '独审记录缺少有效的意见或处理结果')
    return review, checksum


def _decision_record(directory, review_checksum):
    decision, _ = _optional_json(directory / 'visual-decision.json')
    if decision is None:
        return None
    expect(review_checksum and decision.get('review_sha256') == review_checksum,
           '主审决定未对应这版独审记录')
    expect(_text_fields(decision, ['action', 'reason']) and decision['action'] in ROUTES,
           '主审决定格式有误')
    return decision


def _review_summary(directory, board, group, pending, show):
    try:
        review, checksum = _review_record(directory, board)
    except (OSError, ValueError, KeyError, TypeError):
        return None, None, '<p>独审记录无法核验。</p>'
    try:
        decision = _decision_record(directory, checksum)
    except (OSError, ValueError, KeyError, TypeError):
        decision = None
        decision_line = '<p>主审决定无法核验。</p>'
    else:
        decision_line = (f'<p><strong>{ROUTES[decision["action"]]}</strong> · {show(decision["reason"])}</p>'
                         if decision else '')
    if review is None:
        return None, decision, '<p>无本版独审记录。</p>' + decision_line
    details = [decision_line or '<p>已独审，待主审决定。</p>']
    observations = []
    for item in review['resolved']:
        pending.pop((*group, item['id']), None)
        observations.append(f'<li>{show(item["id"])} 已复核 · {show(item["observation"])}</li>')
    for issue in review['issues']:
        key = (*group, issue['id'])
        status = ' · 仍待处理' if key in pending else ''
        pending[key] = issue
        if decision and decision['action'] == 'pass' and issue['severity'] == 'P2':
            basis = decision.get('p2', {}).get(issue['id'])
            if basis:
                pending.pop(key)
                status = ' · ' + show(basis)
        observations.append(
            f'<li><strong>{issue["severity"]} · {show(issue["id"])} · {show(issue["location"])}</strong>'
            f'{status}<br>{show(issue["impact"])}<br>{ROUTES[issue["route"]]} · {show(issue["fix"])}'
            f'<br>保护项 · {show(issue["protect"])}</li>')
    if observations:
        details.append('<ul>' + ''.join(observations) + '</ul>')
    return review, decision, ''.join(details)


def _component_issues(directory, capture, show):
    if capture.get('passed') is not False:
        return ''
    try:
        audit = json.loads(_bytes(directory / 'component-audit.json',
                                  capture['files']['component-audit.json']))
        issues = audit['issues']
        expect(isinstance(issues, list) and all(isinstance(issue, str) for issue in issues),
               '组件审计问题格式有误')
    except (OSError, ValueError, TypeError, KeyError):
        return '<p>组件审计未通过，问题记录无法核验。</p>'
    items = ''.join(f'<li>{show(issue)}</li>' for issue in issues)
    return '<p>组件审计未通过。</p>' + (f'<ul>{items}</ul>' if items else '')


def _section_for_screen(task, directory, screen, runs, active_run, show):
    stats = Counter()
    pending = {}
    sections = []
    for version, run in enumerate(runs, 1):
        captures = run.get('captures', [])
        kind = KINDS[run['kind']]
        group = (kind, run.get('context', {}).get('branch'))
        if not captures:
            status = STATUSES.get(run['status'], '待核对')
            title = f'{kind}第 {version} 轮 · ImageGen 原稿 · {status}'
            try:
                original = _original(_directory(task, run['id']), run)
                _approved_sources(task, run, [original])
                image_url = _url(task, directory, original[0].relative_to(task))
                body = (f'<p><a href="{image_url}">打开 ImageGen 原稿</a></p>'
                        '<p>此轮无 Figma 捕获。</p>')
            except (OSError, ValueError, KeyError, TypeError):
                body = '<p>此轮的原稿无法核验。</p>'
            sections.append(f'<details class="version"><summary>{title}</summary>{body}</details>')
        for index, capture in enumerate(captures, 1):
            title = f'{kind}第 {version} 轮 · ' + ('Figma 初稿' if index == 1 else f'Figma 第 {index} 版')
            final = run['id'] == active_run and run['status'] == 'accepted' and index == len(captures)
            if final:
                title += ' · 当前已签审'
            elif index == len(captures):
                title += ' · ' + STATUSES.get(run['status'], '待核对')
            capture_directory = _directory(task, run['id']) / f'figma-{index:03d}'
            body = _component_issues(capture_directory, capture, show)
            for hold in capture.get('holds', []):
                body += f'<p>暂停 · {show(hold["reason"])}</p>'
                stats['blocked'] += 1
            try:
                board = build(task, {**run, 'captures': captures[:index]})
            except (OSError, ValueError, KeyError, TypeError) as exc:
                body += f'<p>此版对照无法核验。{show(str(exc))}</p>'
            else:
                html_url = _url(task, directory, board['html']['path'])
                png_url = _url(task, directory, board['png']['path'])
                width = board['logical_width']
                columns = len(board['sources'])
                full_width = 28 + width * columns + 14 * (columns - 1)
                core_width = 28 + width * 2 + 14
                preview_width = f'min({full_width}px,{100 * full_width / core_width:.4f}%)'
                body += (f'<p><a href="{html_url}">缩放查看对照与来源</a></p>'
                         f'<div class="preview"><a href="{png_url}">'
                         f'<img src="{png_url}" alt="同宽对照图" loading="lazy" style="width:{preview_width}"></a></div>')
                review, decision, notes = _review_summary(capture_directory, board, group, pending, show)
                if review:
                    stats['reviewed'] += 1
                    stats['with_issues'] += bool(review['issues'])
                if decision:
                    stats[decision['action']] += 1
                body += notes
            opened = ' open' if final or (version == len(runs) and index == len(captures)) else ''
            sections.append(f'<details class="version"{opened}><summary>{escape(title)}</summary>{body}</details>')
    if pending:
        issues = ''.join(f'<li>{issue["severity"]} · {show(issue["id"])} · {show(issue["location"])}</li>'
                         for issue in pending.values())
        sections.append(f'<h3>待处理意见</h3><ul>{issues}</ul>')
    if not sections:
        sections.append('<p>尚无正式画板导出。</p>')
    return stats, f'<h2>{show(screen)}</h2>' + ''.join(sections)


def report(task):
    """Refresh the readable local report from the existing journals and evidence."""
    task = _task(task)
    state = read_json(_archive_path(task / 'workflow.json'))
    runs_root = task / 'runs'
    expect(not runs_root.is_symlink(), '制作目录不能重定向')
    runs = [read_json(_archive_path(path)) for path in runs_root.glob('*/run.json')]
    runs.sort(key=lambda run: (run.get('opened_at') or run.get('started_at') or '', run['id']))
    screens = {screen: [] for screen in state.get('screens', {})}
    for run in runs:
        if run.get('kind') in KINDS and (run.get('captures') or run.get('call', {}).get('output')):
            screens.setdefault(run['screen'], []).append(run)
    directory = task / '视觉审核'
    expect(not directory.is_symlink(), '审核目录不能重定向')
    directory.mkdir(exist_ok=True)
    show = _feedback_filter(task)
    active = state.get('current', {})
    reviewed_screens = issue_screens = signed_screens = captured_versions = 0
    totals = Counter()
    sections = []
    navigation = []
    for index, (screen, versions) in enumerate(screens.items(), 1):
        captured_versions += sum(len(run.get('captures', [])) for run in versions)
        signed_screens += any(run['status'] == 'accepted' and run['id'] == active.get(screen)
                              for run in versions)
        stats, section = _section_for_screen(task, directory, screen, versions, active.get(screen), show)
        reviewed_screens += bool(stats['reviewed'])
        issue_screens += bool(stats['with_issues'])
        totals.update(stats)
        navigation.append(f'<a href="#screen-{index}">{show(screen)}</a>')
        sections.append(f'<section class="screen" id="screen-{index}">{section}</section>')
    routes = ' · '.join(f'{ROUTES[key]} {totals[key]} 次' for key in ('figma', 'asset', 'imagegen', 'blocked'))
    summary = (f'<p>已独审 {reviewed_screens} 屏 / {totals["reviewed"]} 版 · '
               f'独审发现问题 {issue_screens} 屏 · 当前已签审 {signed_screens} 屏 · 捕获记录 {captured_versions} 版</p>'
               f'<p class="secondary">{routes}</p>')
    family = show(state.get('family', task.name))
    body = (f'<h1>视觉审核报告</h1><p>{family}</p>{summary}'
            f'<nav aria-label="按屏查看">{"".join(navigation)}</nav>{"".join(sections)}')
    path = directory / '审核报告.html'
    _write(path, _html('视觉审核报告', body), replace=True)
    return path


def main():
    parser = argparse.ArgumentParser(description='刷新本地逐屏审核报告')
    parser.add_argument('command', choices=['report'])
    parser.add_argument('task', type=Path, metavar='TASK')
    args = parser.parse_args()
    try:
        print(report(args.task))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f'无法生成审核报告：{exc}', file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
