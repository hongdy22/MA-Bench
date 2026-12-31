"""Task provenance and measurements: offline regression tests, no model or cluster."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from compare_arms import compare, classify
from task_identity import task_identity, tree_digest
from measurements import extract, trial_measurements
import aggregate_results


class IdentityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir=os.environ.get('MA_BENCH_SCRATCH'))
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_sparse_and_full_trees_hash_identically_and_working_edits_invalidate(self):
        repo = self.root / 'repo'
        repo.mkdir()
        def git(*args):
            return subprocess.check_output(['git', '-C', str(repo), *args], stderr=subprocess.DEVNULL)
        git('init')
        (repo / 'tests').mkdir()
        (repo / 'tests' / 'grade.py').write_text('original\n')
        git('add', 'tests/grade.py')
        initial = tree_digest(repo / 'tests')
        git('update-index', '--skip-worktree', 'tests/grade.py')
        (repo / 'tests' / 'grade.py').unlink()
        self.assertEqual(tree_digest(repo / 'tests'), initial)
        (repo / 'tests' / 'grade.py').write_text('changed\n')
        self.assertNotEqual(tree_digest(repo / 'tests'), initial)

    def trial(self, job, checksum):
        path = self.root / job / 'R1-test__trial'
        path.mkdir(parents=True)
        agent = {'name': 'claude-code', 'kwargs': {'disallowed_tools': 'Agent,Task' if job == 'single' else ''}}
        (path / 'config.json').write_text(json.dumps({'task': {'path': 'R1-test'}, 'agent': agent}))
        (path / 'result.json').write_text(json.dumps({'task_checksum': checksum,
            'verifier_result': {'rewards': {'reward': .4, 'audit_required': 0}}}))
        return path

    def test_mixed_and_unknown_scales_are_refused(self):
        single = self.trial('single', 'old-checksum')
        multi = self.trial('multi', 'new-checksum')
        with redirect_stdout(StringIO()):
            rc = compare([single.parent], [multi.parent], set(), boot=5, perms=5, bayes=5)
        self.assertEqual(rc, 2)
        data = json.loads((multi / 'result.json').read_text())
        data['task_checksum'] = 'old-checksum'
        (multi / 'result.json').write_text(json.dumps(data))
        with redirect_stdout(StringIO()):
            self.assertEqual(compare([single.parent], [multi.parent], set(), boot=5, perms=5, bayes=5), 0)
        del data['task_checksum']
        (multi / 'result.json').write_text(json.dumps(data))
        with redirect_stdout(StringIO()):
            self.assertEqual(compare([single.parent], [multi.parent], set(), boot=5, perms=5, bayes=5), 2)

    def test_historical_identity_does_not_read_todays_task_version(self):
        trial = self.trial('job', 'historical-source')
        self.assertEqual(classify(trial)['identity'], {'task_checksum': 'historical-source'})

    def test_regrading_cannot_invent_unknown_agent_prompt_provenance(self):
        trial = self.trial('job', 'new-verifier-source')
        (trial / 'grading-identity.json').write_text(json.dumps({
            'task_version': '2.0.0', 'agent_task_checksum': None}))
        self.assertIsNone(classify(trial)['identity_key'])

    def test_checksums_are_compared_within_each_task_not_across_tasks(self):
        for job in ('single', 'multi'):
            first = self.trial(job, 'task-one')
            second = first.parent / 'R2-test__trial'
            second.mkdir()
            config = json.loads((first / 'config.json').read_text())
            config['task']['path'] = 'R2-test'
            (second / 'config.json').write_text(json.dumps(config))
            (second / 'result.json').write_text(json.dumps({'task_checksum': 'task-two',
                'verifier_result': {'rewards': {'reward': .4, 'audit_required': 0}}}))
        with redirect_stdout(StringIO()):
            self.assertEqual(compare([self.root / 'single'], [self.root / 'multi'], set(),
                                     boot=5, perms=5, bayes=5), 0)

    def test_raw_metrics_use_exact_paths_and_never_turn_missing_into_zero(self):
        fields = {'matching': 'details:/metric_by_target/24,3', 'valid': 'reward:/valid',
                  'missing': 'reward:/absent', 'escaped': 'details:/a~1b/~0'}
        self.assertEqual(extract(fields, {'valid': True},
                                 {'metric_by_target': {'24,3': 60}, 'a/b': {'~': 7}}),
                         {'matching': 60, 'valid': 1, 'missing': None, 'escaped': 7})

    def test_without_saved_identity_raw_metrics_are_unknown_not_read_from_today(self):
        task = self.root / 'R1-test'
        task.mkdir()
        (task / 'task.toml').write_text('[metadata.metric_fields]\nscore = "reward:/reward"\n')
        trial = self.trial('job', 'historical-source')
        config = {'task': {'path': str(task)}}
        self.assertEqual(set(trial_measurements(trial, config, {'reward': .4})), {'_unknown'})
        self.assertEqual(trial_measurements(trial, config, {'reward': .4},
                                            {'metric_fields': {'score': 'reward:/reward'}}),
                         {'score': .4})

    def test_malformed_metric_address_is_a_recorded_error_not_a_crash(self):
        fields = {'ok': 'reward:/reward', 'no_colon': 'reward/reward', 'bad_source': 'stdout:/x',
                  'not_text': 3}
        out = extract(fields, {'reward': .4}, {})
        self.assertEqual({k: out[k] for k in fields}, {'ok': .4, 'no_colon': None,
                                                       'bad_source': None, 'not_text': None})
        self.assertEqual(set(out['_errors']), {'no_colon', 'bad_source', 'not_text'})
        trial = self.trial('job', 'checksum')
        (trial / 'grading-identity.json').write_text(json.dumps({'metric_fields': {'x': 'nowhere'}}))
        self.assertIn('x', classify(trial)['raw_metrics']['_errors'])

    def test_aggregate_treats_unknown_identity_as_not_clean(self):
        for name, checksum in (('t1', 'v1'), ('t2', None)):
            trial = self.root / 'R1-run' / name
            (trial / 'verifier').mkdir(parents=True)
            (trial / 'verifier' / 'reward.json').write_text(json.dumps({'reward': .4, 'audit_required': 0}))
            (trial / 'result.json').write_text(json.dumps({'task_checksum': checksum} if checksum else {}))
        out = self.root / 'table.json'
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()) as err:
            self.assertEqual(aggregate_results.main([str(self.root)]), 2)
        self.assertIn('R1', err.getvalue())
        (self.root / 'R1-run' / 't1' / 'result.json').write_text('{}')  # all unknown: still not clean
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            self.assertEqual(aggregate_results.main([str(self.root)]), 2)
            self.assertEqual(aggregate_results.main([str(self.root), '--allow-mismatch',
                                                     '--json', str(out)]), 0)
        row = json.loads(out.read_text())['R1']
        self.assertTrue(row['identity_unknown'] and row['diagnostic_only'])


if __name__ == '__main__':
    unittest.main()
