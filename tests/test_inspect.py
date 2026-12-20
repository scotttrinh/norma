#!/usr/bin/env python3
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

CLI = Path(__file__).resolve().parents[1] / 'norma'


class InspectTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='norma-inspect-')
        self.addCleanup(self.temp.cleanup)
        self.work = Path(self.temp.name).resolve()
        (self.work / '.git').mkdir()
        self.target = self.work / 'Target.fst'
        self.target.write_text('module Target\n')
        self.deps = self.work / 'deps'
        self.deps.mkdir()
        self.config = self.work / 'test.fst.config.json'
        self.marker = self.work / 'launched'
        self.exe = self.work / 'compiler'
        self.exe.write_text(f'#!/bin/sh\ntouch "{self.marker}"\nexit 1\n')
        self.exe.chmod(0o755)
        self.env = os.environ.copy()
        self.env['NORMA_FSTAR'] = str(self.exe)
        self.env['NORMA_INSPECTION_SECRET'] = 'secret-not-for-output'

    def run_cli(self, *args):
        return subprocess.run([str(CLI), *map(str, args)], cwd=self.work, env=self.env,
                              text=True, capture_output=True, timeout=20)

    def inspect(self, *args):
        p = self.run_cli('config', self.target, '--json', *args)
        self.assertNotIn('secret-not-for-output', p.stdout + p.stderr)
        self.assertFalse(self.marker.exists(), 'inspection launched compiler')
        return p, json.loads(p.stdout)

    def test_discovery_standalone_override_and_policy(self):
        p, d = self.inspect()
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(d['target'], str(self.target))
        self.assertEqual(d['project_boundary'], str(self.work))
        self.assertEqual(d['project_root'], str(self.work))
        self.assertIsNone(d['config_path'])
        self.assertEqual(d['configured_include_dirs'], [])
        self.assertEqual(d['include_roots'], [])
        self.assertEqual(d['executable'], str(self.exe))
        self.assertEqual(d['proof_policy'], 'not_checked')
        self.assertEqual(d['source'], 'standalone')
        for options, policy in (([], 'not_checked'), (['--report_assumes', 'error'], 'report_assumes_error')):
            self.config.write_text(json.dumps({'include_dirs': ['deps'], 'options': options}))
            p, d = self.inspect()
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(d['config_path'], str(self.config))
            self.assertEqual(d['configured_include_dirs'], ['deps'])
            self.assertEqual(d['include_roots'], [str(self.deps)])
            self.assertEqual(d['source'], 'discovery')
            self.assertEqual(d['proof_policy'], policy)
            p, d = self.inspect('--include', self.work)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(d['include_roots'], [str(self.work)])
            self.assertEqual(d['source'], 'override')
            self.assertEqual(d['proof_policy'], policy)

    def test_repeatable_include_preserves_order(self):
        other = self.work / 'other'
        other.mkdir()
        self.config.write_text(json.dumps({'include_dirs': ['.']}))
        p = self.run_cli('config', '--include', other, self.target,
                         '--json', '--include', self.deps)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        result = json.loads(p.stdout)
        self.assertEqual(result['include_roots'], [str(other), str(self.deps)])
        self.assertEqual(result['source'], 'override')

    def test_unsupported_preserves_observed_and_separates_effective(self):
        self.config.write_text(json.dumps({'include_dirs': ['deps', '.']}))
        p, d = self.inspect()
        self.assertEqual(p.returncode, 2)
        self.assertEqual(d['status'], 'unsupported')
        self.assertEqual(d['config_path'], str(self.config))
        self.assertEqual(d['configured_include_dirs'], ['deps', '.'])
        self.assertIn('overlap', d['reason'])
        self.assertIsNone(d['include_roots'])
        self.assertIsNone(d['proof_policy'])
        p, d = self.inspect('--include', self.deps)
        self.assertEqual(p.returncode, 0)
        self.assertEqual(d['status'], 'ok')
        self.assertIn('overlap', d['warning'])
        self.assertIn('bypasses', d['warning'])
        self.assertEqual(d['include_roots'], [str(self.deps)])
        self.assertEqual(d['proof_policy'], 'not_checked')
        self.assertEqual(d['source'], 'override')

    def test_malformed_and_human(self):
        self.config.write_text('{invalid')
        p, d = self.inspect()
        self.assertEqual(p.returncode, 2)
        self.assertEqual(d['status'], 'invalid')
        self.assertEqual(d['config_path'], str(self.config))
        self.assertIsNone(d['include_roots'])
        self.assertIn('malformed', d['reason'])
        p, d = self.inspect('--include', self.deps)
        self.assertEqual(p.returncode, 0)
        self.assertEqual(d['status'], 'ok')
        self.assertEqual(d['include_roots'], [str(self.deps)])
        self.assertEqual(d['proof_policy'], 'not_checked')
        self.assertIn('bypasses', d['warning'])
        self.config.write_text('{"include_dirs":["deps"]}')
        p = self.run_cli('config', self.target)
        self.assertEqual(p.returncode, 0, p.stderr)
        for value in (str(self.target), str(self.config), str(self.deps), str(self.exe), 'not_checked', 'discovery'):
            self.assertIn(value, p.stdout)
        self.assertNotIn('secret-not-for-output', p.stdout + p.stderr)
        self.assertFalse(self.marker.exists())

    def test_check_parity(self):
        self.env.pop('NORMA_FSTAR')
        for config, override, policy, check_config in (
                (None, None, 'not_checked', None),
                ({'include_dirs': []}, None, 'not_checked', str(self.config)),
                ({'include_dirs': ['deps'], 'options': ['--report_assumes', 'error']}, None,
                 'report_assumes_error', str(self.config)),
                ({'include_dirs': ['deps'], 'options': ['--report_assumes', 'error']}, self.work,
                 'report_assumes_error', str(self.config)),
                ({'include_dirs': ['deps', '.']}, self.work, 'not_checked', None)):
            with self.subTest(config=config, override=override):
                if config is None:
                    self.config.unlink(missing_ok=True)
                else:
                    self.config.write_text(json.dumps(config))
                args = ('--include', override) if override else ()
                p, d = self.inspect(*args)
                self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
                checked = self.run_cli('check', self.target, '--json', '--clean', *args)
                self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
                result = json.loads(checked.stdout)
                self.assertEqual(d['proof_policy'], result['proof_policy'])
                self.assertEqual(d['proof_policy'], policy)
                self.assertEqual(result.get('config_path'), check_config)

    def test_running_service_unchanged(self):
        fake = CLI.parent / 'tests/fake-bin/fstar.exe'
        self.env['NORMA_FSTAR'] = str(fake)
        self.addCleanup(lambda: self.run_cli('stop'))
        started = self.run_cli('start', self.target)
        self.assertEqual(started.returncode, 0, started.stdout + started.stderr)
        before = self.run_cli('status')
        self.assertEqual(before.returncode, 0, before.stdout + before.stderr)
        self.env['NORMA_FSTAR'] = str(self.exe)
        p, _ = self.inspect()
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(self.run_cli('status').returncode, 2)
        self.env['NORMA_FSTAR'] = str(fake)
        after = self.run_cli('status')
        self.assertEqual(after.returncode, 0, after.stdout + after.stderr)
        self.assertEqual(json.loads(before.stdout), json.loads(after.stdout))

    def test_boundaries_and_observed_lists(self):
        nested = self.work / 'nested'
        nested.mkdir()
        target = nested / 'Target.fst'
        target.write_text('module Target\n')
        self.config.write_text('{"include_dirs":[]}')
        p = self.run_cli('config', target, '--json')
        d = json.loads(p.stdout)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(d['config_path'], str(self.config))
        self.assertEqual(d['include_roots'], [str(nested)])
        (nested / '.jj').mkdir()
        p = self.run_cli('config', target, '--json')
        d = json.loads(p.stdout)
        self.assertEqual(d['project_boundary'], str(nested))
        self.assertIsNone(d['config_path'])
        self.assertEqual(d['source'], 'standalone')
        for dirs in (['z', 'a'], ['a', 'z', 'a'], ['.', 'deps']):
            self.config.write_text(json.dumps({'include_dirs': dirs}))
            p, d = self.inspect()
            self.assertEqual(p.returncode, 2)
            self.assertEqual(d['configured_include_dirs'], dirs)
            self.assertEqual(d['status'], 'unsupported')

    def test_no_runtime_directory_created(self):
        project_id = hashlib.sha256(str(self.work).encode()).hexdigest()
        runtime = Path('/tmp') / f'norma-{os.getuid()}' / project_id
        self.assertFalse(runtime.exists())
        p, _ = self.inspect()
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertFalse(runtime.exists())

    def test_nested_target_under_include_rejected_like_check(self):
        nested = self.work / 'nested'
        nested.mkdir()
        target = nested / 'Target.fst'
        target.write_text('module Target\n')
        p = self.run_cli('config', target, '--include', self.work, '--json')
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
        self.assertIn('nested target', json.loads(p.stdout)['reason'])
        p = self.run_cli('check', target, '--include', self.work, '--json', '--clean')
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
        self.assertIn('nested target', p.stdout + p.stderr)

    def test_strict_policy_cannot_be_bypassed(self):
        self.config.write_text(json.dumps({'include_dirs': ['deps', '.'],
                                           'options': ['--report_assumes', 'error']}))
        p, d = self.inspect('--include', self.deps)
        self.assertEqual(p.returncode, 2)
        self.assertEqual(d['status'], 'unsupported')
        self.assertIsNone(d['proof_policy'])
        checked = self.run_cli('check', self.target, '--json', '--clean', '--include', self.deps)
        self.assertEqual(checked.returncode, 2)
        self.assertFalse(self.marker.exists())

    def test_invalid_cli(self):
        for args in ((), (self.target, '--json', '--json'), (self.target, '--include'),
                     (self.target, '--clean'), (self.target, self.target)):
            with self.subTest(args=args):
                self.assertEqual(self.run_cli('config', *args).returncode, 2)


if __name__ == '__main__':
    unittest.main()
