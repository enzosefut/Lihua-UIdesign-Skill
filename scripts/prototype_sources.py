"""Keep requirement-only images out of visual inputs and follow recorded image ancestry."""
from collections import defaultdict, deque
from pathlib import Path

from shared import digest, expect, read_json


def register(task, existing_entries, declared_paths, prd=None):
    """Remember every known path/content pair even if a later PRD removes or replaces it."""
    expect(isinstance(declared_paths, list), "prototype_images 应为本地原型及其已知衍生文件的路径列表")
    paths = list(declared_paths)
    if isinstance(prd, str) and not prd.startswith(("http://", "https://")):
        source = Path(prd)
        if source.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg", ".heic", ".avif"}:
            try:
                if (task / source).is_file():
                    paths.append(prd)
            except OSError:
                pass  # A PRD reference can also be a chat quotation, rather than a path.
    records = list(existing_entries)
    seen = {(row["path"], row["sha256"]) for row in records}
    for name in paths:
        expect(isinstance(name, str) and name.strip(), "缺少原型图片路径")
        path = (task / name).resolve()
        if not path.exists() and any(old_path == str(path) for old_path, _ in seen):
            continue  # The source may have moved; its captured digest must stay excluded.
        expect(path.is_file(), f"原型文件不存在：{path}")
        key = (str(path), digest(path))
        if key not in seen:
            records.append({"path": key[0], "sha256": key[1]})
            seen.add(key)
    return records


def _keys(items):
    """Paths are canonical file locations; hashes also identify renamed byte-for-byte copies."""
    keys = set()
    for item in items:
        if item.get("sha256"):
            keys.add(item["sha256"])
        if item.get("path"):
            keys.add(str(Path(item["path"]).resolve()))
        if item.get("source_path"):
            keys.add(str(Path(item["source_path"]).resolve()))
        keys.update(_keys(item.get("sources", [])))
    return keys


def exclusions(task, records):
    forbidden = _keys(records)
    affected = set()
    if not forbidden:
        return forbidden, affected

    consumers = defaultdict(set)
    outputs = {}
    for journal in (task / "runs").glob("*/run.json"):
        run = read_json(journal)
        run_id = run["id"]
        out = []
        original = run.get("call", {}).get("output", {})
        if original.get("sha256"):
            # Tool scratch paths can be reused between valid runs. Only the archive path is stable.
            out.append({"path": journal.parent / "raw.png", "sha256": original["sha256"]})
        for version in [run, *run.get("processing_history", [])]:
            if version.get("image"):
                out.append({"path": version["image"], "sha256": version.get("sha256")})
        if run.get("intent_sha256"):
            intent = read_json(journal.parent / "design-intent.json")
            for key in _keys(intent["assets"]):
                consumers[key].add(run_id)
        for capture in run.get("captures", []):
            out.append({"path": journal.parent / capture["directory"] / "figma.png",
                        "sha256": capture["image_sha256"]})
        if run.get("art"):
            out.append({"path": run["art"]["image"], "sha256": run["art"]["sha256"]})
        outputs[run_id] = _keys(out)
        for key in _keys(run.get("inputs", [])) | outputs[run_id]:
            consumers[key].add(run_id)
    pending = deque(forbidden)
    while pending:
        for run_id in consumers[pending.popleft()] - affected:
            affected.add(run_id)
            for key in outputs[run_id] - forbidden:
                forbidden.add(key)
                pending.append(key)
    return forbidden, affected


def reject_matches(forbidden, items):
    for item in items:
        expect(not _keys([item]).intersection(forbidden),
               f"需求原型或其已知衍生图只能用于理解功能和大致位置，不能传给 ImageGen：{item.get('path')}")


def check_inputs(task, inputs):
    task = Path(task).resolve()
    records = read_json(task / "workflow.json").get("prototype_images", [])
    if records and inputs:
        forbidden, _ = exclusions(task, records)
        reject_matches(forbidden, inputs)
