#!/usr/bin/env python3
"""Bind a synced Lihua gallery locally. Never write to or run scripts from the sync folder."""

import argparse
from collections import Counter
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
from urllib.parse import unquote, urlsplit
from zlib import error as ZlibError

from shared import digest, expect, lock, read_json, write_json


# The full export stores long IDs, even when its routing table has not synced yet.
ALIASES = {
    'learn': 'learn-homework', 'ai': 'ai-create', 'community': 'community-feed',
    'member': 'membership-pay', 'profile': 'profile-account', 'record': 'record-book',
    'karaoke': 'karaoke', 'assess': 'assessment-report', 'msg': 'msg-tutor',
    'home': 'home-onboarding', 'ops': 'activity-ops', 'assets': 'assets-ui',
    'misc': 'misc-unclassified',
}
SHORT = {v: k for k, v in ALIASES.items()}
SCHEMA = 1


def local_dir():
    return Path.home() / '.codex/skill-data/lihua-ui-design-precision-image/gallery'


def cache_path(root):
    return local_dir() / (sha256(str(root).encode()).hexdigest() + '.json')


def has_index(root):
    if cache_path(root).is_file():
        return True
    active = local_dir() / 'active.json'
    expect(not active.exists() or read_json(active)['root'] != str(root),
           '已绑定的本机索引丢失，请重新执行 gallery.py init')
    return False


def resolve_root(value=None):
    if value is None:
        active = local_dir() / 'active.json'
        value = read_json(active)['root'] if active.exists() else Path.home() / 'Documents/梨花 app 图库'
    raw = str(value).strip()
    if raw.lower().startswith('file:'):
        uri = urlsplit(raw)
        expect(uri.netloc.lower() in ('', 'localhost') and uri.path.startswith('/')
               and not uri.query and not uri.fragment, '请提供本机文件夹路径或本机 file:// 链接')
        raw = unquote(uri.path, errors='strict')
    expect(raw and '://' not in raw and '\x00' not in raw, '请提供网盘同步后的本地文件夹路径')
    if isinstance(value, str) and raw.startswith(('http:', 'https:')):
        raise ValueError('请提供网盘同步后的本地文件夹路径')
    path = Path(raw).expanduser().resolve()
    if path.name == '_taxonomy':
        path = path.parent
    expect(path.is_dir(), f'图库目录不可用，请检查同步位置和读取权限：{path}')
    return path


def _inside(root, name):
    path = Path(name)
    expect(not path.is_absolute() and '..' not in path.parts and str(path) == name,
           f'无效的图库相对路径：{name}')
    source = root / path
    expect(source.resolve() == source, f'图库内不接受链接或重定向：{name}')
    return source


def _inventory(root):
    files = {}

    def fail(error):
        raise error

    for base, folders, names in os.walk(root, onerror=fail):
        folders[:] = sorted(n for n in folders if not n.startswith('.') and n not in ('_taxonomy', 'by-module'))
        for name in sorted(names):
            if name.startswith('.') or not name.lower().endswith('.png'):
                continue
            path = Path(base) / name
            expect(not path.is_symlink() and path.is_file(), f'图库图片必须是本地普通文件：{path}')
            stat = path.stat()
            files[path.relative_to(root).as_posix()] = [stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns]
    return files


def _sources(root):
    index = root / '_taxonomy' if (root / '_taxonomy').is_dir() else root
    expect(index == index.resolve(), '图库索引不能通过链接重定向')
    paths = [index / name for name in ('page-index.json', 'page-index.slim.json', 'modules-catalog.json')]
    shards = index / 'by-module'
    expect(not shards.is_symlink(), '图库分片目录不能通过链接重定向')
    paths.extend(shards / (module + '.json') for module in sorted(ALIASES.values()))
    return {str(p.relative_to(root)): digest(_inside(root, p.relative_to(root).as_posix()))
            for p in paths if p.is_file() and not p.name.startswith('.')}


def _list(values, field):
    items = values.get(field) or []
    expect(isinstance(items, list) and all(isinstance(x, str) for x in items), f'索引字段应为文字列表：{field}')
    return items


def _short(name):
    key = SHORT.get(name, name)
    expect(key in ALIASES, f'索引含未知模块，请核对分类表：{name}')
    return key


def _page(row, full):
    folder, name = (row['folder'], row['pageName']) if full else (row['f'], row['n'])
    expect(isinstance(folder, str) and isinstance(name, str) and name and '/' not in name,
           '图库索引缺少正确的文件夹或页面名')
    rel = (Path(folder) / (name + '.png')).as_posix()
    expect(not Path(folder).is_absolute() and '..' not in Path(folder).parts
           and (not full or row.get('pngPath', rel) == rel), f'索引内的图片路径不一致或越界：{rel}')
    primary = _short(row['primary' if full else 'p'])
    item = {'f': folder, 'n': name, 'p': primary}
    secondary = [_short(s) for s in _list(row, 'secondary' if full else 's')]
    patterns = _list(row, 'uiPatterns' if full else 'u')
    if secondary:
        item['s'] = secondary
    if patterns:
        item['u'] = patterns
    if full:
        item['k'] = list(dict.fromkeys(_list(row, 'keywords') + _list(row, 'facets')))
        if row.get('pageId'):
            item['page_id'] = row['pageId']
    if primary == 'assets' or row.get('excludeFromUxRefs'):
        item['excluded'] = True
    return rel, item


