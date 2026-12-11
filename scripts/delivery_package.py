"""Check the registered delivery canvas and archive without rendering or extraction."""

from collections import Counter, defaultdict
import hashlib
from html.parser import HTMLParser
import lzma
import posixpath
import stat
import unicodedata
import zipfile
import zlib


SUFFIXES = {'canvas': {'.html', '.htm'}, 'zip': {'.zip'}}
ZIP_ERRORS = (OSError, EOFError, RuntimeError, zipfile.BadZipFile, zlib.error, lzma.LZMAError)


def package_omissions(data):
    """Validate the shape of the exception. The caller authenticates its user event."""
    if 'package_omission' not in data:
        return frozenset()
    omission = data['package_omission']
    label = 'delivery.package_omission'
    if not isinstance(omission, dict):
        raise ValueError(f'{label}: expected an object')
    formats = omission.get('formats')
    if (not isinstance(formats, list) or not formats
            or any(not isinstance(name, str) or name not in SUFFIXES for name in formats)
            or len(set(formats)) != len(formats)):
        raise ValueError(f'{label}.formats: name canvas, zip or both once')
    if not isinstance(omission.get('quote'), str) or not omission['quote'].strip():
        raise ValueError(f'{label}.quote: quote the user request specifying the omitted formats')
    if not omission.get('user_event'):
        raise ValueError(f'{label}.user_event: reference the same user message as the scope quote')
    return frozenset(formats)


class _CanvasDocument(HTMLParser):
    def __init__(self):
        super().__init__()
        self.document = False
        self.visual = False
        self.canvas = False
        self.script = False

    def handle_decl(self, decl):
        self.document |= decl.lower().split()[:2] == ['doctype', 'html']

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in {'html', 'body'}:
            self.document = True
        elif tag == 'img':
            self.visual |= any((attrs.get(name) or '').strip() for name in ('src', 'srcset'))
        elif tag in {'svg', 'object', 'embed'}:
            source = {'object': 'data', 'embed': 'src'}.get(tag)
            self.visual |= source is None or bool((attrs.get(source) or '').strip())
        elif tag == 'canvas':
            self.canvas = True
        elif tag == 'script':
            self.script = True


def _check_canvas(path):
    document = _CanvasDocument()
    try:
        document.feed(path.read_text(encoding='utf-8-sig'))
        document.close()
    except (OSError, UnicodeError, ValueError, AssertionError) as exc:
        raise ValueError(f'{path.name}: cannot read the HTML canvas: {exc}') from exc
    if not document.document or not (document.visual or (document.canvas and document.script)):
        raise ValueError(f'{path.name}: expected an HTML canvas with visual markup')


def _digest(stream):
    digest = hashlib.sha256()
    for chunk in iter(lambda: stream.read(65536), b''):
        digest.update(chunk)
    return digest.hexdigest()


def _selected_images(workflow, data):
    selected = defaultdict(list)
    for screen in data['screens']:
        with workflow.path(screen['image']).open('rb') as stream:
            selected[_digest(stream)].append(screen['id'])
    return selected


def _member_path(member):
    name = member.orig_filename
    if '\x00' in name:
        raise ValueError('ZIP member name contains a NUL character')
    name = posixpath.normpath(name.replace('\\', '/').lstrip('/')).casefold()
    return unicodedata.normalize('NFC', name)


def _check_zip(path, selected, expected_files=None):
    occurrences = Counter()
    names = set()
    member_name = None
    try:
        with zipfile.ZipFile(path) as archive:
            if expected_files is not None and sorted(archive.namelist()) != sorted(expected_files):
                raise ValueError(f'{path.name}: ZIP 条目与交付清单不一致')
            for member in archive.infolist():
                member_name = member.orig_filename
                name = _member_path(member)
                if name in names:
                    raise ValueError(f'{path.name}: duplicate ZIP member path {member_name!r}')
                names.add(name)
                if member.is_dir():
                    continue
                with archive.open(member) as stream:
                    digest = _digest(stream)
                if expected_files is not None and expected_files[member.filename] != digest:
                    raise ValueError(f'{path.name}: ZIP 内容有误：{member.filename}')
                if not (member.create_system == 3 and stat.S_ISLNK(member.external_attr >> 16)):
                    occurrences[digest] += 1
                member_name = None
    except ZIP_ERRORS as exc:
        where = '' if member_name is None else f' member {member_name!r}'
        raise ValueError(f'{path.name}: unreadable ZIP{where}: {exc}') from exc

    problems = []
    for digest, screen_ids in selected.items():
        expected = len(screen_ids)
        actual = occurrences[digest]
        if actual != expected:
            ids = ', '.join(screen_ids)
            problems.append(f'{ids} needs {expected} matching ZIP member(s), found {actual}')
    if problems:
        raise ValueError(f'{path.name}: selected PNG content mismatch: {"; ".join(problems)}')


def _check_format(workflow, records, package, kind, check):
    label = f'delivery.package.{kind}'
    if kind in package:
        selected = workflow.path(package[kind])
        if selected not in records:
            raise ValueError(f'{label}: {selected.name} must be listed in delivery.records')
        candidates = [selected]
    else:
        candidates = [path for path in records if path.suffix.lower() in SUFFIXES[kind]]
        if not candidates:
            raise ValueError(f'{label}: register the {kind} in delivery.records')

    errors = []
    for path in candidates:
        try:
            check(path)
        except ValueError as exc:
            errors.append(str(exc))
        else:
            return
    raise ValueError(f'{label}: {"; ".join(errors)}')


def validate_package(workflow, data):
    """Require current package artifacts to be registered and inspect their file contents."""
    omitted = package_omissions(data)
    package = data.get('package', {})
    if not isinstance(package, dict):
        raise ValueError('delivery.package: expected an object')
    records = tuple(dict.fromkeys(workflow.path(name) for name in data['records']))
    if 'canvas' not in omitted:
        _check_format(workflow, records, package, 'canvas', _check_canvas)
    if 'zip' not in omitted:
        selected = _selected_images(workflow, data)
        _check_format(workflow, records, package, 'zip', lambda path: _check_zip(path, selected))
