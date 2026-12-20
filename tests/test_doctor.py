#!/usr/bin/env python3
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLI = Path(os.environ.get('NORMA_CLI', ROOT / 'norma')).resolve()
VALID = json.loads((ROOT / 'fixtures/requests').read_text().splitlines()[0])['args']['code']


class DoctorCLI(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='norma-doctor-')
        self.addCleanup(self.temp.cleanup)
        self.work = Path(self.temp.name)
        (self.work / 'Rules.fst').write_text(VALID)
        self.env = os.environ.copy()
        self.env.update(HOME=str(self.work), XDG_RUNTIME_DIR=str(self.work),
                        NORMA_TIMEOUT_MS='10000')
        self.env.pop('NORMA_FSTAR', None)
        self.env.pop('NORMA_FAKE_START', None)

    def run_cli(self, *args):
        return subprocess.run([str(CLI), *args], cwd=self.work, env=self.env,
                              text=True, capture_output=True, timeout=45)

    def doctor(self, expected):
        p = self.run_cli('doctor', '--json')
        self.assertEqual(p.returncode, expected, p.stdout + p.stderr)
        result = json.loads(p.stdout)
        self.assertEqual(result['verdict'], 'ready' if expected == 0 else 'error')
        checks = result['checks']
        self.assertEqual(set(checks), {'toolchain', 'solver', 'protocol', 'runtime'})
        for name, check in checks.items():
            self.assertIsInstance(check['ok'], bool, name)
            self.assertIsInstance(check['message'], str, name)
            self.assertTrue(check['message'].strip(), name)
        return checks

    def compiler_wrapper(self, *, missing_solver=False):
        real = shutil.which('fstar.exe')
        self.assertIsNotNone(real, 'real pinned F* is required')
        wrapper = self.work / 'fstar-wrapper'
        log = self.work / 'compiler-invocations.jsonl'
        wrapper.write_text(
            '#!/usr/bin/env python3\n'
            'import json, os, sys\n'
            'with open(' + repr(str(log)) + ", 'a') as f:\n"
            "    f.write(json.dumps({'pid': os.getpid(), 'args': sys.argv[1:]}) + '\\n')\n"
            + ("if '--locate_z3' in sys.argv:\n"
               "    print('/nonexistent/norma-missing-z3')\n"
               '    sys.exit(0)\n' if missing_solver else '')
            + 'real = ' + repr(real) + '\n'
            + ('extra = [\'--smt\', \'/nonexistent/norma-missing-z3\']\n'
               if missing_solver else 'extra = []\n')
            + 'os.execv(real, [real, *extra, *sys.argv[1:]])\n'
        )
        wrapper.chmod(0o755)
        self.env['NORMA_FSTAR'] = str(wrapper)
        return log

    def test_real_toolchain_success_and_human_output(self):
        checks = self.doctor(0)
        for name, check in checks.items():
            self.assertTrue(check['ok'], (name, check))
        self.assertIn('2026.12.06', checks['toolchain']['message'])
        self.assertRegex(checks['solver']['message'].lower(), r'solver|z3|smt')
        self.assertIn('3', checks['protocol']['message'])
        self.assertEqual(self.run_cli('status').returncode, 2, 'doctor must not start a daemon')
        human = self.run_cli('doctor')
        self.assertEqual(human.returncode, 0, human.stdout + human.stderr)
        for name in ('toolchain', 'solver', 'protocol', 'runtime'):
            self.assertIn(name, human.stdout.lower())
        self.assertNotIn('"checks"', human.stdout)

    def test_missing_compiler_is_actionable(self):
        self.env['NORMA_FSTAR'] = str(self.work / 'missing-fstar')
        checks = self.doctor(2)
        self.assertFalse(checks['toolchain']['ok'])
        message = checks['toolchain']['message'].lower()
        self.assertRegex(message, r'f\*|fstar|compiler')
        self.assertRegex(message, r'install|path|norma_fstar|configur')
        self.assertEqual(self.run_cli('status').returncode, 2)

    def test_missing_solver_is_actionable(self):
        log = self.compiler_wrapper(missing_solver=True)
        checks = self.doctor(2)
        self.assertTrue(checks['toolchain']['ok'], checks)
        self.assertFalse(checks['solver']['ok'], checks)
        message = checks['solver']['message'].lower()
        self.assertRegex(message, r'solver|z3')
        self.assertRegex(message, r'install|path|configur|check')
        self.assertTrue(log.exists(), 'doctor did not invoke the compiler')
        self.assertEqual(self.run_cli('status').returncode, 2)

    def test_unsupported_protocol_is_actionable(self):
        real = shutil.which('fstar.exe')
        self.assertIsNotNone(real)
        wrapper = self.work / 'bad-protocol'
        wrapper.write_text('#!/usr/bin/env python3\nimport os, sys, time\n'
                           "if '--ide' in sys.argv:\n"
                           "    print('{\"kind\":\"protocol-info\",\"version\":999,\"features\":[]}', flush=True)\n"
                           '    time.sleep(120)\n'
                           f'os.execv({real!r}, [{real!r}, *sys.argv[1:]])\n')
        wrapper.chmod(0o755)
        self.env['NORMA_FSTAR'] = str(wrapper)
        checks = self.doctor(2)
        self.assertTrue(checks['toolchain']['ok'], checks)
        self.assertTrue(checks['solver']['ok'], checks)
        self.assertFalse(checks['protocol']['ok'], checks)
        self.assertRegex(checks['protocol']['message'].lower(), r'protocol|full-buffer')
        self.assertRegex(checks['protocol']['message'].lower(), r'install|support')

    def test_invalid_timeout_configuration_is_actionable(self):
        for name in ('NORMA_TIMEOUT_MS', 'NORMA_IDLE_TIMEOUT_MS'):
            with self.subTest(name=name):
                self.env[name] = 'invalid'
                checks = self.doctor(2)
                self.assertFalse(checks['runtime']['ok'], checks)
                self.assertIn(name, checks['runtime']['message'])
                if name == 'NORMA_TIMEOUT_MS':
                    self.env[name] = '10000'
                else:
                    del self.env[name]

    def test_unsafe_runtime_is_actionable(self):
        runtime = (Path('/tmp') / f'norma-{os.getuid()}' /
                   hashlib.sha256(str(self.work.resolve()).encode()).hexdigest())
        runtime.mkdir(mode=0o700, parents=True, exist_ok=True)
        runtime.chmod(0o755)
        try:
            checks = self.doctor(2)
            self.assertFalse(checks['runtime']['ok'], checks)
            self.assertRegex(checks['runtime']['message'].lower(), r'runtime|directory')
            self.assertRegex(checks['runtime']['message'].lower(), r'permission|ownership')
        finally:
            runtime.chmod(0o700)

    def test_doctor_does_not_connect_to_service(self):
        runtime = (Path('/tmp') / f'norma-{os.getuid()}' /
                   hashlib.sha256(str(self.work.resolve()).encode()).hexdigest())
        runtime.mkdir(mode=0o700, parents=True, exist_ok=True)
        path = runtime / 'socket'
        server = socket.socket(socket.AF_UNIX)
        server.bind(str(path))
        server.listen()
        server.settimeout(.1)
        stopped = threading.Event()
        connections = []

        def serve():
            while not stopped.is_set():
                try:
                    client, _ = server.accept()
                except socket.timeout:
                    continue
                with client:
                    connections.append(True)
                    try:
                        client.sendall(b'{"verdict":"error","message":"unexpected connection"}\n')
                    except OSError:
                        pass

        thread = threading.Thread(target=serve)
        thread.start()
        try:
            self.doctor(0)
            stopped.set()
            thread.join(timeout=2)
            server.setblocking(False)
            try:
                client, _ = server.accept()
            except BlockingIOError:
                pass
            else:
                connections.append(True)
                client.close()
            self.assertFalse(connections, 'doctor connected to the daemon socket')
        finally:
            stopped.set()
            thread.join(timeout=2)
            server.close()
            path.unlink(missing_ok=True)

    def test_doctor_does_not_interrupt_an_active_check(self):
        log = self.work / 'active-requests.jsonl'
        self.env.update(NORMA_FSTAR=str(ROOT / 'tests/fake-bin/fstar.exe'), NORMA_FAKE_LOG=str(log))
        self.addCleanup(lambda: self.run_cli('stop'))
        first = self.run_cli('check', 'Rules.fst', '--json')
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        pid = json.loads(first.stdout)['worker_pid']
        (self.work / 'Rules.fst').write_text(VALID + '// FAKE_DELAY\n')
        proc = subprocess.Popen([str(CLI), 'check', 'Rules.fst', '--json'], cwd=self.work, env=self.env,
                                text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline and proc.poll() is None:
                if 'FAKE_DELAY' in log.read_text():
                    break
                time.sleep(.01)
            else:
                self.fail('worker did not receive the delayed check')
            self.compiler_wrapper()
            self.doctor(0)
            stdout, stderr = proc.communicate(timeout=15)
            self.assertEqual(proc.returncode, 0, stdout + stderr)
            self.assertEqual(json.loads(stdout)['worker_pid'], pid)
            self.assertEqual(self.run_cli('status').returncode, 2)
            self.env['NORMA_FSTAR'] = str(ROOT / 'tests/fake-bin/fstar.exe')
            status = self.run_cli('status')
            self.assertEqual(status.returncode, 0, status.stdout + status.stderr)
            self.assertEqual(json.loads(status.stdout)['worker_pid'], pid)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.communicate()

    def test_doctor_uses_independent_processes_and_leaves_warm_session_untouched(self):
        fake_log = self.work / 'worker-requests.jsonl'
        self.env.update(NORMA_FSTAR=str(ROOT / 'tests/fake-bin/fstar.exe'),
                        NORMA_FAKE_LOG=str(fake_log))
        self.addCleanup(lambda: self.run_cli('stop'))
        first = self.run_cli('check', 'Rules.fst', '--json')
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        before = json.loads(first.stdout)
        self.assertEqual(before['verdict'], 'verified')
        initial_requests = fake_log.read_bytes()
        log = self.compiler_wrapper()
        checks = self.doctor(0)
        self.assertTrue(all(check['ok'] for check in checks.values()), checks)
        self.assertEqual(fake_log.read_bytes(), initial_requests, 'doctor sent a request to the warm worker')
        calls = [json.loads(line) for line in log.read_text().splitlines()]
        self.assertTrue(any('--ide' in call['args'] for call in calls), calls)
        self.assertTrue(any('--version' in call['args'] for call in calls), calls)
        self.assertTrue(all(call['pid'] != before['worker_pid'] for call in calls), calls)
        self.assertEqual(self.run_cli('status').returncode, 2)
        self.env['NORMA_FSTAR'] = str(ROOT / 'tests/fake-bin/fstar.exe')
        status = self.run_cli('status')
        self.assertEqual(status.returncode, 0, status.stdout + status.stderr)
        current = json.loads(status.stdout)
        self.assertEqual(current['worker_pid'], before['worker_pid'])
        self.assertEqual(current['generation'], before['generation'])
        after = self.run_cli('check', 'Rules.fst', '--json')
        self.assertEqual(after.returncode, 0, after.stdout + after.stderr)
        after = json.loads(after.stdout)
        self.assertEqual(after['verdict'], 'verified')
        self.assertEqual(after['worker_pid'], before['worker_pid'])
        self.assertEqual(after['generation'], before['generation'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
