"""Build a review canvas or a versioned final package from the selected production screens."""
import argparse
import hashlib
import json
import shutil
import sys
import tempfile
from collections import defaultdict
from datetime import datetime, timezone
from html import escape
from pathlib import Path
from urllib.parse import quote
from zipfile import ZIP_DEFLATED, ZipFile

import delivery_package
import figma_actions
import image_actions
import workflow
from approval_source import locate_user_event, verify_user_event
from shared import digest, expect, lock, read_json, safe_id, write_json


def fingerprint(obj):
    raw = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()


def read_selected(task, items):
    entries = []
    for position, item in enumerate(items, 1):
        run_id = safe_id(item["run_id"])
        run = read_json(task / "runs" / run_id / "run.json")
        image_actions.verify_run(task, run)
        path = Path(item["image"])
        expect(run["status"] == "accepted" and run["sha256"] == item["sha256"] == digest(path),
               f"{run_id}: 当前图与已审版本不一致")
        expect(Path(run["image"]).resolve() == path.resolve(), f"{run_id}: 原图路径不一致")
        evidence = {key: run[key] for key in ("kind", "inputs", "design", "review", "lookup") if key in run}
        for key in ("context", "call", "size", "revise", "processing", "processing_history", "constraint_sha256"):
            if key in run:
                evidence[key] = run[key]
        if run.get("captures"):
            evidence.update(art=run["art"], intent_sha256=run["intent_sha256"], captures=run["captures"])
            if run.get("reused_art"):
                evidence["original_art_run"] = run["page_source"]["run_id"]
            evidence["figma"] = run["captures"][-1]
        for category, filename in (("design_system", "ds.json"), ("gallery", "gallery.json")):
            receipt_file = task / "runs" / run_id / filename
            expect(run.get("lookup_receipts", {}).get(category) == digest(receipt_file),
                   f"{run_id}: 本轮查询记录已变化：{filename}")
            receipt = read_json(receipt_file)
            result = receipt["result"]
            evidence.setdefault("queries", {})[category] = {
                "queried_at": receipt["queried_at"], "root": result["root"],
                "query": result["query"], "sources": result["sources"],
                "total_matches": result["total_matches"],
                "candidates": [c["id"] for c in result["candidates"]],
                "receipt_sha256": run["lookup_receipts"][category],
            }
        file = f"PNG/{position:03d}-{safe_id(item['screen'])}.png"
        entries.append({**item, "file": file, "evidence": evidence})
    return entries


def write_canvas(path, family, entries, partial):
    groups = defaultdict(list)
    for row in entries:
        img = quote(row["file"], safe="/")
        title = escape(row["screen"])
        figma = row["evidence"].get("figma")
        link = f' · <a href="{escape(figma["url"])}">Figma</a>' if figma else ""
        groups[row["page"]].append(f'<figure><a href="{img}"><img src="{img}" alt="{title}"></a>'
                                   f'<figcaption>{title}{link}</figcaption></figure>')
    body = "".join(f"<section><h2>{escape(page)}</h2><div>{''.join(parts)}</div></section>"
                   for page, parts in groups.items())
    title = escape(family + (" · 已完成的页面与状态" if partial else " · 设计交付"))
    path.write_text(f'''<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{title}</title>
<style>*{{box-sizing:border-box}}body{{margin:auto;padding:24px;font:16px/1.5 system-ui;color:#253c31;background:#f5f6f3}}
label{{display:inline-flex;gap:12px;align-items:center}}section div{{display:flex;flex-wrap:wrap;align-items:flex-start;gap:18px}}
figure{{margin:0;max-width:100%}}img{{width:min(var(--w,265px),100%);max-width:100%;display:block;height:auto}}
figcaption{{padding-top:5px}}input{{accent-color:#355742}}</style>
<h1>{title}</h1><label>页面宽度 <input id="zoom" type="range" min="160" max="600" value="265"></label>{body}
<script>document.querySelector("#zoom").oninput=e=>document.body.style.setProperty("--w",e.target.value+"px")</script></html>''',
                    encoding="utf-8")


def verify_files(folder, certificate):
    omitted = set((certificate.get("omission") or {}).get("formats", []))
    expected = {row["file"] for row in certificate["screens"]} | {"制作依据.json"}
    if "canvas" not in omitted:
        expected.add("总画布.html")
    if not certificate["partial"] and "zip" not in omitted:
        expected.add("设计交付.zip")
    expect(set(certificate["files"]) == expected, "画布、ZIP、PNG 或制作依据未完整登记")
    for row in certificate["screens"]:
        expect(certificate["files"][row["file"]] == row["sha256"], f"选定的屏幕内容不一致：{row['screen']}")
    for name, expected in certificate["files"].items():
        expect(digest(folder / name) == expected, f"文件已变化：{name}")
    if "总画布.html" in certificate["files"]:
        delivery_package._check_canvas(folder / "总画布.html")
    archive = folder / "设计交付.zip"
    if archive.name in certificate["files"]:
        members = {name: sha for name, sha in certificate["files"].items() if name != archive.name}
        selected = defaultdict(list)
        for row in certificate["screens"]:
            selected[row["sha256"]].append(row["screen"])
        delivery_package._check_zip(archive, selected, expected_files=members)


