import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'eval/score.py'


class EvaluationHarness(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.catalog = {'tasks': [{'id': 'one', 'prompt': 'Implement one.'},
                                  {'id': 'two', 'prompt': 'Repair two.'}]}
        self.write('tasks.json', self.catalog)
        verification = {'method': 'norma_clean_crosschecked', 'exit_code': 0,
                        'direct_exit_code': 0, 'strict': True, 'clean': True,
                        'independent': True}
        task = {'id': 'one', 'prompt': 'Implement one.', 'completed': True,
                'wall_seconds': 10, 'verification_wait_seconds': 2, 'attempts': 4,
                'tokens': 100, 'invalid_intermediate_states': 1, 'proof_escapes': 0,
                'contains_admit': False, 'checks_passed': True, 'contract_reviewed': True,
                'contract_approved': True, 'verification': verification}
        other = copy.deepcopy(task)
        other.update(id='two', prompt='Repair two.')
        self.fresh = {'mode': 'fresh', 'model': 'model-v1', 'repository': 'repo@revision',
                      'budget': {'tokens': 1000, 'seconds': 100}, 'tasks': [task, other]}
        self.persistent = copy.deepcopy(self.fresh)
        self.persistent['mode'] = 'persistent'

    def write(self, name, value):
        path = self.root / name
        path.write_text(json.dumps(value))
        return path

    def score(self):
        return subprocess.run([sys.executable, str(SCRIPT), '--tasks', str(self.root / 'tasks.json'),
                               str(self.write('fresh.json', self.fresh)),
                               str(self.write('persistent.json', self.persistent))],
                              text=True, capture_output=True)

    def test_valid_pair_reports_each_metric(self):
        result = self.score()
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)
        for mode in ('fresh', 'persistent'):
            totals = report[mode]['totals']
            self.assertEqual(totals['successes'], 2)
            self.assertEqual(totals['completed'], 2)
            self.assertEqual(totals['reported_completed'], 2)
            self.assertEqual(totals['wall_seconds'], 20)
            self.assertEqual(totals['verification_wait_seconds'], 4)
            self.assertEqual(totals['attempts'], 8)
            self.assertEqual(totals['tokens'], 200)
            self.assertEqual(totals['invalid_intermediate_states'], 2)
            self.assertEqual(totals['proof_escapes'], 0)

    def test_pair_mismatches_rejected(self):
        for key, value in [('model', 'different'), ('repository', 'different'),
                           ('budget', {'tokens': 1})]:
            with self.subTest(key=key):
                original = self.persistent[key]
                self.persistent[key] = value
                self.assertNotEqual(self.score().returncode, 0)
                self.persistent[key] = original
        self.persistent['tasks'][0]['prompt'] = 'Different prompt'
        self.assertNotEqual(self.score().returncode, 0)
        self.persistent['tasks'].pop()
        self.assertNotEqual(self.score().returncode, 0)

    def test_admit_and_proof_escape_are_not_successes(self):
        self.fresh['tasks'][0]['contains_admit'] = True
        self.fresh['tasks'][1]['proof_escapes'] = 1
        result = self.score()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)['fresh']['totals']['successes'], 0)

    def test_unverified_and_unreviewed_are_not_successes(self):
        for change in ('exit2', 'unreviewed', 'not_independent', 'not_strict',
                       'not_clean', 'checks_failed', 'crosscheck_failure'):
            with self.subTest(change=change):
                original = copy.deepcopy(self.fresh['tasks'][0])
                task = self.fresh['tasks'][0]
                if change == 'exit2':
                    task['verification']['exit_code'] = 2
                elif change == 'unreviewed':
                    task['contract_reviewed'] = False
                elif change == 'not_independent':
                    task['verification']['independent'] = False
                elif change == 'not_strict':
                    task['verification']['strict'] = False
                elif change == 'not_clean':
                    task['verification']['clean'] = False
                elif change == 'checks_failed':
                    task['checks_passed'] = False
                else:
                    task['verification'].update(method='norma_clean_crosschecked', direct_exit_code=2)
                result = self.score()
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertFalse(json.loads(result.stdout)['fresh']['tasks'][0]['success'])
                self.fresh['tasks'][0] = original

    def test_direct_only_and_insufficient_attempts_do_not_succeed(self):
        for change in ('direct_only', 'zero_attempts', 'three_attempts'):
            with self.subTest(change=change):
                task = self.fresh['tasks'][0]
                original = copy.deepcopy(task)
                if change == 'direct_only':
                    task['verification']['method'] = 'direct_fstar'
                    del task['verification']['direct_exit_code']
                else:
                    task['attempts'] = 0 if change == 'zero_attempts' else 3
                result = self.score()
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertFalse(json.loads(result.stdout)['fresh']['tasks'][0]['success'])
                self.fresh['tasks'][0] = original

    def test_contract_review_requires_explicit_approval(self):
        self.fresh['tasks'][0]['contract_approved'] = False
        result = self.score()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(json.loads(result.stdout)['fresh']['tasks'][0]['success'])
        del self.fresh['tasks'][0]['contract_approved']
        self.assertNotEqual(self.score().returncode, 0)
        self.fresh['tasks'][0]['contract_approved'] = 'approved'
        self.assertNotEqual(self.score().returncode, 0)

    def test_completion_totals_distinguish_reported_from_validated(self):
        budget = {'wall_seconds_per_task': 10, 'tokens_per_task': 100}
        self.fresh['budget'] = copy.deepcopy(budget)
        self.persistent['budget'] = copy.deepcopy(budget)
        for task_id in ('three', 'four'):
            prompt = f'Task {task_id}.'
            self.catalog['tasks'].append({'id': task_id, 'prompt': prompt})
            for run in (self.fresh, self.persistent):
                task = copy.deepcopy(run['tasks'][0])
                task.update(id=task_id, prompt=prompt)
                run['tasks'].append(task)
        self.write('tasks.json', self.catalog)
        self.fresh['tasks'][1]['tokens'] = 101
        self.fresh['tasks'][2]['verification']['direct_exit_code'] = 2
        self.fresh['tasks'][3]['proof_escapes'] = 1
        result = self.score()
        self.assertEqual(result.returncode, 0, result.stderr)
        report = json.loads(result.stdout)['fresh']
        self.assertEqual(report['totals']['reported_completed'], 4)
        self.assertEqual(report['totals']['completed'], 1)
        self.assertEqual(report['totals']['successes'], 1)
        self.assertEqual([task['completed'] for task in report['tasks']],
                         [True, False, False, False])
        self.assertTrue(all(task['reported_completed'] for task in report['tasks']))

    def test_budget_limits_and_catalog_budget(self):
        budget = {'wall_seconds_per_task': 10, 'tokens_per_task': 100}
        self.fresh['budget'] = copy.deepcopy(budget)
        self.persistent['budget'] = copy.deepcopy(budget)
        for task in self.catalog['tasks']:
            task['paired_modes'] = {'budget': budget}
        self.write('tasks.json', self.catalog)
        self.fresh['tasks'][0]['tokens'] = 101
        result = self.score()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(json.loads(result.stdout)['fresh']['tasks'][0]['success'])
        self.fresh['budget']['tokens_per_task'] = 200
        self.persistent['budget']['tokens_per_task'] = 200
        self.assertNotEqual(self.score().returncode, 0)

    def test_published_catalog_covers_required_categories_and_fixtures(self):
        catalog = json.loads((ROOT / 'eval/tasks.json').read_text())
        tasks = catalog['tasks']
        self.assertEqual({task['category'] for task in tasks}, {
            'refinement implementation', 'proof repair', 'lemma introduction',
            'refactoring', 'stronger contracts', 'interfaces (.fsti)'})
        self.assertEqual(len(tasks), 6)
        for task in tasks:
            with self.subTest(id=task['id']):
                fixture = ROOT / task['setup']['fixture']
                self.assertTrue((fixture / task['setup']['implementation']).is_file())
                self.assertTrue((fixture / task['setup']['client']).is_file())
                self.assertTrue(task['expected']['checks'])
                self.assertTrue(task['paired_modes']['budget'])

    def test_missing_or_invalid_attestations_are_rejected(self):
        del self.fresh['tasks'][0]['contract_reviewed']
        self.assertNotEqual(self.score().returncode, 0)
        self.fresh['tasks'][0]['contract_reviewed'] = True
        self.fresh['tasks'][0]['tokens'] = -1
        self.assertNotEqual(self.score().returncode, 0)


if __name__ == '__main__':
    unittest.main()
