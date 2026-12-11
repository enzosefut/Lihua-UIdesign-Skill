"""Verify approved scope reduction and retirement of its original versions."""
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import test_workflow
import workflow
from shared import read_json


class AmendmentScopeTest(unittest.TestCase):
    def setUp(self):
        self.case = test_workflow.WorkflowTests("test_exploration_requires_all_reviewed_and_shown_target")
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()
        self.plan = {
            "pages": [{"id": "课程", "base": "B1", "screens": ["B1", "B2", "B3"]},
                      {"id": "练习", "base": "C1", "screens": ["C1"]}],
            "screens": {screen: {"copy": []} for screen in ("B1", "B2", "B3", "C1")},
        }
        self.case.init(manifest=self.plan)

    def amend(self, plan, *args):
        file = self.case.root / "updated.json"
        file.write_text(json.dumps(plan), encoding="utf-8")
        return self.case.cli("amend", "--manifest", str(file), "--reference", "原需求批注", *args)

    def test_remove_state_needs_user_evidence_and_preserves_remaining_state(self):
        case = self.case
        initial = case.reply("课程的两个状态都直接做。")
        case.decision("authorize-production", initial, "--all-states")
        case.accept("base", "课程", "B1", "base")
        removed = case.accept("state", "课程", "B2", "remove-this")
        case.accept("state", "课程", "B3", "keep-this")
        case.accept("base", "练习", "C1", "practice")
        narrowed = {
            "pages": [{"id": "课程", "base": "B1", "screens": ["B1", "B3"]}, self.plan["pages"][1]],
            "screens": {screen: details for screen, details in self.plan["screens"].items() if screen != "B2"},
        }
        with self.assertRaisesRegex(ValueError, "Exact user reply"):
            self.amend(narrowed)
        with self.assertRaisesRegex(ValueError, "No verified user event"):
            self.amend(narrowed, "--quote", case.reply("去掉 B2", origin="assistant"))
        quote = case.reply("这次去掉 B2，保留其他屏。")
        result = self.amend(narrowed, "--quote", quote)
        self.assertEqual(result["removed"], ["B2"])
        self.assertEqual(result["scope_decision"]["quote"], quote)
        self.assertEqual(result["retired"]["B2"]["run_id"], removed["run_id"])
        self.assertTrue(Path(removed["image"]).exists())
        self.assertEqual([item["screen"] for item in workflow.deliverables(case.task)], ["B1", "B3", "C1"])

        self.amend(self.plan)
        self.assertEqual(workflow.scope_revision(case.task, "B2"), 2)
        with self.assertRaisesRegex(ValueError, "No production permission for B2"):
            workflow.authorize(case.task, "state", "课程", "B2")
        with self.assertRaisesRegex(ValueError, "already used"):
            case.decision("authorize-production", initial, "--all-states")
        case.decision("authorize-production", case.reply("重新加入的 B2 可以做。"), "--screen", "B2")
        context = workflow.authorize(case.task, "state", "课程", "B2")
        self.assertEqual(context["scope_revision"], 2)
        self.assertIsNone(context["previous_run"])
        self.assertEqual(context["base_run"], "base")
        self.assertEqual(workflow.authorize(case.task, "state", "课程", "B3")["previous_run"], "keep-this")

    def test_remove_page_retires_open_branch_and_does_not_reuse_base_when_readded(self):
        case = self.case
        case.decision("authorize-production", case.reply("先做 B2 和 B3。"), "--all-states")
        case.accept("base", "课程", "B1", "base")
        case.accept("state", "课程", "B2", "done")
        case.accept("state", "课程", "B3", "other-state")
        case.accept("base", "练习", "C1", "practice")
        case.show("screens", "practice")
        case.decision("explore-page", case.reply("练习页试个方向。"), "--page", "练习", "--run", "practice",
                      "--brief", "调整主要任务的布局")
        narrowed = {"pages": [self.plan["pages"][0]],
                    "screens": {screen: details for screen, details in self.plan["screens"].items() if screen != "C1"}}
        record = self.amend(narrowed, "--quote", case.reply("取消练习整页。"))
        self.assertEqual(record["removed_pages"], ["练习"])
        state = read_json(case.task / "workflow.json")
        self.assertEqual(state["explorations"]["练习"][-1]["status"], "retired")
        self.assertNotIn("C1", state["current"])
        self.assertIn("practice", state["runs"])
        self.amend(self.plan)
        context = workflow.authorize(case.task, "base", "练习", "C1")
        self.assertIsNone(context["base"])
        self.assertIsNone(context["source"])
        self.assertIsNone(context["branch"])
        self.assertEqual(context["scope_revision"], 2)
