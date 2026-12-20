#!/usr/bin/env python3
import fcntl
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import threading
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLI = Path(os.environ.get('NORMA_CLI', ROOT / 'norma')).resolve()
FAKE = ROOT / 'tests/fake-bin/fstar.exe'


class EnvironmentFingerprintTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='norma-env-')
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name).resolve()
        (self.work / '.git').mkdir()
        self.target = self.work / 'Target.fst'
        self.target.write_text(json.loads((ROOT / 'fixtures/requests').read_text().splitlines()[0])['args']['code'])
        self.log = self.work / 'compiler-args'
        self.compiler = self.work / 'compiler'
        self.write_compiler(self.compiler)
        self.bindir = self.work / 'bin'
        self.bindir.mkdir()
        self.solver = self.bindir / 'z3'
        self.write_solver(self.solver)
        self.env = os.environ.copy()
        for key in ('FSTAR_HOME', 'FSTAR_LIB', 'OCAMLPATH', 'Z3',
                    'FSTAR_OPTIONS', 'FSTAR_FLAGS', 'FSTAR_ARGS'):
            self.env.pop(key, None)
        self.env['PATH'] = str(self.bindir) + ':' + self.env.get('PATH', '/usr/bin:/bin')
        self.env['NORMA_FSTAR'] = str(self.compiler)
        self.addCleanup(self.cli, 'stop')

    def write_compiler(self, path):
        path.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> ' +
                        repr(str(self.log)) + '\nexec ' + repr(str(FAKE)) + ' "$@"\n')
        path.chmod(0o755)

    def write_solver(self, path):
        path.write_text('#!/bin/sh\nexit 0\n')
        path.chmod(0o755)

    def cli(self, *args, env=None):
        return subprocess.run([str(CLI), *map(str, args)], cwd=self.work,
                              env=self.env if env is None else env, text=True,
                              capture_output=True, timeout=30)

    def start(self):
        p = self.cli('start', self.target)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        p = self.cli('check', self.target, '--json', '--no-start')
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        pid = json.loads(p.stdout)['worker_pid']
        self.assertIsNotNone(pid)
        return pid

    def assert_mismatch(self, env, pid, *, baseline_valid=True):
        for args in (('start', self.target),
                     ('check', self.target, '--json', '--no-start'), ('status',)):
            with self.subTest(args=args):
                p = self.cli(*args, env=env)
                self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
                self.assertIn('norma stop', p.stdout + p.stderr)
                self.assertNotIn('env-secret-value', p.stdout + p.stderr)
        if baseline_valid:
            status = self.cli('status')
            self.assertEqual(status.returncode, 0, status.stdout + status.stderr)
            self.assertEqual(json.loads(status.stdout)['worker_pid'], pid)
        else:
            os.kill(pid, 0)
            replacement = self.cli('check', self.target, '--json', env=env)
            self.assertEqual(replacement.returncode, 0, replacement.stdout + replacement.stderr)
            self.assertNotEqual(json.loads(replacement.stdout)['worker_pid'], pid)

    def test_environment_changes_are_incompatible_and_do_not_replace_worker(self):
        pid = self.start()
        for key in ('PATH', 'FSTAR_HOME', 'FSTAR_LIB', 'OCAMLPATH', 'Z3'):
            for value in ('', 'env-secret-value'):
                with self.subTest(key=key, value=value):
                    changed = self.env.copy()
                    changed[key] = (self.env['PATH'] + ':' + value if key == 'PATH' else value)
                    self.assert_mismatch(changed, pid)
        check = self.cli('check', self.target, '--json', '--no-start')
        self.assertEqual(check.returncode, 0, check.stdout + check.stderr)
        self.assertEqual(json.loads(check.stdout)['worker_pid'], pid)

    def test_dynamic_loader_environment_changes_do_not_replace_worker(self):
        names = ('LD_PRELOAD', 'DYLD_INSERT_LIBRARIES', 'DYLD_FALLBACK_LIBRARY_PATH',
                 'LD_LIBRARY_PATH', 'DYLD_LIBRARY_PATH')
        for name in names:
            self.env.pop(name, None)
        pid = self.start()
        for name in names:
            with self.subTest(name=name):
                env = self.env.copy()
                env[name] = '' if name in ('LD_PRELOAD', 'DYLD_INSERT_LIBRARIES') else str(self.work)
                self.assert_mismatch(env, pid)

    def test_compiler_realpath_alias_is_equivalent_but_replacement_is_not(self):
        pid = self.start()
        alias = self.work / 'compiler-alias'
        alias.symlink_to(self.compiler)
        env = self.env.copy()
        env['NORMA_FSTAR'] = str(alias)
        p = self.cli('check', self.target, '--json', '--no-start', env=env)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(json.loads(p.stdout)['worker_pid'], pid)
        replacement = self.work / 'replacement'
        self.write_compiler(replacement)
        replacement.replace(self.compiler)
        self.assert_mismatch(self.env, pid, baseline_valid=False)
        self.assertNotIn('--version', self.log.read_text())

    def test_adding_nonexecutable_bundled_solver_is_incompatible(self):
        install = self.work / 'install'
        compiler = install / 'bin' / 'fstar.exe'
        compiler.parent.mkdir(parents=True)
        self.write_compiler(compiler)
        self.env['NORMA_FSTAR'] = str(compiler)
        pid = self.start()
        solver = install / 'lib' / 'fstar' / 'z3-5.3.0' / 'bin' / 'z3'
        solver.parent.mkdir(parents=True)
        solver.write_text('#!/bin/sh\nexit 0\n')
        solver.chmod(0o644)
        self.assert_mismatch(self.env, pid, baseline_valid=False)

    def test_adding_uppercase_solver_on_case_insensitive_path_is_incompatible(self):
        probe = self.work / 'case-probe'
        probe.touch()
        if not (self.work / 'CASE-PROBE').exists():
            self.skipTest('filesystem is case-sensitive')
        self.solver.unlink()
        pid = self.start()
        self.write_solver(self.bindir / 'Z3')
        self.assert_mismatch(self.env, pid, baseline_valid=False)

    def test_path_resolved_solver_replacement_is_incompatible(self):
        pid = self.start()
        replacement = self.work / 'replacement-z3'
        self.write_solver(replacement)
        replacement.replace(self.solver)
        self.assert_mismatch(self.env, pid, baseline_valid=False)

    def test_solver_replacement_during_check_is_inconclusive(self):
        self.target.write_text(self.target.read_text() + '\n// FAKE_DELAY\n')
        marker = self.work / 'requests'
        self.env['NORMA_FAKE_LOG'] = str(marker)
        started = self.cli('start', self.target)
        self.assertEqual(started.returncode, 0, started.stdout + started.stderr)
        proc = subprocess.Popen([str(CLI), 'check', str(self.target), '--json', '--no-start'],
                                cwd=self.work, env=self.env, text=True,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            deadline = time.monotonic() + 10
            while not marker.exists() and proc.poll() is None and time.monotonic() < deadline:
                time.sleep(.01)
            self.assertTrue(marker.exists(), 'fake compiler did not receive the request')
            replacement = self.work / 'replacement-z3'
            self.write_solver(replacement)
            replacement.replace(self.solver)
            out, err = proc.communicate(timeout=15)
            self.assertEqual(proc.returncode, 2, out + err)
            self.assertNotEqual(json.loads(out).get('verdict'), 'verified')
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.communicate()

    def test_path_resolved_versioned_solver_replacement_is_incompatible(self):
        solver = self.bindir / 'z3-5.3.0'
        self.write_solver(solver)
        pid = self.start()
        replacement = self.work / 'replacement-versioned-z3'
        self.write_solver(replacement)
        replacement.replace(solver)
        self.assert_mismatch(self.env, pid, baseline_valid=False)

    def test_fstar_flags_are_unsupported(self):
        env = self.env.copy()
        env['FSTAR_FLAGS'] = '--lax'
        for args in (('start', self.target), ('check', self.target, '--json'),
                     ('check', self.target, '--json', '--no-start'),
                     ('check', self.target, '--json', '--clean')):
            with self.subTest(args=args):
                p = self.cli(*args, env=env)
                self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
                self.assertIn('FSTAR_FLAGS', p.stdout + p.stderr)
                self.assertNotIn('--lax', p.stdout + p.stderr)
                self.assertNotIn('verified', p.stdout)
        self.assertFalse(self.log.exists(), 'unsupported flags launched compiler')

    def test_conclusive_reply_without_fingerprint_is_rejected(self):
        project_id = hashlib.sha256(str(self.work).encode()).hexdigest()
        runtime = Path('/tmp') / f'norma-{os.getuid()}' / project_id
        runtime.mkdir(mode=0o700, parents=True, exist_ok=True)
        socket_path = runtime / 'socket'
        requests = []
        with socket.socket(socket.AF_UNIX) as server:
            server.bind(str(socket_path))
            server.listen()
            server.settimeout(10)

            def malformed_server():
                try:
                    for _ in range(3):
                        conn, _ = server.accept()
                        with conn, conn.makefile() as stream:
                            requests.append(json.loads(stream.readline()))
                            conn.sendall(b'{"verdict":"verified","proof_policy":"not_checked"}\n')
                except socket.timeout:
                    pass

            thread = threading.Thread(target=malformed_server, daemon=True)
            thread.start()
            try:
                for flags in (('--no-start',), ()):
                    with self.subTest(flags=flags):
                        p = self.cli('check', self.target, '--json', *flags)
                        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
                        self.assertIn('norma stop', p.stdout + p.stderr)
                        self.assertNotEqual(json.loads(p.stdout).get('verdict'), 'verified')
                thread.join(timeout=12)
                self.assertFalse(thread.is_alive(), 'malformed daemon did not receive requests')
                self.assertEqual(len(requests), 3)
                self.assertEqual(requests[-1]['command'], 'replace-if-mismatch-v1')
            finally:
                socket_path.unlink(missing_ok=True)

    def test_old_daemon_rejects_new_clients_instead_of_verifying(self):
        project_id = hashlib.sha256(str(self.work).encode()).hexdigest()
        runtime = Path('/tmp') / f'norma-{os.getuid()}' / project_id
        runtime.mkdir(mode=0o700, parents=True, exist_ok=True)
        socket_path = runtime / 'socket'
        lockfd = os.open(runtime / 'lock', os.O_RDWR | os.O_CREAT, 0o600)
        requests = []
        try:
            fcntl.lockf(lockfd, fcntl.LOCK_EX)
            with socket.socket(socket.AF_UNIX) as server:
                server.bind(str(socket_path))
                server.listen()
                server.settimeout(10)

                def legacy():
                    try:
                        for _ in range(5):
                            conn, _ = server.accept()
                            with conn, conn.makefile() as stream:
                                request = json.loads(stream.readline())
                                requests.append(request)
                                command = request.get('command')
                                if command == 'status':
                                    response = {'verdict': 'ready', 'path': str(self.target),
                                                'include': None, 'include_roots': [],
                                                'proof_policy': 'not_checked', 'worker_pid': 123}
                                elif command == 'check':
                                    response = {'verdict': 'verified', 'worker_pid': 123}
                                else:
                                    response = {'verdict': 'error', 'message': 'unknown command'}
                                conn.sendall((json.dumps(response) + '\n').encode())
                    except socket.timeout:
                        pass

                thread = threading.Thread(target=legacy, daemon=True)
                thread.start()
                try:
                    for args in (('check', self.target, '--json', '--no-start'),
                                 ('check', self.target, '--json'), ('status',),
                                 ('start', self.target)):
                        with self.subTest(args=args):
                            p = self.cli(*args)
                            self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
                            self.assertIn('norma stop', p.stdout + p.stderr)
                            self.assertNotIn('verified', p.stdout)
                    thread.join(timeout=12)
                    self.assertFalse(thread.is_alive(), 'legacy daemon did not receive requests')
                    self.assertEqual(len(requests), 5)
                    self.assertIn('replace-if-mismatch-v1', [request.get('command') for request in requests])
                    self.assertNotIn('check', [request.get('command') for request in requests])
                finally:
                    socket_path.unlink(missing_ok=True)
        finally:
            os.close(lockfd)

    def test_unknown_config_and_options_fail_without_override(self):
        config = self.work / 'project.fst.config.json'
        for content in ({'unknown': True}, {'options': ['--unknown-option']}):
            with self.subTest(content=content):
                config.write_text(json.dumps(content))
                for args in (('start', self.target), ('check', self.target, '--json'),
                             ('check', self.target, '--json', '--no-start'),
                             ('check', self.target, '--json', '--clean')):
                    p = self.cli(*args)
                    self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
                    self.assertNotIn('verified', p.stdout)


if __name__ == '__main__':
    unittest.main()
