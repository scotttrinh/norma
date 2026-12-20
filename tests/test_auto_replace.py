import hashlib
import json
import os
import socket
import threading
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / 'norma'


class AutoReplaceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name).resolve()
        self.env = os.environ.copy()
        self.a = self.work / 'A.fst'
        self.b = self.work / 'B.fst'
        self.a.write_text('module A\nlet x = 1\n')
        self.b.write_text('module B\nlet x = 1\n')
        self.addCleanup(self.cli, 'stop')

    def cli(self, *args, env=None):
        return subprocess.run([str(CLI), *map(str, args)], cwd=self.work,
                              env=self.env if env is None else env,
                              capture_output=True, text=True, timeout=30)

    def check(self, target, *flags, env=None, expected=0):
        p = self.cli('check', target, '--json', *flags, env=env)
        self.assertEqual(p.returncode, expected, p.stdout + p.stderr)
        return json.loads(p.stdout)

    def test_target_switch_replaces_only_in_auto_mode(self):
        first = self.check(self.a)
        self.assertNotIn('session_protocol', first)
        self.check(self.b, '--no-start', expected=2)
        self.assertEqual(json.loads(self.cli('status').stdout)['worker_pid'], first['worker_pid'])
        second = self.check(self.b)
        self.assertEqual(second['path'], str(self.b))
        self.assertNotEqual(second['worker_pid'], first['worker_pid'])

    def test_policy_switch_replaces_only_in_auto_mode(self):
        first = self.check(self.a)
        (self.work / 'strict.fst.config.json').write_text('{"options":["--report_assumes","error"]}')
        self.check(self.a, '--no-start', expected=2)
        self.assertEqual(json.loads(self.cli('status').stdout)['worker_pid'], first['worker_pid'])
        second = self.check(self.a)
        self.assertEqual(second['proof_policy'], 'report_assumes_error')
        self.assertNotEqual(second['worker_pid'], first['worker_pid'])

    def test_include_order_switch_replaces_only_in_auto_mode(self):
        first_root = self.work / 'first'
        second_root = self.work / 'second'
        first_root.mkdir()
        second_root.mkdir()
        first_flags = ('--include', first_root, '--include', second_root)
        second_flags = ('--include', second_root, '--include', first_root)
        first = self.check(self.a, *first_flags)
        self.check(self.a, *second_flags, '--no-start', expected=2)
        self.assertEqual(json.loads(self.cli('status').stdout)['worker_pid'], first['worker_pid'])
        second = self.check(self.a, *second_flags)
        self.assertNotEqual(second['worker_pid'], first['worker_pid'])
        self.assertEqual(json.loads(self.cli('status').stdout)['include_roots'],
                         [str(second_root), str(first_root)])

    def test_replacement_detects_protocol_mismatch(self):
        first = self.check(self.a)
        status = json.loads(self.cli('status').stdout)
        runtime = Path('/tmp') / f'norma-{os.getuid()}' / hashlib.sha256(str(self.work).encode()).hexdigest()
        with socket.socket(socket.AF_UNIX) as client:
            client.connect(str(runtime / 'socket'))
            request = {'command': 'replace-if-mismatch-v1', 'fingerprint': status['fingerprint'],
                       'path': str(self.a), 'include': None, 'proof_policy': 'not_checked',
                       'snapshot_protocol': 2, 'session_protocol': 99}
            client.sendall((json.dumps(request) + '\n').encode())
            with client.makefile() as stream:
                self.assertEqual(json.loads(stream.readline())['verdict'], 'stopped')
        second = self.check(self.a)
        self.assertNotEqual(first['worker_pid'], second['worker_pid'])

    def test_replacement_retry_is_bounded(self):
        runtime = Path('/tmp') / f'norma-{os.getuid()}' / hashlib.sha256(str(self.work).encode()).hexdigest()
        runtime.mkdir(mode=0o700, parents=True, exist_ok=True)
        socket_path = runtime / 'socket'
        commands = []
        with socket.socket(socket.AF_UNIX) as server:
            server.bind(str(socket_path))
            server.listen()
            server.settimeout(5)

            def disagree():
                for _ in range(3):
                    conn, _ = server.accept()
                    with conn, conn.makefile() as stream:
                        command = json.loads(stream.readline())['command']
                        commands.append(command)
                        response = ({'verdict': 'stopped'} if command == 'replace-if-mismatch-v1'
                                    else {'verdict': 'error', 'message':
                                          'target does not match running session; run norma stop first'})
                        conn.sendall((json.dumps(response) + '\n').encode())

            thread = threading.Thread(target=disagree, daemon=True)
            thread.start()
            try:
                self.check(self.a, expected=2)
                thread.join(timeout=6)
                self.assertFalse(thread.is_alive())
                self.assertEqual(commands, ['env-v1:check', 'replace-if-mismatch-v1', 'env-v1:check'])
            finally:
                socket_path.unlink(missing_ok=True)

    def test_plain_success_is_one_line(self):
        p = self.cli('check', self.a)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(p.stdout, f'Verified {self.a}\n')

    def test_environment_switch_replaces_only_in_auto_mode(self):
        first = self.check(self.a)
        env = self.env.copy()
        env['FSTAR_HOME'] = str(self.work)
        self.check(self.a, '--no-start', env=env, expected=2)
        self.assertEqual(self.cli('status', env=env).returncode, 2)
        self.assertEqual(json.loads(self.cli('status').stdout)['worker_pid'], first['worker_pid'])
        second = self.check(self.a, env=env)
        self.assertNotEqual(second['worker_pid'], first['worker_pid'])
        self.assertEqual(json.loads(self.cli('status', env=env).stdout)['worker_pid'], second['worker_pid'])


if __name__ == '__main__':
    unittest.main()
