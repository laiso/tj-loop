#!/usr/bin/env python3
"""Unit tests for tj-loop-state.py deterministic state transitions."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent / "tj-loop-state.py"


def run_cli(*args: str) -> dict:
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(proc.stdout)


class TjLoopStateTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.state = str(self.root / "supervisor-state.json")
        self.log = str(self.root / "supervisor-log.md")
        self.prog_a = self.root / "progress-a.md"
        self.prog_b = self.root / "progress-b.md"
        self.prog_a.write_text("# start\n", encoding="utf-8")
        self.prog_b.write_text("# start\n", encoding="utf-8")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_baseline_no_change_stalled_resume_then_needs_judgment(self) -> None:
        run_cli(
            "init",
            "--state-file", self.state,
            "--log-file", self.log,
            "--wakeup-id", "job-1",
            "--goal", "tests pass",
            "--max-wakeups", "10",
            "--target", f"worker-a={self.prog_a}",
        )
        # Tick 1: baseline -> Progressing
        r1 = run_cli("tick", "--state-file", self.state, "--log-file", self.log, "--target", "worker-a", "--runtime", "idle")
        self.assertEqual(r1["judgment"], "Progressing")
        self.assertEqual(r1["tick"], 1)
        self.assertFalse(r1["remove_wakeup"])

        # Tick 2: idle, unchanged -> No change (1/2)
        r2 = run_cli("tick", "--state-file", self.state, "--log-file", self.log, "--target", "worker-a", "--runtime", "idle")
        self.assertEqual(r2["judgment"], "No change (1/2)")
        self.assertEqual(r2["action"], "wait")

        # Tick 3: idle, unchanged -> Stalled (resume sent once)
        r3 = run_cli("tick", "--state-file", self.state, "--log-file", self.log, "--target", "worker-a", "--runtime", "idle")
        self.assertEqual(r3["judgment"], "Stalled")
        self.assertEqual(r3["action"], "resume")

        # Tick 4: active tool call at same marker -> Progressing (allowed)
        r4 = run_cli("tick", "--state-file", self.state, "--log-file", self.log, "--target", "worker-a", "--runtime", "active")
        self.assertEqual(r4["judgment"], "Progressing")

        # Tick 5: idle at same marker after earlier resume -> Needs judgment (no double resume!)
        r5 = run_cli("tick", "--state-file", self.state, "--log-file", self.log, "--target", "worker-a", "--runtime", "idle")
        self.assertEqual(r5["judgment"], "Needs judgment")
        self.assertTrue(r5["remove_wakeup"])

    def test_delegated_approval_after_resume_and_max_wakeups_priority(self) -> None:
        run_cli(
            "init",
            "--state-file", self.state,
            "--log-file", self.log,
            "--wakeup-id", "job-2",
            "--goal", "build green",
            "--max-wakeups", "3",
            "--target", f"worker-a={self.prog_a}",
        )
        # Tick 1: blocked_error -> Stalled (resume)
        r1 = run_cli("tick", "--state-file", self.state, "--log-file", self.log, "--target", "worker-a", "--runtime", "blocked_error")
        self.assertEqual(r1["judgment"], "Stalled")

        # Tick 2: delegated approval at same marker -> Approved (not shadowed by Needs judgment!)
        r2 = run_cli(
            "tick", "--state-file", self.state, "--log-file", self.log,
            "--target", "worker-a", "--runtime", "delegated_approval", "--approval-key", "npm-test",
        )
        self.assertEqual(r2["judgment"], "Approved")
        self.assertFalse(r2["remove_wakeup"])

        # Tick 3: tick == max_wakeups -> Needs judgment EVEN IF delegated_approval! (P1-2)
        r3 = run_cli(
            "tick", "--state-file", self.state, "--log-file", self.log,
            "--target", "worker-a", "--runtime", "delegated_approval", "--approval-key", "npm-build",
        )
        self.assertEqual(r3["judgment"], "Needs judgment")
        self.assertTrue(r3["remove_wakeup"])

    def test_multi_worker_holding_predecessor_terminal_and_shared_wakeup(self) -> None:
        run_cli(
            "init",
            "--state-file", self.state,
            "--log-file", self.log,
            "--wakeup-id", "job-3",
            "--goal", "both lanes done",
            "--max-wakeups", "5",
            "--target", f"worker-a={self.prog_a}",
            "--target", f"worker-b={self.prog_b}",
        )
        # Tick 1: worker-a hits outside_approval -> Needs judgment (remove_wakeup still False because worker-b active)
        ra1 = run_cli("tick", "--state-file", self.state, "--log-file", self.log, "--target", "worker-a", "--runtime", "outside_approval")
        self.assertEqual(ra1["judgment"], "Needs judgment")
        self.assertFalse(ra1["remove_wakeup"])

        # Same tick 1: worker-b was holding on worker-a -> predecessor terminated without Done -> immediate Needs judgment (P1-2)
        rb1 = run_cli(
            "tick", "--state-file", self.state, "--log-file", self.log,
            "--target", "worker-b", "--runtime", "idle", "--holding-on", "worker-a", "--same-tick",
        )
        self.assertEqual(rb1["judgment"], "Needs judgment")
        self.assertTrue(rb1["all_terminal"])
        self.assertTrue(rb1["remove_wakeup"])

    def test_log_contains_three_part_report_and_verify_cmd(self) -> None:
        report_file = self.root / "cron-report.log"
        run_cli(
            "init",
            "--state-file", self.state,
            "--log-file", self.log,
            "--wakeup-id", "cron-1",
            "--goal", "all green",
            "--max-wakeups", "5",
            "--target", f"worker-a={self.prog_a}",
        )
        r1 = run_cli(
            "tick", "--state-file", self.state, "--log-file", self.log,
            "--target", "worker-a", "--runtime", "done",
            "--verify-cmd", "true",
            "--delta", "all tests passed", "--blocker", "none", "--next-step", "summarize and stop",
            "--report-file", str(report_file),
        )
        self.assertEqual(r1["judgment"], "Done")
        self.assertTrue(r1["remove_wakeup"])
        log_text = Path(self.log).read_text(encoding="utf-8")
        self.assertIn("# meta | wake-up: cron-1", log_text)
        self.assertIn("delta: all tests passed | blocker: none | next: summarize and stop", log_text)
        self.assertTrue(report_file.exists())


if __name__ == "__main__":
    unittest.main()
