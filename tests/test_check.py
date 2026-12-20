#!/usr/bin/env python3
import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import threading
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / 'norma'
VALID = json.loads((ROOT / 'fixtures/requests').read_text().splitlines()[0])['args']['code']
INVALID = json.loads((ROOT / 'fixtures/requests').read_text().splitlines()[1])['args']['code']


class CheckCLI(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='norma-check-')
        self.addCleanup(self.temp.cleanup)
        self.work = Path(self.temp.name)
        (self.work / 'Rules.fst').write_text(VALID)
        self.env = os.environ.copy()
        self.env.update(NORMA_FSTAR=str(ROOT / 'tests/fake-bin/fstar.exe'),
                        NORMA_TIMEOUT_MS='3000', NORMA_FAKE_LOG=str(self.work / 'log'))
        self.addCleanup(lambda: self.run_cli('stop'))

    def run_cli(self, *args):
        return subprocess.run([str(CLI), *args], cwd=self.work, env=self.env,
                              text=True, capture_output=True, timeout=20)

    def test_help_and_invalid_commands_do_not_start_a_worker(self):
        for args in [('--help',), ('check', '--help')]:
            p = self.run_cli(*args)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertIn('check FILE', p.stdout)
        for args in [('Rules.fst',), ('check',), ('check', 'Rules.fst', '--no-start', '--clean'),
                     ('format', 'Rules.fst'), ('lint', 'Rules.fst')]:
            self.assertEqual(self.run_cli(*args).returncode, 2, args)
        self.assertEqual(self.run_cli('status').returncode, 2)

    def test_no_start_requires_an_existing_service(self):
        result = self.run_cli('check', 'Rules.fst', '--no-start', '--json')
        self.assertEqual(result.returncode, 2)
        self.assertEqual(json.loads(result.stdout)['verdict'], 'error')
        self.assertEqual(self.run_cli('status').returncode, 2)

    def test_cold_clients_converge_and_replace_other_target(self):
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda _: self.run_cli('check', 'Rules.fst', '--json'), range(8)))
        for p in results:
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        checks = [json.loads(p.stdout) for p in results]
        self.assertEqual(len({r['worker_pid'] for r in checks}), 1)
        self.assertEqual(len({r['request_id'] for r in checks}), 8)
        (self.work / 'Other.fst').write_text(VALID)
        no_start = self.run_cli('check', 'Other.fst', '--no-start', '--json')
        self.assertEqual(no_start.returncode, 2, no_start.stdout + no_start.stderr)
        self.assertNotEqual(json.loads(no_start.stdout)['verdict'], 'verified')
        self.assertEqual(json.loads(self.run_cli('status').stdout)['worker_pid'], checks[0]['worker_pid'])
        other = self.run_cli('check', 'Other.fst', '--json')
        self.assertEqual(other.returncode, 0, other.stdout + other.stderr)
        other_json = json.loads(other.stdout)
        self.assertEqual(other_json['verdict'], 'verified')
        self.assertNotEqual(other_json['worker_pid'], checks[0]['worker_pid'])
        self.assertEqual(json.loads(self.run_cli('status').stdout)['worker_pid'], other_json['worker_pid'])

    def test_readable_output_and_exit_codes(self):
        p = self.run_cli('check', 'Rules.fst')
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn('verified', p.stdout.lower())
        self.assertNotIn('"verdict"', p.stdout)
        (self.work / 'Rules.fst').write_text(INVALID)
        p = self.run_cli('check', 'Rules.fst')
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn('Subtyping', p.stdout)
        self.assertIn('19', p.stdout)
        self.assertIn('Rules.fst', p.stdout)
        p = self.run_cli('check', 'missing.fst')
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
        self.assertNotIn('"verdict"', p.stdout)

    def test_absent_service_start_failure_is_inconclusive(self):
        self.env['NORMA_FAKE_START'] = 'wrong-version'
        p = self.run_cli('check', 'Rules.fst', '--json')
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
        self.assertNotIn(json.loads(p.stdout)['verdict'], ('verified', 'failed'))
        self.assertEqual(self.run_cli('status').returncode, 2)

    def test_dead_worker_replaced_before_next_request(self):
        first = self.run_cli('check', 'Rules.fst', '--json')
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        pid = json.loads(first.stdout)['worker_pid']
        os.kill(pid, 9)
        import time
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            status = Path('/proc', str(pid), 'status')
            if not status.exists() or '\nState:\tZ' in status.read_text():
                break
            time.sleep(.01)
        p = self.run_cli('check', 'Rules.fst', '--json')
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertNotEqual(pid, json.loads(p.stdout)['worker_pid'])

    def test_no_restart_after_request_sent_to_unresponsive_service(self):
        runtime = Path('/tmp') / f'norma-{os.getuid()}' / hashlib.sha256(str(self.work.resolve()).encode()).hexdigest()
        runtime.mkdir(mode=0o700, parents=True, exist_ok=True)
        path = runtime / 'socket'
        server = socket.socket(socket.AF_UNIX)
        server.bind(str(path))
        server.listen()
        received = []
        def drop_reply():
            client, _ = server.accept()
            with client:
                received.append(client.recv(65536))
        thread = threading.Thread(target=drop_reply)
        thread.start()
        try:
            p = self.run_cli('check', 'Rules.fst', '--json')
            thread.join(timeout=5)
            self.assertFalse(thread.is_alive())
            self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
            self.assertEqual(len(received), 1)
            self.assertEqual(json.loads(received[0])['command'], 'env-v1:check')
            self.assertFalse((self.work / 'log').exists())
        finally:
            server.close()
            path.unlink(missing_ok=True)

    def test_ambiguous_worker_failure_is_not_retried(self):
        self.assertEqual(self.run_cli('check', 'Rules.fst', '--json').returncode, 0)
        (self.work / 'Rules.fst').write_text(VALID + '// FAKE_CRASH\n')
        result = self.run_cli('check', 'Rules.fst', '--json')
        self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
        requests = [json.loads(line)['request'] for line in (self.work / 'log').read_text().splitlines()]
        self.assertEqual(sum('FAKE_CRASH' in r.get('args', {}).get('code', '') for r in requests), 1)
        (self.work / 'Rules.fst').write_text(VALID)
        self.assertEqual(self.run_cli('check', 'Rules.fst', '--json').returncode, 0)


if __name__ == '__main__':
    unittest.main(verbosity=2)
