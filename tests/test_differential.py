#!/usr/bin/env python3
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / 'norma'


class Differential(unittest.TestCase):
    def test_edit_sequence_against_fresh_compiler(self):
        base = 'module Rules\nlet answer : x:int{x > 0} = 1\n'
        body = base.replace('= 1', '= 2')
        broken = base.replace('= 1', '= -1')
        signature = base.replace('x > 0', 'x > 2')
        syntax = 'module Rules\nlet answer : int =\n'
        edits = [('initial', base, 0), ('body', body, 0), ('broken body', broken, 1),
                 ('undo', body, 0), ('signature', signature, 1), ('syntax', syntax, 1),
                 ('undo to initial', base, 0), ('redo broken', broken, 1), ('repair', base, 0)]
        with tempfile.TemporaryDirectory(prefix='norma-differential-') as temp:
            work = Path(temp)
            env = os.environ.copy()
            env.pop('NORMA_FSTAR', None)
            env.pop('NORMA_FAKE_START', None)
            def run(*args):
                return subprocess.run([str(CLI), *args], cwd=work, env=env,
                                      text=True, capture_output=True, timeout=180)
            try:
                for name, source, expected in edits:
                    with self.subTest(edit=name):
                        (work / 'Rules.fst').write_text(source)
                        warm = run('check', 'Rules.fst', '--json')
                        clean = run('check', 'Rules.fst', '--json', '--clean')
                        self.assertEqual(warm.returncode, expected, warm.stdout + warm.stderr)
                        self.assertEqual(clean.returncode, expected, clean.stdout + clean.stderr)
                        warm_result, clean_result = json.loads(warm.stdout), json.loads(clean.stdout)
                        self.assertEqual(warm_result['verdict'], clean_result['verdict'])
                        digest = hashlib.sha256(source.encode()).hexdigest()
                        self.assertEqual(warm_result['sha256'], digest)
                        self.assertEqual(clean_result['sha256'], digest)
            finally:
                run('stop')


if __name__ == '__main__':
    unittest.main(verbosity=2)
