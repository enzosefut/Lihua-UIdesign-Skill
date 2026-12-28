#!/usr/bin/env python3
"""Preview App references with the same sources, filters and ranking as formal lookups."""
import argparse
import json

import gallery
from lookup import _gallery_hits


def main():
    parser = argparse.ArgumentParser(description='预查 App 页面图库，正式查询使用 lookup.py gallery。')
    parser.add_argument('--root', help='App 页面图库的本地路径或 file:// 链接，优先于本机绑定')
    scope = parser.add_mutually_exclusive_group(required=True)
    scope.add_argument('--module', nargs='+')
    scope.add_argument('--all', action='store_true')
    parser.add_argument('--query', nargs='+', default=[])
    parser.add_argument('--ui', nargs='+', default=[])
    parser.add_argument('--secondary', nargs='+', default=[])
    parser.add_argument('--include-assets', action='store_true')
    parser.add_argument('--include-unindexed', action='store_true',
                        help='仅限已初始化图库的 --all 预查，按文件名附带未分类图片')
    parser.add_argument('--limit', type=int, default=12)
    args = parser.parse_args()
    if args.limit < 1:
        parser.error('--limit must be positive')
    try:
        root = gallery.resolve_root(args.root)
        query = {'terms': args.query, 'modules': args.module or [], 'all': args.all,
                 'secondary': args.secondary, 'ui': args.ui}
        if gallery.has_index(root):
            query['local_index'] = gallery.SCHEMA
        if args.include_unindexed and not (args.all and query.get('local_index')):
            parser.error('--include-unindexed 仅用于已初始化图库的 --all 预查')
        sources = {}
        hits, version = _gallery_hits(root, query, sources, include_assets=args.include_assets,
                                      include_unindexed=args.include_unindexed)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.error(str(exc))
    rows = [{'f': item['version'], 'n': item['page'], 'p': item['module'], 's': item['secondary'],
             'u': item['ui'], 'score': item['score'], 'path': item['path'], 'exists': item['exists'],
             'id': item['id']} for item in hits[:args.limit]]
    print(json.dumps({'root': str(root), 'sources': list(sources), 'version': version,
                      'totalMatches': len(hits), 'returned': len(rows),
                      'ranking': '关键词匹配，完整命中优先，适用性需实看原图',
                      'results': rows}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
