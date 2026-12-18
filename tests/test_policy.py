import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

CLI = Path(__file__).resolve().parents[1] / 'norma'


class Acceptance(unittest.TestCase):
    def setUp(self):
        project = tempfile.TemporaryDirectory()
        self.addCleanup(project.cleanup)
        self.work = Path(project.name)
        self.addCleanup(self.cli, 'stop')

    def cli(self, *args):
        return subprocess.run([CLI, *args], cwd=self.work, timeout=30, capture_output=True, text=True)

    def test_acceptance_does_not_claim_a_proof_policy(self):
        bad = 'let x : n:int{n > 0} = 0'
        pid = None
        for body, expected in [('let x : int = admit ()', 0), ('assume val x : int', 0),
                               ('#push-options "--lax"\n' + bad, 0), (bad, 1),
                               ('#push-options "--admit_smt_queries true"\n' + bad, 0),
                               (bad, 1), ('let x : n:int{n > 0} = 1', 0)]:
            source = f'module Rules\n{body}\n'.encode()
            (self.work / 'Rules.fst').write_bytes(source)
            for flags in [(), ('--clean',)]:
                p = self.cli('check', 'Rules.fst', '--json', *flags)
                self.assertEqual(p.returncode, expected, p)
                report = json.loads(p.stdout)
                self.assertEqual(report['sha256'], hashlib.sha256(source).hexdigest())
                self.assertEqual(report['proof_policy'], 'not_checked')
            warm = json.loads(self.cli('check', 'Rules.fst', '--no-start', '--json').stdout)
            pid = pid or warm['worker_pid']
            self.assertEqual(warm['worker_pid'], pid)
            self.assertEqual(warm['verdict'], ['verified', 'failed'][expected])

    def test_oversized_input_cannot_reuse_a_pass(self):
        target = self.work / 'Rules.fst'
        target.write_text('module Rules\nlet x = 1\n')
        self.cli('check', target.name).check_returncode()
        target.write_bytes(b'module Rules\n//' + b'x' * (8 * 1024 * 1024))
        for flags in [(), ('--clean',)]:
            p = self.cli('check', target.name, '--json', *flags)
            self.assertEqual(p.returncode, 2, p)
            self.assertEqual(json.loads(p.stdout)['verdict'], 'error')
        target.write_text('module Rules\nlet x : int = false\n')
        self.assertEqual(self.cli('check', target.name).returncode, 1)


if __name__ == '__main__':
    unittest.main(verbosity=2)
