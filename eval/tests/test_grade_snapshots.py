"""Offline tests of which snapshots are graded. No cluster access, no regrade."""

import io
import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import grade_snapshots as gs

START = datetime(2026, 10, 26, 0, 0, tzinfo=timezone.utc)


class PointTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=os.environ.get("MA_BENCH_SCRATCH"))
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def trial(self, task, budget_h, ran_h, snapshot_every_min=10, agent=None, config=None,
              content=lambda minute: f"state at {minute}"):
        """A finished trial of `task` (task.toml budget `budget_h`) that ran `ran_h` hours.

        `agent`/`config` are merged into config.json (e.g. the override_timeout_sec that
        run.sh --agent-time records); `content(minute)` is the submission in each snapshot."""
        task_dir = self.root / "dataset" / task
        task_dir.mkdir(parents=True, exist_ok=True)
        (task_dir / "task.toml").write_text(f"[agent]\ntimeout_sec = {budget_h * 3600}\n")
        trial = self.root / "jobs" / f"{task}__abc"
        (trial / "artifacts").mkdir(parents=True)
        (trial / "artifacts" / "out.txt").write_text(content(None))
        (trial / "config.json").write_text(json.dumps(
            {"task": {"path": str(task_dir)}, "agent": agent or {}, **(config or {})}))
        end = START + timedelta(hours=ran_h)
        (trial / "result.json").write_text(json.dumps({"agent_execution": {
            "started_at": START.isoformat(), "finished_at": end.isoformat()}}))
        minute = snapshot_every_min
        while START + timedelta(minutes=minute) <= end:
            snap = trial / "snapshots" / f"m{minute:04d}"
            snap.mkdir(parents=True)
            (snap / "out.txt").write_text(content(minute))
            # taken a little after each mark, as a real timer would
            taken = START + timedelta(minutes=minute, seconds=20)
            (snap / "snapshot.json").write_text(json.dumps({"taken_at": taken.isoformat()}))
            minute += snapshot_every_min
        return trial

    def minutes(self, trial, **schedule):
        return [m for m, _ in gs.points(trial, gs.Schedule(**schedule))[1]]

    def test_default_is_every_snapshot_then_final(self):
        _, plan = gs.points(self.trial("R1-x", 8, 8))
        minutes = [m for m, _ in plan]
        self.assertEqual(minutes[:3], [10, 20, 30])
        self.assertEqual(plan[-1][1].name, "artifacts")
        # a snapshot a little after its mark (timer lag) still counts for that mark
        self.assertEqual(plan[5][1].name, "m0060")

    def test_every_task_gets_the_same_default(self):
        # Research and Engineering alike: every 10 min, then the final submission
        for task in ("R1-x", "E4-x", "E7-x"):
            self.assertEqual(self.minutes(self.trial(task, 2, 2)), list(range(10, 130, 10)), task)
        self.assertEqual(self.minutes(self.trial("E5-x", 8, 8)), list(range(10, 490, 10)))

    def test_points_stop_when_the_agent_stopped(self):
        _, plan = gs.points(self.trial("R1-x", 8, 2))
        self.assertEqual(plan[-1], (120, plan[-1][1]))
        self.assertEqual(plan[-1][1].name, "artifacts")
        self.assertTrue(all(m <= 120 for m, _ in plan))

    def test_budget_is_the_recorded_agent_time_not_task_toml(self):
        # an 8 h task run with run.sh --agent-time 7200: points laid out over 2 h, not 8 h
        trial = self.trial("E4-x", 8, 2, agent={"override_timeout_sec": 7200.0})
        info = gs.plan(trial)
        self.assertEqual((info["budget"], info["budget_source"]),
                         (120, "config.json agent.override_timeout_sec"))
        self.assertEqual([m for m, _ in info["points"]], list(range(10, 130, 10)))
        self.assertEqual(info["points"][0][1].name, "m0010")
        # a coarser step still works within the same budget
        research = self.trial("R3-x", 8, 2, agent={"override_timeout_sec": 7200.0})
        self.assertEqual(self.minutes(research, step=30), [30, 60, 90, 120])

    def test_task_toml_is_the_fallback_and_harbor_caps_and_multipliers_apply(self):
        self.assertEqual(gs.plan(self.trial("E1-x", 8, 8))["budget_source"],
                         "task.toml [agent].timeout_sec")
        task = self.root / "dataset" / "E1-x"
        cases = [({"agent": {"override_timeout_sec": 7200, "max_timeout_sec": 3600}}, 60),
                 ({"agent": {"override_timeout_sec": 7200}, "timeout_multiplier": 2.0}, 240),
                 ({"agent": {"override_timeout_sec": 7200}, "timeout_multiplier": 2.0,
                   "agent_timeout_multiplier": 0.5}, 60),
                 ({"agent": {"override_timeout_sec": None}}, 480)]
        for config, budget in cases:
            self.assertEqual(gs.agent_budget(config, task)[0], budget, config)

    def test_explicit_minutes_with_five_minute_snapshots(self):
        trial = self.trial("E6-x", 2, 2, snapshot_every_min=5, agent={"override_timeout_sec": 7200})
        _, plan = gs.points(trial, gs.Schedule(minutes=[5, 10, 30, 60, 120, 240]))
        self.assertEqual([m for m, _ in plan], [5, 10, 30, 60, 120])
        self.assertEqual([s.name for _, s in plan], ["m0005", "m0010", "m0030", "m0060", "artifacts"])
        self.assertEqual(self.minutes(trial, step=15), [15, 30, 45, 60, 75, 90, 105, 120])

    def test_per_task_minutes_override_the_rest(self):
        override = {"E7": [60], "R7-full-name": [10, 20]}
        e7 = self.trial("E7-x", 8, 2, snapshot_every_min=5, agent={"override_timeout_sec": 7200})
        self.assertEqual(self.minutes(e7, minutes=[5, 10], task_minutes=override), [60, 120])
        r7 = self.trial("R7-full-name", 2, 2, snapshot_every_min=5)
        self.assertEqual(self.minutes(r7, minutes=[5], task_minutes=override), [10, 20, 120])
        other = self.trial("E8-x", 2, 2, snapshot_every_min=5)
        self.assertEqual(self.minutes(other, minutes=[5], task_minutes=override), [5, 120])
        # an empty list grades only the final submission
        self.assertEqual(self.minutes(e7, task_minutes={"E7": []}), [120])

    def test_minute_without_a_snapshot_yet_is_skipped(self):
        trial = self.trial("R9-x", 2, 2, snapshot_every_min=30)
        self.assertEqual(self.minutes(trial, minutes=[5, 30]), [30, 120])
        # 30-min snapshot cadence: default skips 10 and 20 and
        # grades each later point on the latest snapshot (identical content is graded once)
        _, plan = gs.points(trial)
        self.assertEqual([m for m, _ in plan][:3], [30, 40, 50])
        self.assertEqual([s.name for _, s in plan][:4], ["m0030", "m0030", "m0030", "m0060"])

    def test_cli_parsing(self):
        self.assertEqual(gs.minute_list("120, 5,10,5"), [5, 10, 120])
        self.assertEqual(gs.task_minutes("E7=60,120"), ("E7", [60, 120]))
        self.assertEqual(gs.task_minutes("E7="), ("E7", []))
        for bad in ("E7", "=60"):
            with self.assertRaises(Exception):
                gs.task_minutes(bad)
        with self.assertRaises(Exception):
            gs.minute_list("0,5")

    def test_dry_run_lists_points_and_marks_identical_content(self):
        # nothing changes after 60 min: 70-110 and the final submission reuse the 60-min score
        trial = self.trial("R5-x", 2, 2, agent={"override_timeout_sec": 7200},
                           content=lambda m: "early" if m is not None and m < 60 else "late")
        argv = ["grade_snapshots.py", str(trial.parent), "--dry-run"]
        with patch.object(sys, "argv", argv), patch("sys.stdout", new=io.StringIO()) as out:
            gs.main()
        text = out.getvalue()
        self.assertIn("budget 120 min (config.json agent.override_timeout_sec)", text)
        self.assertRegex(text, r"10 min  m0010 \(taken at 10\.3 min\)\n")
        self.assertIn("20 min  m0020 (taken at 20.3 min)  = same content as 10 min", text)
        self.assertIn("90 min  m0090 (taken at 90.3 min)  = same content as 60 min", text)
        self.assertIn("120 min  artifacts (final submission)  = same content as 60 min", text)
        self.assertIn("12 points, 2 to grade", text)

    def test_repeated_snapshot_input_is_refused_before_grading(self):
        trial = self.trial("R5-x", 2, 2)
        argv = ["grade_snapshots.py", str(trial.parent), str(trial.parent), "--dry-run"]
        with patch.object(sys, "argv", argv), patch("sys.stdout", new=io.StringIO()), \
                patch("sys.stderr", new=io.StringIO()) as err, self.assertRaises(SystemExit) as stopped:
            gs.main()
        self.assertEqual(stopped.exception.code, 2)
        self.assertIn("duplicate trial", err.getvalue())

    def test_identical_points_are_graded_once(self):
        trial = self.trial("R5-x", 2, 2, content=lambda m: "same")
        calls = []
        def grade_one(item):
            calls.append(item[2])
            return {"trial": str(item[0]), "minute": item[2], "source": item[3].name, "reward": .5}
        entries = [((trial, None, 30, trial / "snapshots" / "m0030"), None),
                   ((trial, None, 60, trial / "snapshots" / "m0060"), 0),
                   ((trial, None, 120, trial / "artifacts"), 0)]
        rows = gs.reuse_rows(entries, grade_one)
        self.assertEqual(calls, [30])
        self.assertEqual([(r["minute"], r["source"], r["reward"]) for r in rows],
                         [(30, "m0030", .5), (60, "m0060", .5), (120, "artifacts", .5)])


