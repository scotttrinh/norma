#!/usr/bin/env python3
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


class DevShell(unittest.TestCase):
    def test_checkout_launcher(self):
        with tempfile.TemporaryDirectory(prefix='norma-dev-shell-') as temp:
            base = Path(temp).resolve()
            project = base / 'project'
            project.mkdir()
            for name in ('Makefile', 'dune', 'dune-project'):
                shutil.copy2(ROOT / name, project / name)
            shutil.copytree(ROOT / 'src', project / 'src')
            (project / 'dev/bin').mkdir(parents=True)
            shutil.copy2(ROOT / 'dev/bin/norma', project / 'dev/bin/norma')

            env = os.environ.copy()
            env['PATH'] = str(project / 'dev/bin') + os.pathsep + env['PATH']
            env['NORMA_TRUSTED_ROOT'] = str(project)
            env.pop('NORMA_FSTAR', None)
            env.pop('NORMA_TIMEOUT_MS', None)

            def run(*args, cwd=project):
                return subprocess.run(args, cwd=cwd, env=env, text=True,
                                      capture_output=True, timeout=600)

            def check(path, expected, *, cwd=project, flags=()):
                result = run('norma', 'check', path, '--json', *flags, cwd=cwd)
                self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
                return json.loads(result.stdout)

            binary = project / 'norma'
            self.assertFalse(binary.exists())
            result = check('src/check/Fold.fst', 0, flags=('--clean',))
            self.assertEqual(result['verdict'], 'verified')
            self.assertEqual(result['proof_policy'], 'report_assumes_error')
            self.assertTrue(binary.is_file())

            source = project / 'src/main.ml'
            original = source.read_text()
            subdir = project / 'src'
            result = check('main.ml', 0, cwd=subdir)
            self.assertEqual((result['checker'], result['verdict']), ('ocaml', 'accepted'))

            last_good = hashlib.sha256(binary.read_bytes()).digest()
            line = original.count('\n') + 2
            source.write_text(original + '\nlet launcher_test_error : int = "wrong"\n')
            build = run('make', 'norma')
            self.assertNotEqual(build.returncode, 0, build.stdout + build.stderr)
            self.assertEqual(hashlib.sha256(binary.read_bytes()).digest(), last_good)
            result = check('main.ml', 1, cwd=subdir)
            self.assertEqual(result['verdict'], 'failed')
            self.assertTrue(any(d.get('range', {}).get('fname') == str(source)
                                and d['range']['beg'][0] == line
                                for d in result['diagnostics']), result)

            source.write_text(original)
            result = check('main.ml', 0, cwd=subdir)
            self.assertEqual(result['verdict'], 'accepted')
            build = run('make', 'norma')
            self.assertEqual(build.returncode, 0, build.stdout + build.stderr)

            outside = base / 'outside'
            outside.mkdir()
            (outside / 'dune-project').write_text('(lang dune 3.0)\n')
            (outside / 'dune').write_text('(library (name outside))\n')
            (outside / 'outside.ml').write_text('let x = 1\n')
            result = check('outside.ml', 2, cwd=outside)
            self.assertEqual(result['verdict'], 'error')
            self.assertIn('not trusted', result['message'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
