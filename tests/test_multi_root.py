#!/usr/bin/env python3
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import shutil
import tempfile
import threading
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLI = Path(os.environ.get('NORMA_CLI', ROOT / 'norma')).resolve()
TARGET = 'module Target\nlet answer : nat = Dep.value\n'
POSITIVE = 'module Dep\nlet value : nat = 1\n'
NEGATIVE = 'module Dep\nlet value : int = -1\n'


class MultiRootRealFStar(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='norma-multi-root-')
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name).resolve()
        (self.work / '.git').mkdir()
        self.roots = [self.work / 'first', self.work / 'second']
        for root in self.roots:
            root.mkdir()
        self.target = self.work / 'Target.fst'
        self.target.write_text(TARGET)
        self.env = os.environ.copy()
        self.env.update(HOME=str(self.work), XDG_RUNTIME_DIR=str(self.work), NORMA_TIMEOUT_MS='30000')
        self.env.pop('NORMA_FSTAR', None)
        self.addCleanup(self.cli, 'stop')

    def cli(self, *args):
        return subprocess.run([str(CLI), *map(str, args)], cwd=self.work, env=self.env,
                              capture_output=True, text=True, timeout=90)

    def includes(self, roots=None):
        return [item for root in (self.roots if roots is None else roots)
                for item in ('--include', str(root))]

    def direct(self, expected, roots=None, policy=False):
        args = ['fstar.exe', *self.includes(roots)]
        if policy:
            args += ['--report_assumes', 'error']
        result = subprocess.run([*args, str(self.target)], cwd=self.work, env=self.env,
                                capture_output=True, text=True, timeout=90)
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)

    def check(self, expected, *flags, roots=None, configured=False):
        includes = [] if configured else self.includes(roots)
        p = self.cli('check', self.target, *includes, '--json', *flags)
        self.assertEqual(p.returncode, expected, p.stdout + p.stderr)
        result = json.loads(p.stdout)
        self.assertEqual(result['verdict'], {0: 'verified', 1: 'failed'}[expected])
        return result

    def assert_inconclusive(self, p):
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
        self.assertTrue(p.stdout.strip(), p.stderr)
        self.assertNotIn(json.loads(p.stdout).get('verdict'), ('verified', 'failed'))

    def test_duplicate_implementations_last_include_wins_like_fstar(self):
        (self.roots[0] / 'Dep.fst').write_text(POSITIVE)
        (self.roots[1] / 'Dep.fst').write_text(NEGATIVE)
        for roots, expected in ((self.roots, 1), (self.roots[::-1], 0)):
            with self.subTest(roots=roots):
                self.cli('stop')
                self.direct(expected, roots)
                warm = self.check(expected, roots=roots)
                self.assertIsNotNone(warm['worker_pid'])
                self.check(expected, '--no-start', roots=roots)
                self.check(expected, '--clean', roots=roots)

    def test_interface_preferred_over_implementation_in_either_root_order(self):
        (self.roots[0] / 'Dep.fst').write_text(NEGATIVE)
        (self.roots[1] / 'Dep.fsti').write_text('module Dep\nval value : nat\n')
        for roots in (self.roots, self.roots[::-1]):
            with self.subTest(roots=roots):
                self.cli('stop')
                self.direct(0, roots)
                self.check(0, roots=roots)
                self.check(0, '--clean', roots=roots)

    def test_changes_in_each_root_restart_worker_and_match_fresh(self):
        dep = self.roots[0] / 'Dep.fst'
        dep.write_text(POSITIVE)
        extra = self.roots[1] / 'Extra.fst'
        extra.write_text('module Extra\nlet value = 1\n')
        first = self.check(0)
        self.assertIsNotNone(first['worker_pid'])
        for path, content, expected in ((dep, NEGATIVE, 1),
                                        (extra, 'module Extra\nlet value = 2\n', 1),
                                        (dep, POSITIVE, 0)):
            with self.subTest(path=path, content=content):
                path.write_text(content)
                self.direct(expected)
                current = self.check(expected, '--no-start')
                self.assertNotEqual(first['worker_pid'], current['worker_pid'])
                self.check(expected, '--clean')
                first = current

    def test_order_is_session_identity_and_stop_restart_changes_it(self):
        (self.roots[0] / 'Dep.fst').write_text(POSITIVE)
        (self.roots[1] / 'Dep.fst').write_text(NEGATIVE)
        started = self.cli('start', self.target, *self.includes())
        self.assertEqual(started.returncode, 0, started.stdout + started.stderr)
        first = self.check(1, '--no-start')
        equivalent = ['first/./', './second//']
        self.assertEqual(self.check(1, '--no-start', roots=equivalent)['worker_pid'], first['worker_pid'])
        reversed_roots = self.roots[::-1]
        self.assert_inconclusive(self.cli('check', self.target, *self.includes(reversed_roots),
                                          '--no-start', '--json'))
        self.assert_inconclusive(self.cli('check', self.target, *self.includes(reversed_roots), '--json'))
        self.assertEqual(self.cli('stop').returncode, 0)
        self.direct(0, reversed_roots)
        second = self.check(0, roots=reversed_roots)
        self.assertNotEqual(first['worker_pid'], second['worker_pid'])

    def test_configured_roots_and_explicit_roots_have_same_semantics_and_identity(self):
        (self.roots[0] / 'Dep.fst').write_text(POSITIVE)
        (self.roots[1] / 'Dep.fst').write_text(NEGATIVE)
        config = self.work / 'project.fst.config.json'
        config.write_text(json.dumps({'include_dirs': ['first', 'second']}))
        self.direct(1)
        configured = self.check(1, configured=True)
        self.assertEqual(configured['config_path'], str(config))
        explicit = self.check(1, '--no-start')
        self.assertEqual(explicit['worker_pid'], configured['worker_pid'])
        self.check(1, '--clean', configured=True)
        self.check(1, '--clean')

    def test_strict_policy_and_target_interface_fallback(self):
        (self.roots[0] / 'Dep.fst').write_text(POSITIVE)
        config = self.work / 'project.fst.config.json'
        config.write_text(json.dumps({'include_dirs': ['first', 'second'],
                                      'options': ['--report_assumes', 'error']}))
        self.target.write_text('module Target\nlet answer : nat = admit ()\n')
        for interface in (False, True):
            with self.subTest(interface=interface):
                if interface:
                    (self.roots[1] / 'Target.fsti').write_text('module Target\nval answer : nat\n')
                self.direct(1, policy=True)
                for flags in ((), ('--no-start',), ('--clean',)):
                    result = self.check(1, *flags, configured=True)
                    self.assertEqual(result['proof_policy'], 'report_assumes_error')
                    self.assertIn(335, [d.get('code') for d in result['diagnostics']])
                    if interface:
                        self.assertIsNone(result['worker_pid'])
                explicit = self.check(1, '--clean')
                self.assertEqual(explicit['proof_policy'], 'report_assumes_error')

    def test_target_interface_in_second_root_forces_fresh_checks(self):
        (self.roots[0] / 'Dep.fst').write_text(POSITIVE)
        first = self.check(0)
        self.assertIsNotNone(first['worker_pid'])
        interface = self.roots[1] / 'Target.fsti'
        for signature, expected in (('nat', 0), ('bool', 1)):
            with self.subTest(signature=signature):
                interface.write_text(f'module Target\nval answer : {signature}\n')
                self.direct(expected)
                for flags in ((), ('--no-start',), ('--clean',)):
                    self.assertIsNone(self.check(expected, *flags)['worker_pid'])
        interface.unlink()
        self.assertIsNotNone(self.check(0, '--no-start')['worker_pid'])

    def test_target_and_sibling_interface_in_either_root_use_fresh_compiler(self):
        for index, root in enumerate(self.roots):
            with self.subTest(root=root):
                self.cli('stop')
                dep = self.roots[1 - index] / 'Dep.fst'
                dep.write_text(POSITIVE)
                original_target = self.target
                self.target = root / 'Target.fst'
                self.target.write_text(TARGET)
                interface = root / 'Target.fsti'
                try:
                    for signature, expected in (('nat', 0), ('bool', 1)):
                        interface.write_text(f'module Target\nval answer : {signature}\n')
                        self.direct(expected)
                        for flags in ((), ('--no-start',), ('--clean',)):
                            result = self.check(expected, *flags)
                            self.assertIsNone(result['worker_pid'])
                finally:
                    self.cli('stop')
                    interface.unlink(missing_ok=True)
                    self.target.unlink(missing_ok=True)
                    self.target = original_target
                    dep.unlink(missing_ok=True)

    def test_multi_root_request_cannot_reuse_legacy_multi_root_daemon(self):
        import fcntl

        runtime = Path('/tmp') / f'norma-{os.getuid()}' / hashlib.sha256(str(self.work.resolve()).encode()).hexdigest()
        runtime.mkdir(mode=0o700, parents=True, exist_ok=True)
        socket_path = runtime / 'socket'
        roots = [str(root.resolve()) for root in self.roots]
        requests = []
        self.env['NORMA_FSTAR'] = str(ROOT / 'tests/fake-bin/fstar.exe')
        lockfd = os.open(runtime / 'lock', os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.lockf(lockfd, fcntl.LOCK_EX)
            with socket.socket(socket.AF_UNIX) as server:
                server.bind(str(socket_path))
                server.listen()
                server.settimeout(10)

                def legacy():
                    try:
                        for _ in range(4):
                            conn, _ = server.accept()
                            with conn, conn.makefile() as stream:
                                request = json.loads(stream.readline())
                                requests.append(request)
                                command = request.get('command')
                                if command == 'status':
                                    result = {'verdict': 'ready', 'path': str(self.target.resolve()),
                                              'include': roots, 'include_roots': roots,
                                              'proof_policy': 'not_checked'}
                                elif (command == 'verify-project-v1' and
                                      request.get('path') == str(self.target.resolve()) and
                                      request.get('include') == roots):
                                    result = {'verdict': 'verified', 'proof_policy': 'not_checked'}
                                else:
                                    result = {'verdict': 'error', 'message': 'unknown command'}
                                conn.sendall((json.dumps(result) + '\n').encode())
                    except socket.timeout:
                        pass

                thread = threading.Thread(target=legacy, daemon=True)
                thread.start()
                try:
                    with socket.socket(socket.AF_UNIX) as probe:
                        probe.connect(str(socket_path))
                        probe.sendall((json.dumps({'command': 'verify-project-v1',
                                                   'path': str(self.target.resolve()),
                                                   'include': roots}) + '\n').encode())
                        with probe.makefile() as stream:
                            self.assertEqual(json.loads(stream.readline())['verdict'], 'verified')
                    for flags in (('--no-start',), ()):
                        p = self.cli('check', self.target, *self.includes(), *flags, '--json')
                        self.assert_inconclusive(p)
                        self.assertEqual(json.loads(p.stdout)['verdict'], 'error')
                    started = self.cli('start', self.target, *self.includes())
                    self.assert_inconclusive(started)
                    self.assertIn('run norma stop first', json.loads(started.stdout)['message'])
                    thread.join(timeout=12)
                    self.assertFalse(thread.is_alive(), 'legacy server did not receive all requests')
                    self.assertEqual([request['command'] for request in requests],
                                     ['verify-project-v1', 'env-v1:verify-project-v2',
                                      'env-v1:verify-project-v2', 'status'])
                    self.assertTrue(all(request['include'] == roots for request in requests[:3]))
                finally:
                    socket_path.unlink(missing_ok=True)
        finally:
            os.close(lockfd)

    def test_invalid_root_sets_fail_closed_in_all_modes(self):
        (self.roots[0] / 'Dep.fst').write_text(POSITIVE)
        (self.roots[0] / 'nested').mkdir()
        alias = self.work / 'alias'
        alias.symlink_to(self.roots[1], target_is_directory=True)
        invalid = ([self.roots[0], self.roots[0]],
                   [self.roots[0], self.roots[0] / 'nested'],
                   [self.roots[0] / 'nested', self.roots[0]],
                   [self.roots[0], alias], [self.roots[0], self.work / 'missing'])
        for roots in invalid:
            with self.subTest(roots=roots):
                self.cli('stop')
                start = self.cli('start', self.target, *self.includes(roots))
                self.assertEqual(start.returncode, 2, start.stdout + start.stderr)
                for flags in ((), ('--no-start',), ('--clean',)):
                    self.assert_inconclusive(self.cli('check', self.target, *self.includes(roots),
                                                      '--json', *flags))

        config = self.work / 'project.fst.config.json'
        for roots in (['first', 'first'], ['first', 'first/nested'],
                      ['first/nested', 'first'], ['first', 'alias'], ['first', 'missing']):
            with self.subTest(config_roots=roots):
                config.write_text(json.dumps({'include_dirs': roots}))
                start = self.cli('start', self.target)
                self.assertEqual(start.returncode, 2, start.stdout + start.stderr)
                for flags in ((), ('--no-start',), ('--clean',)):
                    self.assert_inconclusive(self.cli('check', self.target, '--json', *flags))

    def test_more_than_128_roots_fail_closed(self):
        roots = []
        for index in range(129):
            root = self.work / f'root{index}'
            root.mkdir()
            roots.append(root)
        config = self.work / 'project.fst.config.json'
        config.write_text(json.dumps({'include_dirs': [root.name for root in roots]}))
        for configured in (False, True):
            with self.subTest(configured=configured):
                includes = [] if configured else self.includes(roots)
                p = self.cli('start', self.target, *includes)
                self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
                for flags in ((), ('--clean',), ('--no-start',)):
                    self.assert_inconclusive(self.cli('check', self.target, *includes, '--json', *flags))

    def test_root_change_during_real_warm_check_is_stale(self):
        (self.roots[0] / 'Dep.fst').write_text(POSITIVE)
        for index, root in enumerate(self.roots):
            (root / f'Extra{index}.fst').write_text(f'module Extra{index}\nlet value = 1\n')
        real_fstar = subprocess.run(['sh', '-c', 'command -v fstar.exe'], env=self.env,
                                    capture_output=True, text=True, check=True).stdout.strip()
        marker, release = self.work / 'ready', self.work / 'release'
        wrapper = self.work / 'fstar-ide-proxy'
        wrapper.write_text(
            '#!/usr/bin/env python3\n'
            'import json, os, pathlib, subprocess, sys, threading, time\n'
            f'real = {real_fstar!r}\n'
            'if "--ide" not in sys.argv[1:]: os.execv(real, [real] + sys.argv[1:])\n'
            'child = subprocess.Popen([real] + sys.argv[1:], stdin=subprocess.PIPE, stdout=subprocess.PIPE)\n'
            'def forward():\n'
            '    while data := os.read(child.stdout.fileno(), 65536):\n'
            '        sys.stdout.buffer.write(data)\n'
            '        sys.stdout.buffer.flush()\n'
            'threading.Thread(target=forward, daemon=True).start()\n'
            'for line in sys.stdin.buffer:\n'
            '    if json.loads(line).get("query") == "full-buffer":\n'
            f'        pathlib.Path({str(marker)!r}).touch()\n'
            f'        while not pathlib.Path({str(release)!r}).exists(): time.sleep(.01)\n'
            '    child.stdin.write(line)\n'
            '    child.stdin.flush()\n'
            'child.stdin.close()\n'
            'child.wait()\n')
        wrapper.chmod(0o755)
        self.env['NORMA_FSTAR'] = str(wrapper)
        for index, root in enumerate(self.roots):
            with self.subTest(root=root):
                marker.unlink(missing_ok=True)
                release.unlink(missing_ok=True)
                proc = None
                try:
                    started = self.cli('start', self.target, *self.includes())
                    self.assertEqual(started.returncode, 0, started.stdout + started.stderr)
                    proc = subprocess.Popen([str(CLI), 'check', str(self.target), *self.includes(),
                                             '--json', '--no-start'], cwd=self.work, env=self.env,
                                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                    deadline = time.monotonic() + 15
                    while not marker.exists() and proc.poll() is None and time.monotonic() < deadline:
                        time.sleep(.01)
                    self.assertTrue(marker.exists(), 'real IDE proxy did not receive full-buffer')
                    (root / f'Extra{index}.fst').write_text(f'module Extra{index}\nlet value = 2\n')
                    release.touch()
                    out, err = proc.communicate(timeout=90)
                    self.assertEqual(proc.returncode, 2, out + err)
                    result = json.loads(out)
                    self.assertEqual(result['verdict'], 'stale')
                    self.assertTrue(result['retryable'])
                finally:
                    release.touch()
                    if proc is not None:
                        if proc.poll() is None:
                            proc.kill()
                        proc.communicate()
                    self.cli('stop')

    @unittest.skipUnless(sys.platform == 'linux' and shutil.which('cc'), 'requires Linux and a C compiler')
    def test_change_in_earlier_root_during_final_capture_is_stale(self):
        dep = self.roots[0] / 'Dep.fst'
        late = self.roots[1] / 'Late.fst'
        late.write_text('module Late\nlet value = 1\n')
        real_fstar = subprocess.run(['sh', '-c', 'command -v fstar.exe'], env=self.env,
                                    capture_output=True, text=True, check=True).stdout.strip()
        sync_temp = tempfile.TemporaryDirectory(prefix='norma-capture-sync-', dir='/tmp')
        self.addCleanup(sync_temp.cleanup)
        sync = Path(sync_temp.name).resolve()
        compiler_done = sync / 'compiler-done'
        marker, release = sync / 'capture-ready', sync / 'capture-release'
        early_marker = sync / 'earlier-root-read'
        wrapper = self.work / 'compiler-wrapper'
        wrapper.write_text('#!/usr/bin/env python3\nimport pathlib, subprocess, sys\n'
                           f'result = subprocess.run([{real_fstar!r}] + sys.argv[1:])\n'
                           f'pathlib.Path({str(compiler_done)!r}).write_text(str(result.returncode))\n'
                           'sys.exit(result.returncode)\n')
        wrapper.chmod(0o755)
        interposer = self.work / 'gate.c'
        interposer.write_text(r'''
#define _GNU_SOURCE
#include <fcntl.h>
#include <stdarg.h>
#include <stdlib.h>
#include <string.h>
#include <sys/syscall.h>
#include <time.h>
#include <unistd.h>

static void gate(const char *path) {
  const char *file = getenv("NORMA_GATE_FILE"), *done = getenv("NORMA_GATE_DONE");
  const char *ready = getenv("NORMA_GATE_READY"), *release = getenv("NORMA_GATE_RELEASE");
  const char *early = getenv("NORMA_GATE_EARLY"), *early_marker = getenv("NORMA_GATE_EARLY_MARKER");
  if (early && early_marker && done && !strcmp(path, early) && access(done, F_OK) == 0) {
    int fd = syscall(SYS_openat, AT_FDCWD, early_marker, O_WRONLY | O_CREAT | O_TRUNC, 0600);
    if (fd >= 0) close(fd);
  }
  static int triggered = 0;
  if (!triggered && file && done && ready && release && !strcmp(path, file) && access(done, F_OK) == 0) {
    triggered = 1;
    int fd = syscall(SYS_openat, AT_FDCWD, ready, O_WRONLY | O_CREAT | O_TRUNC, 0600);
    if (fd >= 0) close(fd);
    struct timespec pause = {0, 10000000};
    while (access(release, F_OK) != 0) nanosleep(&pause, NULL);
  }
}
int open(const char *path, int flags, ...) {
  mode_t mode = 0;
  if (flags & O_CREAT) { va_list args; va_start(args, flags); mode = va_arg(args, int); va_end(args); }
  gate(path);
  return syscall(SYS_openat, AT_FDCWD, path, flags, mode);
}
int open64(const char *path, int flags, ...) {
  mode_t mode = 0;
  if (flags & O_CREAT) { va_list args; va_start(args, flags); mode = va_arg(args, int); va_end(args); }
  gate(path);
  return syscall(SYS_openat, AT_FDCWD, path, flags, mode);
}
''')
        library = self.work / 'gate.so'
        subprocess.run(['cc', '-shared', '-fPIC', '-o', str(library), str(interposer)],
                       check=True, capture_output=True, text=True, timeout=30)
        self.env.update(NORMA_FSTAR=str(wrapper), LD_PRELOAD=str(library), NORMA_GATE_FILE=str(late),
                        NORMA_GATE_DONE=str(compiler_done), NORMA_GATE_READY=str(marker),
                        NORMA_GATE_RELEASE=str(release), NORMA_GATE_EARLY=str(dep),
                        NORMA_GATE_EARLY_MARKER=str(early_marker))
        added = self.roots[0] / 'Added.fst'
        for change in ('file', 'directory'):
            with self.subTest(change=change):
                dep.write_text(POSITIVE)
                added.unlink(missing_ok=True)
                for path in (compiler_done, marker, release, early_marker):
                    path.unlink(missing_ok=True)
                proc = subprocess.Popen([str(CLI), 'check', str(self.target), *self.includes(),
                                         '--clean', '--json'], cwd=self.work, env=self.env,
                                        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                try:
                    deadline = time.monotonic() + 20
                    while not marker.exists() and proc.poll() is None and time.monotonic() < deadline:
                        time.sleep(.01)
                    self.assertTrue(marker.exists(), 'later root was not opened after real F* completed')
                    self.assertEqual(compiler_done.read_text(), '0')
                    self.assertTrue(early_marker.exists(), 'earlier root was not read before the gate')
                    if change == 'file':
                        dep.write_text(NEGATIVE)
                    else:
                        added.write_text('module Added\nlet value = 1\n')
                    release.touch()
                    out, err = proc.communicate(timeout=90)
                    self.assertEqual(proc.returncode, 2, out + err)
                    result = json.loads(out)
                    self.assertEqual(result['verdict'], 'stale')
                    self.assertTrue(result['retryable'])
                finally:
                    release.touch()
                    if proc.poll() is None:
                        proc.kill()
                    proc.communicate()

    def test_root_change_during_real_clean_check_is_stale(self):
        (self.roots[0] / 'Dep.fst').write_text(POSITIVE)
        for index, root in enumerate(self.roots):
            (root / f'Extra{index}.fst').write_text(f'module Extra{index}\nlet value = 1\n')
        real_fstar = subprocess.run(['sh', '-c', 'command -v fstar.exe'], env=self.env,
                                    capture_output=True, text=True, check=True).stdout.strip()
        marker, release = self.work / 'ready', self.work / 'release'
        wrapper = self.work / 'fstar-wrapper'
        wrapper.write_text('#!/usr/bin/env python3\nimport os, pathlib, sys, time\n'
                           f'pathlib.Path({str(marker)!r}).touch()\n'
                           f'while not pathlib.Path({str(release)!r}).exists(): time.sleep(.01)\n'
                           f'os.execv({real_fstar!r}, [{real_fstar!r}] + sys.argv[1:])\n')
        wrapper.chmod(0o755)
        self.env['NORMA_FSTAR'] = str(wrapper)
        for index, root in enumerate(self.roots):
            with self.subTest(root=root):
                marker.unlink(missing_ok=True)
                release.unlink(missing_ok=True)
                proc = subprocess.Popen([str(CLI), 'check', str(self.target), *self.includes(), '--json', '--clean'],
                                        cwd=self.work, env=self.env, stdout=subprocess.PIPE,
                                        stderr=subprocess.PIPE, text=True)
                try:
                    deadline = time.monotonic() + 15
                    while not marker.exists() and proc.poll() is None and time.monotonic() < deadline:
                        time.sleep(.01)
                    self.assertTrue(marker.exists(), 'real compiler wrapper not reached')
                    (root / f'Extra{index}.fst').write_text(f'module Extra{index}\nlet value = 2\n')
                    release.touch()
                    out, err = proc.communicate(timeout=90)
                    self.assertEqual(proc.returncode, 2, out + err)
                    result = json.loads(out)
                    self.assertEqual(result['verdict'], 'stale')
                    self.assertTrue(result['retryable'])
                finally:
                    release.touch()
                    if proc.poll() is None:
                        proc.kill()
                    proc.communicate()


if __name__ == '__main__':
    unittest.main(verbosity=2)
