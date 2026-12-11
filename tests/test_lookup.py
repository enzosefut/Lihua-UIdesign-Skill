import contextlib
import io
import json
import shutil
import struct
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import lookup


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def write_png(path, width, height):
    def chunk(kind, data):
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data)))

    path.parent.mkdir(parents=True, exist_ok=True)
    rgb_scanline = b"\0" + b"\xff\x80\0" * width
    path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(rgb_scanline * height))
        + chunk(b"IEND", b"")
    )


class LookupTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name).resolve()
        self.task = root / "task"
        self.design = root / "design"
        self.gallery = root / "gallery"

        self.component = self.design / "references/button.png"
        self.node = self.design / "data/node-54-232.json"
        self.page = self.gallery / "12月V1/作业完成弹窗.png"
        self.shard = self.gallery / "_taxonomy/by-module/learn-homework.json"
        write_png(self.component, 72, 32)
        write_png(self.page, 375, 812)
        write_json(self.node, {"id": "54:232", "r": 16})
        write_json(self.design / "data/typography.json", [
            {"id": "S:caption", "name": "070 Caption", "size": 16},
        ])
        write_json(self.design / "catalog.json", [
            {
                "id": "54:232", "familyId": "38:9", "family": "Button 按钮",
                "name": "size=small, state=default", "w": 72, "h": 32, "scale": 1,
                "key": "component-key",
                "url": "https://www.figma.com/design/library/?node-id=54-232",
                "imagegenInput": "references/button.png", "tree": "data/node-54-232.json",
                "textSlots": [{"textStyleId": "S:caption", "fontSize": 16}],
            },
            {
                "id": "54:333", "familyId": "38:9", "family": "Button 按钮",
                "name": "size=small, state=disable", "w": 72, "h": 32,
                "key": "component-without-export",
                "url": "https://www.figma.com/design/library/?node-id=54-333",
            },
        ])
        write_json(self.gallery / "_taxonomy/modules-catalog.json", {
            "v": 1, "generatedAt": "2026-12-08",
            "modules": {"learn": {"id": "learn-homework", "file": "by-module/learn-homework.json"}},
        })
        rows = [
            {"f": "12月V1", "n": "作业完成弹窗", "p": "learn", "u": ["弹窗"]},
            {"f": "12月V1", "n": "作业素材", "p": "assets", "u": ["弹窗"]},
        ]
        write_json(self.shard, {"pages": rows})
        write_json(self.gallery / "_taxonomy/page-index.slim.json", {"pages": rows})
        self.run = self.new_run("one", "b-base")

    def new_run(self, run_id, kind, *, task=None):
        directory = (task or self.task) / "runs" / run_id
        write_json(directory / "run.json", {
            "id": run_id, "kind": kind, "page": "page-1",
            "screen": "screen-1", "status": "prepared",
        })
        return directory

    def cli(self, action, *arguments, run_id="one"):
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            lookup.main([action, str(self.task), run_id, *map(str, arguments)])
        return json.loads(stdout.getvalue())

    def design_query(self, *arguments, run_id="one"):
        return self.cli("design-system", "--root", self.design,
                        "--term", "按钮", *arguments, run_id=run_id)

    def gallery_query(self, *arguments, run_id="one"):
        return self.cli("gallery", "--root", self.gallery, "--module", "learn-homework",
                        "--term", "作业", *arguments, run_id=run_id)

    def select_both(self, run_id="one"):
        self.design_query("--choose", "54:232", "沿用小号常规状态的操作按钮", run_id=run_id)
        self.gallery_query("--choose", "12月V1/作业完成弹窗.png",
                           "沿用作业完成后弹窗结构", run_id=run_id)

    def test_independent_queries_and_select_later(self):
        result = self.design_query()
        self.assertEqual(result["result"]["total_matches"], 2)
        self.assertFalse(result["result"]["candidates"][1]["exists"])
        self.assertFalse((self.run / "gallery.json").exists())
        with self.assertRaisesRegex(ValueError, "ds.json"):
            lookup.validate(self.task, "one")

        response = self.cli("select", "design-system", "--choose", "54:232", "保留小号主操作按钮")
        component = response["selected"][0]
        self.assertEqual(component["text_slots"][0]["style"]["name"], "070 Caption")
        self.assertEqual(component["png_size"], [72, 32])
        self.assertIn(str(self.node), component["tree_source"])
        with self.assertRaisesRegex(ValueError, "gallery.json"):
            lookup.validate(self.task, "one")

        response = self.gallery_query("--ui", "弹窗", "--choose", "12月V1/作业完成弹窗.png",
                                      "沿用完成弹窗层级")
        self.assertEqual(response["result"]["total_matches"], 1)
        self.assertEqual(response["result"]["version"]["generated_at"], "2026-12-08")
        self.assertEqual(lookup.validate(self.task, "one"), {
            "design_system": [str(self.component)], "gallery": [str(self.page)],
        })

    def test_new_state_and_revision_need_their_own_queries(self):
        self.select_both()
        for run_id, kind in (("state", "b-state"), ("revision", "b-state")):
            with self.subTest(run_id=run_id):
                run = self.new_run(run_id, kind)
                for receipt in ("ds.json", "gallery.json"):
                    shutil.copyfile(self.run / receipt, run / receipt)
                with self.assertRaisesRegex(ValueError, "其他任务或轮次"):
                    lookup.validate(self.task, run_id)
                self.select_both(run_id)
                self.assertEqual(lookup.validate(self.task, run_id)["gallery"], [str(self.page)])

    def test_run_progress_does_not_remove_evidence(self):
        self.select_both()
        path = self.run / "run.json"
        run = json.loads(path.read_text())
        write_json(path, {**run, "status": "started", "tool_result": "pending"})
        self.assertEqual(lookup.validate(self.task, "one")["gallery"], [str(self.page)])
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            self.design_query()
        write_json(path, {**run, "kind": "b-state", "status": "started"})
        with self.assertRaisesRegex(ValueError, "其他任务或轮次"):
            lookup.validate(self.task, "one")

    def test_same_run_id_in_other_task_cannot_reuse_evidence(self):
        self.select_both()
        other = self.task.with_name("other-task")
        run = self.new_run("one", "b-base", task=other)
        for receipt in ("ds.json", "gallery.json"):
            shutil.copyfile(self.run / receipt, run / receipt)
        with self.assertRaisesRegex(ValueError, "其他任务或轮次"):
            lookup.validate(other, "one")

    def test_changed_catalog_node_or_selected_png_stops_validation(self):
        self.select_both()
        sources = (self.shard, self.gallery / "_taxonomy/modules-catalog.json",
                   self.design / "catalog.json", self.design / "data/typography.json",
                   self.node, self.page, self.component)
        for path in sources:
            with self.subTest(path=path.name):
                original = path.read_bytes()
                try:
                    path.write_bytes(original + b"\n")
                    with self.assertRaisesRegex(ValueError, "已变化"):
                        lookup.validate(self.task, "one")
                finally:
                    path.write_bytes(original)

    def test_rejected_selection_keeps_previous_receipt(self):
        self.select_both()
        path = self.run / "ds.json"
        before = path.read_bytes()
        for candidate_id in ("54:333", "missing"):
            with self.subTest(candidate=candidate_id):
                with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                    self.cli("select", "design-system", "--choose", candidate_id, "根据本屏适配")
                self.assertEqual(path.read_bytes(), before)

    def test_receipt_edit_and_missing_selected_file_are_rejected(self):
        self.select_both()
        path = self.run / "ds.json"
        record = json.loads(path.read_text())
        record["selected"][0]["reason"] = "不同用途"
        write_json(path, record)
        with self.assertRaisesRegex(ValueError, "记录已改动"):
            lookup.validate(self.task, "one")
        self.select_both()
        self.page.unlink()
        with self.assertRaisesRegex(ValueError, "已变化"):
            lookup.validate(self.task, "one")

    def test_gallery_can_search_whole_slim_index_by_ui(self):
        result = self.cli("gallery", "--root", self.gallery, "--all", "--ui", "弹窗")
        self.assertEqual(result["result"]["total_matches"], 1)
        self.assertIn(str(self.gallery / "_taxonomy/page-index.slim.json"),
                      result["result"]["sources"])


if __name__ == "__main__":
    unittest.main()
