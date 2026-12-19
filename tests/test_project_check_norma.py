#!/usr/bin/env python3
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / 'norma'


def replace_once(path, old, new):
    text = path.read_text()
    if text.count(old) != 1:
        raise AssertionError(f'expected one occurrence of {old!r} in {path}')
    path.write_text(text.replace(old, new))


def objects(value):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from objects(child)
    elif isinstance(value, list):
        for child in value:
            yield from objects(child)


def strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for child in value.values():
            yield from strings(child)
    elif isinstance(value, list):
        for child in value:
            yield from strings(child)


class NormaProjectCheck(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='norma-project-norma-')
        self.addCleanup(self.tmp.cleanup)
        directory = Path(self.tmp.name).resolve()
        self.root = directory / 'project'
        self.root.mkdir()
        for name in ('dune', 'dune-project', 'norma-project.json'):
            shutil.copy2(ROOT / name, self.root / name)
        shutil.copytree(ROOT / 'src', self.root / 'src')
        (self.root / 'tests').mkdir()
        shutil.copy2(ROOT / 'tests/dune', self.root / 'tests/dune')
        shutil.copy2(ROOT / 'tests/Fold_test.ml', self.root / 'tests/Fold_test.ml')
        shutil.copytree(ROOT / 'fixtures', self.root / 'fixtures')

        fstar = shutil.which('fstar.exe')
        self.assertIsNotNone(fstar, 'fstar.exe must be on PATH')
        self.calls = directory / 'fstar-calls.jsonl'
        wrapper = directory / 'fstar-wrapper'
        wrapper.write_text(
            f'#!{sys.executable}\n'
            'import json, os, sys\n'
            f'with open({str(self.calls)!r}, "a") as log:\n'
            '    log.write(json.dumps(sys.argv[1:]) + "\\n")\n'
            f'os.execv({fstar!r}, [{fstar!r}, *sys.argv[1:]])\n'
        )
        wrapper.chmod(0o755)
        self.env = os.environ.copy()
        self.env.pop('NORMA_FSTAR', None)
        self.env.update(FSTAR=str(wrapper), NORMA_TRUSTED_ROOT=str(self.root),
                        DUNE_CACHE='disabled', HOME=str(directory),
                        XDG_RUNTIME_DIR=str(directory))

    def check(self, expected, *args):
        result = subprocess.run([str(CLI), 'check', *args], cwd=self.root,
                                env=self.env, text=True, capture_output=True,
                                timeout=300)
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        return result

    def calls_since_reset(self):
        if not self.calls.exists():
            return []
        return [json.loads(line) for line in self.calls.read_text().splitlines()]

    def test_broken_fold_proof_reports_original_source(self):
        fold = self.root / 'src/check/Fold.fst'
        replace_once(fold, '  previous = current\n', '  true\n')
        report = json.loads(self.check(1, '--json').stdout)
        self.assertTrue(any(d.get('range', {}).get('fname') == str(fold)
                            for d in report.get('diagnostics', [])), report)
        self.assertTrue(any(s.get('name') == 'verification' for s in report['stages']))

    def test_extraction_breaks_caller_and_repair_reuses_fstar(self):
        baseline = json.loads(self.check(0, '--json').stdout)
        self.assertEqual(baseline.get('root'), str(self.root))
        self.assertEqual(baseline.get('scope'), 'project')
        self.assertTrue(self.calls_since_reset(), 'baseline did not invoke F*')
        self.assertTrue((self.root / '_build/default/src/check/Fold.ml').is_file())
        self.check(0)

        self.calls.write_text('')
        fold = self.root / 'src/check/Fold.fst'
        replace_once(fold,
                     'let reuse_manifest (previous current:manifest) : Tot bool =\n  previous = current',
                     'let reuse_manifest (previous current:manifest) (enabled:bool) : Tot bool =\n  enabled && previous = current')
        replace_once(fold, '(requires reuse_manifest previous current)',
                     '(requires reuse_manifest previous current true)')
        broken = json.loads(self.check(1, '--json').stdout)
        stages = list(objects(broken.get('stages', [])))
        self.assertTrue(any(stage.get('name', stage.get('stage')) == 'verification' and
                            stage.get('verdict', stage.get('status')) in ('accepted', 'verified', 'passed')
                            for stage in stages), broken)
        diagnostic_strings = list(strings(broken.get('diagnostics', [])))
        callers = [str(self.root / 'src/check/check.ml'),
                   str(self.root / 'src/check/clean.ml')]
        self.assertTrue(any(caller in text for caller in callers for text in diagnostic_strings), broken)
        calls = self.calls_since_reset()
        self.assertTrue(any('--report_assumes' in call and 'error' in call for call in calls), calls)
        self.assertTrue(any('--codegen' in call and 'OCaml' in call for call in calls), calls)

        for name, changes in {
            'src/check/check.ml': [
                ('Fold.reuse_manifest previous current', 'Fold.reuse_manifest previous current true'),
                ('Fold.reuse_manifest before after', 'Fold.reuse_manifest before after true'),
            ],
            'src/check/clean.ml': [
                ('Fold.reuse_manifest before (Project.capture_roots ~roots:include_dirs ~target:path)',
                 'Fold.reuse_manifest before (Project.capture_roots ~roots:include_dirs ~target:path) true'),
            ],
        }.items():
            for old, new in changes:
                replace_once(self.root / name, old, new)
        self.calls.write_text('')
        self.check(0, '--json')
        self.assertEqual(self.calls_since_reset(), [], 'caller repair unexpectedly launched F*')


if __name__ == '__main__':
    unittest.main()
