"""Researcher-owned goals in the monitor state machine."""

from __future__ import annotations

import unittest

from roundweft.monitor import MonitorError, run_monitor
from tests.test_monitor import (
    NOW1,
    NOW2,
    NOW3,
    MonitorTestCase,
    load_json,
    run_count,
)

GOALS_A = [
    {
        "id": "goal-ultimate",
        "level": "ultimate",
        "status": "existing",
        "statement": "Does the synthetic intervention improve the primary outcome?",
        "success_conditions": [],
    }
]

GOALS_B = [
    {
        "id": "goal-ultimate",
        "level": "ultimate",
        "status": "existing",
        "statement": "Does the synthetic intervention improve the primary outcome at six months?",
        "success_conditions": [],
    }
]


class MonitorGoalsTests(MonitorTestCase):
    def test_goals_are_recorded_and_preserved_across_reuse(self):
        fixture = self.make_project()
        project = fixture["project"]
        first = run_monitor(
            project, runner=self.runner, goals=GOALS_A, now=NOW1
        )
        self.assertEqual(first["status"], "audited")
        self.assertEqual(first["exit_code"], 0)
        self.assertEqual(first["audit"]["goals"], GOALS_A)
        self.assertEqual(first["monitor_info"]["goals"]["declared"], 1)
        self.assertEqual(first["monitor_info"]["goals"]["existing"], 1)
        self.assertFalse(first["monitor_info"]["goals_changed"])
        state = load_json(project / ".roundweft" / "state.json")
        self.assertEqual(state["goals"], GOALS_A)
        self.assertEqual(run_count(self.counter), 1)

        reused = run_monitor(project, runner=None, now=NOW2)
        self.assertEqual(reused["status"], "reused")
        self.assertEqual(reused["audit"]["goals"], GOALS_A)
        self.assertFalse(reused["monitor_info"]["goals_changed"])
        self.assertEqual(run_count(self.counter), 1)
        self.assertEqual(load_json(project / ".roundweft" / "state.json")["goals"], GOALS_A)

        same = run_monitor(project, runner=None, goals=GOALS_A, now=NOW3)
        self.assertEqual(same["status"], "reused")
        self.assertEqual(same["audit"]["goals"], GOALS_A)
        self.assertEqual(run_count(self.counter), 1)

    def test_changed_goals_force_a_full_audit_and_replace_goals(self):
        fixture = self.make_project()
        project = fixture["project"]
        run_monitor(project, runner=self.runner, goals=GOALS_A, now=NOW1)
        self.assertEqual(run_count(self.counter), 1)

        changed = run_monitor(
            project, runner=self.runner, goals=GOALS_B, now=NOW2
        )
        self.assertEqual(changed["status"], "audited")
        self.assertEqual(changed["exit_code"], 0)
        self.assertEqual(changed["audit"]["goals"], GOALS_B)
        self.assertTrue(changed["monitor_info"]["goals_changed"])
        self.assertEqual(run_count(self.counter), 2)
        self.assertTrue(
            any("goals changed" in line for line in changed["messages"])
        )
        state = load_json(project / ".roundweft" / "state.json")
        self.assertEqual(state["goals"], GOALS_B)
        self.assertEqual(state["last_audit"]["run_id"], changed["run_id"])
        self.assertTrue((project / ".roundweft" / "runs" / "0001" / "report.html").is_file())

        reused = run_monitor(project, runner=None, now=NOW3)
        self.assertEqual(reused["status"], "reused")
        self.assertEqual(reused["audit"]["goals"], GOALS_B)
        self.assertEqual(run_count(self.counter), 2)

    def test_check_only_rejects_changed_goals(self):
        fixture = self.make_project()
        project = fixture["project"]
        run_monitor(project, runner=self.runner, goals=GOALS_A, now=NOW1)
        with self.assertRaises(MonitorError) as caught:
            run_monitor(
                project,
                runner=None,
                goals=GOALS_B,
                check_only=True,
                now=NOW2,
            )
        self.assertIn("check_only", str(caught.exception))
        self.assertEqual(run_count(self.counter), 1)
        self.assertTrue(
            not (project / ".roundweft" / "runs" / "0002").exists()
        )

    def test_invalid_goals_fail_before_writing_state(self):
        fixture = self.make_project()
        project = fixture["project"]
        bad = [{"id": "g", "level": "ultimate", "status": "existing", "statement": None, "success_conditions": []}]
        with self.assertRaises(MonitorError) as caught:
            run_monitor(project, runner=self.runner, goals=bad, now=NOW1)
        self.assertIn("invalid goals", str(caught.exception))
        self.assertFalse((project / ".roundweft").exists())
        self.assertEqual(run_count(self.counter), 0)

    def test_explicit_empty_goals_clears_prior_goals(self):
        fixture = self.make_project()
        project = fixture["project"]
        run_monitor(project, runner=self.runner, goals=GOALS_A, now=NOW1)
        cleared = run_monitor(project, runner=self.runner, goals=[], now=NOW2)
        self.assertEqual(cleared["status"], "audited")
        self.assertEqual(cleared["audit"]["goals"], [])
        self.assertTrue(cleared["monitor_info"]["goals_changed"])
        self.assertEqual(run_count(self.counter), 2)


if __name__ == "__main__":
    unittest.main()
