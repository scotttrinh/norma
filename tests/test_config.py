#!/usr/bin/env python3
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest

CLI = Path(__file__).resolve().parents[1] / 'norma'


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='norma-config-')
        self.addCleanup(self.temp.cleanup)
        self.work = Path(self.temp.name).resolve()
        (self.work / '.git').mkdir()
        self.target = self.work / 'Target.fst'
        self.target.write_text('module Target\nlet x : nat = Dep.value\n')
        self.deps = self.work / 'deps'
        self.deps.mkdir()
        (self.deps / 'Dep.fst').write_text('module Dep\nlet value : nat = 1\n')
        self.config = self.work / 'test.fst.config.json'
        self.config.write_text(json.dumps({'include_dirs': ['deps']}))
        self.env = os.environ.copy()
        self.env.pop('NORMA_FSTAR', None)
        self.addCleanup(lambda: self.run_cli('stop'))

    def run_cli(self, *args):
        return subprocess.run([str(CLI), *args], cwd=self.work, env=self.env, text=True,
                              capture_output=True, timeout=45)

    def test_discovered_checks_and_start(self):
        for mode in ((), ('--clean',)):
            with self.subTest(mode=mode):
                p = self.run_cli('check', str(self.target), '--json', *mode)
                self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
                self.assertEqual(json.loads(p.stdout)['config_path'], str(self.config))
        self.run_cli('stop')
        p = self.run_cli('start', str(self.target))
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(json.loads(p.stdout)['config_path'], str(self.config))
        p = self.run_cli('check', str(self.target), '--json', '--no-start')
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(json.loads(p.stdout)['config_path'], str(self.config))

    def test_invalid_configs_fail_closed_and_include_bypasses(self):
        bad = [('{} trailing', 'malformed'), ('[]', 'object'),
               ('{"include_dirs":[],"include_dirs":[]}', 'duplicate'),
               ('{"unexpected":true}', 'unknown'), ('{"_comment":false}', '_comment'),
               ('{"fstar_exe":"/bin/false"}', 'fstar_exe'),
               ('{"options":["--admit_smt_queries"]}', 'options'),
               ('{"options":null}', 'options'), ('{"include_dirs":[1]}', 'include_dirs'),
               ('{"include_dirs":["deps","deps"]}', 'include_dirs'),
               ('{"include_dirs":["../"]}', 'include_dirs'),
               ('{"include_dirs":["/tmp"]}', 'include_dirs'),
               ('{"include_dirs":["missing"]}', 'include_dirs')]
        for text, message in bad:
            with self.subTest(text=text):
                self.config.write_text(text)
                for mode in ((), ('--clean',), ('--no-start',)):
                    p = self.run_cli('check', str(self.target), '--json', *mode)
                    self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
                    self.assertIn(message, p.stdout + p.stderr)
                    self.assertIn(str(self.config), p.stdout + p.stderr)
                p = self.run_cli('start', str(self.target))
                self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
                p = self.run_cli('check', str(self.target), '--include', str(self.deps), '--json', '--clean')
                self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
                self.assertNotIn('config_path', json.loads(p.stdout))

    def test_config_requires_strict_json_syntax(self):
        self.target.write_text('module Target\n')
        bad = ['{include_dirs:[]}', '{/* comment */"include_dirs":[]}',
               '{// comment\n"include_dirs":[]}', '{"_comment":"raw\nnewline"}',
               '{"_comment":"raw\ttab"}', '{"_comment":"bad\\q"}',
               '{"include_dirs":[],}', '{"options":[NaN]}',
               '{"options":[Infinity]}', '{true:[]}', '{"include_dirs":[]}/**/',
               '{"include_dirs":[]\x0b}'] + [f'{{"_comment":"a{chr(c)}b"}}' for c in range(32)]
        for text in bad:
            with self.subTest(text=text):
                self.config.write_text(text)
                for args in (('check', str(self.target), '--json', '--clean'), ('start', str(self.target))):
                    p = self.run_cli(*args)
                    self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
                    self.assertIn('malformed', p.stdout + p.stderr)
        for comment in ('// not a comment /* either */', 'quote: " slash: \\\\ newline:\n',
                        'unicode: \u263a'):
            with self.subTest(comment=comment):
                self.config.write_text(json.dumps({'_comment': comment, 'include_dirs': []}))
                p = self.run_cli('check', str(self.target), '--json', '--clean')
                self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.config.write_text(r'{"_comment":"escaped \/ and \u002f\u002a and \"//\"", "include_dirs":[]}')
        p = self.run_cli('check', str(self.target), '--json', '--clean')
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)

    def test_empty_include_and_supported_fields(self):
        (self.deps / 'Dep.fst').rename(self.work / 'Dep.fst')
        for data in ({}, {'include_dirs': [], 'options': [], 'fstar_exe': 'fstar.exe', '_comment': 'ok'},
                     {'include_dirs': ['.']}):
            with self.subTest(data=data):
                self.config.write_text(json.dumps(data))
                p = self.run_cli('check', str(self.target), '--json', '--clean')
                self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
                self.assertEqual(json.loads(p.stdout)['config_path'], str(self.config))

    def test_policy_options_are_exactly_allowlisted(self):
        self.target.write_text('module Target\nlet x : int = 1\n')
        for options in (['--report_assumes'], ['--report_assumes', 'warning'],
                        ['--report_assumes=error'], ['--report_assumes', 'error', '--lax'],
                        ['error', '--report_assumes'], [1], ['--report_assumes', 'error'] * 2):
            with self.subTest(options=options):
                self.config.write_text(json.dumps({'options': options}))
                p = self.run_cli('check', str(self.target), '--json', '--clean')
                self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
                self.assertIn('options', p.stdout + p.stderr)

    def test_policy_service_mismatch_both_directions(self):
        self.target.write_text('module Target\nlet x : int = 1\n')
        default = json.dumps({'include_dirs': ['deps']})
        strict = json.dumps({'include_dirs': ['deps'], 'options': ['--report_assumes', 'error']})
        for first, second in ((default, strict), (strict, default)):
            with self.subTest(first=first):
                self.run_cli('stop')
                self.config.write_text(first)
                p = self.run_cli('start', str(self.target))
                self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
                pid = json.loads(self.run_cli('status').stdout)['worker_pid']
                self.config.write_text(second)
                for args in (('start', str(self.target)),
                             ('check', str(self.target), '--json', '--no-start')):
                    p = self.run_cli(*args)
                    self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
                    self.assertIn('norma stop', p.stdout + p.stderr)
                self.assertEqual(json.loads(self.run_cli('status').stdout)['worker_pid'], pid)
                p = self.run_cli('check', str(self.target), '--json')
                self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
                result = json.loads(p.stdout)
                self.assertNotEqual(result['worker_pid'], pid)
                self.assertEqual(result['proof_policy'],
                                 'report_assumes_error' if second == strict else 'not_checked')

    def test_include_does_not_hide_a_strict_or_ambiguous_config(self):
        self.target.write_text('module Target\nlet x : int = 1\n')
        strict = '{"include_dirs":["missing"],"options":["--report_assumes","error"]}'
        for text in (strict, '{"options":[],"options":["--report_assumes","error"]}',
                     '{"unknown":true,"options":["--report_assumes","error"]}',
                     '{"options":["--report_assumes","error","--lax"]}'):
            with self.subTest(text=text):
                self.config.write_text(text)
                p = self.run_cli('check', str(self.target), '--include', str(self.deps), '--json', '--clean')
                self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
        self.config.write_text('{"options":["--report_assumes","error"]}')
        other = self.work / 'other.fst.config.json'
        other.write_text('{}')
        p = self.run_cli('check', str(self.target), '--include', str(self.deps), '--json', '--clean')
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
        self.assertIn('ambiguous', p.stdout + p.stderr)

    def test_include_rechecks_config_changes_during_clean(self):
        marker, release = self.work / 'ready', self.work / 'release'
        compiler = self.work / 'compiler'
        compiler.write_text('#!/usr/bin/env python3\nimport pathlib, time\n'
                            f'pathlib.Path({str(marker)!r}).touch()\n'
                            f'while not pathlib.Path({str(release)!r}).exists(): time.sleep(.01)\n'
                            "print('Verified module: Target\\nAll verification conditions discharged successfully')\n")
        compiler.chmod(0o755)
        self.env['NORMA_FSTAR'] = str(compiler)
        self.config.write_text('{invalid')
        proc = subprocess.Popen([str(CLI), 'check', str(self.target), '--include', str(self.deps),
                                 '--json', '--clean'], cwd=self.work, env=self.env, text=True,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            deadline = time.monotonic() + 10
            while not marker.exists() and proc.poll() is None and time.monotonic() < deadline:
                time.sleep(.01)
            self.assertTrue(marker.exists())
            self.config.write_text('{"options":["--report_assumes","error"]}')
            release.touch()
            out, err = proc.communicate(timeout=15)
            self.assertEqual(proc.returncode, 2, out + err)
            self.assertEqual(json.loads(out)['verdict'], 'stale')
        finally:
            release.touch()
            if proc.poll() is None: proc.kill()
            proc.communicate()

    def test_nearest_boundary_ambiguity_and_symlinks(self):
        sub = self.work / 'sub'
        sub.mkdir()
        target = sub / 'Target.fst'
        target.write_text('module Target\nlet x : nat = Dep.value\n')
        local_deps = sub / 'deps'
        local_deps.mkdir()
        (local_deps / 'Dep.fst').write_text('module Dep\nlet value : nat = 2\n')
        local = sub / 'local.fst.config.json'
        local.write_text('{"include_dirs":["deps"]}')
        p = self.run_cli('check', str(target), '--json', '--clean')
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(json.loads(p.stdout)['config_path'], str(local))
        other = sub / 'other.fst.config.json'
        other.write_text('{}')
        p = self.run_cli('check', str(target), '--json', '--clean')
        self.assertEqual(p.returncode, 2)
        self.assertIn('ambiguous', p.stdout + p.stderr)
        other.unlink()
        local.unlink()
        (sub / '.jj').mkdir()
        p = self.run_cli('check', str(target), '--json', '--clean')
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertNotIn('config_path', json.loads(p.stdout))
        (sub / '.jj').rmdir()
        local.symlink_to(self.config)
        p = self.run_cli('check', str(target), '--json', '--clean')
        self.assertEqual(p.returncode, 2)
        self.assertIn('regular', p.stdout + p.stderr)
        local.unlink()
        (sub / 'link').symlink_to(local_deps, target_is_directory=True)
        local.write_text('{"include_dirs":["link"]}')
        p = self.run_cli('check', str(target), '--json', '--clean')
        self.assertEqual(p.returncode, 2)
        self.assertIn('include_dirs', p.stdout + p.stderr)

    def test_running_service_mismatch_is_actionable(self):
        p = self.run_cli('start', str(self.target))
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.config.write_text('{"include_dirs":[]}')
        for args in (('start', str(self.target)),
                     ('check', str(self.target), '--json', '--no-start')):
            with self.subTest(args=args):
                p = self.run_cli(*args)
                self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
                self.assertIn('norma stop', p.stdout + p.stderr)
        p = self.run_cli('check', str(self.target), '--json')
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)

    def test_config_changes_during_clean_verification_are_stale(self):
        marker = self.work / 'ready'
        release = self.work / 'release'
        compiler = self.work / 'compiler'
        compiler.write_text('#!/usr/bin/env python3\nimport pathlib, time\n'
                            f'pathlib.Path({str(marker)!r}).touch()\n'
                            f'while not pathlib.Path({str(release)!r}).exists(): time.sleep(.01)\n'
                            "print('Verified module: Target\\nAll verification conditions discharged successfully')\n")
        compiler.chmod(0o755)
        self.env['NORMA_FSTAR'] = str(compiler)
        for change in ('create', 'delete', 'edit', 'rename', 'nearer'):
            with self.subTest(change=change):
                marker.unlink(missing_ok=True)
                release.unlink(missing_ok=True)
                self.config.unlink(missing_ok=True)
                other = self.work / 'other.fst.config.json'
                other.unlink(missing_ok=True)
                sub = self.work / 'nested'
                sub.mkdir(exist_ok=True)
                near = sub / 'near.fst.config.json'
                near.unlink(missing_ok=True)
                target = sub / 'Target.fst' if change == 'nearer' else self.target
                target.write_text('module Target\n')
                if change != 'create':
                    self.config.write_text('{"include_dirs":["deps"]}')
                proc = subprocess.Popen([str(CLI), 'check', str(target), '--json', '--clean'], cwd=self.work,
                                        env=self.env, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                try:
                    deadline = time.monotonic() + 10
                    while not marker.exists() and proc.poll() is None and time.monotonic() < deadline:
                        time.sleep(.01)
                    self.assertTrue(marker.exists(), 'compiler not reached')
                    if change == 'create': self.config.write_text('{}')
                    elif change == 'delete': self.config.unlink()
                    elif change == 'edit': self.config.write_text('{"include_dirs":["deps"],"_comment":"changed"}')
                    elif change == 'rename': self.config.rename(other)
                    else: near.write_text('{}')
                    release.touch()
                    out, err = proc.communicate(timeout=15)
                    self.assertEqual(proc.returncode, 2, out + err)
                    self.assertEqual(json.loads(out)['verdict'], 'stale')
                    self.assertTrue(json.loads(out)['retryable'])
                finally:
                    release.touch()
                    if proc.poll() is None: proc.kill()
                    proc.communicate()

    def test_without_repository_discovery_stops_at_cwd(self):
        (self.work / '.git').rmdir()
        nested = self.work / 'nested'
        nested.mkdir()
        target = nested / 'Target.fst'
        target.write_text('module Target\nlet x : nat = Dep.value\n')
        p = self.run_cli('check', str(target), '--json', '--clean')
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(json.loads(p.stdout)['config_path'], str(self.config))

    def test_repository_boundary_itself_is_included(self):
        sub = self.work / 'repository'
        sub.mkdir()
        (sub / '.git').write_text('gitdir: elsewhere\n')
        nested = sub / 'nested'
        nested.mkdir()
        target = nested / 'Target.fst'
        target.write_text('module Target\nlet x : nat = Dep.value\n')
        deps = sub / 'deps'
        deps.mkdir()
        (deps / 'Dep.fst').write_text('module Dep\nlet value : nat = 1\n')
        local = sub / 'repo.fst.config.json'
        local.write_text('{"include_dirs":["deps"]}')
        p = self.run_cli('check', str(target), '--json', '--clean')
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(json.loads(p.stdout)['config_path'], str(local))
        local.unlink()
        p = self.run_cli('check', str(target), '--json', '--clean')
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertNotIn('config_path', json.loads(p.stdout))

    def test_outside_cwd_does_not_scan_unrelated_parent(self):
        with tempfile.TemporaryDirectory(prefix='norma-outside-') as tmp:
            outer = Path(tmp)
            (outer / 'bad.fst.config.json').write_text('{invalid')
            target_dir = outer / 'nested'
            target_dir.mkdir()
            target = target_dir / 'Target.fst'
            target.write_text('module Target\nlet x : nat = 1\n')
            p = self.run_cli('check', str(target), '--json', '--clean')
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            self.assertNotIn('config_path', json.loads(p.stdout))

    def test_config_changes_during_warm_verification_are_stale(self):
        self.target.write_text(json.loads((CLI.parent / 'fixtures/requests').read_text().splitlines()[0])['args']['code'] + '// FAKE_DELAY\n')
        self.env['NORMA_FSTAR'] = str(CLI.parent / 'tests/fake-bin/fstar.exe')
        marker = self.work / 'requests'
        self.env['NORMA_FAKE_LOG'] = str(marker)
        for change in ('create', 'delete', 'edit', 'rename'):
            with self.subTest(change=change):
                self.run_cli('stop')
                marker.unlink(missing_ok=True)
                self.config.unlink(missing_ok=True)
                other = self.work / 'other.fst.config.json'
                other.unlink(missing_ok=True)
                if change != 'create': self.config.write_text('{"include_dirs":["deps"]}')
                proc = subprocess.Popen([str(CLI), 'check', str(self.target), '--json'], cwd=self.work,
                                        env=self.env, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                try:
                    deadline = time.monotonic() + 10
                    while not marker.exists() and proc.poll() is None and time.monotonic() < deadline:
                        time.sleep(.01)
                    self.assertTrue(marker.exists(), 'check not reached')
                    if change == 'create': self.config.write_text('{}')
                    elif change == 'delete': self.config.unlink()
                    elif change == 'edit': self.config.write_text('{"include_dirs":["deps"],"_comment":"changed"}')
                    else: self.config.rename(other)
                    out, err = proc.communicate(timeout=15)
                    self.assertEqual(proc.returncode, 2, out + err)
                    self.assertEqual(json.loads(out)['verdict'], 'stale')
                    self.assertTrue(json.loads(out)['retryable'])
                finally:
                    if proc.poll() is None: proc.kill()
                    proc.communicate()
                    self.run_cli('stop')

    def test_config_changes_during_start_are_stale(self):
        marker, release = self.work / 'ready', self.work / 'release'
        compiler = self.work / 'compiler'
        fake = CLI.parent / 'tests/fake-bin/fstar.exe'
        compiler.write_text('#!/usr/bin/env python3\nimport os, pathlib, sys, time\n'
                            f'pathlib.Path({str(marker)!r}).touch()\n'
                            f'while not pathlib.Path({str(release)!r}).exists(): time.sleep(.01)\n'
                            f'os.execv({str(fake)!r}, [{str(fake)!r}] + sys.argv[1:])\n')
        compiler.chmod(0o755)
        self.env['NORMA_FSTAR'] = str(compiler)
        proc = subprocess.Popen([str(CLI), 'start', str(self.target)], cwd=self.work, env=self.env,
                                text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            deadline = time.monotonic() + 10
            while not marker.exists() and proc.poll() is None and time.monotonic() < deadline:
                time.sleep(.01)
            self.assertTrue(marker.exists(), 'startup not reached')
            self.config.write_text('{"include_dirs":["deps"],"_comment":"changed"}')
            release.touch()
            out, err = proc.communicate(timeout=15)
            self.assertEqual(proc.returncode, 2, out + err)
            self.assertEqual(json.loads(out)['verdict'], 'stale')
            self.assertTrue(json.loads(out)['retryable'])
        finally:
            release.touch()
            if proc.poll() is None: proc.kill()
            proc.communicate()


if __name__ == '__main__':
    unittest.main()
