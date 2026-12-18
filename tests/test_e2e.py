#!/usr/bin/env python3
import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import signal
import stat
import subprocess
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLI = Path(os.environ.get('NORMA_CLI', ROOT / 'norma')).resolve()
MODE = os.environ.get('NORMA_TEST_MODE', 'fake')
REQUESTS = [json.loads(line) for line in (ROOT / 'fixtures/requests').read_text().splitlines()]
VALID = REQUESTS[0]['args']['code']
INVALID = REQUESTS[1]['args']['code']
SYNTAX = REQUESTS[4]['args']['code']
TYPE_ERROR = 'module Rules\nlet answer : int = true\n'


class NormaE2E(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='norma-e2e-')
        self.addCleanup(self.temp.cleanup)
        self.work = Path(self.temp.name)
        self.target = self.work / 'Rules.fst'
        self.target.write_text(VALID, encoding='utf-8')
        self.env = os.environ.copy()
        self.env['HOME'] = str(self.work)
        self.env['XDG_RUNTIME_DIR'] = str(self.work)
        self.env['NORMA_FAKE_LOG'] = str(self.work / 'requests.jsonl')
        if MODE == 'fake':
            self.env['NORMA_FSTAR'] = str(ROOT / 'tests/fake-bin/fstar.exe')
            self.env['NORMA_TIMEOUT_MS'] = '3000'
        else:
            self.env.pop('NORMA_FSTAR', None)
            self.env.pop('NORMA_FAKE_START', None)
        self.started = False
        self.addCleanup(self.stop_if_started)

    def run_cli(self, *args, timeout=90):
        return subprocess.run([str(CLI), *args], cwd=self.work, env=self.env,
                              capture_output=True, text=True, timeout=timeout)

    def start(self):
        p = self.run_cli('start', 'Rules.fst')
        self.assertEqual(p.returncode, 0, p.stderr)
        self.started = True
        status = self.run_cli('status')
        self.assertEqual(status.returncode, 0, status.stderr)

    def stop_if_started(self):
        if self.started:
            self.run_cli('stop', timeout=15)
            self.started = False

    def assert_error(self, p):
        self.assertEqual(p.returncode, 2, p.stderr + p.stdout)
        result = json.loads(p.stdout)
        self.assertIsInstance(result, dict)
        self.assertNotIn(result.get('verdict'), (None, 'verified', 'failed'))
        return result

    def check(self, source, expected, *, write=True):
        if write:
            self.target.write_text(source, encoding='utf-8')
        if MODE == 'real':
            fresh = subprocess.run(['fstar.exe', 'Rules.fst'], cwd=self.work, env=self.env,
                                   capture_output=True, text=True, timeout=90)
            self.assertEqual(fresh.returncode, expected, fresh.stderr + fresh.stdout)
            self.assertEqual(self.target.read_text(encoding='utf-8'), source)
        p = self.run_cli('check', 'Rules.fst', '--no-start', '--json')
        self.assertEqual(p.returncode, expected, p.stderr + p.stdout)
        result = json.loads(p.stdout)
        self.assertIsInstance(result, dict)
        self.assertEqual(Path(result['path']).resolve(), self.target.resolve())
        self.assertEqual(result['sha256'], hashlib.sha256(source.encode()).hexdigest())
        self.assertIsNotNone(result['request_id'])
        self.assertIsInstance(result['worker_pid'], int)
        self.assertGreater(result['worker_pid'], 0)
        self.assertIsNotNone(result['generation'])
        for field in ('elapsed_ms', 'worker_ms'):
            self.assertIsInstance(result[field], (int, float))
            self.assertGreaterEqual(result[field], 0)
        self.assertIsInstance(result['diagnostics'], list)
        for diagnostic in result['diagnostics']:
            self.assertIsInstance(diagnostic['severity'], str)
            self.assertIsInstance(diagnostic['message'], str)
        self.assertEqual(result['verdict'], 'verified' if expected == 0 else 'failed')
        if expected == 1:
            self.assertTrue(result['diagnostics'], result)
        if MODE == 'fake':
            entries = [json.loads(line) for line in (self.work / 'requests.jsonl').read_text().splitlines()]
            matching = [entry for entry in entries if entry['pid'] == result['worker_pid']
                        and str(entry['request'].get('query-id')) == str(result['request_id'])]
            self.assertEqual(len(matching), 1, entries)
            self.assertEqual(matching[0]['pid'], result['worker_pid'])
            self.assertEqual(matching[0]['request']['query'], 'full-buffer')
            self.assertEqual(matching[0]['request']['args']['code'], source)
        self.assertEqual(self.target.read_text(encoding='utf-8'), source)
        return result

    def test_valid_invalid_repair_unchanged_and_syntax_type_errors(self):
        self.start()
        results = [self.check(source, expected) for source, expected in [
            (VALID, 0), (INVALID, 1), (VALID, 0), (VALID, 0),
            (SYNTAX, 1), (TYPE_ERROR + ('// FAKE_TYPE_ERROR\n' if MODE == 'fake' else ''), 1),
            (VALID, 0), (VALID + '// Unicode: λ 雪\n', 0),
        ]]
        self.assertEqual(len({r['worker_pid'] for r in results}), 1)
        self.assertEqual(len({str(r['request_id']) for r in results}), len(results))
        if MODE == 'fake':
            diagnostic = results[1]['diagnostics'][0]
            self.assertEqual(diagnostic['code'], 19)
            self.assertIn('range', diagnostic)
            self.assertIn('Subtyping', diagnostic['message'])

    def test_concurrent_clients_are_serialized(self):
        self.start()
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(lambda _: self.check(VALID, 0, write=False), range(6)))
        self.assertEqual(len({r['worker_pid'] for r in results}), 1)
        self.assertEqual(len({str(r['request_id']) for r in results}), 6)

    @unittest.skipUnless(MODE == 'fake' and Path('/proc/net/unix').exists(), 'Linux scripted peer only')
    def test_socket_is_private(self):
        pid_file = self.work / 'fake.pid'
        self.env['NORMA_FAKE_PID_FILE'] = str(pid_file)
        self.start()
        worker_pid = int(pid_file.read_text())
        status = Path('/proc', str(worker_pid), 'status').read_text().splitlines()
        daemon_pid = next(line.split()[1] for line in status if line.startswith('PPid:'))
        inodes = set()
        for fd in Path('/proc', daemon_pid, 'fd').iterdir():
            try:
                link = os.readlink(fd)
            except FileNotFoundError:
                continue
            if link.startswith('socket:[') and link.endswith(']'):
                inodes.add(link[8:-1])
        paths = []
        for line in Path('/proc/net/unix').read_text().splitlines()[1:]:
            fields = line.split()
            if len(fields) >= 8 and fields[6] in inodes and fields[7].startswith('/'):
                paths.append(Path(fields[7]))
        self.assertTrue(paths, f'no daemon-owned named socket for pid {daemon_pid}')
        for path in paths:
            info, parent = path.stat(), path.parent.stat()
            self.assertTrue(stat.S_ISSOCK(info.st_mode), path)
            self.assertEqual(info.st_uid, os.getuid(), path)
            self.assertEqual(parent.st_uid, os.getuid(), path)
            self.assertEqual(parent.st_mode & 0o077, 0, path)

    def test_stop_and_restart(self):
        self.start()
        first = self.check(VALID, 0)
        stopped = self.run_cli('stop')
        self.assertEqual(stopped.returncode, 0, stopped.stderr)
        self.started = False
        deadline = time.monotonic() + 5
        while Path('/proc', str(first['worker_pid'])).exists() and time.monotonic() < deadline:
            time.sleep(.05)
        if Path('/proc').is_dir():
            self.assertFalse(Path('/proc', str(first['worker_pid'])).exists(), 'worker was not reaped')
        self.start()
        second = self.check(VALID, 0)
        self.assertNotEqual(first['worker_pid'], second['worker_pid'])

    @unittest.skipUnless(MODE == 'fake', 'requires the scripted IDE peer')
    def test_stale_events_do_not_complete_or_poison_new_request(self):
        self.start()
        for source, expected in ((VALID, 0), (INVALID, 1)):
            self.check(VALID, 0)
            source += '// FAKE_STALE\n'
            self.target.write_text(source)
            p = self.run_cli('check', 'Rules.fst', '--no-start', '--json')
            self.assertIn(p.returncode, (expected, 2), p.stdout + p.stderr)
            if p.returncode == expected:
                result = json.loads(p.stdout)
                self.assertEqual(result['sha256'], hashlib.sha256(source.encode()).hexdigest())
                self.assertEqual(result['verdict'], 'verified' if expected == 0 else 'failed')
                if expected == 1:
                    self.assertTrue(result['diagnostics'])
            if p.returncode == 2:
                self.assert_error(p)
                self.stop_if_started()
                self.start()

    @unittest.skipUnless(MODE == 'fake', 'requires the scripted IDE peer')
    def test_incomplete_or_malformed_protocol_is_never_verified(self):
        for marker in ('FAKE_EMPTY', 'FAKE_BAD_ID', 'FAKE_UNMATCHED', 'FAKE_RANGE_MISMATCH',
                       'FAKE_NO_START', 'FAKE_MALFORMED', 'FAKE_EOF', 'FAKE_TRUNCATED',
                       'FAKE_PREFIX_OK', 'FAKE_PREFIX_FAILURE'):
            with self.subTest(marker=marker):
                self.start()
                self.target.write_text(VALID + '// ' + marker + '\n')
                p = self.run_cli('check', 'Rules.fst', '--no-start', '--json', timeout=12)
                self.assert_error(p)
                self.stop_if_started()

    @unittest.skipUnless(MODE == 'fake', 'requires the scripted IDE peer')
    def test_resource_limits_discard_worker_before_late_success(self):
        self.start()
        last = self.check(VALID, 0)
        for marker in ('FAKE_DIAGNOSTIC_FLOOD', 'FAKE_LONG_LINE'):
            with self.subTest(marker=marker):
                self.target.write_text(VALID + '// ' + marker + '\n')
                self.assert_error(self.run_cli('check', 'Rules.fst', '--json'))
                current = self.check(VALID, 0)
                self.assertGreater(current['generation'], last['generation'])
                self.assertNotEqual(current['worker_pid'], last['worker_pid'])
                last = current

    @unittest.skipUnless(MODE == 'fake', 'requires the scripted IDE peer')
    def test_diagnostic_envelope_severity_is_not_lost(self):
        self.start()
        first = self.check(VALID, 0)
        self.check(VALID, 0)
        self.check(VALID, 0)
        for case, expected in (('ERROR_ROOT_WARNING', 1), ('ERROR_GLOBAL_WARNING', 1),
                               ('ERROR_DESC_WARNING', 1), ('ERROR_ROOT_ERROR', 1),
                               ('ERROR_GLOBAL_MIXED', 1), ('WARNING_ROOT_ERROR', 1),
                               ('WARNING_GLOBAL_ERROR', 1), ('WARNING_ROOT_WARNING', 0),
                               ('WARNING_GLOBAL_WARNING', 0)):
            with self.subTest(case=case):
                result = self.check(VALID + '// FAKE_ENVELOPE:' + case + '\n', expected)
                self.assertEqual(result['worker_pid'], first['worker_pid'])
                if expected == 1:
                    self.assertTrue(any(d['severity'] == 'error' for d in result['diagnostics']))
                else:
                    self.assertTrue(any(d['severity'] == 'warning' for d in result['diagnostics']))
                if case == 'ERROR_GLOBAL_MIXED':
                    self.assertEqual([d['severity'] for d in result['diagnostics']], ['warning', 'error'])
                self.assertEqual(result['diagnostics'][0]['message'], 'envelope diagnostic')

    @unittest.skipUnless(MODE == 'fake', 'requires the scripted IDE peer')
    def test_malformed_diagnostic_envelopes_discard_worker(self):
        self.start()
        previous = self.check(VALID, 0)
        for case in ('ERROR_ROOT_MISSING', 'ERROR_ROOT_NULL', 'ERROR_ROOT_EMPTY', 'ERROR_ROOT_WRONG',
                     'ERROR_GLOBAL_MISSING', 'ERROR_GLOBAL_NULL', 'ERROR_GLOBAL_EMPTY',
                     'WARNING_ROOT_NULL', 'WARNING_GLOBAL_EMPTY', 'ERROR_MISSING_WARNING',
                     'ERROR_NULL_WARNING', 'ERROR_NUMBER_WARNING', 'ERROR_ROOT_BADDIAG',
                     'WARNING_GLOBAL_BADDIAG'):
            with self.subTest(case=case):
                self.target.write_text(VALID + '// FAKE_ENVELOPE:' + case + '\n')
                self.assert_error(self.run_cli('check', 'Rules.fst', '--no-start', '--json'))
                recovered = self.check(VALID, 0)
                self.assertNotEqual(previous['worker_pid'], recovered['worker_pid'])
                self.assertNotEqual(previous['generation'], recovered['generation'])
                previous = recovered

    @unittest.skipUnless(MODE == 'fake', 'requires the scripted IDE peer')
    def test_startup_failure_is_reported(self):
        for startup in ('eof', 'malformed', 'wrong-version'):
            with self.subTest(startup=startup):
                self.env['NORMA_FAKE_START'] = startup
                p = self.run_cli('start', 'Rules.fst', timeout=12)
                if p.returncode == 0:
                    self.started = True
                self.assertNotEqual(p.returncode, 0, p.stderr + p.stdout)
                status = self.run_cli('status', timeout=12)
                self.assertNotEqual(status.returncode, 0, status.stdout + status.stderr)
        self.env.pop('NORMA_FAKE_START')
        self.start()
        self.check(VALID, 0)

    def worker_failure_and_recovery(self, marker):
        self.start()
        first = self.check(VALID, 0)
        self.target.write_text(VALID + '// ' + marker + '\n')
        p = self.run_cli('check', 'Rules.fst', '--no-start', '--json', timeout=12)
        self.assert_error(p)
        recovered = self.check(VALID, 0)
        self.assertNotEqual(first['worker_pid'], recovered['worker_pid'])
        self.assertNotEqual(first['generation'], recovered['generation'])

    @unittest.skipUnless(MODE == 'fake', 'requires the scripted IDE peer')
    def test_worker_crash_is_not_a_verification_failure(self):
        self.worker_failure_and_recovery('FAKE_CRASH')

    @unittest.skipUnless(MODE == 'fake', 'requires the scripted IDE peer')
    def test_worker_timeout_is_an_infrastructure_error(self):
        self.worker_failure_and_recovery('FAKE_HANG')

    @unittest.skipUnless(MODE == 'fake', 'requires the scripted IDE peer')
    def test_worker_not_reading_large_request_times_out(self):
        self.env['NORMA_FAKE_PRE_READ_HANG'] = '1'
        pid_file = self.work / 'fake.pid'
        self.env['NORMA_FAKE_PID_FILE'] = str(pid_file)
        self.start()
        self.target.write_text(VALID + '// ' + 'x' * (2 * 1024 * 1024) + '\n')
        try:
            p = self.run_cli('check', 'Rules.fst', '--no-start', '--json', timeout=12)
        except subprocess.TimeoutExpired:
            self.kill_stalled_peer(pid_file)
            raise
        self.assert_error(p)

    def kill_stalled_peer(self, pid_file):
        try:
            os.kill(int(pid_file.read_text()), signal.SIGKILL)
        except ProcessLookupError:
            pass

    def changed_snapshot(self, original, replacement, stale_exit):
        self.target.write_text(original)
        log = self.work / 'requests.jsonl'
        offset = log.stat().st_size if log.exists() else 0
        proc = subprocess.Popen([str(CLI), 'check', 'Rules.fst', '--no-start', '--json'], cwd=self.work,
                                env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                if log.exists() and 'FAKE_DELAY' in log.read_text()[offset:]:
                    break
                time.sleep(.02)
            else:
                self.fail('worker never received delayed snapshot')
            self.target.write_text(replacement)
            stdout, stderr = proc.communicate(timeout=20)
            self.assertIn(proc.returncode, (0, 1, 2), stdout + stderr)
            result = json.loads(stdout)
            self.assertIsInstance(result, dict)
            if proc.returncode in (0, 1):
                self.assertEqual(result['sha256'], hashlib.sha256(replacement.encode()).hexdigest(),
                                 f'returned stale snapshot: {result}, {stderr}')
                self.assertEqual(result['verdict'], 'verified' if proc.returncode == 0 else 'failed')
                self.assertNotEqual(proc.returncode, stale_exit, stdout + stderr)
            else:
                self.assertNotIn(result.get('verdict'), (None, 'verified', 'failed'))
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.communicate()

    @unittest.skipUnless(MODE == 'fake', 'requires the scripted IDE peer')
    def test_stop_during_a_check_then_restart(self):
        self.start()
        source = VALID + '// FAKE_DELAY\n'
        self.target.write_text(source)
        proc = subprocess.Popen([str(CLI), 'check', 'Rules.fst', '--no-start', '--json'], cwd=self.work,
                                env=self.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            log = self.work / 'requests.jsonl'
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                if log.exists() and 'FAKE_DELAY' in log.read_text():
                    break
                time.sleep(.02)
            else:
                self.fail('worker never received delayed snapshot')
            stop = self.run_cli('stop', timeout=15)
            self.assertEqual(stop.returncode, 0, stop.stderr)
            self.started = False
            stdout, stderr = proc.communicate(timeout=15)
            self.assertIn(proc.returncode, (0, 2), stdout + stderr)
            result = json.loads(stdout)
            self.assertIsInstance(result, dict)
            if proc.returncode == 0:
                self.assertEqual(result['verdict'], 'verified')
                self.assertEqual(result['sha256'], hashlib.sha256(source.encode()).hexdigest())
            else:
                self.assertNotIn(result.get('verdict'), (None, 'verified', 'failed'))
            self.target.write_text(VALID)
            self.start()
            self.check(VALID, 0)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.communicate()

    @unittest.skipUnless(MODE == 'fake', 'requires the scripted IDE peer')
    def test_changed_snapshots_never_return_stale_success_or_failure(self):
        self.start()
        self.changed_snapshot(VALID + '// FAKE_DELAY\n', INVALID, 0)
        self.stop_if_started()
        self.start()
        self.changed_snapshot(INVALID + '// FAKE_DELAY\n', VALID, 1)


if __name__ == '__main__':
    unittest.main(verbosity=2)
