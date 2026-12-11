"""Validate the executable route and its display-only projection."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import route_manifest
import test_workflow
import workflow


class RouteManifestTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.manifest = self.root / "workflow.yaml"
        self.original = route_manifest.MANIFEST_PATH.read_text(encoding="utf-8")
        self.steps = self.root / "references" / "steps"
        self.steps.mkdir(parents=True)
        for stage in ("refine", "present", "extend", "explore", "deliver"):
            (self.steps / f"{stage}.md").write_text(f"# {stage}\n", encoding="utf-8")

    def load(self, content=None):
        self.manifest.write_text(content if content is not None else self.original, encoding="utf-8")
        return route_manifest.load_route_manifest(self.manifest)

    def test_production_and_page_exploration_have_separate_routes(self):
        route = self.load()
        self.assertEqual(route.modes, ("production", "page_exploration"))
        self.assertEqual(list(route.stages("production")), ["refine", "present", "extend", "deliver"])
        self.assertEqual(list(route.stages("page_exploration")), ["explore"])
        self.assertEqual(route.stage_for("production", "state_permission"), "extend")
        with self.assertRaisesRegex(ValueError, "unavailable"):
            route.stage_for("production", "exploration_request")

    def test_rejects_missing_conflicting_or_out_of_order_route(self):
        pairs = [
            ("schema_version: 1", "schema_version: true", "unsupported schema_version"),
            ("schema_version: 1", "schema_version: 1\nschema_version: 1", "duplicate key"),
            ("schema_version: 1", "schema_version: [", "invalid value"),
            ("schema_version: 1", "schema_version: 1\nextra: 0", "unknown or unused"),
            ("route.production:", "route.unknown:", "missing route.production"),
            ('route.page_exploration: ["explore"]', 'route.page_exploration: ["refine", "explore"]', "out-of-order stages"),
            ('"extend", "deliver"', '"deliver", "extend"', "out-of-order stages"),
            ('"extend", "deliver"', '"deliver"', "missing"),
            ('"state_permission", "page_state"', '"page_state"', "missing evidence"),
            ('"state_permission", "page_state"', '"page_state", "state_permission"', "out-of-order evidence"),
            ('"exploration_request"', '"state_permission"', "unsupported evidence"),
            ("references/steps/extend.md", "references/steps/present.md", "distinct step files"),
        ]
        for original, replacement, error in pairs:
            with self.subTest(replacement=replacement):
                with self.assertRaisesRegex(ValueError, error):
                    self.load(self.original.replace(original, replacement, 1))

    def test_rejects_missing_config_and_escaping_step_path(self):
        with self.assertRaisesRegex(ValueError, "cannot read"):
            route_manifest.load_route_manifest(self.manifest)
        outside = self.root / "private.md"
        outside.write_text("# Private\n", encoding="utf-8")
        (self.steps / "escape.md").symlink_to(outside)
        for filename in ("references/steps/nonexistent.md", "references/steps/escape.md",
                         "references/steps/../../private.md", str(outside), r"C:\temp\private.md"):
            with self.subTest(filename=filename):
                config = self.original.replace('"references/steps/refine.md"', json.dumps(filename))
                with self.assertRaisesRegex(ValueError, "step.refine"):
                    self.load(config)

    def test_config_controls_the_display_step_and_concrete_authorization(self):
        case = test_workflow.WorkflowTests("test_exploration_requires_all_reviewed_and_shown_target")
        self.addCleanup(case.doCleanups)
        case.setUp()
        case.init(single=True)
        alternate = "references/steps/custom-refine.md"
        (self.root / alternate).write_text("# Alternate refine\n", encoding="utf-8")
        self.load(self.original.replace("references/steps/refine.md", alternate))
        with patch.object(route_manifest, "MANIFEST_PATH", self.manifest):
            self.assertEqual(case.cli("next")["step_file"], alternate)
            workflow.authorize(case.task, "base", "课程", "B1")
            self.manifest.write_text(self.original.replace('"page_base", ', ""), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "missing evidence"):
                workflow.authorize(case.task, "base", "课程", "B1")


class RouteProgressTest(unittest.TestCase):
    def setUp(self):
        self.case = test_workflow.WorkflowTests("test_exploration_requires_all_reviewed_and_shown_target")
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()

    def test_next_has_no_write_and_status_overwrites_only_the_derived_view(self):
        case = self.case
        case.init()
        state = case.task / "workflow.json"
        view = case.task / "workflow-status.yaml"
        before = state.read_bytes()
        self.assertEqual(case.cli("next")["next_action"], "generate_or_record_sample")
        self.assertFalse(view.exists())
        view.write_text('stage: "deliver"\nnext_action: "finished"\n', encoding="utf-8")
        tampered = view.read_bytes()
        self.assertEqual(case.cli("next")["stage"], "refine")
        self.assertEqual(view.read_bytes(), tampered)
        status = case.cli("status")
        self.assertEqual(status["stage"], "refine")
        self.assertIn("production_progress", status)
        self.assertIn("pages", status)
        self.assertIn('stage: "refine"', view.read_text(encoding="utf-8"))
        self.assertEqual(state.read_bytes(), before)

    def test_state_can_advance_before_the_family_and_across_a_wait(self):
        case = self.case
        case.init(other_state=True)
        case.decision("authorize-production", case.reply("练习完成可以先做。"), "--screen", "C2")
        case.accept("base", "课程", "B1", "course")
        case.accept("base", "练习", "C1", "practice")
        next_step = case.cli("next")
        self.assertEqual(next_step["next_action"], "present_sample")
        self.assertIn(("extend", "generate_or_record_extensions", "C2"),
                      [(item["stage"], item["next_action"], item.get("screen")) for item in next_step["available"]])
        case.show("sample", "course")
        next_step = case.cli("next")
        self.assertEqual((next_step["stage"], next_step["screen"]), ("extend", "C2"))
        self.assertIn(("waiting_for_user", "B2"),
                      [(item["status"], item.get("screen")) for item in next_step["available"]])

    def test_exploration_follows_real_page_request_and_resumes_production_after_selection(self):
        case = self.case
        case.init(single=True)
        case.accept("base", "课程", "B1", "base")
        case.show("screens", "base")
        with patch("delivery.current_delivery", return_value=None, create=True):
            before = case.cli("next")
        self.assertEqual((before["stage"], before["next_action"]), ("deliver", "build_delivery"))
        case.explore("explore-page", case.reply("这页再看方向。"), "--run", "base", "--brief", "突出主要任务")
        self.assertEqual(case.cli("next")["next_action"], "generate_or_record_exploration")
        case.accept("candidate", "课程", "A-1", "option")
        self.assertEqual(case.cli("next")["next_action"], "present_exploration")
        case.show("candidate", "option")
        self.assertEqual(case.cli("next")["next_action"], "await_direction_choice")
        case.explore("select-design", case.reply("选已经展示的方向。"), "--run", "option")
        self.assertEqual(case.cli("next")["next_action"], "refine_selected_design")

    def test_status_does_not_expose_private_paths_or_accept_unverifiable_decisions(self):
        case = self.case
        case.init(single=True)
        case.accept("base", "课程", "B1", "base")
        case.show("sample", "base")
        case.decision("confirm-sample", case.reply("仅这份未公开的样板可以。"), "--run", "base")
        case.rollout.unlink()
        next_step = case.cli("status")
        self.assertFalse(next_step["delivery_ready"])
        self.assertIn("sample_decision_issue", next_step["pages"][0])
        yaml = (case.task / "workflow-status.yaml").read_text(encoding="utf-8")
        self.assertNotIn(str(case.root), yaml)
        self.assertNotIn("未公开", yaml)
