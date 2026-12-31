"""Offline tests of the reward.json contract reader and of the consumers that use it."""

import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import aggregate_results
import compare_arms
from reward_contract import OUT_OF_RANGE, normalize


class NormalizeTests(unittest.TestCase):
    def test_contract_record_passes_through(self):
        n = normalize({"reward": 0.42, "valid": 1, "grader_failed": 0, "audit_required": 0})
        self.assertEqual(n, {"reward": 0.42, "valid": 1, "grader_failed": 0,
                             "audit_required": 0, "fault": None, "partial": 0})

    def test_every_legacy_fault_spelling_is_a_fault(self):
        # Spellings emitted by various graders (grader_internal_error, grader_crashed, grader_error,
        # internal_error).
        for key in ("grader_failed", "internal_error", "grader_internal_error", "grader_error",
                    "grader_crashed"):
            n = normalize({"reward": 0.0, key: 1, "audit_required": 0})
            self.assertEqual((n["grader_failed"], n["fault"]), (1, key), key)
            self.assertEqual(n["audit_required"], 1, f"a fault must stay flagged ({key})")

    def test_incomplete_measurement_is_a_fault(self):
        # Legacy completeness flags: their failure records carry no reward at all.
        for key in ("measurement_valid", "measurement_complete", "score_complete", "grading_complete"):
            n = normalize({key: 0, "audit_required": 1})
            self.assertEqual((n["grader_failed"], n["reward"]), (1, None), key)
        self.assertEqual(normalize({"reward": 0.3, "measurement_valid": 1})["grader_failed"], 0)

    def test_interrupted_r6_keeps_earned_credit_under_audit(self):
        # R6 rewrites reward.json after every stage with grading_complete 0 (and grade_seconds);
        # a verifier kill leaves the credit earned so far. That is a score, not a fault.
        n = normalize({"reward": 0.25, "reward_incl_leak_prone": 0.25, "grader_error": 0,
                       "grading_complete": 0, "grade_seconds": 5012.3, "audit_required": 0})
        self.assertEqual((n["reward"], n["grader_failed"], n["fault"], n["partial"]),
                         (0.25, 0, None, 1))
        self.assertEqual(n["audit_required"], 1, "partial credit is always audited")
        done = normalize({"reward": 0.25, "grader_error": 0, "grading_complete": 1,
                          "grade_seconds": 812.0})
        self.assertEqual((done["grader_failed"], done["partial"]), (0, 0))

    def test_r6_killed_before_any_stage_is_a_fault(self):
        # The record written at the start of grading: no stage persisted, no measurement.
        n = normalize({"reward": 0.0, "reward_incl_leak_prone": 0.0, "grader_error": 0,
                       "grading_complete": 0})
        self.assertEqual((n["grader_failed"], n["fault"], n["partial"]), (1, "grading_complete", 0))
        self.assertEqual(n["audit_required"], 1)
        # R6's exception path and test.sh's fallback set grader_error.
        n = normalize({"reward": 0.0, "grader_error": 1, "grading_complete": 0, "grade_seconds": 3.1})
        self.assertEqual((n["grader_failed"], n["fault"], n["partial"]), (1, "grader_error", 0))

    def test_missing_audit_flag_is_fail_safe(self):
        self.assertEqual(normalize({"reward": 0.5})["audit_required"], 1)
        self.assertEqual(normalize({"reward": 0.5, "audit_required": False})["audit_required"], 0)

    def test_reward_must_be_a_finite_number(self):
        for bad in (None, True, "x", float("nan"), float("inf")):
            n = normalize({"reward": bad})
            self.assertEqual((n["reward"], n["grader_failed"]), (None, 0), bad)
        self.assertEqual(normalize({"reward": 1})["reward"], 1.0)

    def test_out_of_range_reward_is_a_labelled_fault(self):
        # A 0-100 legacy scale or an overshoot breaks the contract; it is not "no reward".
        for bad in (-0.01, 1.01, 1.02, 73.5, "1.5"):
            n = normalize({"reward": bad, "audit_required": 0})
            self.assertEqual((n["reward"], n["grader_failed"], n["fault"], n["audit_required"]),
                             (None, 1, OUT_OF_RANGE, 1), bad)
        # A declared fault keeps its own label.
        self.assertEqual(normalize({"reward": 2, "grader_error": 1})["fault"], "grader_error")
        # Out of range never passes as partial credit either.
        n = normalize({"reward": 40, "grading_complete": 0, "grade_seconds": 9.0})
        self.assertEqual((n["fault"], n["partial"]), (OUT_OF_RANGE, 0))
        for edge in (0, 1, 0.0, 1.0):
            self.assertEqual(normalize({"reward": edge})["grader_failed"], 0, edge)

    def test_valid_is_coerced_from_bool(self):
        # Some graders write JSON booleans.
        self.assertEqual(normalize({"reward": 0.2, "valid": True})["valid"], 1)
        self.assertIsNone(normalize({"reward": 0.2})["valid"])

    def test_non_dict_input_is_no_reward(self):
        n = normalize([1, 2])
        self.assertEqual((n["reward"], n["audit_required"]), (None, 1))


class AggregateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=os.environ.get("MA_BENCH_SCRATCH"))
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def write(self, trial, record):
        d = self.root / trial / "verifier"
        d.mkdir(parents=True)
        (d / "reward.json").write_text(json.dumps(record))
        # A known scoring identity; unknown ones keep a task out of the main result.
        (self.root / trial / "result.json").write_text(json.dumps({"task_checksum": "v1"}))

    def test_legacy_faults_never_enter_a_mean(self):
        self.write("R1-run/t1", {"reward": 0.9, "audit_required": 0})
        self.write("R1-run/t2", {"reward": 0.0, "grader_crashed": 1, "audit_required": 0})
        self.write("R1-run/t3", {"measurement_valid": 0, "grader_failed": 1})
        self.write("R1-run/t4", {"reward": 0.4})  # no audit flag: pending review
        out = self.root / "table.json"
        with redirect_stdout(StringIO()):
            rc = aggregate_results.main([str(self.root), "--json", str(out)])
        self.assertEqual(rc, 0)
        row = json.loads(out.read_text())["R1"]
        self.assertEqual(row["n_main"], 1)
        self.assertAlmostEqual(row["main_mean"], 0.9)
        self.assertAlmostEqual(row["unfiltered_mean"], 0.65)
        self.assertEqual(len(row["grader_faults"]), 2)
        self.assertEqual(row["awaiting_review"], ["R1-run/t4/verifier"])

    def test_interrupted_r6_credit_waits_for_review_then_counts(self):
        partial = {'reward': .25, 'grading_complete': 0, 'grader_error': 0, 'grade_seconds': 5001.0}
        self.write('R6-run/t1', partial)
        self.write('R6-run/t2', {'reward': 0.0, 'grading_complete': 0, 'grader_error': 0})
        out = self.root / 'table.json'
        with redirect_stdout(StringIO()):
            aggregate_results.main([str(self.root), '--json', str(out)])
        raw = out.read_text()
        self.assertNotIn('NaN', raw)
        row = json.loads(raw)['R6']
        self.assertEqual(row['n_main'], 0)
        self.assertIsNone(row['main_mean'])
        self.assertEqual(row['awaiting_review'], ['R6-run/t1/verifier'])
        self.assertEqual([t for t, _ in row['grader_faults']], ['R6-run/t2/verifier'])
        cleared = self.root / 'cleared.txt'
        cleared.write_text('R6-run/t1/verifier\n')
        with redirect_stdout(StringIO()):
            aggregate_results.main([str(self.root), '--cleared', str(cleared), '--json', str(out)])
        row = json.loads(out.read_text())['R6']
        self.assertEqual(row['n_main'], 1)
        self.assertAlmostEqual(row['main_mean'], 0.25)

    def test_out_of_range_reward_is_reported_as_a_contract_violation(self):
        self.write('R1-run/t1', {'reward': 87.0, 'audit_required': 0})
        out = self.root / 'table.json'
        with redirect_stdout(StringIO()):
            aggregate_results.main([str(self.root), '--json', str(out)])
        row = json.loads(out.read_text())['R1']
        self.assertEqual(row['n_main'], 0)
        self.assertEqual(len(row['grader_faults']), 1)
        self.assertIn('outside [0, 1]', row['grader_faults'][0][1])

    def test_single_arm_summary_refuses_mixed_scoring_versions(self):
        for trial, checksum in (('R1-run/t1', 'v1'), ('R1-run/t2', 'v2')):
            self.write(trial, {'reward': .4, 'audit_required': 0})
            (self.root / trial / 'result.json').write_text(json.dumps({'task_checksum': checksum}))
        with redirect_stdout(StringIO()):
            self.assertEqual(aggregate_results.main([str(self.root)]), 2)


class CompareArmsTests(unittest.TestCase):
    setUp = AggregateTests.setUp

    def classify(self, record):
        trial = self.root / "trial"
        (trial / "verifier").mkdir(parents=True)
        (trial / "verifier" / "reward.json").write_text(json.dumps(record))
        (trial / "result.json").write_text(json.dumps({"task_name": "R6-rcpsp-j120"}))
        (trial / "config.json").write_text(json.dumps({"task": {"path": "dataset/R6-rcpsp-j120"}}))
        return compare_arms.classify(str(trial))

    def test_interrupted_r6_credit_is_a_flagged_score(self):
        t = self.classify({"reward": 0.25, "grading_complete": 0, "grader_error": 0,
                           "grade_seconds": 5001.0})
        self.assertEqual((t["reward"], t["status"], t["flagged"]), (0.25, "valid", True))

    def test_out_of_range_reward_reason(self):
        t = self.classify({"reward": 1.02, "audit_required": 0})
        self.assertEqual((t["reward"], t["status"], t["flagged"]), (None, "env", True))
        self.assertIn("outside [0, 1]", t["reason"])


if __name__ == "__main__":
    unittest.main()
