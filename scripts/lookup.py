#!/usr/bin/env python3
"""Search the current Lihua component and App page sources for one image run."""

import argparse
import hashlib
import json
import shutil
import struct
from datetime import datetime, timezone
from pathlib import Path

import figma_lookup
import gallery
from shared import digest, expect, lock, read_json, safe_id, write_json


DESIGN_ROOT = Path.home() / ".codex/skills/lihua-design-system"
RECEIPTS = {"design-system": "ds.json", "gallery": "gallery.json"}


def _words(values):
    return [value.strip() for value in values if value.strip()]


def _run(task, run_id, *, prepared=False):
    safe_id(run_id)
    directory = task / "runs" / run_id
    expect(directory == directory.resolve(), f"生图轮次目录不能通过符号链接重定向：{directory}")
    path = directory / "run.json"
    expect(path.is_file() and not path.is_symlink(), f"找不到本轮清单：{path}")
    run = read_json(path)
    expect(isinstance(run, dict), f"生图轮次清单格式无效：{path}")
    expect(run.get("id") == run_id, f"生图轮次 ID 与目录不符：{run_id}")
    if prepared:
        expect(run.get("status") == "prepared", f"只能为已准备但尚未生图的轮次查询：{run_id}")
    fields = {key: run.get(key) for key in ("id", "kind", "page", "screen")}
    expect(all(isinstance(value, str) and value.strip() for value in fields.values()),
           f"生图轮次缺少身份字段：{run_id}")
    return directory, {"task": str(task), **fields}


def _source_path(root, relative):
    relative = Path(relative)
    expect(not relative.is_absolute() and ".." not in relative.parts,
           f"来源索引包含无效相对路径：{relative}")
    path = (root / relative).resolve()
    expect(path.is_relative_to(root), f"来源路径超出查询目录：{path}")
    return path


def _read_source(path, sources):
    expect(path.is_file(), f"找不到来源文件：{path}")
    sources[str(path)] = digest(path)
    return read_json(path)


def _score(terms, fields):
    fields = [str(value).casefold() for value in fields if value]
    # A node ID, variant name, or full page name should beat a substring hit.
    return sum(2 if term in fields else int(any(term in field for field in fields))
               for term in (word.casefold() for word in terms))


def _design_hits(root, query, sources):
    catalog = _read_source(_source_path(root, "catalog.json"), sources)
    styles = _read_source(_source_path(root, "data/typography.json"), sources)
    styles_by_id = {style["id"]: style for style in styles}
    hits = []
    for variant in catalog:
        score = _score(query["terms"], (
            variant["family"], variant["name"], variant["id"], variant["familyId"],
            variant["key"], variant.get("scope"),
            *(slot.get("characters") for slot in variant.get("textSlots", [])),
        ))
        if not score:
            continue
        relative = variant.get("imagegenInput")
        path = _source_path(root, relative) if relative else None
        hits.append({
            "id": variant["id"],
            "family": variant["family"],
            "family_id": variant["familyId"],
            "variant": variant["name"],
            "key": variant["key"],
            "scope": variant.get("scope"),
            "figma_url": variant["url"],
            "logical_size": [variant["w"], variant["h"]],
            "scale": variant.get("scale"),
            "tree": variant.get("tree"),
            "text_slots": [
                {**slot, "style": styles_by_id.get(slot.get("textStyleId"))}
                for slot in variant.get("textSlots", [])
            ],
            "path": str(path) if path else None,
            "exists": path.is_file() if path else False,
            "score": score,
        })
    hits.sort(key=lambda item: (-item["score"], not item["exists"], item["id"]))
    return hits, {}


def _module_key(modules, value):
    if value in modules:
        return value
    for key, record in modules.items():
        if value == record["id"]:
            return key
    raise ValueError(f"图库模块不存在：{value}。可选模块：{', '.join(modules)}")


def _export_pages(root, query, sources):
    """Keep the original source and scoring contract for pre-initialization receipts."""
    index = root / "_taxonomy" if (root / "_taxonomy").is_dir() else root
    routing = _read_source(_source_path(root, index.relative_to(root) / "modules-catalog.json"),
                           sources)
    modules = routing["modules"]
    secondary = {_module_key(modules, key) for key in query["secondary"]}
    if query["all"]:
        indexes = ["page-index.slim.json"]
    else:
        indexes = [modules[_module_key(modules, key)]["file"] for key in query["modules"]]
    pages = {}
    for name in dict.fromkeys(indexes):
        source = _source_path(root, index.relative_to(root) / name)
        for item in _read_source(source, sources)["pages"]:
            pages[(item["f"], item["n"])] = item

    return pages, secondary, {"index_version": routing.get("v"), "generated_at": routing.get("generatedAt")}


