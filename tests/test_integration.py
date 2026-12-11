"""Exercise the Lihua UI design workflow, two live fixture indexes, per-image gates and package."""
import contextlib
from datetime import datetime, timezone
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import delivery
import image_actions as images
import lookup
import workflow
from shared import digest, read_json, write_json
from test_lookup import write_png


class ProductionFlowTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.task = self.root / "task"
        self.task.mkdir()
        self.chat = str(uuid4())
        env = patch.dict(os.environ, {"HOME": str(self.root), "CODEX_SESSION_ID": self.chat,
                                     "CODEX_THREAD_ID": self.chat})
        env.start()
        self.addCleanup(env.stop)
        chats = self.root / ".codex/sessions/2026/12/08"
        chats.mkdir(parents=True)
        self.rollout = chats / f"rollout-fixture-{self.chat}.jsonl"
        self.log({"type": "session_meta", "payload": {"id": self.chat}})
        self.ds, self.gallery = self.root / "design", self.root / "gallery"
        write_png(self.ds / "ref.png", 36, 24)
        write_json(self.ds / "data/typography.json", [])
        write_json(self.ds / "node.json", {"id": "a:1"})
        write_json(self.ds / "catalog.json", [{
            "family": "按钮", "familyId": "x", "name": "默认按钮", "id": "a:1", "key": "demo",
            "url": "https://example.org/component", "tree": "node.json", "imagegenInput": "ref.png",
            "w": 36, "h": 24, "textSlots": []
        }])
        write_png(self.gallery / "V1/朗读.png", 37, 24)
        write_json(self.gallery / "_taxonomy/modules-catalog.json", {"modules": {}})
        write_json(self.gallery / "_taxonomy/page-index.slim.json", {"pages": [{"f": "V1", "n": "朗读"}]})
        self.counter = 0
        manifest = {"pages": [{"id": "read", "base": "r", "screens": ["r", "s"]},
                              {"id": "home", "base": "h", "screens": ["h"]}],
                    "screens": {s: {"copy": [s + "的原文"], "protected": ["返回位置"]} for s in ("r", "h", "s")}}
        workflow.initialize(self.task, "测试", manifest)

    def log(self, obj):
        with self.rollout.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(obj) + "\n")

    def decision(self, action, phrase, *args):
        turn, item = str(uuid4()), str(uuid4())
        self.log({"type": "response_item", "payload": {"type": "message", "role": "user",
                  "content": [{"type": "input_text", "text": phrase}], "internal_chat_message_metadata_passthrough":
                  {"turn_id": turn, "content_item_kinds": ["user.text"], "content_item_metadata":
                  [{"provenance": {"type": "user"}}]}}})
        self.log({"type": "event_msg", "timestamp": datetime.now(timezone.utc).isoformat(), "payload":
                  {"type": "item_completed", "thread_id": self.chat, "turn_id": turn,
                   "item": {"type": "UserMessage", "id": item, "content": [{"type": "text", "text": phrase}]}}})
        with contextlib.redirect_stdout(io.StringIO()):
            workflow.main(["decide", str(self.task), action, *args, "--quote", phrase])

    def shown(self, kind, run):
        with contextlib.redirect_stdout(io.StringIO()):
            workflow.main(["present", str(self.task), kind, "--run", run["id"], "--reference", "fixture-display"])

    def render(self, kind, page, screen):
        self.counter += 1
        run_id = images.open_run(self.task, kind, page, screen)["id"]
        plan = {"task": "看清文稿与操作", "layout": "文稿在上、操作在下", "primary_action": "朗读",
                "typography": "正文两行，标题用较大字号", "preserve": ["返回位置"], "changes": ["更新本屏内容"]}
        with contextlib.redirect_stdout(io.StringIO()):
            lookup.main(["design-system", str(self.task), run_id, "--root", str(self.ds),
                         "--term", "按钮", "--choose", "a:1", "参考按钮真实变体"])
            with self.assertRaises(ValueError):
                images.start(self.task, run_id, plan)
            lookup.main(["gallery", str(self.task), run_id, "--root", str(self.gallery), "--all",
                         "--term", "朗读", "--choose", "V1/朗读.png", "参考朗读页导航"])
        run = images.start(self.task, run_id, plan)
        source = self.root / f"returned-{self.counter}.png"
        size = [40 + self.counter, 32]
        write_png(source, *size)
        receipt = {"tool": "image_gen", "actor": "main",
                   "call_reference": {"chat": self.chat, "call_id": "fixture-" + run_id},
                   "prompt": run["imagegen_args"]["prompt"],
                   "inputs": [{k: v[k] for k in ("path", "sha256")} for v in run["inputs"]],
                   "output": {"path": str(source), "size": size, "sha256": digest(source)}}
        images.finish(self.task, run_id, receipt)
        observed = {"pass": True, "observation": "fixture-only"}
        report = {"reviewer": "main", "image_sha256": digest(source), "call_reference": receipt["call_reference"],
                  "checks": {k: observed for k in images.CHECKS}, "changes": {"更新本屏内容": observed},
                  "protected": {"返回位置": observed}, "issues": []}
        return images.review(self.task, run_id, report)

    def test_compatibility_commands_keep_real_per_run_gates(self):
        def run_command(*args):
            with contextlib.redirect_stdout(io.StringIO()) as log:
                workflow.main([args[0], str(self.task / "workflow.json"), *args[1:]])
            return json.loads(log.getvalue())

        # The old lookup CLI, YAML view, and manual check cannot replace a new run's queries.
        first = run_command("next")
        self.assertEqual(first["stage"], "refine")
        self.assertFalse(first["gate_recorded"])
        self.assertFalse((self.task / "workflow-status.yaml").exists())
        with self.assertRaises(ValueError):
            run_command("check", "refine", "--screen", "r", "--record")
        queued = images.open_run(self.task, "base", "read", "r")
        resumed = run_command("next")
        self.assertEqual(resumed["screens"]["r"]["attempts"][0]["run_id"], queued["id"])
        self.assertEqual(resumed["next_action"], "prepare_run_inputs")
        images.abandon(self.task, queued["id"], "fixture aborted before generation")
        self.render("base", "read", "r")
        check = run_command("check", "refine", "--page", "read", "--screen", "r", "--record")
        self.assertTrue(check["gate_recorded"])
        self.assertEqual(check["fingerprint"], run_command("check", "refine", "--screen", "r",
                                                          "--page", "read")["fingerprint"])
        shown = run_command("complete", "present", "--reference", "fixture displayed")
        self.assertEqual(shown, run_command("complete", "present", "--reference", "fixture displayed"))
        self.assertEqual(run_command("status")["next_action"], run_command("next")["next_action"])
        self.assertIn("step_file:", (self.task / "workflow-status.yaml").read_text())
        with self.assertRaises(ValueError):
            run_command("complete", "deliver", "--reference", "too early")

    def test_complete_production_then_explore_one_page_and_deliver(self):
        self.decision("authorize-production", "这套先全部做好，我再看。", "--all-states")
        with self.assertRaises(ValueError):
            images.open_run(self.task, "candidate", "read", "r")
        read = self.render("base", "read", "r")
        self.shown("screens", read)
        first_preview, partial = delivery.compose(self.task, True)
        self.assertTrue((first_preview / "总画布.html").is_file())
        self.assertEqual(len(partial["screens"]), 1)
        home = self.render("base", "home", "h")
        # Two of three screens are ready; the required state has not been produced yet.
        with self.assertRaises(ValueError):
            self.decision("explore-page", "给朗读页做一个新方案。", "--run", read["id"],
                          "--page", "read", "--brief", "文稿优先")
        state = self.render("state", "read", "s")
        self.assertEqual(state["inputs"][0]["path"], read["image"])
        old, original = delivery.compose(self.task, False)
        self.assertTrue((old / "设计交付.zip").is_file())
        self.decision("explore-page", "朗读页再看一个方向。", "--run", read["id"], "--page", "read", "--brief", "文稿优先")
        with self.assertRaises(ValueError):
            delivery.compose(self.task, False)
        candidate = self.render("candidate", "read", "r")
        self.assertIn(read["image"], [item["path"] for item in candidate["inputs"]])
        self.shown("candidate", candidate)
        self.decision("select-design", "选这个朗读页方案。", "--run", candidate["id"], "--page", "read")
        new_read = self.render("base", "read", "r")
        self.assertIn(candidate["image"], [v["path"] for v in new_read["inputs"]])
        self.assertEqual([v["screen"] for v in workflow.current_images(self.task)], ["r", "h"])
        with self.assertRaises(ValueError):
            delivery.compose(self.task, False)
        new_state = self.render("state", "read", "s")
        self.assertEqual(new_state["inputs"][0]["path"], new_read["image"])
        self.assertEqual([r["screen"] for r in delivery.impact(self.task, candidate["image"])], ["r", "s"])
        final, checked = delivery.compose(self.task, False)
        self.assertNotEqual(checked["version"], original["version"])
        self.assertEqual(read_json(final / "manifest.json")["screens"][-1]["run_id"], home["id"])
        self.assertEqual(original["screens"][-1]["sha256"], checked["screens"][-1]["sha256"])
        delivery.verify_files(final, checked)
        self.assertEqual(delivery.current_delivery(self.task)["stage"], "built")
        with self.assertRaises(ValueError):
            delivery.verify_current(self.task, original["version"])
        final_review = self.root / "final-review.json"
        write_json(final_review, {"version": checked["version"], "result": "pass", "issues": [],
                                  "screens": {s: "fixture-only" for s in ("r", "s", "h")},
                                  "canvas": "fixture canvas opened", "zip": "fixture archive opened"})
        with patch.object(sys, "argv", ["delivery", "verify", str(self.task), checked["version"],
                                         "--review", str(final_review)]):
            self.assertEqual(delivery.main()["status"], "可提交")
        self.assertEqual(delivery.current_delivery(self.task)["stage"], "verified")
        with patch.object(sys, "argv", ["delivery", "submitted", str(self.task), checked["version"],
                                         "--reference", "fixture submission"]):
            self.assertEqual(delivery.main()["status"], "已交付")
        self.assertEqual(delivery.current_delivery(self.task)["stage"], "submitted")
        # A reviewed file still has to refer to the inputs it was actually generated from.
        ref = self.ds / "ref.png"
        content = ref.read_bytes()
        ref.write_bytes(content + b"changed reference")
        with self.assertRaisesRegex(ValueError, "Input changed"):
            delivery.verify_current(self.task, checked["version"])
        ref.write_bytes(content)
        (final / checked["screens"][1]["file"]).write_bytes(b"modified after review")
        with self.assertRaises(ValueError):
            delivery.verify_files(final, checked)
        self.assertIsNone(delivery.current_delivery(self.task))


if __name__ == "__main__":
    unittest.main()

