#!/usr/bin/env python3
"""Public CLI tests for the multi-file differential gate."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
GATE = ROOT / 'tests/multi_file_gate.py'


class MultiFileGate(unittest.TestCase):
    def test_all_mutation_families_against_fresh_compiler(self):
        run = subprocess.run(['python3', str(GATE), '--seed', '12', '--count', '4',
                              '--jobs', '2'], capture_output=True, text=True, timeout=120)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertIn('4/4 sequences completed; 0 failures', run.stdout)

    def test_multi_edit_detects_a_stale_dependency(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp).resolve()
            wrapper = work / 'stale-dependency-wrapper'
            wrapper.write_text('''#!/usr/bin/env python3
from pathlib import Path
import subprocess, sys
args = sys.argv[1:]
root = Path.cwd()
saved = Path(%r)
dep = root / 'first/Dep.fst'
target = root / 'Target.fst'
if args[:1] == ['check'] and target.is_file() and dep.is_file():
    source = dep.read_text()
    if not saved.exists():
        saved.write_text(source)
    if 'x:int{x < 0}' in target.read_text():
        dep.write_text(saved.read_text())
        try:
            p = subprocess.run([%r, *args])
        finally:
            dep.write_text(source)
        sys.exit(p.returncode)
sys.exit(subprocess.run([%r, *args]).returncode)
''' % (str(work / 'baseline'), str(ROOT / 'norma'), str(ROOT / 'norma')))
            wrapper.chmod(0o755)
            artifacts = work / 'artifacts'
            run = subprocess.run(['python3', str(GATE), '--seed', '12', '--count', '1',
                                  '--cli', str(wrapper), '--artifacts', str(artifacts)],
                                 capture_output=True, text=True, timeout=120)
            self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
            manifests = list(artifacts.glob('*/manifest.json'))
            self.assertEqual(len(manifests), 1, run.stdout + run.stderr)
            manifest = json.loads(manifests[0].read_text())
            self.assertTrue(any('multi-edit Target.fst: fresh/norma disagreement' in reason
                                for reason in manifest['reason']), manifest['reason'])

    def test_forced_disagreement_artifact_and_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp).resolve()
            wrapper = work / 'norma-wrapper'
            wrapper.write_text('''#!/usr/bin/env python3
import json, subprocess, sys
p = subprocess.run([%r, *sys.argv[1:]], capture_output=True, text=True)
out = p.stdout
if sys.argv[1:2] == ['check'] and p.returncode == 0:
    report = json.loads(out)
    report['verdict'] = 'failed'
    out = json.dumps(report)
    p.returncode = 1
sys.stdout.write(out)
sys.stderr.write(p.stderr)
sys.exit(p.returncode)
''' % str(ROOT / 'norma'))
            wrapper.chmod(0o755)
            artifacts = work / 'artifacts'
            run = subprocess.run(['python3', str(GATE), '--count', '1', '--cli', str(wrapper),
                                  '--artifacts', str(artifacts)], capture_output=True, text=True, timeout=120)
            self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
            manifests = list(artifacts.glob('*/manifest.json'))
            self.assertEqual(len(manifests), 1, run.stdout + run.stderr)
            manifest = json.loads(manifests[0].read_text())
            self.assertTrue(any('fresh/norma disagreement' in reason for reason in manifest['reason']))
            self.assertTrue(any(Path(item['argv'][0]).name == 'fstar.exe' for item in manifest['transcript']))
            self.assertIn('first/Dep.fst', manifest['steps'][0]['files'])
            replay_artifacts = work / 'replay'
            replay = subprocess.run(['python3', str(GATE), '--replay', str(manifests[0].parent),
                                     '--cli', str(wrapper), '--artifacts', str(replay_artifacts)],
                                    capture_output=True, text=True, timeout=120)
            self.assertEqual(replay.returncode, 1, replay.stdout + replay.stderr)
            self.assertEqual(len(list(replay_artifacts.glob('*/manifest.json'))), 1)
            manifest['steps'][0]['files']['Target.fst'] += '\n// corrupt\n'
            manifests[0].write_text(json.dumps(manifest))
            rejected = subprocess.run(['python3', str(GATE), '--replay', str(manifests[0].parent),
                                       '--cli', str(wrapper), '--artifacts', str(work / 'unsafe')],
                                      capture_output=True, text=True, timeout=30)
            self.assertEqual(rejected.returncode, 2, rejected.stdout + rejected.stderr)
            self.assertIn('digest mismatch', rejected.stderr)
            self.assertFalse((work / 'unsafe').exists())


if __name__ == '__main__':
    unittest.main(verbosity=2)