def _gallery_hits(root, query, sources, *, include_assets=False, include_unindexed=False):
    local = None
    if query.get("local_index"):
        expect(query["local_index"] == gallery.SCHEMA, "本机图库索引版本不受支持")
        local = gallery.load(root, sources)
        modules = {key: {"id": name} for key, name in gallery.ALIASES.items()}
        secondary = {_module_key(modules, key) for key in query["secondary"]}
        scope = {_module_key(modules, key) for key in query["modules"]}
        pages = {(row["f"], row["n"]): row for row in local["rows"].values()
                 if query["all"] or row["p"] in scope}
        if include_unindexed and query["all"]:
            for rel in local["unindexed"]:
                file = Path(rel)
                pages[(str(file.parent), file.stem)] = {"p": "unindexed", "relative": rel}
        version_info = {"index_version": local["schema"], "generated_at": local["generated_at"],
                        "local_index": local["summary"]["mode"]}
    else:
        pages, secondary, version_info = _export_pages(root, query, sources)

    hits = []
    for (version, name), page in pages.items():
        tags = page.get("u", [])
        if not include_assets and (page.get("p") in {"assets", "assets-ui"} or page.get("excluded")):
            continue
        if secondary and secondary.isdisjoint(page.get("s", [])):
            continue
        if query["ui"] and set(query["ui"]).isdisjoint(tags):
            continue
        extras = page.get("k", []) if local else []
        score = _score(query["terms"], (name, *tags, *extras))
        if query["terms"] and not score:
            continue
        relative = Path(page["relative"]) if local and "relative" in page else Path(version) / (name + ".png")
        path = _source_path(root, relative)
        if local:
            expect(path == root / relative and path.is_file(), f"本机索引与图片不符：{relative}")
        hits.append({
            "id": relative.as_posix(),
            "version": version,
            "page": name,
            "module": page.get("p"),
            "secondary": page.get("s", []),
            "ui": tags,
            "path": str(path),
            "exists": path.is_file(),
            "score": score,
        })
        if local:
            hits[-1]["indexed_sha256"] = local["images"][relative.as_posix()]
            if page.get("page_id"):
                hits[-1]["page_id"] = page["page_id"]
    hits.sort(key=lambda item: (-item["score"], not item["exists"], item["id"]))
    return hits, version_info


def _search(category, root, query):
    expect(root.is_dir() and root == root.resolve(), f"来源目录不可用：{root}")
    expect(query["limit"] > 0, "候选数量必须大于 0")
    expect(query["terms"] or category == "gallery" and query["ui"],
           "请提供本轮关键词，或图库界面形态")
    if category == "gallery":
        expect(bool(query["all"]) != bool(query["modules"]), "请指定图库模块或全库范围")
        search = _gallery_hits
    else:
        search = _design_hits
    sources = {}
    hits, version = search(root, query, sources)
    return {
        "category": category,
        "root": str(root),
        "query": query,
        "sources": sources,
        "version": version,
        "total_matches": len(hits),
        "candidates": hits[:query["limit"]],
    }


def _png_size(path):
    expect(path.suffix.lower() == ".png" and path.is_file(), f"找不到原始 PNG：{path}")
    with path.open("rb") as file:
        header = file.read(24)
    expect(len(header) == 24 and header[:16] == b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR",
           f"来源文件缺少 PNG 图像头：{path}")
    width, height = struct.unpack(">II", header[16:])
    expect(width > 0 and height > 0, f"原始 PNG 尺寸无效：{path}")
    return [width, height]


def _pin_gallery(directory, item, *, create):
    """Keep original bytes for later visual review, with the source still checked before start."""
    source = Path(item["path"])
    expect(item["indexed_sha256"] == item["sha256"], f"原图已变化，请刷新图库再查询：{source}")
    folder = directory / "gallery-inputs"
    name = hashlib.sha256(item["id"].encode()).hexdigest()[:16] + "-" + item["sha256"] + ".png"
    path = folder / name
    expect(not folder.is_symlink() and not path.is_symlink(), "图库归档位置不能是符号链接")
    if create and not path.exists():
        folder.mkdir(exist_ok=True)
        with source.open("rb") as src, path.open("xb") as dest:
            try:
                shutil.copyfileobj(src, dest)
                dest.flush()
                expect(digest(path) == item["sha256"], "归档时原图发生变化，请重新查询")
            except Exception:
                path.unlink(missing_ok=True)
                raise
    expect(path.is_file() and digest(path) == item["sha256"], f"本轮图库归档已变化或缺失：{path}")
    return {**item, "source_path": str(source), "path": str(path)}


