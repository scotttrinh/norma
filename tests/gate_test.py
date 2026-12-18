#!/usr/bin/env python3
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import gate

ROOT = Path(__file__).resolve().parents[1]
GATE = ROOT / 'tests/gate.py'


class GateCLI(unittest.TestCase):
    def test_generated_sequences_cover_edits_are_unique_and_repeatable(self):
        seen, categories = set(), set()
        for index in range(1000):
            filename, steps = gate.generated(12, index)
            self.assertEqual((filename, steps), gate.generated(12, index))
            self.assertEqual([s[0] for s in steps[2:]], ['undo', 'redo', 'undo-again'])
            original, changed = steps[0][1], steps[1][1]
            self.assertNotEqual(original, changed)
            self.assertEqual([s[1] for s in steps[2:]], [original, changed, original])
            self.assertNotIn(original, seen)
            seen.add(original)
            categories.add(steps[1][0])
        self.assertEqual(categories, set(gate.CATEGORIES))
        self.assertNotEqual(gate.generated(12, 0), gate.generated(13, 0))

    def test_forced_disagreement_is_saved_and_replayable(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            wrapper = work / 'norma-wrapper'
            real = os.environ.get('NORMA_CLI', str(ROOT / 'norma'))
            wrapper.write_text('''#!/usr/bin/env python3
import json, subprocess, sys
p = subprocess.run([%r, *sys.argv[1:]], capture_output=True, text=True)
out = p.stdout
if sys.argv[1:2] == ['check'] and '--clean' in sys.argv and p.returncode == 0:
    data = json.loads(out)
    data['verdict'] = 'failed'
    out = json.dumps(data)
    p.returncode = 1
sys.stdout.write(out)
sys.stderr.write(p.stderr)
sys.exit(p.returncode)
''' % real)
            wrapper.chmod(0o755)
            artifacts = work / 'artifacts'
            run = subprocess.run(['python3', str(GATE), '--seed', '12', '--count', '1',
                                  '--jobs', '1', '--artifacts', str(artifacts),
                                  '--cli', str(wrapper)], text=True, capture_output=True, timeout=240)
            self.assertNotEqual(run.returncode, 0, run.stdout + run.stderr)
            cases = list(artifacts.glob('*/manifest.json'))
            self.assertEqual(len(cases), 1, run.stdout + run.stderr)
            manifest = json.loads(cases[0].read_text())
            self.assertEqual(manifest['seed'], 12)
            self.assertTrue(manifest['versions'])
            self.assertIn('initial: warm/clean disagreement', manifest['reason'])
            self.assertTrue(manifest['transcript'])
            self.assertTrue(all((cases[0].parent / step['snapshot']).is_file() for step in manifest['steps']))
            replay = subprocess.run(['python3', str(GATE), '--replay', str(cases[0].parent),
                                     '--cli', str(wrapper), '--artifacts', str(work / 'replay')],
                                    text=True, capture_output=True, timeout=240)
            self.assertNotEqual(replay.returncode, 0, replay.stdout + replay.stderr)
            self.assertEqual(len(list((work / 'replay').glob('*/manifest.json'))), 1,
                             replay.stdout + replay.stderr)
            for mode in ('reject-baseline', 'accept-invalid'):
                with self.subTest(mode=mode):
                    both = work / mode
                    script = wrapper.read_text().replace(" and '--clean' in sys.argv", '')
                    if mode == 'accept-invalid':
                        script = script.replace('p.returncode == 0', 'p.returncode == 1')
                        script = script.replace("data['verdict'] = 'failed'", "data['verdict'] = 'verified'")
                        script = script.replace('p.returncode = 1', 'p.returncode = 0')
                    both.write_text(script)
                    both.chmod(0o755)
                    output = work / ('artifacts-' + mode)
                    check = subprocess.run(['python3', str(GATE), '--seed', '12', '--count', '1',
                                            '--cli', str(both), '--artifacts', str(output)],
                                           text=True, capture_output=True, timeout=240)
                    self.assertEqual(check.returncode, 1, check.stdout + check.stderr)
                    captured = json.loads(next(output.glob('*/manifest.json')).read_text())
                    expected_reason = 'initial: expected exit 0' if mode == 'reject-baseline' else 'reorder: expected exit 1'
                    self.assertIn(expected_reason, captured['reason'])
            manifest_path = cases[0]
            original_manifest = manifest_path.read_text()
            for field, value in [('filename', '../escape.fst'), ('filename', '/tmp/Escape.fst'),
                                 ('snapshot', '../escape.fst'), ('snapshot', '/tmp/escape.fst'),
                                 ('label', '../escape'), ('label', '/tmp/escape')]:
                with self.subTest(field=field, value=value):
                    broken = json.loads(original_manifest)
                    if field == 'filename':
                        broken[field] = value
                    else:
                        broken['steps'][0][field] = value
                    manifest_path.write_text(json.dumps(broken))
                    rejected = subprocess.run(['python3', str(GATE), '--replay', str(manifest_path.parent),
                                               '--cli', str(wrapper), '--artifacts', str(work / 'unsafe')],
                                              text=True, capture_output=True, timeout=30)
                    self.assertEqual(rejected.returncode, 2, rejected.stdout + rejected.stderr)
                    self.assertFalse((work / 'unsafe').exists())
            manifest_path.write_text(original_manifest)
            snapshot = manifest_path.parent / manifest['steps'][0]['snapshot']
            snapshot.write_text(snapshot.read_text() + '\n// corrupt\n')
            rejected = subprocess.run(['python3', str(GATE), '--replay', str(manifest_path.parent),
                                       '--cli', str(wrapper), '--artifacts', str(work / 'unsafe')],
                                      text=True, capture_output=True, timeout=30)
            self.assertEqual(rejected.returncode, 2, rejected.stdout + rejected.stderr)
            self.assertIn('digest mismatch', rejected.stderr)
            self.assertFalse((work / 'unsafe').exists())


if __name__ == '__main__':
    unittest.main(verbosity=2)
