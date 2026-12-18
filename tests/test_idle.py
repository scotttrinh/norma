#!/usr/bin/env python3
import fcntl
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / 'fcheck'
VALID = json.loads((ROOT / 'fixtures/requests').read_text().splitlines()[0])['args']['code']


class IdleShutdown(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='fcheck-idle-')
        self.addCleanup(self.temp.cleanup)
        self.work = Path(self.temp.name)
        self.target = self.work / 'Rules.fst'
        self.target.write_text(VALID)
        self.env = os.environ.copy()
        self.env.update(FCHECK_FSTAR=str(ROOT / 'tests/fake-bin/fstar.exe'), FCHECK_TIMEOUT_MS='3000',
                        FCHECK_IDLE_TIMEOUT_MS='500', FCHECK_FAKE_LOG=str(self.work / 'log'))
        self.addCleanup(lambda: self.run_cli('stop'))

    def run_cli(self, *args):
        return subprocess.run([str(CLI), *args], cwd=self.work, env=self.env,
                              text=True, capture_output=True, timeout=15)

    def test_idle_worker_is_reaped_and_shorthand_restarts(self):
        first = self.run_cli('Rules.fst', '--json')
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        pid = json.loads(first.stdout)['worker_pid']
        deadline = time.monotonic() + 5
        while Path('/proc', str(pid)).exists() and time.monotonic() < deadline:
            time.sleep(.05)
        self.assertFalse(Path('/proc', str(pid)).exists(), 'idle worker was not reaped')
        self.assertEqual(self.run_cli('status').returncode, 2)
        second = self.run_cli('Rules.fst', '--json')
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.assertNotEqual(json.loads(second.stdout)['worker_pid'], pid)

    def test_check_longer_than_idle_timeout_finishes_and_resets_deadline(self):
        self.target.write_text(VALID + '// FAKE_DELAY\n')
        p = self.run_cli('Rules.fst', '--json')
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        pid = json.loads(p.stdout)['worker_pid']
        status = self.run_cli('status')
        self.assertEqual(status.returncode, 0, status.stdout + status.stderr)
        self.assertEqual(json.loads(status.stdout)['worker_pid'], pid)
        deadline = time.monotonic() + 5
        while Path('/proc', str(pid)).exists() and time.monotonic() < deadline:
            time.sleep(.05)
        self.assertFalse(Path('/proc', str(pid)).exists(), 'worker did not expire after active check')

    def test_cold_start_waits_for_retiring_service_lock(self):
        self.env['FCHECK_IDLE_TIMEOUT_MS'] = '3000'
        runtime = (Path('/tmp') / f'fcheck-{os.getuid()}' /
                   hashlib.sha256(str(self.work.resolve()).encode()).hexdigest())
        runtime.mkdir(mode=0o700, parents=True, exist_ok=True)
        lockpath = runtime / 'lock'
        with open(lockpath, 'w') as lock:
            os.chmod(lockpath, 0o600)
            fcntl.lockf(lock, fcntl.LOCK_EX)
            proc = subprocess.Popen([str(CLI), 'Rules.fst', '--json'], cwd=self.work, env=self.env,
                                    text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            try:
                time.sleep(.4)
                self.assertIsNone(proc.poll(), 'startup must wait until the retiring lock is released')
                fcntl.lockf(lock, fcntl.LOCK_UN)
                stdout, stderr = proc.communicate(timeout=10)
                self.assertEqual(proc.returncode, 0, stdout + stderr)
                self.assertEqual(json.loads(stdout)['verdict'], 'verified')
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.communicate()

    def test_contended_startup_is_bounded_without_sending_check(self):
        self.env['FCHECK_TIMEOUT_MS'] = '200'
        runtime = (Path('/tmp') / f'fcheck-{os.getuid()}' /
                   hashlib.sha256(str(self.work.resolve()).encode()).hexdigest())
        runtime.mkdir(mode=0o700, parents=True, exist_ok=True)
        lockpath = runtime / 'lock'
        with open(lockpath, 'w') as lock:
            os.chmod(lockpath, 0o600)
            fcntl.lockf(lock, fcntl.LOCK_EX)
            started = time.monotonic()
            p = self.run_cli('Rules.fst', '--json')
            self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
            self.assertLess(time.monotonic() - started, 3)
            self.assertFalse((self.work / 'log').exists(), 'no check should be sent under contention')

    def test_invalid_idle_timeout_is_an_error(self):
        for value in ('0', '-1', 'abc'):
            with self.subTest(value=value):
                self.env['FCHECK_IDLE_TIMEOUT_MS'] = value
                p = self.run_cli('start', 'Rules.fst')
                self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
                self.assertIn('FCHECK_IDLE_TIMEOUT_MS', p.stdout + p.stderr)


if __name__ == '__main__':
    unittest.main(verbosity=2)
