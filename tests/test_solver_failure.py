#!/usr/bin/env python3
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / 'fstcheck'


class SolverFailure(unittest.TestCase):
    def test_missing_solver_is_inconclusive(self):
        with tempfile.TemporaryDirectory(prefix='fstcheck-no-solver-') as tmp:
            work = Path(tmp)
            (work / 'Rules.fst').write_text((ROOT / 'fixtures/Rules.fst').read_text())
            wrapper = work / 'fstar-wrapper'
            wrapper.write_text('#!/bin/sh\nexec fstar.exe --smt /nonexistent "$@"\n')
            wrapper.chmod(0o755)
            env = os.environ.copy()
            env['FSTCHECK_FSTAR'] = str(wrapper)
            env['FSTCHECK_TIMEOUT_MS'] = '10000'
            try:
                for flags in (('--json',), ('--clean', '--json')):
                    with self.subTest(flags=flags):
                        p = subprocess.run([str(CLI), 'Rules.fst', *flags], cwd=work, env=env,
                                           text=True, capture_output=True, timeout=25)
                        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
                        result = json.loads(p.stdout)
                        self.assertNotIn(result['verdict'], ('verified', 'failed'))
                        self.assertTrue(any(d.get('code') == 17 for d in result['diagnostics']), result)
            finally:
                subprocess.run([str(CLI), 'stop'], cwd=work, env=env, capture_output=True, timeout=10)


if __name__ == '__main__':
    unittest.main(verbosity=2)
