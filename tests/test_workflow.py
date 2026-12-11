from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

import workflow
from shared import digest, lock, read_json, write_json


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.task = self.root / "task"
        self.chat_id = str(uuid4())
        directory = self.root / ".codex" / "sessions" / "2026/12/08"
        directory.mkdir(parents=True)
        self.rollout = directory / f"rollout-test-{self.chat_id}.jsonl"
        self._append({"type": "session_meta", "payload": {"id": self.chat_id}})
        self.clock = datetime(2026, 12, 8, tzinfo=timezone.utc)
        for replacement in (
            patch("approval_source.Path.home", return_value=self.root),
            patch.dict("os.environ", {"CODEX_SESSION_ID": self.chat_id}),
            patch("workflow._now", side_effect=self._tick),
        ):
            replacement.start()
            self.addCleanup(replacement.stop)

    def _tick(self):
        self.clock += timedelta(seconds=1)
        return self.clock.isoformat()

    def _append(self, *records):
        with self.rollout.open("a", encoding="utf-8") as stream:
            for record in records:
                stream.write(json.dumps(record, ensure_ascii=False) + "\n")

    def reply(self, quote, *, origin="user"):
        turn_id, item_id = str(uuid4()), str(uuid4())
        self._append(
            {"type": "response_item", "payload": {
                "type": "message", "role": "user", "content": [{"type": "input_text", "text": quote}],
                "internal_chat_message_metadata_passthrough": {
                    "turn_id": turn_id,
                    "content_item_kinds": ["user.text"],
                    "content_item_metadata": [{"provenance": {"type": origin}}],
                },
            }},
            {"type": "event_msg", "timestamp": self._tick(), "payload": {
                "type": "item_completed", "thread_id": self.chat_id, "turn_id": turn_id,
                "item": {"type": "UserMessage", "id": item_id, "content": [{"type": "text", "text": quote}]},
            }},
        )
        return quote

    def cli(self, command, *args):
        output = io.StringIO()
        with redirect_stdout(output):
            workflow.main([command, str(self.task), *args])
        return json.loads(output.getvalue())

    def init(self, *, other_state=False, single=False, manifest=None):
        if manifest is None:
            pages = [{"id": "课程", "base": "B1", "screens": ["B1"]}]
            copy = {"B1": {"copy": ["开始学习"], "protected": ["保留顶栏"]}}
            if not single:
                pages[0]["screens"].append("B2")
                pages.append({"id": "练习", "base": "C1", "screens": ["C1"]})
                copy.update(B2={"copy": ["学习完成"]}, C1={"copy": []})
            if other_state:
                pages[1]["screens"].append("C2")
                copy["C2"] = {"copy": ["查看练习结果"]}
            manifest = {"prd": "已核对的需求稿", "pages": pages, "screens": copy}
        checklist = self.root / "plan.json"
        checklist.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
        return self.cli("init", "--family", "课后练习", "--manifest", str(checklist))

    def amend(self, manifest):
        updated = self.root / "updated.json"
        updated.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
        return self.cli("amend", "--manifest", str(updated), "--reference", "原需求最新批注")

    def decision(self, action, quote, *args):
        return self.cli("decide", action, "--quote", quote, *args)

    def show(self, kind, *runs):
        args = [item for run_id in runs for item in ("--run", run_id)]
        return self.cli("present", kind, "--reference", "已把本版成图发给用户", *args)

    def accept(self, kind, page, screen, run_id, *, image=None, context=None):
        if image is None:
            image = self.task / f"{run_id}.png"
            image.write_bytes(run_id.encode("utf-8"))
        with lock(self.task):
            if context is None:
                context = workflow.authorize(self.task, kind, page, screen)
            return workflow.accept(self.task, kind, page, screen, run_id, image, digest(image), context)

    def explore(self, action, quote, *args):
        return self.decision(action, quote, "--page", "课程", *args)

    def test_manifest_requires_exact_unique_screen_copy_and_base(self):
        self.assertEqual(self.init()["type"], "lihua-ui-v7")
        with self.assertRaisesRegex(ValueError, "Already initialized"):
            self.init()
        for pages, screens, error in (
            ([{"id": "课程", "base": "B1", "screens": ["B2"]}], {}, "include its base"),
            ([{"id": "课程", "base": "B1", "screens": ["B1", "B1"]}], {}, "must be unique"),
            ([{"id": "课程", "base": "B1", "screens": ["B1"]}], {"B1": {}}, "copy"),
            ([{"id": "课程", "base": "B1", "screens": ["B1"]}], {"B1": {"copy": []}, "B2": {}}, "exactly cover"),
        ):
            self.task = self.root / str(uuid4())
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                self.init(manifest={"pages": pages, "screens": screens})

    def test_production_and_separate_sample_and_state_decisions(self):
        state = self.init(other_state=True)
        self.assertEqual([page["base"] for page in state["pages"]], ["B1", "C1"])
        self.assertEqual(workflow.current_images(self.task), [])
        self.assertIsNone(workflow.authorize(self.task, "base", "课程", "B1")["base"])
        with self.assertRaisesRegex(ValueError, "before producing"):
            workflow.authorize(self.task, "state", "课程", "B2")
        base = self.accept("base", "课程", "B1", "course-base")
        self.accept("base", "练习", "C1", "exercise-base")
        approval = self.reply("课程样板可以，按它做课程完成。")
        with self.assertRaisesRegex(ValueError, "Present reviewed run"):
            self.decision("confirm-sample", approval, "--run", "course-base")
        self.show("sample", "course-base")
        with self.assertRaisesRegex(ValueError, "predates"):
            self.decision("confirm-sample", approval, "--run", "course-base")
        reply = self.reply("这版课程样板可以，也可以继续做课程完成状态。")
        self.decision("confirm-sample", reply, "--run", "course-base")
        with self.assertRaisesRegex(ValueError, "No production permission"):
            workflow.authorize(self.task, "state", "课程", "B2")
        with self.assertRaisesRegex(ValueError, "no listed sample"):
            self.decision("authorize-states", reply, "--run", "course-base", "--screen", "B2", "--screen", "C2")
        self.decision("authorize-states", reply, "--run", "course-base", "--screen", "B2")
        context = workflow.authorize(self.task, "state", "课程", "B2")
        self.assertEqual(context["base"], base["image"])
        self.assertEqual(context["copy"], ["学习完成"])
        self.assertIsNone(context["direction"])
        self.accept("state", "课程", "B2", "course-done")
        self.show("sample", "exercise-base")
        permission_only = self.reply("可以先把练习完成状态出出来看。")
        self.decision("authorize-states", permission_only, "--run", "exercise-base", "--screen", "C2")
        self.accept("state", "练习", "C2", "exercise-done")
        status = self.cli("status")
        self.assertTrue(status["delivery_ready"])
        self.assertIsNone(status["pages"][1]["sample_decision"])
        self.assertEqual([item["screen"] for item in workflow.deliverables(self.task)],
                         ["B1", "B2", "C1", "C2"])

    def test_upfront_permission_keeps_scope_and_does_not_need_sample_presentation(self):
        early = self.reply("课程和练习这套都做完再发我看，包含它们的完成状态。")
        self.init(other_state=True)
        self.decision("authorize-production", early, "--all-states")
        with self.assertRaisesRegex(ValueError, "before producing"):
            workflow.authorize(self.task, "state", "课程", "B2")
        self.accept("base", "课程", "B1", "course-base")
        self.accept("state", "课程", "B2", "course-done")
        with self.assertRaisesRegex(ValueError, "Missing reviewed base image for 练习"):
            workflow.deliverables(self.task)
        self.accept("base", "练习", "C1", "exercise-base")
        self.accept("state", "练习", "C2", "exercise-done")
        self.assertEqual(len(workflow.deliverables(self.task)), 4)
        self.assertEqual(self.cli("status")["production_progress"]["displayed"], 0)
        with self.assertRaisesRegex(ValueError, "already used"):
            self.decision("authorize-production", early, "--screen", "B2")

    def test_exploration_requires_all_reviewed_and_shown_target(self):
        self.init()
        self.decision("authorize-production", self.reply("学习完成也直接做。"), "--all-states")
        self.accept("base", "课程", "B1", "course-base")
        self.accept("base", "练习", "C1", "exercise-base")
        self.show("screens", "course-base")
        self.assertEqual(self.show("b", "course-base")["kind"], "screens")
        self.accept("base", "课程", "B1", "course-base-v2")
        self.show("screens", "course-base-v2")
        args = ("--run", "course-base-v2", "--brief", "给课程页探索另一种阅读顺序")
        early = self.reply("课程这一页先选出来做些方向。")
        for action in ("explore-page", "open-a"):
            with self.subTest(action=action), self.assertRaisesRegex(ValueError, r"every planned screen.*2/3"):
                self.explore(action, early, *args)
        status = self.cli("status")
        self.assertEqual(status["production_progress"]["reviewed"], 2)
        self.assertEqual(status["production_progress"]["displayed"], 1)
        self.assertFalse(status["production_progress"]["all_reviewed"])
        self.assertFalse(status["pages"][0]["exploration_available"])
        self.accept("state", "课程", "B2", "course-done")
        status = self.cli("status")
        self.assertEqual(status["production_progress"]["reviewed"], 3)
        self.assertTrue(status["production_progress"]["all_reviewed"])
        self.assertTrue(status["pages"][0]["exploration_available"])
        self.assertFalse(status["pages"][1]["exploration_available"])
        with self.assertRaisesRegex(ValueError, "predates completion"):
            self.explore("explore-page", early, *args)
        with self.assertRaisesRegex(ValueError, "Present reviewed run"):
            self.decision("explore-page", self.reply("练习页看新的方向。"), "--page", "练习",
                          "--run", "exercise-base", "--brief", "探索新方向")
        with self.assertRaisesRegex(ValueError, "No verified user event"):
            self.explore("explore-page", self.reply("课程再做探索。", origin="assistant"), *args)
        request = self.reply("课程这一页单独做些方向给我看。")
        result = self.explore("explore-page", request, *args)
        self.assertEqual(self.explore("explore-page", request, *args), result)
        candidate = workflow.authorize(self.task, "candidate", "课程", "课程方案01")
        self.assertEqual(candidate["copy"], ["开始学习"])
        self.assertEqual(candidate["brief"], "给课程页探索另一种阅读顺序")
        with self.assertRaisesRegex(ValueError, "No open page exploration"):
            workflow.authorize(self.task, "candidate", "练习", "练习方案01")

    def test_selected_design_only_invalidates_the_target_page(self):
        self.init(other_state=True)
        early = self.reply("整套所有状态先出，我最后看。")
        self.decision("authorize-production", early, "--all-states")
        base = self.accept("base", "课程", "B1", "course-base")
        old_state = self.accept("state", "课程", "B2", "course-done")
        self.accept("base", "练习", "C1", "exercise-base")
        other_page_state = self.accept("state", "练习", "C2", "exercise-done")
        self.show("screens", "course-done")
        self.explore("explore-page", self.reply("只给课程试试另一种方向。"),
                     "--run", "course-done", "--brief", "以当前步骤分组")
        preview = self.accept("preview", "课程", "P-1", "preview-1")
        self.show("preview", "preview-1")
        candidate = self.accept("candidate", "课程", "A-1", "course-alt")
        self.assertEqual(candidate["context"]["base"], base["image"])
        self.assertEqual(len(workflow.current_images(self.task)), 4)
        with self.assertRaisesRegex(ValueError, "unfinished page exploration"):
            workflow.deliverables(self.task)
        with self.assertRaisesRegex(ValueError, "not a reviewed candidate"):
            self.explore("select-design", self.reply("选示意图。"), "--run", preview["run_id"])
        early = self.reply("还没收到就选另一种。")
        with self.assertRaisesRegex(ValueError, "Present reviewed run"):
            self.explore("select-design", early, "--run", candidate["run_id"])
        self.show("candidate", candidate["run_id"])
        with self.assertRaisesRegex(ValueError, "predates this decision's displayed version"):
            self.explore("select-design", early, "--run", candidate["run_id"])
        picked = self.reply("用课程的方向一，练习沿用。")
        selection = self.explore("select-design", picked, "--run", candidate["run_id"])
        self.assertEqual(self.explore("select-design", picked, "--run", candidate["run_id"]), selection)
        self.assertEqual(workflow.current_images(self.task)[0]["run_id"], "course-base")
        with self.assertRaisesRegex(ValueError, "waiting for the base image"):
            workflow.deliverables(self.task)
        context = workflow.authorize(self.task, "base", "课程", "B1")
        self.assertEqual(context["direction"], candidate["image"])
        self.accept("base", "课程", "B1", "course-base-v2", context=context)
        with self.assertRaisesRegex(ValueError, "B2 must be refreshed"):
            workflow.deliverables(self.task)
        self.assertEqual([item["run_id"] for item in workflow.current_images(self.task)],
                         ["course-base-v2", "exercise-base", other_page_state["run_id"]])
        status = self.cli("status")
        self.assertEqual(status["pages"][0]["screens"][1]["status"], "stale")
        self.assertIsNone(status["pages"][0]["sample_decision"])
        self.assertFalse(status["production_progress"]["all_reviewed"])
        self.accept("state", "课程", "B2", "course-done-v2")
        final = workflow.deliverables(self.task)
        self.assertEqual([item["run_id"] for item in final],
                         ["course-base-v2", "course-done-v2", "exercise-base", "exercise-done"])
        self.assertTrue(Path(old_state["image"]).is_file())
        data = read_json(self.task / "workflow.json")
        self.assertEqual(data["explorations"]["课程"][0]["status"], "applied")
        self.assertEqual(data["runs"]["course-alt"]["kind"], "candidate")

    def test_single_screen_may_keep_current_after_selecting_design(self):
        self.init(single=True)
        base = self.accept("base", "课程", "B1", "base")
        self.show("sample", "base")
        self.explore("explore-page", self.reply("这一页也给我一个方向。"), "--run", "base", "--brief", "把主要操作放在底部")
        self.accept("candidate", "课程", "B1", "option")
        self.show("candidate", "option")
        self.explore("select-design", self.reply("我选方案一。"), "--run", "option")
        started = workflow.authorize(self.task, "base", "课程", "B1")
        self.explore("keep-current", self.reply("还是保留原来的课程图。"))
        self.assertEqual(workflow.deliverables(self.task)[0]["image"], base["image"])
        with self.assertRaisesRegex(ValueError, "Stale rendering context"):
            self.accept("base", "课程", "B1", "option-as-base", context=started)
        self.assertTrue(Path(self.task / "option.png").is_file())

    def test_rejected_sample_blocks_shipping_but_keeps_reviewed_progress(self):
        self.init(single=True)
        self.accept("base", "课程", "B1", "base")
        self.show("sample", "base")
        self.decision("reject-sample", self.reply("这版课程样板先不要交付。"), "--run", "base")
        with self.assertRaisesRegex(ValueError, "was rejected"):
            workflow.deliverables(self.task)
        status = self.cli("status")
        self.assertEqual(status["production_progress"]["reviewed"], 1)
        self.assertTrue(status["production_progress"]["all_reviewed"])
        self.assertFalse(status["delivery_ready"])

    def test_rejected_target_can_explore_after_all_screens_are_reviewed(self):
        self.init(manifest={
            "pages": [{"id": "课程", "base": "B1", "screens": ["B1"]},
                      {"id": "练习", "base": "C1", "screens": ["C1", "C2"]}],
            "screens": {"B1": {"copy": []}, "C1": {"copy": []}, "C2": {"copy": []}},
        })
        self.decision("authorize-production", self.reply("练习的两个状态直接做。"), "--screen", "C2")
        self.accept("base", "课程", "B1", "course-base")
        self.accept("base", "练习", "C1", "exercise-base")
        self.accept("state", "练习", "C2", "exercise-done")
        self.show("sample", "course-base")
        self.decision("reject-sample", self.reply("这张课程样板先不要。"), "--run", "course-base")
        status = self.cli("status")
        self.assertEqual(status["production_progress"]["reviewed"], 3)
        self.assertTrue(status["production_progress"]["all_reviewed"])
        self.assertFalse(status["delivery_ready"])
        self.assertTrue(status["pages"][0]["exploration_available"])
        self.explore("explore-page", self.reply("给课程试个方向。"),
                     "--run", "course-base", "--brief", "优化课程阅读顺序")
        self.assertEqual(self.cli("next")["next_action"], "generate_or_record_exploration")

    def test_legacy_exploration_can_resume_without_reopening_under_the_new_gate(self):
        self.init()
        self.decision("authorize-production", self.reply("课程完成直接做。"), "--all-states")
        self.accept("base", "课程", "B1", "course")
        self.accept("state", "课程", "B2", "course-done")
        self.accept("base", "练习", "C1", "practice")
        self.show("screens", "course")
        original_quote = self.reply("按原流程给课程页打开 A。")
        args = ("--run", "course", "--brief", "按阅读顺序重排")
        opening = self.explore("explore-page", original_quote, *args)
        context = workflow.authorize(self.task, "candidate", "课程", "旧候选")
        option = self.accept("candidate", "课程", "旧候选", "option", context=context)
        presentation = self.show("candidate", "option")

        path = self.task / "workflow.json"
        legacy = read_json(path)
        legacy["runs"].pop(legacy["current"].pop("C1"))
        legacy["runs"]["option"]["kind"] = "a"
        legacy["presentations"][0]["kind"] = "b"
        legacy["presentations"][1]["kind"] = "a"
        legacy["decisions"][-1]["action"] = "open-a"
        legacy["explorations"]["课程"][0]["opened_by"]["action"] = "open-a"
        write_json(path, legacy)
        frozen = path.read_bytes()
        journal = self.task / "runs" / "pending-option" / "run.json"
        write_json(journal, {"id": "pending-option", "kind": "a", "page": "课程", "screen": "旧候选二",
                             "status": "started", "context": context})
        journal_before = journal.read_bytes()
        status = self.cli("status")
        self.assertEqual(path.read_bytes(), frozen)
        self.assertEqual(journal.read_bytes(), journal_before)
        self.assertEqual(status["screens"]["旧候选二"]["attempts"][0]["kind"], "candidate")
        self.assertFalse(status["production_progress"]["all_reviewed"])
        self.assertEqual(status["pages"][0]["exploration"]["opened_by"], opening)
        self.assertEqual(status["pages"][0]["exploration"]["candidates"][0]["kind"], "candidate")
        self.assertEqual(status["pages"][0]["base_presentations"][0]["kind"], "screens")
        self.assertEqual(status["pages"][0]["exploration"]["opened_by"]["quote"], original_quote)
        self.assertEqual(workflow.authorize(self.task, "a", "课程", "旧候选"), context)
        self.assertEqual(self.accept("a", "课程", "旧候选", "option", image=Path(option["image"]), context=context),
                         option)
        self.assertEqual(self.explore("open-a", original_quote, *args), opening)
        picked = self.explore("choose-a", self.reply("原来给我的课程方案就用这版。"), "--run", "option")
        self.assertEqual(picked["action"], "select-design")
        self.assertEqual(read_json(path)["presentations"][-1], presentation)
        self.assertEqual(workflow.authorize(self.task, "base", "课程", "B1")["direction"], option["image"])
        self.explore("keep-b", self.reply("还是沿用原来的课程成图。"))
        self.assertEqual(read_json(path)["explorations"]["课程"][0]["status"], "kept-current")
        self.assertNotIn("旧候选二", self.cli("status")["screens"])
        with self.assertRaisesRegex(ValueError, r"every planned screen.*2/3"):
            self.explore("open-a", self.reply("再给课程开一个新探索。"), *args)

    def test_normal_state_permission_is_tied_to_the_shown_base_version(self):
        self.init(other_state=True)
        self.accept("base", "课程", "B1", "course-base")
        self.accept("base", "练习", "C1", "exercise-base")
        self.show("sample", "course-base", "exercise-base")
        reply = self.reply("同意延展当前这两个样板各自的完成状态。")
        self.decision("authorize-states", reply, "--run", "course-base", "--run", "exercise-base",
                      "--screen", "B2", "--screen", "C2")
        self.accept("state", "课程", "B2", "course-done")
        self.accept("state", "练习", "C2", "exercise-done")
        self.accept("base", "课程", "B1", "course-base-v2")
        with self.assertRaisesRegex(ValueError, "No production permission for B2"):
            workflow.authorize(self.task, "state", "课程", "B2")
        self.assertEqual(workflow.authorize(self.task, "state", "练习", "C2")["base_run"], "exercise-base")
        self.show("sample", "course-base-v2")
        self.decision("authorize-states", self.reply("课程按新样板做学习完成。"),
                      "--run", "course-base-v2", "--screen", "B2")
        self.accept("state", "课程", "B2", "course-done-v2")
        self.assertEqual(len(workflow.deliverables(self.task)), 4)

    def test_amend_changes_only_affected_screens_and_keeps_historical_base_for_editing(self):
        self.init(other_state=True)
        self.decision("authorize-production", self.reply("目前列出的状态都直接做完。"), "--all-states")
        base = self.accept("base", "课程", "B1", "course-base")
        state = self.accept("state", "课程", "B2", "course-done")
        self.accept("base", "练习", "C1", "exercise-base")
        self.accept("state", "练习", "C2", "exercise-done")
        started = workflow.authorize(self.task, "state", "课程", "B2")
        plan = read_json(self.task / "workflow.json")
        plan["pages"][0]["screens"].append("B3")
        plan["screens"]["B2"]["copy"] = ["本次学习已完成"]
        plan["screens"]["B3"] = {"copy": ["再练一遍"]}
        update = self.amend(plan)
        self.assertEqual(list(update["changed"]), ["B2"])
        self.assertEqual(update["added"], ["B3"])
        self.assertEqual(update["invalidated"]["B2"]["run_id"], state["run_id"])
        self.assertEqual([item["run_id"] for item in workflow.current_images(self.task)],
                         ["course-base", "exercise-base", "exercise-done"])
        with self.assertRaisesRegex(ValueError, "No production permission for B3"):
            workflow.authorize(self.task, "state", "课程", "B3")
        with self.assertRaisesRegex(ValueError, "Stale rendering context"):
            self.accept("state", "课程", "B2", "old-copy", context=started)
        self.accept("state", "课程", "B2", "new-copy")
        plan["screens"]["B1"]["copy"].append("课程总览")
        update = self.amend(plan)
        self.assertEqual(set(update["invalidated"]), {"B1", "B2"})
        revised = workflow.authorize(self.task, "base", "课程", "B1")
        self.assertIsNone(revised["base"])
        self.assertEqual((revised["source"], revised["source_sha256"], revised["source_run"]),
                         (base["image"], base["sha256"], base["run_id"]))
        self.assertEqual([item["run_id"] for item in workflow.current_images(self.task)],
                         ["exercise-base", "exercise-done"])
        self.assertTrue(Path(state["image"]).exists())
        replacement = self.root / "other-screen.png"
        replacement.write_bytes(b"requested replacement baseline")
        plan["screens"]["B1"]["source"] = str(replacement)
        self.amend(plan)
        revised = workflow.authorize(self.task, "base", "课程", "B1")
        self.assertEqual(revised["source"], str(replacement.resolve()))
        self.assertIsNone(revised["source_run"])

    def test_copy_amendment_before_new_base_retains_selected_design(self):
        self.init(single=True)
        base = self.accept("base", "课程", "B1", "base")
        self.show("screens", "base")
        self.explore("explore-page", self.reply("这页给我看个方向。"), "--run", "base", "--brief", "突出主要任务")
        option = self.accept("candidate", "课程", "A-1", "option")
        self.show("candidate", "option")
        self.explore("select-design", self.reply("选这一版。"), "--run", "option")
        plan = read_json(self.task / "workflow.json")
        plan["screens"]["B1"]["copy"] = ["接着学习"]
        self.amend(plan)
        context = workflow.authorize(self.task, "base", "课程", "B1")
        self.assertEqual(context["copy"], ["接着学习"])
        self.assertEqual(context["direction"], option["image"])
        self.assertEqual(context["source"], base["image"])
        self.accept("base", "课程", "B1", "selected-b")
        self.assertEqual(workflow.deliverables(self.task)[0]["run_id"], "selected-b")

    def test_resume_tracks_active_chat_without_retargeting_historical_decision(self):
        initial_chat = self.chat_id
        self.init(other_state=True)
        self.decision("authorize-production", self.reply("课程完成可以先做。"), "--screen", "B2")
        self.chat_id = str(uuid4())
        self.rollout = self.rollout.parent / f"rollout-test-{self.chat_id}.jsonl"
        self._append({"type": "session_meta", "payload": {"id": self.chat_id}})
        with patch.dict("os.environ", {"CODEX_SESSION_ID": self.chat_id}):
            self.cli("resume", "--quote", self.reply("继续之前的课后练习任务。"))
        self.decision("authorize-production", self.reply("这个任务的练习完成也先做。"), "--screen", "C2")
        self.accept("base", "课程", "B1", "course-base")
        self.accept("base", "练习", "C1", "exercise-base")
        self.accept("state", "课程", "B2", "course-done")
        self.accept("state", "练习", "C2", "exercise-done")
        self.assertEqual(len(workflow.deliverables(self.task)), 4)
        state = read_json(self.task / "workflow.json")
        self.assertEqual(state["approval_binding"]["chat_id"], initial_chat)
        self.assertEqual(state["active_chat"], self.chat_id)
        self.assertEqual([entry["event"]["chat_id"] for entry in state["decisions"]],
                         [initial_chat, self.chat_id])

    def test_source_current_context_and_stale_acceptance(self):
        source = self.root / "old.png"
        source.write_bytes(b"actual old screen")
        self.init(manifest={"pages": [{"id": "课程", "base": "B1", "screens": ["B1"]}],
                            "screens": {"B1": {"copy": [], "source": str(source)}}})
        first = workflow.authorize(self.task, "base", "课程", "B1")
        self.assertEqual(first["source"], str(source.resolve()))
        base = self.accept("base", "课程", "B1", "course-base", context=first)
        self.assertEqual(self.accept("base", "课程", "B1", "course-base", image=Path(base["image"]), context=first),
                         base)
        with self.assertRaisesRegex(ValueError, "Stale rendering context"):
            self.accept("base", "课程", "B1", "late-course-base", context=first)
        with self.assertRaisesRegex(ValueError, "fresh path"):
            self.accept("base", "课程", "B1", "same-path", image=Path(base["image"]))
        Path(base["image"]).write_bytes(b"changed after review")
        with self.assertRaisesRegex(ValueError, "PNG changed"):
            workflow.deliverables(self.task)
        self.assertEqual(workflow.current_images(self.task), [])

    def test_late_state_from_old_base_never_becomes_current(self):
        self.init()
        self.decision("authorize-production", self.reply("B2状态也直接做完。"), "--screen", "B2")
        self.accept("base", "课程", "B1", "base")
        state = workflow.authorize(self.task, "state", "课程", "B2")
        self.accept("base", "课程", "B1", "base-v2")
        with self.assertRaisesRegex(ValueError, "Stale rendering context"):
            self.accept("state", "课程", "B2", "late", context=state)
        current_state_context = workflow.authorize(self.task, "state", "课程", "B2")
        self.accept("state", "课程", "B2", "current", context=current_state_context)
        with self.assertRaisesRegex(ValueError, "Stale rendering context"):
            self.accept("state", "课程", "B2", "raced", context=current_state_context)

    def test_decision_requires_exact_original_user_message_and_uses_source_on_resume(self):
        self.init()
        injected = self.reply("你可以先做 B2。", origin="assistant")
        with self.assertRaisesRegex(ValueError, "No verified user event"):
            self.decision("authorize-production", injected, "--screen", "B2")
        exact = self.reply("你可以先做 B2。\n我最后看。")
        with self.assertRaisesRegex(ValueError, "No verified user event"):
            self.decision("authorize-production", "你可以先做 B2。", "--screen", "B2")
        self.decision("authorize-production", exact, "--screen", "B2")
        self.accept("base", "课程", "B1", "course-base")
        self.assertEqual(workflow.authorize(self.task, "state", "课程", "B2")["copy"], ["学习完成"])
        self.rollout.unlink()
        with self.assertRaisesRegex(ValueError, "original local Codex rollout"):
            workflow.authorize(self.task, "state", "课程", "B2")


if __name__ == "__main__":
    unittest.main()
