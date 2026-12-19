#!/usr/bin/env python3
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

CLI = Path(__file__).resolve().parents[1] / 'norma'

class NativeCheck(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='norma-native-')
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        (self.root / 'dune-project').write_text('(lang dune 3.0)\n')
        (self.root / 'dune').write_text('(library (name demo))\n')
        self.path = self.root / 'good.ml'
        self.path.write_text('let x : int = 1\n')
        self.env = os.environ.copy()
        self.env.pop('NORMA_TRUSTED_ROOT', None)

    def check(self, path=None, *args, env=None):
        p = subprocess.run([str(CLI), 'check', str(path or self.path), '--json', *args],
                           cwd=self.root, env=env or self.env, text=True,
                           capture_output=True, timeout=30)
        return p, json.loads(p.stdout)

    def test_valid_invalid_repair_and_unrelated(self):
        (self.root / 'broken.ml').write_text('let x : int = "broken"\n')
        p, result = self.check(None, '--trust-project')
        self.assertEqual((p.returncode, result['verdict']), (0, 'accepted'), p.stdout + p.stderr)
        self.assertEqual(result['checker'], 'ocaml')
        self.assertEqual(result['scope'], 'module')
        self.assertEqual(result['path'], str(self.path))
        self.assertEqual(result['sha256'], hashlib.sha256(self.path.read_bytes()).hexdigest())
        self.path.write_text('let x : int = "bad"\n')
        p, result = self.check(None, '--trust-project')
        self.assertEqual((p.returncode, result['verdict']), (1, 'failed'), p.stdout + p.stderr)
        self.assertEqual(result['diagnostics'][0]['range']['fname'], str(self.path))
        self.path.write_text('let x =\n')
        p, result = self.check(None, '--trust-project')
        self.assertEqual((p.returncode, result['verdict']), (1, 'failed'), p.stdout + p.stderr)
        self.path.write_text('let x : int = 2\n')
        p, result = self.check(None, '--trust-project')
        self.assertEqual((p.returncode, result['verdict']), (0, 'accepted'), p.stdout + p.stderr)

    def wrapper(self, body):
        real = shutil.which('dune')
        self.assertIsNotNone(real)
        bindir = self.root / '.bin'
        bindir.mkdir()
        wrapper = bindir / 'dune'
        wrapper.write_text('#!/usr/bin/python3\nimport os, sys, time\n' + body + '\nos.execv(' + repr(real) + ', [' + repr(real) + ', *sys.argv[1:]])\n')
        wrapper.chmod(0o755)
        self.env['PATH'] = str(bindir) + ':' + self.env['PATH']

    def test_trust_gates_all_dune_calls(self):
        log = self.root / 'calls'
        self.wrapper('open(' + repr(str(log)) + ", 'a').write('called\\n')")
        p, result = self.check()
        self.assertEqual((p.returncode, result['verdict']), (2, 'error'))
        self.assertFalse(log.exists())
        env = self.env.copy()
        env['NORMA_TRUSTED_ROOT'] = str(self.root / '..' / self.root.name)
        p, result = self.check(env=env)
        self.assertEqual((p.returncode, result['verdict']), (2, 'error'))
        self.assertFalse(log.exists())
        p, result = self.check(None, '--trust-project')
        self.assertEqual((p.returncode, result['verdict']), (0, 'accepted'))
        self.assertEqual(len(log.read_text().splitlines()), 2)

    def test_progress_and_forced_root(self):
        self.path.write_text('let x : int = "wrong"\n')
        self.wrapper('assert "--root" in sys.argv and sys.argv[sys.argv.index("--root") + 1] == "."\nassert "--display=quiet" in sys.argv\nif sys.argv[1:2] == ["build"]:\n    sys.stderr.write("Done: 1/2\\r   \\r")\n    sys.stderr.flush()')
        p, result = self.check(None, '--trust-project')
        self.assertEqual((p.returncode, result['verdict']), (1, 'failed'), p.stdout + p.stderr)
        self.assertEqual(result['diagnostics'][0]['range']['fname'], str(self.path))
        human = subprocess.run([str(CLI), 'check', str(self.path), '--trust-project'], cwd=self.root,
                               env=self.env, text=True, capture_output=True, timeout=30)
        self.assertEqual(human.returncode, 1, human.stdout + human.stderr)
        self.assertIn(str(self.path) + ':1:', human.stdout)

    def test_missing_staged_source_is_inconclusive(self):
        stage = self.root / '_build/default/good.ml'
        self.wrapper('if sys.argv[1:2] == ["build"]:\n    p = ' + repr(str(stage)) + '\n    if os.path.exists(p): os.unlink(p)\n    sys.stderr.write(\'File "good.ml", line 1, characters 0-1:\\nError: Syntax error\\n\')\n    sys.exit(1)')
        p, result = self.check(None, '--trust-project')
        self.assertEqual((p.returncode, result['verdict']), (2, 'error'), p.stdout + p.stderr)

    def test_changed_source_is_stale(self):
        before = self.path.read_bytes()
        self.wrapper('if sys.argv[1:2] == ["build"]:\n    open(' + repr(str(self.path)) + ', "w").write("let x = 8\\n")')
        p, result = self.check(None, '--trust-project')
        self.assertEqual((p.returncode, result['verdict']), (2, 'stale'), p.stdout + p.stderr)
        self.assertEqual(result['sha256'], hashlib.sha256(before).hexdigest())
        self.assertTrue(result['retryable'])

    def test_unsupported_options_and_paths(self):
        for option in [('--clean',), ('--no-start',), ('--include', str(self.root))]:
            with self.subTest(option=option):
                p, result = self.check(None, '--trust-project', *option)
                self.assertEqual((p.returncode, result['verdict']), (2, 'error'))
        alias = self.root / 'link.ml'
        alias.symlink_to(self.path)
        p, result = self.check(alias, '--trust-project')
        self.assertEqual((p.returncode, result['verdict']), (2, 'error'))
        orphan = self.root / 'orphan.ml'
        orphan.write_text('let x = 1\n')
        (self.root / 'dune').write_text('(library (name demo) (modules good))\n')
        p, result = self.check(orphan, '--trust-project')
        self.assertEqual((p.returncode, result['verdict']), (2, 'error'))
        p, result = self.check(None, '--trust-project')
        self.assertEqual((p.returncode, result['verdict']), (0, 'accepted'))
        staged = self.root / '_build/default/good.ml'
        p, result = self.check(staged, '--trust-project')
        self.assertEqual((p.returncode, result['verdict']), (2, 'error'))

    def test_timeout_is_inconclusive(self):
        self.wrapper('time.sleep(2)')
        self.env['NORMA_TIMEOUT_MS'] = '100'
        p, result = self.check(None, '--trust-project')
        self.assertEqual((p.returncode, result['verdict']), (2, 'error'))
        self.assertIn('timed out', result['message'])

    def test_interface(self):
        interface = self.root / 'good.mli'
        interface.write_text('val x : int\n')
        p, result = self.check(interface, '--trust-project')
        self.assertEqual((p.returncode, result['verdict']), (0, 'accepted'), p.stdout + p.stderr)
        interface.write_text('val x : missing_type\n')
        p, result = self.check(interface, '--trust-project')
        self.assertEqual((p.returncode, result['verdict']), (1, 'failed'), p.stdout + p.stderr)

    def test_trust_and_missing_dune(self):
        p, result = self.check()
        self.assertEqual((p.returncode, result['verdict']), (2, 'error'))
        env = self.env.copy()
        env['NORMA_TRUSTED_ROOT'] = str(self.root)
        p, result = self.check(env=env)
        self.assertEqual((p.returncode, result['verdict']), (0, 'accepted'), p.stdout + p.stderr)
        env['PATH'] = '/nonexistent'
        p, result = self.check(env=env)
        self.assertEqual((p.returncode, result['verdict']), (2, 'error'))

if __name__ == '__main__':
    unittest.main()