def selection_version(task, partial, omission=None):
    state = read_json(task / "workflow.json")
    items = workflow.current_images(task) if partial else workflow.deliverables(task)
    expect(items, "尚无通过复审的页面可展示")
    entries = read_selected(task, items)
    selection = [{k: v for k, v in entry.items() if k != "image"} for entry in entries]
    key = fingerprint([state["family"], partial, selection, omission])
    return state["family"], entries, selection, key


def compose(task, partial, omission=None):
    family, entries, selection, key = selection_version(task, partial, omission)
    if read_json(task / 'workflow.json').get('visual_schema'):
        from visual_board import report
        report(task)
    omissions = set(omission["formats"]) if omission else set()
    out = task / ("previews" if partial else "deliveries")
    out.mkdir(parents=True, exist_ok=True)
    folder = out / key
    if folder.exists():
        certificate = read_json(folder / "manifest.json")
        expect(certificate["version"] == key, "版本标识与目录不同")
        verify_files(folder, certificate)
        return folder, certificate

    tmp = Path(tempfile.mkdtemp(prefix=".assembling-", dir=out))
    try:
        (tmp / "PNG").mkdir()
        for row in entries:
            shutil.copyfile(row["image"], tmp / row["file"])
            expect(digest(tmp / row["file"]) == row["sha256"], "复制期间原图发生变化")
        write_json(tmp / "制作依据.json", {"family": family, "version": key, "screens": selection})
        if "canvas" not in omissions:
            write_canvas(tmp / "总画布.html", family, entries, partial)
        members = sorted(p for p in tmp.rglob("*") if p.is_file())
        if not partial and "zip" not in omissions:
            with ZipFile(tmp / "设计交付.zip", "w", ZIP_DEFLATED) as z:
                for p in members:
                    z.write(p, p.relative_to(tmp))
            members.append(tmp / "设计交付.zip")
        certificate = {"version": key, "partial": partial, "omission": omission,
                       "screens": [{k: row[k] for k in ("page", "screen", "run_id", "file", "sha256")}
                                   for row in entries],
                       "files": {str(p.relative_to(tmp)): digest(p) for p in members}}
        write_json(tmp / "manifest.json", certificate)
        verify_files(tmp, certificate)
        tmp.rename(folder)
    finally:
        if tmp.exists():
            shutil.rmtree(tmp)
    return folder, certificate


def impact(task, source):
    """Follow recorded input files through approved screens and the source designs or page bases they use."""
    target = Path(source)
    target = (task / target).resolve() if not target.is_absolute() else target.resolve()
    found = {target}
    records = []
    for file in (task / "runs").glob("*/run.json"):
        run = read_json(file)
        if run.get("status") == "accepted":
            refs = {Path(item["path"]).resolve() for item in run.get("inputs", [])}
            refs.update(Path(item["source_path"]).resolve() for item in run.get("inputs", [])
                        if item.get("role") == "gallery" and item.get("source_path"))
            if run.get("captures"):
                refs.add(Path(run["art"]["image"]).resolve())
                refs.add(file.parent / "raw.png")
                for asset in read_json(file.parent / "design-intent.json")["assets"]:
                    refs.add(Path(asset["path"]).resolve())
                for capture in run["captures"]:
                    call_file = file.parent / capture["directory"] / "figma-calls.json"
                    if capture.get("visual") or run.get("visual_schema"):
                        refs.update(Path(a["path"]).resolve() for a in read_json(call_file).get("repair_assets", []))
                frame = run["captures"][-1]
                selected = run["lookup"]["design_system"]
                refs.update(Path(c["local_reference"]["path"]).resolve() for c in selected if "local_reference" in c)
                components = {c["key"] for c in selected}
                nodes = read_json(file.parent / frame["directory"] / "figma-nodes.json")["nodes"]
                components.update(n.get("main_key") for n in nodes if n.get("main_key"))
                if str(source) in {frame["url"], *("component:" + k for k in components)}:
                    found.add(Path(run["image"]).resolve())
            records.append((Path(run["image"]).resolve(), refs))
    while True:
        more = {image for image, refs in records if refs & found} - found
        if not more:
            break
        found.update(more)
    return [item for item in workflow.current_images(task) if Path(item["image"]).resolve() in found]


def package_omission(task, args):
    if not args.omit:
        return None
    expect(args.quote_file, "缩减交付格式时需要可回查的用户原话")
    quoted = args.quote_file.read_text(encoding="utf-8").rstrip("\r\n")
    state = read_json(task / "workflow.json")
    event = locate_user_event(state["approval_binding"], quoted, from_chat_id=state.get("active_chat"), item_id=args.item_id)
    return {"formats": sorted(set(args.omit)), "quote": quoted, "event": event}