def _selection(result, choices, *, directory=None, create=False):
    root = Path(result["root"])
    candidates = {candidate["id"]: candidate for candidate in result["candidates"]}
    selected = []
    selected_ids = set()
    for candidate_id, note in choices:
        expect(isinstance(note, str) and note.strip(), f"请填写本轮使用理由：{candidate_id}")
        expect(candidate_id not in selected_ids, f"选图重复：{candidate_id}")
        expect(candidate_id in candidates, f"选图不在本轮候选中：{candidate_id}")
        candidate = candidates[candidate_id]
        expect(candidate["exists"], f"索引缺少可用原图：{candidate_id}")
        path = Path(candidate["path"])
        expect(path.is_relative_to(root) and path == path.resolve(), f"原图路径已变化：{path}")
        selected_item = {
            **candidate, "reason": note.strip(), "png_size": _png_size(path),
            "sha256": digest(path),
        }
        if result["category"] == "design-system":
            expect(candidate["tree"], f"组件缺少原始节点数据：{candidate_id}")
            tree_path = _source_path(root, candidate["tree"])
            tree_sources = {}
            tree = _read_source(tree_path, tree_sources)
            expect(tree.get("id") == candidate_id, f"组件原始节点 ID 不一致：{tree_path}")
            selected_item["tree_source"] = tree_sources
        selected.append(selected_item)
        selected_ids.add(candidate_id)
    if result["category"] == "gallery" and result["query"].get("local_index"):
        return [_pin_gallery(directory, item, create=create) for item in selected]
    return selected


