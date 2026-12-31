"""Regression tests with synthetic Harbor trial directories. No agent calls."""
import json
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import aggregate_results
import compare_arms
import grade_snapshots
from trial_policy import trial_arm


class TrialPolicyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.out = self.root / "summary.json"
        self.log = StringIO()
        self.enterContext(redirect_stdout(self.log))
        self.enterContext(redirect_stderr(self.log))

    def trial(self, job, arm, *, error="", message="", started=True):
        path = self.root / job / "E1-demo__trial"
        (path / "verifier").mkdir(parents=True)
        env = {"MA_BENCH_ARM": arm}
        kwargs = {}
        if arm == "team":
            env["CLAUDE_CODE_EXPERIMENTAL_AGENT_TEAMS"] = "1"
        if arm == "single":
            kwargs["disallowed_tools"] = "Agent,Task"
        config = {"task": {"path": "dataset/E1-demo"},
                  "agent": {"name": "claude-code", "env": env, "kwargs": kwargs}}
        result = {"task_checksum": "test", "id": job, "agent_execution": {"started": True} if started else None,
                  "exception_info": {"exception_type": error, "exception_message": message}}
        (path / "config.json").write_text(json.dumps(config))
        (path / "result.json").write_text(json.dumps(result))
        (path / "verifier/reward.json").write_text(json.dumps({"reward": .6, "audit_required": 0}))
        return path

    def compare(self, left, *right, allow=False):
        return compare_arms.compare([left.parent], [p.parent for p in right], set(),
                                    boot=10, perms=10, bayes=10, allow_mismatch=allow, json_out=self.out)

    def summary(self, directory):
        return aggregate_results.main([str(directory), "--json", str(self.out)])

    def test_legacy_team_flags_and_prompt(self):
        team = self.trial("t", "team")
        config = json.loads((team / "config.json").read_text())
        del config["agent"]["env"]["MA_BENCH_ARM"]
        (team / "config.json").write_text(json.dumps(config))
        self.assertEqual(grade_snapshots.arm(team), "team")
        config["agent"] = {"name": "codex", "kwargs": {
            "config": {"features": {"multi_agent_v2": True}},
            "user_prompt_suffix": "Use Codex to lead an agent team on this engineering or research task."}}
        self.assertEqual(trial_arm(config), "team")
        config["agent"]["env"] = {"MA_BENCH_ARM": "multi"}
        self.assertEqual(trial_arm(config), "unknown")

    def test_team_and_multi_must_be_compared_separately(self):
        s = self.trial("s", "single")
        m = self.trial("m", "multi")
        t = self.trial("t", "team")
        for trial, label in ((m, "multi"), (t, "team")):
            self.assertEqual(self.compare(s, trial), 0)
            report = json.loads(self.out.read_text())
            self.assertEqual(report["arm_labels"], {"single": "single", "multi": label})
            self.assertFalse(report["diagnostic_only"])
        self.assertEqual(self.compare(s, m, t, allow=True), 2)
        self.assertEqual(self.compare(m, t), 2)
        self.assertEqual(self.compare(s, self.trial("s2", "single")), 2)
        self.assertEqual(self.summary(t.parent), 0)
        self.assertEqual(json.loads(self.out.read_text())["E1"]["arm"], "team")
        self.assertEqual(self.summary(self.root), 2)
        (m / "config.json").write_text("{}")
        self.assertEqual(self.compare(s, m), 2)

    def test_jobs_root_and_nested_job_cannot_double_count(self):
        s = self.trial("s", "single")
        m = self.trial("jobs/batch", "multi")
        (m.parent / "config.json").write_text('{"agents":[{"name":"claude-code"}]}')
        (m.parent / "result.json").write_text('{"n_total_trials":1}')
        root = m.parent.parent
        self.assertEqual(compare_arms.compare([s.parent], [root], set(), boot=5, perms=5, bayes=5,
                                            json_out=self.out), 0)
        tasks = json.loads(self.out.read_text())["results"]["main (audit policy)"]["per_task"]
        self.assertEqual(tasks["E1-demo"]["multi"], [.6])
        self.assertEqual(compare_arms.compare([s.parent], [root, m.parent], set()), 2)
        self.assertIn("duplicate trial", self.log.getvalue())

    def test_empty_job_is_not_silently_ignored(self):
        s = self.trial("s", "single")
        m = self.trial("m", "multi")
        empty = self.root / "empty"
        empty.mkdir()
        self.assertEqual(self.compare(s, m, empty / "missing"), 2)
        self.assertIn("no trial directories", self.log.getvalue())

    def test_repeated_and_aliased_directories_even_without_id(self):
        s = self.trial("s", "single")
        m = self.trial("m", "multi")
        (m / "result.json").write_text('{"task_checksum":"test"}')
        alias = self.root / "alias"
        alias.symlink_to(m.parent, target_is_directory=True)
        for inputs in ((s, m, m), (s, m, alias / m.name), (s, s)):
            self.log.truncate(0)
            self.assertEqual(self.compare(*inputs, allow=True), 2)
            self.assertIn("duplicate trial", self.log.getvalue())

    def test_copied_trials_and_independent_repeats(self):
        s = self.trial("s", "single")
        m = self.trial("m/a", "multi")
        repeat = self.trial("m/b", "multi")
        self.assertEqual(self.compare(s, m, repeat), 0)
        self.assertEqual(self.summary(self.root / "m"), 0)
        self.assertEqual(json.loads(self.out.read_text())["E1"]["n_main"], 2)
        copy = self.root / "m/c" / m.name
        shutil.copytree(m, copy)
        self.assertEqual(self.compare(s, m, copy), 2)
        self.assertEqual(self.summary(self.root / "m"), 2)
        shutil.copyfile(s / "result.json", copy / "result.json")
        self.assertEqual(self.compare(s, copy), 2)

    def test_regrades_are_not_independent_agent_runs(self):
        s = self.trial("s", "single")
        original = self.trial("m", "multi")
        regrades = [self.trial(job, "multi") for job in ("r1", "r2")]
        for trial in regrades:
            config = json.loads((trial / "config.json").read_text())
            config["source_trial"] = {"action": "regrade", "type": "hub", "trial_id": "m"}
            (trial / "config.json").write_text(json.dumps(config))
        self.assertEqual(self.compare(s, regrades[0]), 0)
        self.assertEqual(self.compare(s, original, regrades[0]), 2)
        self.assertEqual(self.compare(s, *regrades), 2)

    def test_same_exit_policy_even_with_a_persisted_reward(self):
        for i, (etype, message, started, status) in enumerate([
            ("AgentError", "exited (exit 137)", True, "env"),
            ("AgentError", "exit code: 143", True, "env"),
            ("EnvironmentStartTimeoutError", "", False, "env"),
            ("RuntimeError", "", False, "env"),
            ("RuntimeError", "exit 1370", True, "model"),
            ("AgentTimeoutError", "", True, "valid"),
            ("AgentError", "Command failed (exit 1): echo exit 137", True, "model"),
        ]):
            with self.subTest(etype=etype, message=message):
                path = self.trial(str(i), "multi", error=etype, message=message, started=started)
                paired = compare_arms.classify(path)
                self.assertEqual(paired["status"], status)
                self.assertEqual(self.summary(path.parent), 0)
                row = json.loads(self.out.read_text())["E1"]
                self.assertEqual(row["n_main"], int(status != "env"))
                if status == "env":
                    self.assertEqual(row["grader_faults"][0][1], paired["reason"])
                else:
                    self.assertEqual(row["main_mean"], paired["reward"])
