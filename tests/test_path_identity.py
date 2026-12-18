#!/usr/bin/env python3
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / 'fstcheck'
VALID = json.loads((ROOT / 'fixtures/requests').read_text().splitlines()[0])['args']['code']


class PathIdentity(unittest.TestCase):
    def test_retargeted_file_and_parent_symlinks_are_stale(self):
        for mode in ('warm', 'explicit', 'clean'):
            for kind in ('file', 'parent'):
                with self.subTest(mode=mode, kind=kind), tempfile.TemporaryDirectory(prefix='fstcheck-link-') as tmp:
                    work = Path(tmp)
                    a, b = work / 'a', work / 'b'
                    a.mkdir(); b.mkdir()
                    for directory in (a, b):
                        (directory / 'Rules.fst').write_text(VALID + '// FAKE_DELAY\n')
                    link = work / ('Alias.fst' if kind == 'file' else 'alias')
                    link.symlink_to(a / 'Rules.fst' if kind == 'file' else a)
                    argument = link.name if kind == 'file' else 'alias/Rules.fst'
                    marker = work / 'ready'
                    env = os.environ.copy()
                    env['FSTCHECK_TIMEOUT_MS'] = '3000'
                    env['FSTCHECK_FAKE_LOG'] = str(marker)
                    args = [str(CLI), argument, '--json']
                    if mode in ('warm', 'explicit'):
                        env['FSTCHECK_FSTAR'] = str(ROOT / 'tests/fake-bin/fstar.exe')
                        if mode == 'explicit':
                            started = subprocess.run([str(CLI), 'start', argument], cwd=work, env=env,
                                                     text=True, capture_output=True, timeout=10)
                            self.assertEqual(started.returncode, 0, started.stdout + started.stderr)
                            args.insert(1, 'check')
                    else:
                        compiler = work / 'compiler'
                        compiler.write_text('#!/usr/bin/env python3\nimport pathlib, time\n'
                                            f'pathlib.Path({str(marker)!r}).touch()\n'
                                            'time.sleep(1)\n'
                                            "print('Verified module: Rules\\nAll verification conditions discharged successfully')\n")
                        compiler.chmod(0o755)
                        env['FSTCHECK_FSTAR'] = str(compiler)
                        args.append('--clean')
                    proc = subprocess.Popen(args, cwd=work, env=env, text=True,
                                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                    try:
                        deadline = time.monotonic() + 10
                        while not marker.exists() and proc.poll() is None and time.monotonic() < deadline:
                            time.sleep(.01)
                        self.assertTrue(marker.exists(), 'check never reached compiler')
                        link.unlink()
                        link.symlink_to(b / 'Rules.fst' if kind == 'file' else b)
                        stdout, stderr = proc.communicate(timeout=15)
                        self.assertEqual(proc.returncode, 2, stdout + stderr)
                        result = json.loads(stdout)
                        self.assertEqual(result['verdict'], 'stale')
                        self.assertTrue(result.get('retryable'))
                    finally:
                        if proc.poll() is None:
                            proc.kill(); proc.communicate()
                        subprocess.run([str(CLI), 'stop'], cwd=work, env=env, capture_output=True, timeout=10)


if __name__ == '__main__':
    unittest.main(verbosity=2)