def _read_pages(doc, full=False):
    expect(isinstance(doc['pages'], list), '缺少页面列表')
    rows = {}
    for row in doc['pages']:
        rel, item = _page(row, full)
        expect(rel not in rows, f'索引相对路径重复：{rel}')
        rows[rel] = item
    return rows


def _labels(root, sources):
    # Do not follow the exporter's pngRoot or execute build_slim_index.py.
    docs, errors, relocated = {}, [], 0
    for key in sources:
        path = root / key
        try:
            doc = read_json(path)
            expect(isinstance(doc, dict), '索引应为对象')
            if doc.get('pngRoot') and doc['pngRoot'] != str(root):
                relocated += 1
            docs[path.name] = doc
        except (ValueError, OSError) as exc:
            if path.name == 'page-index.json':
                raise ValueError(f'完整索引不可读，请检查同步：{key}') from exc
            errors.append(path.name)

    full = docs.get('page-index.json')
    slim = docs.get('page-index.slim.json')
    catalog = docs.get('modules-catalog.json', {})
    if full is not None:
        mode, master = 'full', full
        rows = _read_pages(master, True)
        expect(full.get('stats', {}).get('totalPages', len(rows)) == len(rows), '完整索引条数与汇总不符')
    elif slim is not None:
        mode, master = 'slim', slim
        rows = _read_pages(master)
    else:
        mode, master, rows = 'shards', catalog, {}
        expect(catalog.get('modules'), '缺少可用索引，请同步 _taxonomy 及页面文件夹')
        for key, meta in catalog['modules'].items():
            filename = ALIASES[_short(key)] + '.json'
            expect(filename in docs, f'缺少索引分片：{filename}')
            part = _read_pages(docs[filename])
            expect(len(part) == meta.get('count', len(part)) and not (rows.keys() & part.keys())
                   and all(r['p'] == key for r in part.values()), f'分片与目录不符：{filename}')
            rows.update(part)
    expect(rows, '图库索引为空，请检查网盘同步')
    excluded = {_short(value) for value in _list(master, 'defaultUxExcludeModules' if full else 'defaultUxExclude')}
    for item in rows.values():
        if item['p'] in excluded:
            item['excluded'] = True

    # The full index wins. Recreate the search projection in local storage only.
    def core(mapping):
        return {p: {k: r[k] for k in ('f', 'n', 'p', 's', 'u') if k in r} for p, r in mapping.items()}

    if mode == 'full':
        try:
            if slim is None or core(_read_pages(slim)) != core(rows):
                errors.append('page-index.slim.json')
        except (KeyError, TypeError, ValueError, AttributeError):
            errors.append('page-index.slim.json')
    for key, long_id in ALIASES.items():
        filename = long_id + '.json'
        expected = {p: row for p, row in rows.items() if row['p'] == key}
        try:
            info = catalog.get('modules', {}).get(key, {})
            if info.get('id') != long_id or info.get('count') != len(expected):
                errors.append('modules-catalog.json')
            if filename not in docs or core(_read_pages(docs[filename])) != core(expected):
                errors.append(filename)
        except (KeyError, TypeError, ValueError, AttributeError):
            errors.append(filename)
    return mode, master.get('generatedAt'), rows, sorted(set(errors)), relocated


def _verify_image(path):
    from PIL import Image
    try:
        data = path.read_bytes()
        with Image.open(BytesIO(data)) as img:
            if img.format != 'PNG':
                return None, f'扩展名为 PNG，实际为 {img.format}'
            img.verify()
        return sha256(data).hexdigest(), None
    except (OSError, ValueError, SyntaxError, ZlibError, Image.DecompressionBombError) as exc:
        return None, f'无法核验 PNG：{exc.__class__.__name__}'