class RowTests(unittest.TestCase):
    """A points.csv row reads the regraded rewards through the contract (no harbor run: the
    regraded result.json is already there)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=os.environ.get("MA_BENCH_SCRATCH"))
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.trial = self.root / "jobs" / "E5-x__abc"
        (self.trial / "artifacts").mkdir(parents=True)
        (self.trial / "config.json").write_text(json.dumps({"agent": {"name": "claude-code"}}))
        self.task = self.root / 'dataset' / 'E5-x'
        (self.task / 'tests').mkdir(parents=True)
        (self.task / 'task.toml').write_text('[task]\nversion="2.0.0"\n')
        (self.task / 'instruction.md').write_text('Build the product.\n')

    def row(self, rewards):
        binding = gs.grading_inputs(self.trial, self.task, self.trial / 'artifacts', {})
        target = self.root / "out" / "trials" / f"{self.trial.name}__t0120__{gs.digest(binding)[:20]}"
        target.mkdir(parents=True, exist_ok=True)
        (target / 'grading-inputs.json').write_text(json.dumps(binding))
        (target / "result.json").write_text(json.dumps({"verifier_result": {"rewards": rewards}}))
        item = (self.trial, self.root / "dataset" / "E5-x", 120, self.trial / "artifacts")
        return gs.grade(item, self.root / "out", {})

    def test_codex_inline_survives_regrade_in_another_directory(self):
        cfg = {"agent": {"name": "codex_offline:CodexOffline",
                         "kwargs": {"config": {"agents": {"enabled": False}}}},
               "trials_dir": "/archive/jobs/multi/run"}
        (self.trial / "config.json").write_text(json.dumps(cfg))
        self.assertEqual(self.row({"reward": .7, "audit_required": 0})["arm"], "single")

    def test_codex_modes_and_legacy_configs(self):
        toml = self.root / "ma-bench-codex.abc123.toml"

        def classify(config, directory=None):
            record = {"agent": {"name": "codex", "kwargs": {"config": config}},
                      "trials_dir": directory}
            (self.trial / "config.json").write_text(json.dumps(record))
            return gs.arm(self.trial)

        for cfg in ({"features": {"multi_agent_v2": True}},
                    {"features": {"multi_agent_v2": {"enabled": True}}},
                    {"features": {"multi_agent": True, "multi_agent_v2": False}}):
            self.assertEqual(classify(cfg), "multi")
        toml.write_text("[agents]\nenabled=false # no spaces\n")
        self.assertEqual(classify(str(toml)), "single")
        toml.write_text("[analytics]\nenabled = false\n[agents]\nenabled = true\n")
        self.assertEqual(classify(str(toml)), "multi")
        toml.write_text("[invalid")
        self.assertEqual(classify(str(toml)), "unknown")
        self.assertEqual(classify(str(toml), "/opt/jobs/multi/run"), "unknown")
        toml.unlink()
        self.assertEqual(classify(str(toml)), "unknown")
        self.assertEqual(classify(str(toml), "/opt/jobs/single/old-run"), "single")
        self.assertEqual(classify(str(toml), "/opt/jobs/multi/old-run"), "multi")
        self.assertEqual(classify(str(self.root / "ma-bench-codex.abc123/config.toml"),
                                  "/opt/jobs/single/run"), "single")
        self.assertEqual(classify(str(self.root / "other.toml"), "/opt/jobs/single/run"), "unknown")
        self.assertEqual(classify(str(toml), "/unrelated/single/run"), "unknown")
        for unknown in ({}, {"analytics": {"enabled": False}}, None, 42):
            self.assertEqual(classify(unknown), "unknown")
            self.assertEqual(classify(unknown, "/opt/jobs/multi/run"), "unknown")

    def test_claude_disallowed_tools(self):
        cfg = {"agent": {"name": "claude-code", "kwargs": {"disallowed_tools": "Agent,Task"}}}
        (self.trial / "config.json").write_text(json.dumps(cfg))
        self.assertEqual(gs.arm(self.trial), "single")

    def test_changed_task_or_artifacts_cannot_reuse_cached_score(self):
        self.row({'reward': .8, 'audit_required': 0})
        item = (self.trial, self.task, 120, self.trial / 'artifacts')
        for path, content in ((self.task / 'task.toml', '[task]\nversion="3.0.0"\n'),
                              (self.task / 'tests' / 'grade.py', 'print("new grader")\n'),
                              (self.trial / 'artifacts' / 'submission', 'new submission')):
            path.write_text(content)
            with patch.object(gs, 'HARBOR', '/missing-test-regrade-executable'):
                with self.assertRaises(FileNotFoundError):
                    gs.grade(item, self.root / 'out', {})

    def test_successful_regrade_is_reused_only_for_the_same_bound_inputs(self):
        executable = self.root / 'fake-harbor'
        counter = self.root / 'calls'
        executable.write_text('#!' + sys.executable + '\n' +
            'import json,sys\nfrom pathlib import Path\n' +
            f'counter=Path({str(counter)!r})\n' +
            'counter.write_text(str(int(counter.read_text())+1) if counter.exists() else "1")\n' +
            'args=sys.argv\n' +
            'target=Path(args[args.index("-o")+1])/args[args.index("--trial-name")+1]\n' +
            'target.mkdir(parents=True,exist_ok=True)\n' +
            '(target/"result.json").write_text(json.dumps({"verifier_result":{"rewards":{"reward":0.6,"audit_required":0}}}))\n')
        executable.chmod(0o755)
        item = (self.trial, self.task, 120, self.trial / 'artifacts')
        with patch.object(gs, 'HARBOR', str(executable)):
            self.assertEqual(gs.grade(item, self.root / 'out', {})['reward'], .6)
            self.assertEqual(gs.grade(item, self.root / 'out', {})['reward'], .6)
            self.assertEqual(counter.read_text(), '1')
            (self.task / 'instruction.md').write_text('Changed task instruction.\n')
            self.assertEqual(gs.grade(item, self.root / 'out', {})['reward'], .6)
            self.assertEqual(counter.read_text(), '2')

    def test_identical_content_at_another_minute_reuses_the_cached_regrade(self):
        executable, counter = self.fake_harbor()
        snapshot = self.root / 'jobs' / 'snap'
        snapshot.mkdir(parents=True)
        (self.trial / 'artifacts' / 'submission').write_text('v1')
        (snapshot / 'submission').write_text('v1')
        (snapshot / 'snapshot.json').write_text('{"taken_at": "excluded from the content"}')
        out = self.root / 'out'
        with patch.object(gs, 'HARBOR', str(executable)):
            first = gs.grade((self.trial, self.task, 60, snapshot), out, {})
            # a later run, another minute, same content: no new regrade
            final = gs.grade((self.trial, self.task, 120, self.trial / 'artifacts'), out, {})
            self.assertEqual((first['reward'], final['reward'], final['minute']), (.6, .6, 120))
            self.assertEqual(final['source'], 'artifacts')
            self.assertEqual(counter.read_text(), '1')
            (self.trial / 'artifacts' / 'submission').write_text('v2')
            gs.grade((self.trial, self.task, 120, self.trial / 'artifacts'), out, {})
            self.assertEqual(counter.read_text(), '2')

    def fake_harbor(self, during=''):
        """A regrade that writes reward 0.6 and counts its calls; `during` runs before it ends."""
        executable, counter = self.root / 'fake-harbor', self.root / 'calls'
        executable.write_text('#!' + sys.executable + '\n' +
            'import json,sys\nfrom pathlib import Path\n' +
            f'counter=Path({str(counter)!r})\n' +
            'counter.write_text(str(int(counter.read_text())+1) if counter.exists() else "1")\n' +
            'args=sys.argv\n' +
            'target=Path(args[args.index("-o")+1])/args[args.index("--trial-name")+1]\n' +
            'target.mkdir(parents=True,exist_ok=True)\n' + during +
            '(target/"result.json").write_text(json.dumps({"verifier_result":{"rewards":{"reward":0.6,"audit_required":0}}}))\n')
        executable.chmod(0o755)
        return executable, counter

    def test_interrupted_cache_is_set_aside_and_regraded(self):
        # harbor wrote result.json, then the process died before grading-inputs.json
        binding = gs.grading_inputs(self.trial, self.task, self.trial / 'artifacts', {})
        out = self.root / 'out'
        target = out / 'trials' / f"{self.trial.name}__t0120__{gs.digest(binding)[:20]}"
        target.mkdir(parents=True)
        (target / 'result.json').write_text(json.dumps({'verifier_result': {'rewards': {'reward': 1.0}}}))
        executable, counter = self.fake_harbor()
        item = (self.trial, self.task, 120, self.trial / 'artifacts')
        with patch.object(gs, 'HARBOR', str(executable)):
            self.assertEqual(gs.grade(item, out, {})['reward'], .6)
            self.assertEqual(counter.read_text(), '1')
            self.assertEqual(json.loads((target / 'grading-inputs.json').read_text()), binding)
            aside = list((out / 'unverified').iterdir())
            self.assertEqual(len(aside), 1)
            self.assertIn('"reward": 1.0', (aside[0] / 'result.json').read_text())
            # now verified: reused, not regraded
            self.assertEqual(gs.grade(item, out, {})['reward'], .6)
            self.assertEqual(counter.read_text(), '1')

    def test_inputs_changed_during_regrade_is_recorded_not_raised_nor_cached(self):
        submission = self.trial / 'artifacts' / 'submission'
        submission.write_text('first')
        executable, counter = self.fake_harbor(
            f'Path({str(submission)!r}).write_text("edited while grading")\n')
        item = (self.trial, self.task, 120, self.trial / 'artifacts')
        out = self.root / 'out'
        with patch.object(gs, 'HARBOR', str(executable)):
            row = gs.grade(item, out, {})
        self.assertIsNone(row.get('reward'))
        self.assertIn('inputs changed during regrade', row['error'])
        self.assertFalse(list((out / 'trials').glob('*/result.json')))
        self.assertEqual(len(list((out / 'unverified').iterdir())), 1)

    def test_one_failing_point_does_not_lose_the_others(self):
        good = (self.trial, self.task, 120, self.trial / 'artifacts')
        bad = (self.trial, self.root / 'dataset' / 'missing-task', 60, self.trial / 'artifacts')
        executable, _ = self.fake_harbor()
        with patch.object(gs, 'HARBOR', str(executable)):
            rows = [gs.grade_point(item, self.root / 'out', {}) for item in (bad, good)]
        self.assertEqual((rows[0]['minute'], rows[0]['task']), (60, 'missing-task'))
        self.assertIn('FileNotFoundError', rows[0]['error'])
        self.assertEqual((rows[1]['reward'], rows[1]['error']), (.6, ''))

    def test_missing_audit_flag_reads_as_audit_required(self):
        row = self.row({"reward": 0.5})
        self.assertEqual((row["reward"], row["audit_required"], row["grader_failed"]), (0.5, 1, 0))

    def test_a_fault_forces_audit_whatever_the_grader_wrote(self):
        row = self.row({"reward": 0.5, "audit_required": 0, "grader_failed": 1})
        self.assertEqual((row["audit_required"], row["grader_failed"]), (1, 1))
        row = self.row({"reward": 0.0, "audit_required": 0, "internal_error": 1})
        self.assertEqual((row["audit_required"], row["grader_failed"]), (1, 1))

    def test_non_finite_or_boolean_reward_is_no_reward(self):
        for value in (float("nan"), float("inf"), True):
            self.assertIsNone(self.row({"reward": value, "audit_required": 0})["reward"])

    def test_explicitly_cleared_trial_keeps_its_values(self):
        row = self.row({"reward": 0.7, "valid": 1, "audit_required": 0})
        self.assertEqual((row["reward"], row["valid"], row["audit_required"], row["grader_failed"]),
                         (0.7, 1, 0, 0))
        self.assertEqual((row["arm"], row["minute"], row["error"]), ("multi", 120, ""))


if __name__ == "__main__":
    unittest.main()