def _integrity(record):
    content = json.dumps(record, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def _receipt(run, result, choices, queried_at):
    directory = Path(run["task"]) / "runs" / run["id"]
    record = {
        "run": run, "queried_at": queried_at, "result": result,
        "selected": _selection(result, choices, directory=directory, create=True),
    }
    return {**record, "receipt_sha256": _integrity(record)}


def _load(directory, run, category, *, require_selected=True):
    path = directory / RECEIPTS[category]
    expect(path.is_file() and not path.is_symlink(), f"本轮缺少查询：{path.name}")
    record = read_json(path)
    expect(isinstance(record, dict), f"查询记录格式无效：{path}")
    stamp = record.pop("receipt_sha256", None)
    expect(stamp == _integrity(record), f"查询记录已改动，请重新查询：{path}")
    expect(record["run"] == run, f"查询记录属于其他任务或轮次：{path}")
    result = record["result"]
    expect(result["category"] == category, f"查询来源类型不匹配：{path}")

    library_key = figma_lookup.library_key(run["task"]) if category == "design-system" else None
    if library_key:
        figma_lookup.validate(directory, run, library_key, record)
        return record
    expect(result.get("provider") != figma_lookup.PROVIDER, "此任务未启用实时 Figma 组件查询")

    # Rebuild from the current indexed sources so the receipt never stands in for them.
    current = _search(category, Path(result["root"]), result["query"])
    expect(result == current, f"索引、候选或来源路径已变化，请重新查询：{path}")
    selected = record["selected"]
    if require_selected:
        expect(selected, f"本轮查询还未选择适用原图：{path.name}")
    choices = [(item["id"], item["reason"]) for item in selected]
    expect(selected == _selection(current, choices, directory=directory), f"选中的原图或节点已变化，请重新查询：{path}")
    return record


def validate(task: Path, run_id: str) -> dict[str, list[str]]:
    """Validate both receipts without taking the task lock or writing files."""
    directory, run = _run(task.expanduser().resolve(), run_id)
    records = {category: _load(directory, run, category) for category in RECEIPTS}
    return {
        category.replace("-", "_"): [item["path"] for item in record["selected"]]
        for category, record in records.items()
    }


def _add_choices(parser, *, required=False):
    parser.add_argument("--choose", action="append", nargs=2, default=[], required=required,
                        metavar=("ID", "理由"), help="选择本轮候选与具体用途，可重复")


def _parse(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    for category, description in (("design-system", "旧任务查询梨花组件切图库与字号规范"),
                                  ("gallery", "查询 App 页面图库中的整页截图")):
        search = actions.add_parser(category, help=description)
        search.add_argument("task", type=Path)
        search.add_argument("run_id")
        search.add_argument("--root", default=DESIGN_ROOT if category == "design-system" else None,
                            help="组件切图库所属的设计系统根目录" if category == "design-system"
                            else "App 页面图库的网盘本地目录，默认使用已绑定的位置")
        search.add_argument("--term", action="append", default=[], help="关键词，可重复")
        search.add_argument("--limit", type=int, default=12, help="最多显示的候选数量")
        _add_choices(search)
        if category == "gallery":
            scope = search.add_mutually_exclusive_group(required=True)
            scope.add_argument("--module", action="append", default=[], help="主模块，可重复")
            scope.add_argument("--all", action="store_true", help="跨模块检索 App 页面图库")
            search.add_argument("--secondary", action="append", default=[], help="按次模块筛选")
            search.add_argument("--ui", action="append", default=[], help="按界面形态筛选")
    figma = actions.add_parser("figma-design-system", help="登记本轮 Figma 查询和组件切图库选图")
    figma.add_argument("task", type=Path)
    figma.add_argument("--root", type=Path, help="含 catalog.json 和组件切图库的完整设计系统根目录")
    figma.add_argument("run_id")
    figma.add_argument("--receipt", type=Path, required=True, help="实际 MCP 回执与选图记录")
    select = actions.add_parser("select", help="从同轮已查询的候选中选图")
    select.add_argument("task", type=Path)
    select.add_argument("run_id")
    select.add_argument("category", choices=RECEIPTS)
    _add_choices(select, required=True)
    return parser, parser.parse_args(argv)


def main(argv=None):
    parser, args = _parse(argv)
    task = args.task.expanduser().resolve()
    if task.name == "workflow.json":
        task = task.parent
    try:
        expect(task.is_dir(), f"任务目录不存在：{task}")
        with lock(task):
            directory, run = _run(task, args.run_id, prepared=True)
            library_key = figma_lookup.library_key(task)
            if args.action == "figma-design-system":
                from component_contract import compile_selected, preview
                expect(library_key, "仅混合任务使用实时 Figma 组件查询")
                record = figma_lookup.register(directory, run, library_key, read_json(args.receipt), root=args.root)
                record["constraint_basis"] = preview(compile_selected(record["selected"]), record["selected"])
                record["receipt_sha256"] = _integrity(record)
                category = "design-system"
            else:
                category = args.category if args.action == "select" else args.action
                expect(category != "design-system" or not library_key,
                       "混合任务请使用 figma-design-system，按本轮登记 Figma 查询和实图")
                if args.action == "select":
                    previous = _load(directory, run, category, require_selected=False)
                    result = previous["result"]
                    queried_at = previous["queried_at"]
                else:
                    query = {"terms": _words(args.term), "limit": args.limit}
                    if category == "gallery":
                        query.update(modules=_words(args.module), all=args.all,
                                     secondary=_words(args.secondary), ui=_words(args.ui))
                        root = gallery.resolve_root(args.root)
                        if gallery.has_index(root):
                            query["local_index"] = gallery.SCHEMA
                    else:
                        root = Path(args.root).expanduser().resolve()
                    result = _search(category, root, query)
                    queried_at = datetime.now(timezone.utc).isoformat()
                record = _receipt(run, result, args.choose, queried_at)
            path = directory / RECEIPTS[category]
            if category == "gallery" and path.is_file() and record["result"]["query"].get("local_index"):
                # The latest receipt alone is eligible for start. Preserve earlier searches for review.
                expect(not path.is_symlink(), "图库回执不能是链接")
                history = directory / "gallery-history"
                expect(not history.is_symlink(), "检索记录目录不能是链接")
                history.mkdir(exist_ok=True)
                previous = history / (digest(path) + ".json")
                if not previous.exists():
                    with previous.open("xb") as stream:
                        stream.write(path.read_bytes())
                expect(not previous.is_symlink() and digest(previous) == digest(path), "历史检索记录有冲突")
            write_json(path, record)
        print(json.dumps({"receipt": str(path), **record}, ensure_ascii=False, indent=2))
    except (OSError, KeyError, TypeError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