def _scan(root, previous=None):
    sources = _sources(root)
    mode, generated, rows, derived, relocated = _labels(root, sources)
    files = _inventory(root)
    old = previous or {}
    usable, invalid, checksums = {}, {}, {}
    for rel, stamp in files.items():
        checksum = old.get('images', {}).get(rel) if old.get('files', {}).get(rel) == stamp else None
        if not checksum:
            checksum, reason = _verify_image(root / rel)
            if not checksum:
                invalid[rel] = reason
                continue
        checksums[rel] = checksum
        if rel in rows:
            usable[rel] = rows[rel]
    expect(sources == _sources(root) and files == _inventory(root), '扫描时图库发生变化，等同步结束后重试')
    missing = sorted(rows.keys() - files.keys())
    pending = sorted(checksums.keys() - rows.keys())
    asset_count = sum(bool(r.get('excluded')) for r in usable.values())
    summary = {
        'mode': mode, 'versions': len({Path(p).parts[0] for p in files}),
        'folders': len({str(Path(p).parent) for p in files}),
        'files': len(files), 'indexed': len(rows), 'usable_pages': len(usable) - asset_count,
        'assets': asset_count, 'missing': len(missing), 'invalid': len(invalid), 'unindexed': len(pending),
        'by_module': dict(Counter(r['p'] for r in usable.values())), 'rebuilt_locally': derived,
        'foreign_png_roots_ignored': relocated,
    }
    return {
        'schema': SCHEMA, 'root': str(root), 'generated_at': generated, 'summary': summary,
        'sources': sources, 'files': files, 'images': checksums, 'rows': usable,
        'invalid': invalid, 'missing': missing, 'unindexed': pending,
    }


def _stored(root):
    path = cache_path(root)
    expect(path.is_file() and not path.is_symlink(), '未找到本机索引，请先执行 gallery.py init --root "图库目录"')
    snapshot = read_json(path)
    expect(snapshot['schema'] == SCHEMA and snapshot['root'] == str(root), '本机索引与目录不符，请重新初始化')
    checksum = snapshot.pop('sha256', None)
    expect(checksum == _checksum(snapshot), '本机索引已变化或损坏，请重新初始化')
    return snapshot


def _checksum(snapshot):
    return sha256(json.dumps(snapshot, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def _report(data, limit=6):
    return {
        'root': data['root'], **data['summary'],
        'invalid_examples': dict(list(data['invalid'].items())[:limit]),
        'missing_examples': data['missing'][:limit], 'unindexed_examples': data['unindexed'][:limit],
    }


def _changes(root, snapshot):
    files, before = _inventory(root), snapshot['files']
    return {'indexes_changed': _sources(root) != snapshot['sources'],
            'added': len(files.keys() - before.keys()), 'removed': len(before.keys() - files.keys()),
            'changed': sum(files[p] != before[p] for p in files.keys() & before.keys())}


def load(root, sources):
    """Read-only check, including replays before selection and ImageGen start."""
    path = cache_path(root)
    expect(path.is_file() and not path.is_symlink(), '本机索引不可用，请重新初始化图库')
    checksum = digest(path)
    snapshot = _stored(root)
    expect(not any(_changes(root, snapshot).values()) and digest(path) == checksum,
           '图库文件或索引已变化。请执行 gallery.py refresh，再为当前轮重新查询和选图')
    sources.update({str(root / k): v for k, v in snapshot['sources'].items()})
    sources[str(path)] = checksum
    return snapshot


def initialize(root, action, *, bind=True):
    if action == 'check':
        return {'status': 'checked', **_report(_scan(root))}
    path = cache_path(root)
    if action == 'status':
        if not path.is_file():
            return {'status': 'uninitialized', 'root': str(root)}
        previous = _stored(root)
        diff = _changes(root, previous)
        return {'status': 'stale' if any(diff.values()) else 'ready',
                'changes': diff, 'index': str(path), **_report(previous)}
    expect(not local_dir().resolve().is_relative_to(root), '请指定图库本身，不能指定包含本机配置的上层目录')
    with lock(local_dir()):
        previous = _stored(root) if action == 'refresh' else None
        current = _scan(root, previous)
        expect(current['summary']['usable_pages'], '未找到索引与图片相符的可用页面，已保留原配置')
        if previous:
            expect(previous['summary']['mode'] != 'full' or current['summary']['mode'] == 'full',
                   '完整索引尚未同步，已保留原配置。请检查 _taxonomy/page-index.json')
        if current != previous:
            write_json(path, {**current, 'sha256': _checksum(current)})
        if action == 'init' and bind:
            write_json(local_dir() / 'active.json', {'root': str(root)})
        return {'status': 'ready', 'index': str(path), **_report(current)}


def main():
    parser = argparse.ArgumentParser(description='检查、初始化或刷新 App 页面图库的本机索引。组件切图库由梨花设计系统维护。')
    parser.add_argument('action', choices=['init', 'status', 'check', 'refresh'],
                        help='绑定本机目录、检查变化、只读检查或增量刷新')
    parser.add_argument('--root', help='App 页面图库的本地路径或 file:// 链接，包含页面索引和各版本截图')
    parser.add_argument('--no-bind', action='store_true', help='仅为本次指定位置建索引，保留本机默认图库')
    args = parser.parse_args()
    if args.no_bind and (args.action != 'init' or not args.root):
        parser.error('--no-bind 仅与 init --root 一起使用')
    try:
        root = resolve_root(args.root)
        result = initialize(root, args.action, bind=not args.no_bind)
    except ImportError:
        parser.error('校验原图需使用已安装 Pillow 的 Python 3')
    except (ValueError, OSError, KeyError, TypeError, AttributeError) as exc:
        parser.error(f'App 页面图库检查失败：{exc}')
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
