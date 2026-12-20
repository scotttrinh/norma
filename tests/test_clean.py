#!/usr/bin/env python3
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLI = Path(os.environ.get('NORMA_CLI', ROOT / 'norma')).resolve()
VALID = 'module CleanCase\nlet answer : nat = 1\n'
INVALID = 'module CleanCase\nlet answer : nat = -1\n'


class CleanCLI(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='norma-clean-')
        self.addCleanup(self.temp.cleanup)
        self.work = Path(self.temp.name)
        self.target = self.work / 'CleanCase.fst'
        self.target.write_text(VALID)
        self.env = os.environ.copy()
        self.env['HOME'] = str(self.work)
        self.env['XDG_RUNTIME_DIR'] = str(self.work)
        self.env['NORMA_TIMEOUT_MS'] = '1000'
        self.env.pop('NORMA_FSTAR', None)

    def run_cli(self, *args):
        return subprocess.run([str(CLI), *args], cwd=self.work, env=self.env,
                              text=True, capture_output=True, timeout=15)

    def clean(self, expected):
        p = self.run_cli('check', 'CleanCase.fst', '--clean', '--json')
        self.assertEqual(p.returncode, expected, p.stdout + p.stderr)
        result = json.loads(p.stdout)
        self.assertEqual(result['verdict'], {0: 'verified', 1: 'failed'}.get(expected, 'error'))
        return result

    def stub(self, body):
        path = self.work / 'compiler'
        self.marker = self.work / 'invoked'
        self.marker.unlink(missing_ok=True)
        path.write_text('#!/usr/bin/env python3\nimport pathlib\npathlib.Path(' + repr(str(self.marker)) + ').touch()\n' + body)
        path.chmod(0o755)
        self.env['NORMA_FSTAR'] = str(path)

    def test_clean_without_service_and_missing_compiler(self):
        self.env['NORMA_TIMEOUT_MS'] = '30000'
        p = self.run_cli('check', 'CleanCase.fst', '--json', '--clean')
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(self.run_cli('status').returncode, 2)
        self.env['NORMA_FSTAR'] = str(self.work / 'missing-compiler')
        p = self.run_cli('check', 'CleanCase.fst', '--clean', '--json')
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
        self.assertNotIn(json.loads(p.stdout)['verdict'], ('verified', 'failed'))
        self.assertEqual(self.run_cli('status').returncode, 2)

    def test_readable_diagnostic_has_code_location_obligation_and_context(self):
        self.env['NORMA_TIMEOUT_MS'] = '30000'
        self.target.write_text(INVALID)
        p = self.run_cli('check', 'CleanCase.fst', '--clean')
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn('CleanCase.fst:', p.stdout)
        self.assertIn('19', p.stdout)
        self.assertIn('Subtyping', p.stdout)
        self.assertIn('While ', p.stdout)
        self.assertNotIn('"verdict"', p.stdout)

    def test_real_compiler_accepts_rejects_and_preserves_locations(self):
        self.env['NORMA_TIMEOUT_MS'] = '30000'
        temp_link = self.work / 'temp-link'
        temp_link.symlink_to(self.work, target_is_directory=True)
        self.env['TMPDIR'] = str(temp_link)
        result = self.clean(0)
        self.assertEqual(result['sha256'], hashlib.sha256(VALID.encode()).hexdigest())
        self.target.write_text(INVALID)
        result = self.clean(1)
        self.assertTrue(result['diagnostics'])
        diag = result['diagnostics'][0]
        self.assertEqual(diag['severity'], 'error')
        self.assertEqual(diag['code'], 19)
        self.assertIn('Subtyping', diag['message'])
        self.assertEqual(diag['range']['fname'], str(self.target.resolve()))

    def test_compiler_crash_invalid_json_and_contradictory_result_are_inconclusive(self):
        for body in ("import sys\nsys.exit(1)\n",
                     "import sys\nsys.stderr.write('{bad json}\\n')\n",
                     "import sys\nsys.stderr.write('{\"level\":\"Error\",\"msg\":[\"bad\"],\"number\":19,\"ctx\":[],\"range\":null}\\n')\n"):
            with self.subTest(body=body):
                self.stub(body)
                self.clean(2)
                self.assertTrue(self.marker.exists(), 'compiler was not invoked')

    def test_missing_solver_is_inconclusive(self):
        self.target.write_text(INVALID)
        self.env['NORMA_TIMEOUT_MS'] = '30000'
        fstar = shutil.which('fstar.exe')
        self.assertIsNotNone(fstar, 'real F* is required for this regression')
        self.stub('import os, sys\n'
                  'os.execv(' + repr(fstar) + ', [' + repr(fstar) +
                  ", '--smt', '/nonexistent', *sys.argv[1:]])\n")
        result = self.clean(2)
        self.assertTrue(self.marker.exists(), 'compiler was not invoked')
        diagnostic = next(d for d in result['diagnostics'] if d['code'] == 17)
        self.assertIn('SMT solver', diagnostic['message'])
        self.assertEqual(diagnostic['severity'], 'error')

    def test_solver_failure_takes_precedence_over_proof_error(self):
        self.stub('import json, sys\n'
                  "for code in (19, 17):\n"
                  "    print(json.dumps({'level': 'Error', 'msg': ['failed'], 'number': code, "
                  "'ctx': [], 'range': None}), file=sys.stderr)\n"
                  'sys.exit(1)\n')
        result = self.clean(2)
        self.assertTrue(self.marker.exists(), 'compiler was not invoked')
        self.assertEqual([d['code'] for d in result['diagnostics']], [19, 17])

    def test_namespace_debug_output_cannot_authorize_success(self):
        self.stub("print('Could not resolve namespace C')\n"
                  "print(' valid namespaces are [\"a.b\"]')\n"
                  "print('All verification conditions discharged successfully')\n")
        self.clean(2)

    def test_namespace_debug_output_needs_matching_error(self):
        self.stub("import json, sys\n"
                  "print('Could not resolve namespace C')\n"
                  "print(' valid namespaces are [\"a.b\"]')\n"
                  "print(json.dumps({'level': 'Error', 'msg': ['failed'], 'number': 19, "
                  "'ctx': [], 'range': None}))\n"
                  "sys.exit(1)\n")
        self.clean(2)

    def test_snapshot_basename_and_stale_disk_detection(self):
        self.stub("import os, pathlib, sys, time\n"
                  "p = pathlib.Path(sys.argv[-1])\n"
                  "assert p.name == 'CleanCase.fst'\n"
                  "assert p.read_text() == " + repr(VALID) + "\n"
                  "pathlib.Path(os.environ['READY']).write_text('ready')\n"
                  "time.sleep(.5)\n"
                  "sys.stderr.write('Verified module: CleanCase\\nAll verification conditions discharged successfully\\n')\n")
        ready = self.work / 'ready'
        self.env['READY'] = str(ready)
        proc = subprocess.Popen([str(CLI), 'check', 'CleanCase.fst', '--clean', '--json'], cwd=self.work,
                                env=self.env, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        deadline = time.monotonic() + 5
        while not ready.exists() and time.monotonic() < deadline and proc.poll() is None:
            time.sleep(.01)
        self.assertTrue(ready.exists(), proc.communicate(timeout=5) if proc.poll() is not None else 'compiler did not start')
        self.target.write_text(INVALID)
        out, err = proc.communicate(timeout=10)
        self.assertEqual(proc.returncode, 2, out + err)
        self.assertNotIn(json.loads(out)['verdict'], ('verified', 'failed'))

    def test_changed_snapshot_cannot_return_stale_failure(self):
        self.target.write_text(INVALID)
        self.stub("import os, pathlib, sys, time\n"
                  "pathlib.Path(os.environ['READY']).touch()\n"
                  "time.sleep(.5)\n"
                  "sys.stderr.write('{\\\"level\\\":\\\"Error\\\",\\\"msg\\\":[\\\"failed\\\"],\\\"number\\\":19,\\\"ctx\\\":[],\\\"range\\\":null}\\n')\n"
                  "sys.exit(1)\n")
        ready = self.work / 'ready'
        self.env['READY'] = str(ready)
        proc = subprocess.Popen([str(CLI), 'check', 'CleanCase.fst', '--clean', '--json'], cwd=self.work,
                                env=self.env, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            deadline = time.monotonic() + 5
            while not ready.exists() and time.monotonic() < deadline and proc.poll() is None:
                time.sleep(.01)
            self.assertTrue(ready.exists(), 'compiler did not start')
            self.target.write_text(VALID)
            out, err = proc.communicate(timeout=10)
            self.assertEqual(proc.returncode, 2, out + err)
            self.assertEqual(json.loads(out)['verdict'], 'stale')
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.communicate()

    def test_timeout_and_output_limit_are_inconclusive(self):
        for body in ('import time\ntime.sleep(30)\n',
                     "import sys\nsys.stdout.write('x' * (20 * 1024 * 1024))\nsys.stdout.flush()\n"):
            with self.subTest(body=body):
                self.stub(body)
                started = time.monotonic()
                self.clean(2)
                self.assertTrue(self.marker.exists(), 'compiler was not invoked')
                self.assertLess(time.monotonic() - started, 8)

    def test_clean_does_not_touch_warm_worker(self):
        requests = [json.loads(line) for line in (ROOT / 'fixtures/requests').read_text().splitlines()]
        (self.work / 'Rules.fst').write_text(requests[0]['args']['code'])
        self.env['NORMA_FSTAR'] = str(ROOT / 'tests/fake-bin/fstar.exe')
        self.addCleanup(lambda: self.run_cli('stop'))
        started = self.run_cli('check', 'Rules.fst', '--json')
        self.assertEqual(started.returncode, 0, started.stdout + started.stderr)
        pid = json.loads(started.stdout)['worker_pid']
        self.env.pop('NORMA_FSTAR')
        self.env['NORMA_TIMEOUT_MS'] = '30000'
        self.clean(0)
        status = self.run_cli('status')
        self.assertEqual(status.returncode, 2, status.stdout + status.stderr)
        self.env['NORMA_FSTAR'] = str(ROOT / 'tests/fake-bin/fstar.exe')
        status = self.run_cli('status')
        self.assertEqual(status.returncode, 0, status.stdout + status.stderr)
        self.assertEqual(json.loads(status.stdout)['worker_pid'], pid)


if __name__ == '__main__':
    unittest.main(verbosity=2)