def verify_current(task, version):
    safe_id(version)
    folder = task / "deliveries" / version
    manifest = read_json(folder / "manifest.json")
    omission = manifest["omission"]
    if omission:
        state = read_json(task / "workflow.json")
        verify_user_event(state["approval_binding"], omission["quote"], omission["event"],
                          from_chat_id=omission["event"]["chat_id"])
    _, entries, _, current = selection_version(task, False, omission)
    expect(current == version == manifest["version"], "已有更新的页面或证据；请复核当前版本")
    expect(manifest["screens"] == [{k: row[k] for k in ("page", "screen", "run_id", "file", "sha256")} for row in entries],
           "交付清单与当前选定屏不一致")
    verify_files(folder, manifest)
    return folder, manifest


def validate_report(certificate, version, report):
    expect(report.get("version") == version and report.get("result") == "pass"
           and report.get("issues") == [], "终审必须对应本版、通过且无未解决问题")
    observations = report.get("screens", {})
    expect(isinstance(observations, dict) and set(observations) == {r["screen"] for r in certificate["screens"]}
           and all(isinstance(v, str) and v.strip() for v in observations.values()), "终审需列出各屏实看结果")
    for format_key, name in (("canvas", "总画布.html"), ("zip", "设计交付.zip")):
        if name in certificate["files"]:
            expect(isinstance(report.get(format_key), str) and report[format_key].strip(),
                   f"请打开并记录 {name} 的复查结果")


def check_final_review(folder, certificate):
    signed = read_json(folder / "final-review.json")
    expect(signed.get("manifest_sha256") == digest(folder / "manifest.json"), "交付包必须先做本版终审")
    validate_report(certificate, certificate["version"], signed["review"])
    figma_actions.verify_delivery(folder.parent.parent, certificate, signed["review"])


def record_submission(folder, certificate, reference):
    check_final_review(folder, certificate)
    expect(isinstance(reference, str) and reference.strip(), "需要真实提交消息定位")
    path = folder / "submitted.json"
    version = certificate["version"]
    if path.exists():
        record = read_json(path)
        expect(record["version"] == version and record["reference"] == reference, "该版本已登记其他提交消息")
        return record
    record = {"version": version, "status": "已交付", "reference": reference,
              "time": datetime.now(timezone.utc).isoformat()}
    write_json(path, record)
    return record


def current_delivery(task):
    """Read-only selection for next/status. Ignore obsolete deliveries; recheck evidence."""
    manifests = (task / "deliveries").glob("*/manifest.json")
    for manifest in sorted(manifests, key=lambda item: item.stat().st_mtime_ns, reverse=True):
        try:
            folder, certificate = verify_current(task, manifest.parent.name)
            stage = "built"
            if (folder / "final-review.json").is_file():
                try:
                    check_final_review(folder, certificate)
                except (ValueError, KeyError, TypeError, OSError):
                    return {"version": certificate["version"], "stage": "built", "directory": str(folder)}
                stage = "verified"
                receipt = folder / "submitted.json"
                if receipt.is_file():
                    record = read_json(receipt)
                    expect(record.get("version") == certificate["version"] and record.get("reference"),
                           "提交记录与本版不一致")
                    stage = "submitted"
            return {"version": certificate["version"], "stage": stage, "directory": str(folder)}
        except (KeyError, TypeError, OSError, ValueError):
            continue
    return None


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="command", required=True)
    for command in ("show", "build", "verify", "submitted", "impact"):
        p = sub.add_parser(command)
        p.add_argument("task", type=Path)
        if command == "build":
            p.add_argument("--omit", action="append", choices=("canvas", "zip"))
            p.add_argument("--quote-file", type=Path)
            p.add_argument("--item-id")
        elif command == "impact":
            p.add_argument("source", help="输入路径、画板完整链接或 component:变体key")
        elif command in ("verify", "submitted"):
            p.add_argument("version")
            p.add_argument("--review" if command == "verify" else "--reference", required=True)
    args = cli.parse_args()
    task = workflow._task(args.task)
    with lock(task):
        if args.command in ("build", "show"):
            partial = args.command == "show"
            omission = None if partial else package_omission(task, args)
            folder, certificate = compose(task, partial, omission)
            return {"directory": str(folder), **certificate}
        if args.command == "impact":
            return {"affected_current_screens": impact(task, args.source)}
        folder, certificate = verify_current(task, args.version)
        review_file = folder / "final-review.json"
        if args.command == "verify":
            image_actions._main_only(task)
            report = read_json(args.review)
            validate_report(certificate, args.version, report)
            figma_actions.verify_delivery(task, certificate, report)
            write_json(review_file, {"manifest_sha256": digest(folder / "manifest.json"), "review": report})
            return {"version": args.version, "status": "可提交", "directory": str(folder)}
        return record_submission(folder, certificate, args.reference)


if __name__ == "__main__":
    try:
        print(json.dumps(main(), ensure_ascii=False, indent=2))
    except (ValueError, OSError, KeyError, TypeError) as exc:
        sys.exit(f"BLOCKED: {exc}")

