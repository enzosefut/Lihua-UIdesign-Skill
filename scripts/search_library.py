#!/usr/bin/env python3
"""Read-only search of the existing compact UI library index; stdlib only."""
import argparse
import json
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path('/Users/zhangjinglin/Documents/梨花需求处理/APP UI图库'))
    scope = parser.add_mutually_exclusive_group(required=True)
    scope.add_argument('--module', nargs='+')
    scope.add_argument('--all', action='store_true')
    parser.add_argument('--query', nargs='+', default=[])
    parser.add_argument('--ui', nargs='+', default=[])
    parser.add_argument('--secondary', nargs='+', default=[])
    parser.add_argument('--include-assets', action='store_true')
    parser.add_argument('--limit', type=int, default=12)
    args = parser.parse_args()
    if args.limit < 1:
        parser.error('--limit must be positive')
    root = args.root.expanduser().resolve()
    index = root / '_taxonomy'
    if not (index / 'modules-catalog.json').exists():
        index = root
    catalog = json.loads((index / 'modules-catalog.json').read_text())
    modules = catalog['modules']
    aliases = {v['id']: k for k, v in modules.items()}
    aliases.update({k: k for k in modules})
    def normalize(value):
        if value not in aliases:
            parser.error('Unknown module: ' + value + '; choices: ' + ', '.join(aliases))
        return aliases[value]
    secondary = {normalize(v) for v in args.secondary}
    if args.all:
        sources = [index / 'page-index.slim.json']
    else:
        sources = [index / modules[normalize(v)]['file'] for v in args.module]
    records = {}
    for source in sources:
        data = json.loads(source.read_text())
        for page in data['pages']:
            records[(page['f'], page['n'])] = page
    hits = []
    query = [v.casefold() for v in args.query]
    for page in records.values():
        if page.get('p') in ('assets', 'assets-ui') and not args.include_assets:
            continue
        if secondary and not secondary.intersection(page.get('s', [])):
            continue
        if args.ui and not set(args.ui).intersection(page.get('u', [])):
            continue
        haystack = ' '.join([page['n'], *page.get('u', [])]).casefold()
        score = sum(term in haystack for term in query)
        if query and not score:
            continue
        path = root / page['f'] / (page['n'] + '.png')
        hits.append({**page, 'score': score, 'path': str(path), 'exists': path.is_file()})
    hits.sort(key=lambda p: (-p['score'], p['f'], p['n']))
    print(json.dumps({'root': str(root), 'sources': [str(p) for p in sources],
                      'totalMatches': len(hits), 'returned': min(len(hits), args.limit),
                      'ranking': 'keyword matches; version suitability requires visual review',
                      'results': hits[:args.limit]}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
