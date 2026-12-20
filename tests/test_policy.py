import hashlib
import json
import os
import socket
import threading
from pathlib import Path
import subprocess
import tempfile
import unittest

CLI = Path(__file__).resolve().parents[1] / 'norma'


class Acceptance(unittest.TestCase):
    def setUp(self):
        project = tempfile.TemporaryDirectory()
        self.addCleanup(project.cleanup)
        self.work = Path(project.name).resolve()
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

    def test_report_assumes_policy_matches_fresh_fstar(self):
        (self.work / 'rules.fst.config.json').write_text(json.dumps({'options': ['--report_assumes', 'error']}))
        target = self.work / 'Rules.fst'
        cases = [('let x : int = admit ()', 1),
                 ('#push-options "--lax"\nlet x : n:int{n > 0} = 0', 1),
                 ('assume val x : int', 0), ('let x : int = 1', 0)]
        for body, expected in cases:
            with self.subTest(body=body):
                target.write_text(f'module Rules\n{body}\n')
                direct = subprocess.run(['fstar.exe', '--report_assumes', 'error', str(target)],
                                        cwd=self.work, capture_output=True, text=True, timeout=30)
                self.assertEqual(direct.returncode, expected, direct.stdout + direct.stderr)
                for flags in ((), ('--no-start',), ('--clean',), ('--include', str(self.work))):
                    p = self.cli('check', target.name, '--json', *flags)
                    self.assertEqual(p.returncode, expected, p.stdout + p.stderr)
                    report = json.loads(p.stdout)
                    self.assertEqual(report['proof_policy'], 'report_assumes_error')
                    if expected:
                        self.assertIn(335, [d.get('code') for d in report['diagnostics']])
        status = json.loads(self.cli('status').stdout)
        self.assertEqual(status['proof_policy'], 'report_assumes_error')

    def test_strict_policy_target_interface_fallback(self):
        (self.work / 'rules.fst.config.json').write_text('{"options":["--report_assumes","error"]}')
        (self.work / 'Rules.fsti').write_text('module Rules\nval x : int\n')
        (self.work / 'Rules.fst').write_text('module Rules\nlet x : int = admit ()\n')
        for flags in ((), ('--no-start',), ('--clean',)):
            p = self.cli('check', 'Rules.fst', '--json', *flags)
            self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
            self.assertEqual(json.loads(p.stdout)['proof_policy'], 'report_assumes_error')
            self.assertIn  (335, [d.get('code') for d in json.loads(p.stdout)['diagnostics']])

    def test_legacy_service_cannot_claim_strict_verification(self):
        (self.work / 'rules.fst.config.json').write_text('{"options":["--report_assumes","error"]}')
        (self.work / 'Rules.fst').write_text('module Rules\nlet x : int = admit ()\n')
        runtime = Path('/tmp') / f'norma-{os.getuid()}' / hashlib.sha256(str(self.work).encode()).hexdigest()
        runtime.mkdir(mode=0o700, parents=True, exist_ok=True)
        sock = socket.socket(socket.AF_UNIX)
        sock.bind(str(runtime / 'socket'))
        sock.listen()
        requests = []
        def legacy():
            conn, _ = sock.accept()
            with conn:
                requests.append(json.loads(conn.makefile().readline()))
                conn.sendall(b'{"verdict":"verified"}\n')
        thread = threading.Thread(target=legacy)
        thread.start()
        try:
            p = self.cli('check', 'Rules.fst', '--no-start', '--json')
            self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
            self.assertEqual(json.loads(p.stdout)['verdict'], 'error')
            self.assertEqual(requests[0]['command'], 'env-v1:verify-project-policy-v1')
        finally:
            thread.join(timeout=5)
            sock.close()
            (runtime / 'socket').unlink(missing_ok=True)

    def test_strict_service_rejects_legacy_check(self):
        (self.work / 'rules.fst.config.json').write_text('{"options":["--report_assumes","error"]}')
        target = self.work / 'Rules.fst'
        target.write_text('module Rules\nlet x : int = 1\n')
        self.cli('start', target.name).check_returncode()
        runtime = Path('/tmp') / f'norma-{os.getuid()}' / hashlib.sha256(str(self.work).encode()).hexdigest()
        with socket.socket(socket.AF_UNIX) as sock:
            sock.connect(str(runtime / 'socket'))
            sock.sendall((json.dumps({'command': 'verify-project-v1', 'path': str(target),
                                      'include': str(self.work)}) + '\n').encode())
            response = json.loads(sock.makefile().readline())
        self.assertEqual(response['verdict'], 'error')
        self.assertIn('norma stop', response['message'])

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
