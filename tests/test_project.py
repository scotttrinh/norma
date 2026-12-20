#!/usr/bin/env python3
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLI = Path(os.environ.get('NORMA_CLI', ROOT / 'norma')).resolve()
TARGET = 'module Target\nlet answer : nat = Dep.value\n'
DEP_POSITIVE = 'module Dep\nlet value : int = 1\n'
DEP_NEGATIVE = 'module Dep\nlet value : int = -1\n'


class ProjectCLI(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='norma-project-')
        self.addCleanup(self.temp.cleanup)
        self.work = Path(self.temp.name).resolve()
        self.deps = self.work / 'deps'
        self.deps.mkdir()
        self.target = self.work / 'Target.fst'
        self.target.write_text(TARGET)
        (self.deps / 'Dep.fst').write_text(DEP_POSITIVE)
        self.env = os.environ.copy()
        self.env.update(HOME=str(self.work), XDG_RUNTIME_DIR=str(self.work), NORMA_TIMEOUT_MS='30000')
        self.env.pop('NORMA_FSTAR', None)
        self.addCleanup(lambda: self.run_cli('stop'))

    def run_cli(self, *args):
        return subprocess.run([str(CLI), *args], cwd=self.work, env=self.env,
                              text=True, capture_output=True, timeout=45)

    def check(self, expected, *options):
        p = self.run_cli('check', 'Target.fst', '--include', 'deps', '--json', *options)
        self.assertEqual(p.returncode, expected, p.stdout + p.stderr)
        result = json.loads(p.stdout)
        self.assertEqual(result['verdict'], {0: 'verified', 1: 'failed', 2: 'stale'}[expected])
        return result

    def test_body_edits_invalidate_worker_target_edits_do_not(self):
        first = self.check(0)
        self.check(0, '--clean')
        self.target.write_text(TARGET + '// target-only edit\n')
        second = self.check(0)
        self.assertEqual(first['worker_pid'], second['worker_pid'])
        for source, expected in ((DEP_NEGATIVE, 1), (DEP_POSITIVE, 0)):
            with self.subTest(source=source):
                (self.deps / 'Dep.fst').write_text(source)
                current = self.check(expected)
                self.assertNotEqual(second['worker_pid'], current['worker_pid'])
                self.check(expected, '--clean')
                second = current

    def test_interface_changes_and_manifest_add_delete_invalidate(self):
        (self.deps / 'Dep.fsti').write_text('module Dep\nval value : nat\n')
        previous = self.check(0)
        for interface, expected in (('module Dep\nval value : int\n', 1),
                                    ('module Dep\nval value : nat\n', 0)):
            with self.subTest(interface=interface):
                (self.deps / 'Dep.fsti').write_text(interface)
                result = self.check(expected)
                self.assertNotEqual(previous['worker_pid'], result['worker_pid'])
                self.check(expected, '--clean')
                previous = result
        extra = self.deps / 'Extra.fst'
        extra.write_text('module Extra\nlet x = 1\n')
        result = self.check(0)
        self.assertNotEqual(previous['worker_pid'], result['worker_pid'])
        extra.unlink()
        again = self.check(0)
        self.assertNotEqual(result['worker_pid'], again['worker_pid'])
        self.check(0, '--clean')

    def test_clean_is_independent_and_leaves_project_service_unchanged(self):
        first = self.check(0)
        (self.deps / 'Dep.fst').write_text(DEP_NEGATIVE)
        self.check(1, '--clean')
        status = self.run_cli('status')
        self.assertEqual(status.returncode, 0, status.stdout + status.stderr)
        self.assertEqual(json.loads(status.stdout)['worker_pid'], first['worker_pid'])
        second = self.check(1)
        self.assertNotEqual(second['worker_pid'], first['worker_pid'])

    def test_start_and_service_configuration_are_not_interchangeable(self):
        other = self.work / 'other'
        other.mkdir()
        (other / 'Dep.fst').write_text(DEP_POSITIVE)
        started = self.run_cli('start', 'Target.fst', '--include', 'deps')
        self.assertEqual(started.returncode, 0, started.stdout + started.stderr)
        initial_pid = self.check(0, '--no-start')['worker_pid']
        for args in (('check', 'Target.fst', '--no-start', '--json'),
                     ('check', 'Target.fst', '--include', 'other', '--no-start', '--json')):
            with self.subTest(args=args):
                p = self.run_cli(*args)
                self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
                self.assertNotIn(json.loads(p.stdout).get('verdict'), ('verified', 'failed'))
        p = self.run_cli('check', 'Target.fst', '--include', 'other', '--json')
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertNotEqual(json.loads(p.stdout)['worker_pid'], initial_pid)
        self.assertEqual(self.run_cli('stop').returncode, 0)
        standalone = self.run_cli('start', 'Target.fst')
        self.assertEqual(standalone.returncode, 0, standalone.stdout + standalone.stderr)
        p = self.run_cli('check', 'Target.fst', '--include', 'deps', '--no-start', '--json')
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
        self.assertNotIn(json.loads(p.stdout).get('verdict'), ('verified', 'failed'))
        p = self.run_cli('check', 'Target.fst', '--include', 'deps', '--json')
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)

    def test_symlinked_dependency_is_rejected_and_checked_files_ignored(self):
        (self.deps / 'Dep.fst.checked').write_text('not a checked module')
        first = self.check(0)
        self.check(0, '--clean')
        dep = self.deps / 'Dep.fst'
        dep.unlink()
        outside = self.work / 'outside.fst'
        outside.write_text(DEP_POSITIVE)
        dep.symlink_to(outside)
        for options in ((), ('--clean',)):
            with self.subTest(options=options):
                p = self.run_cli('check', 'Target.fst', '--include', 'deps', '--json', *options)
                self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
                self.assertNotIn(json.loads(p.stdout).get('verdict'), ('verified', 'failed'))
        dep.unlink()
        dep.write_text(DEP_POSITIVE)
        self.assertNotEqual(first['worker_pid'], self.check(0)['worker_pid'])

    def test_sources_beside_an_outside_target_are_not_implicitly_included(self):
        (self.work / 'Outside.fst').write_text('module Outside\nlet value : nat = 1\n')
        self.target.write_text('module Target\nlet answer : nat = Outside.value\n')
        self.check(1)
        self.check(1, '--clean')
        (self.deps / 'Outside.fst').write_text('module Outside\nlet value : nat = 1\n')
        self.check(0)
        self.check(0, '--clean')

    def test_target_interface_outside_include_is_not_silently_ignored(self):
        interface = 'module Target\nval answer : nat\n'
        (self.work / 'Target.fsti').write_text(interface)
        for options in ((), ('--clean',)):
            with self.subTest(options=options):
                p = self.run_cli('check', 'Target.fst', '--include', 'deps', '--json', *options)
                self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
                self.assertNotIn(json.loads(p.stdout).get('verdict'), ('verified', 'failed'))
        (self.work / 'Target.fsti').unlink()
        target_interface = self.deps / 'Target.fsti'
        target_interface.write_text(interface)
        self.assertIsNone(self.check(0)['worker_pid'])
        self.assertIsNone(self.check(0, '--no-start')['worker_pid'])
        self.assertIsNone(self.check(0, '--clean')['worker_pid'])
        status = self.run_cli('status')
        self.assertEqual(status.returncode, 0, status.stdout + status.stderr)
        self.assertIsNone(json.loads(status.stdout)['worker_pid'])
        target_interface.write_text('module Target\nval answer : bool\n')
        self.assertIsNone(self.check(1)['worker_pid'])
        self.check(1, '--clean')
        target_interface.unlink()
        self.assertIsNotNone(self.check(0)['worker_pid'])
        target_interface.write_text(interface)
        self.assertIsNone(self.check(0)['worker_pid'])

    def test_ambiguous_and_nonregular_sources_are_rejected(self):
        dep = self.deps / 'Dep.fst'
        for kind in ('case', 'hardlink', 'directory', 'fifo'):
            with self.subTest(kind=kind):
                if kind == 'case':
                    with tempfile.TemporaryDirectory(dir=self.work) as probe:
                        (Path(probe) / 'CaseProbe').touch()
                        if (Path(probe) / 'caseprobe').exists():
                            self.skipTest('filesystem is case-insensitive')
                extra = self.deps / ('dep.fst' if kind == 'case' else 'Extra.fst')
                if kind == 'case':
                    extra.write_text(DEP_POSITIVE)
                elif kind == 'hardlink':
                    os.link(dep, extra)
                elif kind == 'directory':
                    extra.mkdir()
                else:
                    os.mkfifo(extra)
                try:
                    for options in ((), ('--clean',)):
                        p = self.run_cli('check', 'Target.fst', '--include', 'deps', '--json', *options)
                        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
                        self.assertNotIn(json.loads(p.stdout).get('verdict'), ('verified', 'failed'))
                finally:
                    extra.rmdir() if extra.is_dir() else extra.unlink()

    def test_symlinked_include_directory_and_target_are_rejected(self):
        alias = self.work / 'alias'
        alias.symlink_to(self.deps, target_is_directory=True)
        link = self.work / 'Alias.fst'
        link.symlink_to(self.target)
        for target, directory in (('Target.fst', 'alias'), ('Alias.fst', 'deps')):
            for options in ((), ('--clean',)):
                with self.subTest(target=target, directory=directory, options=options):
                    p = self.run_cli('check', target, '--include', directory, '--json', *options)
                    self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
                    self.assertNotIn(json.loads(p.stdout).get('verdict'), ('verified', 'failed'))
        start = self.run_cli('start', 'Alias.fst', '--include', 'deps')
        self.assertEqual(start.returncode, 2, start.stdout + start.stderr)
        self.target.write_text('module Target\nlet answer : nat = 1\n')
        for options in ((), ('--clean',)):
            p = self.run_cli('check', 'Alias.fst', '--json', *options)
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            self.assertEqual(json.loads(p.stdout)['verdict'], 'verified')

    def test_symlinked_include_spellings_are_rejected(self):
        (self.work / 'alias').symlink_to(self.deps, target_is_directory=True)
        for directory in ('alias', 'alias/', 'alias/.', 'alias//', './alias//././'):
            for mode in ('warm', 'clean', 'start'):
                with self.subTest(directory=directory, mode=mode):
                    try:
                        if mode == 'warm':
                            started = self.run_cli('start', 'Target.fst', '--include', 'deps')
                            self.assertEqual(started.returncode, 0, started.stdout + started.stderr)
                        if mode == 'start':
                            p = self.run_cli('start', 'Target.fst', '--include', directory)
                        else:
                            options = ('--clean',) if mode == 'clean' else ('--no-start',)
                            p = self.run_cli('check', 'Target.fst', '--include', directory, '--json', *options)
                        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
                        if mode != 'start':
                            self.assertNotIn(json.loads(p.stdout).get('verdict'), ('verified', 'failed'))
                    finally:
                        self.run_cli('stop')

    def test_real_include_spellings_share_a_session(self):
        spellings = ('deps/', 'deps/.', './deps//./')
        for initial in spellings:
            with self.subTest(initial=initial):
                try:
                    started = self.run_cli('start', 'Target.fst', '--include', initial)
                    self.assertEqual(started.returncode, 0, started.stdout + started.stderr)
                    status = self.run_cli('status')
                    self.assertEqual(status.returncode, 0, status.stdout + status.stderr)
                    session = json.loads(status.stdout)
                    self.assertEqual(session['include'], str(self.deps.resolve()))
                    self.assertIsNotNone(session['worker_pid'])
                    for directory in spellings:
                        with self.subTest(directory=directory):
                            warm = self.run_cli('check', 'Target.fst', '--include', directory,
                                                '--no-start', '--json')
                            self.assertEqual(warm.returncode, 0, warm.stdout + warm.stderr)
                            self.assertEqual(json.loads(warm.stdout)['worker_pid'], session['worker_pid'])
                            clean = self.run_cli('check', 'Target.fst', '--include', directory,
                                                 '--clean', '--json')
                            self.assertEqual(clean.returncode, 0, clean.stdout + clean.stderr)
                            self.assertEqual(json.loads(clean.stdout)['verdict'], 'verified')
                            status = self.run_cli('status')
                            self.assertEqual(status.returncode, 0, status.stdout + status.stderr)
                            self.assertEqual(json.loads(status.stdout)['worker_pid'], session['worker_pid'])
                finally:
                    self.run_cli('stop')

    def test_source_count_and_size_limits_fail_closed(self):
        too_large = self.deps / 'Large.fst'
        with too_large.open('wb') as stream:
            stream.truncate(8 * 1024 * 1024 + 1)
        for options in ((), ('--clean',)):
            p = self.run_cli('check', 'Target.fst', '--include', 'deps', '--json', *options)
            self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
            self.assertNotIn(json.loads(p.stdout).get('verdict'), ('verified', 'failed'))
        too_large.unlink()
        for n in range(1024):
            (self.deps / f'Extra{n}.fst').touch()
        for options in ((), ('--clean',)):
            p = self.run_cli('check', 'Target.fst', '--include', 'deps', '--json', *options)
            self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
            self.assertNotIn(json.loads(p.stdout).get('verdict'), ('verified', 'failed'))

    def test_hierarchical_sources_and_nested_changes(self):
        (self.deps / 'Dep.fst').unlink()
        nested = self.deps / 'A' / 'B'
        nested.mkdir(parents=True)
        dep = nested / 'C.fst'
        self.target.write_text('module Target\nlet answer : nat = A.B.C.value\n')
        dep.write_text('module A.B.C\nlet value : nat = 1\n')
        first = self.check(0)
        self.check(0, '--clean')
        dep.write_text('module A.B.C\nlet value : int = -1\n')
        second = self.check(1)
        self.assertNotEqual(first['worker_pid'], second['worker_pid'])
        self.check(1, '--clean')
        extra = nested / 'Extra.fst'
        extra.write_text('module A.B.Extra\nlet value = 1\n')
        third = self.check(1)
        self.assertNotEqual(second['worker_pid'], third['worker_pid'])
        extra.unlink()
        self.assertNotEqual(third['worker_pid'], self.check(1)['worker_pid'])

    def test_fstar_include_controls_resolution_and_invalidates_worker(self):
        (self.deps / 'Dep.fst').unlink()
        sub = self.deps / 'lib'
        sub.mkdir()
        (sub / 'Dep.fst').write_text(DEP_POSITIVE)
        manifest = self.deps / 'fstar.include'
        manifest.write_text('# comment\n lib \n')
        first = self.check(0)
        self.check(0, '--clean')
        manifest.write_text('# no paths\n')
        second = self.check(1)
        self.assertNotEqual(first['worker_pid'], second['worker_pid'])
        self.check(1, '--clean')
        manifest.unlink()
        self.assertNotEqual(second['worker_pid'], self.check(1)['worker_pid'])

    def test_nested_matching_interface_uses_fresh_compiler(self):
        lib = self.deps / 'lib'
        lib.mkdir()
        (self.deps / 'fstar.include').write_text('lib\n')
        interface = lib / 'Target.fsti'
        interface.write_text('module Target\nval answer : nat\n')
        self.assertIsNone(self.check(0)['worker_pid'])
        interface.write_text('module Target\nval answer : bool\n')
        self.assertIsNone(self.check(1)['worker_pid'])
        self.check(1, '--clean')

    def test_hierarchical_ambiguity_rejected(self):
        (self.deps / 'A').mkdir()
        (self.deps / 'A' / 'B.fst').write_text('module A.B\n')
        dotted = self.deps / 'A.B.fst'
        for suffix in ('.fst', '.fsti'):
            with self.subTest(suffix=suffix):
                dotted = self.deps / ('A.B' + suffix)
                dotted.write_text('module A.B\n')
                for options in ((), ('--clean',)):
                    p = self.run_cli('check', 'Target.fst', '--include', 'deps', '--json', *options)
                    self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
                dotted.unlink()

    def test_unsafe_include_entries_and_nested_symlinks_rejected(self):
        (self.deps / 'child').mkdir()
        manifest = self.deps / 'fstar.include'
        for entry in ('../outside', '/tmp', '.', 'child/../child', 'child/child'):
            with self.subTest(entry=entry):
                manifest.write_text(entry + '\n')
                for options in ((), ('--clean',)):
                    p = self.run_cli('check', 'Target.fst', '--include', 'deps', '--json', *options)
                    self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
        manifest.unlink()
        (self.deps / 'alias').symlink_to(self.work, target_is_directory=True)
        for options in ((), ('--clean',)):
            p = self.run_cli('check', 'Target.fst', '--include', 'deps', '--json', *options)
            self.assertEqual(p.returncode, 2, p.stdout + p.stderr)

    def test_nested_dependency_diagnostics_map_to_original_path(self):
        (self.deps / 'Dep.fst').unlink()
        nested = self.deps / 'A' / 'B'
        nested.mkdir(parents=True)
        dep = nested / 'C.fst'
        dep.write_text('module A.B.C\nlet value : nat = 1\n')
        self.target.write_text('module Target\nlet answer : nat = A.B.C.value\n')
        for options in ((), ('--clean',)):
            result = self.check(0, *options)
            paths = [r['fname'] for d in result['diagnostics'] for r in d.get('ranges', [])]
            self.assertIn(str(dep), paths, result)

    def test_nested_manifests_and_no_unlisted_lookup(self):
        (self.deps / 'Dep.fst').unlink()
        lib = self.deps / 'lib'
        nested = lib / 'nested'
        nested.mkdir(parents=True)
        (self.deps / 'fstar.include').write_text('lib\n')
        (lib / 'fstar.include').write_text('nested\n')
        (nested / 'Dep.fst').write_text(DEP_POSITIVE)
        self.check(0)
        self.check(0, '--clean')
        (lib / 'fstar.include').write_text('# nothing\n')
        self.check(1)
        self.check(1, '--clean')

    def test_nested_target_is_rejected(self):
        target = self.deps / 'sub' / 'Target.fst'
        target.parent.mkdir()
        target.write_text(TARGET)
        for options in ((), ('--clean',)):
            p = self.run_cli('check', str(target), '--include', 'deps', '--json', *options)
            self.assertEqual(p.returncode, 2, p.stdout + p.stderr)

    def test_nested_changes_during_checks_are_stale(self):
        nested = self.deps / 'nested'
        nested.mkdir()
        dep = nested / 'Extra.fst'
        dep.write_text('module Extra\n')
        fake_source = json.loads((ROOT / 'fixtures/requests').read_text().splitlines()[0])['args']['code']
        self.target.write_text(fake_source + '// FAKE_DELAY\n')
        for mode in ('warm', 'clean'):
            for change in ('source', 'manifest-add', 'manifest-delete'):
                with self.subTest(mode=mode, change=change):
                    manifest = nested / 'fstar.include'
                    manifest.unlink(missing_ok=True)
                    if change == 'manifest-delete':
                        manifest.write_text('# initially present\n')
                    marker = self.work / 'ready'
                    marker.unlink(missing_ok=True)
                    if mode == 'warm':
                        self.env['NORMA_FSTAR'] = str(ROOT / 'tests/fake-bin/fstar.exe')
                        self.env['NORMA_FAKE_LOG'] = str(marker)
                    else:
                        compiler = self.work / 'compiler'
                        compiler.write_text('#!/usr/bin/env python3\nimport pathlib, time\n'
                                            f'pathlib.Path({str(marker)!r}).touch()\n'
                                            'time.sleep(1)\n'
                                            "print('Verified module: Rules\\nAll verification conditions discharged successfully')\n")
                        compiler.chmod(0o755)
                        self.env['NORMA_FSTAR'] = str(compiler)
                    args = [str(CLI), 'check', 'Target.fst', '--include', 'deps', '--json']
                    if mode == 'clean':
                        args.append('--clean')
                    proc = subprocess.Popen(args, cwd=self.work, env=self.env, text=True,
                                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                    try:
                        deadline = time.monotonic() + 10
                        while time.monotonic() < deadline and proc.poll() is None:
                            if marker.exists() and (mode == 'clean' or 'FAKE_DELAY' in marker.read_text()):
                                break
                            time.sleep(.01)
                        else:
                            self.fail('check did not reach the compiler')
                        if change == 'source':
                            dep.write_text(dep.read_text() + '// edit\n')
                        elif change == 'manifest-add':
                            manifest.write_text('# added\n')
                        else:
                            manifest.unlink()
                        out, err = proc.communicate(timeout=15)
                        self.assertEqual(proc.returncode, 2, out + err)
                        self.assertEqual(json.loads(out)['verdict'], 'stale')
                        self.assertTrue(json.loads(out).get('retryable'))
                    finally:
                        if proc.poll() is None:
                            proc.kill()
                        proc.communicate()
                        self.run_cli('stop')

    def test_dependency_mutation_during_warm_and_clean_checks_is_stale(self):
        fake_source = json.loads((ROOT / 'fixtures/requests').read_text().splitlines()[0])['args']['code']
        self.target.write_text(fake_source + '// FAKE_DELAY\n')
        for mode in ('warm', 'clean'):
            with self.subTest(mode=mode):
                dep = self.deps / 'Dep.fst'
                dep.write_text(DEP_POSITIVE)
                marker = self.work / 'ready'
                marker.unlink(missing_ok=True)
                if mode == 'warm':
                    self.env['NORMA_FSTAR'] = str(ROOT / 'tests/fake-bin/fstar.exe')
                    self.env['NORMA_FAKE_LOG'] = str(marker)
                else:
                    compiler = self.work / 'compiler'
                    compiler.write_text('#!/usr/bin/env python3\nimport pathlib, time\n'
                                        f'pathlib.Path({str(marker)!r}).touch()\n'
                                        'time.sleep(1)\n'
                                        "print('Verified module: Rules\\nAll verification conditions discharged successfully')\n")
                    compiler.chmod(0o755)
                    self.env['NORMA_FSTAR'] = str(compiler)
                args = [str(CLI), 'check', 'Target.fst', '--include', 'deps', '--json']
                if mode == 'clean':
                    args.append('--clean')
                proc = subprocess.Popen(args, cwd=self.work, env=self.env, text=True,
                                        stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                try:
                    deadline = time.monotonic() + 10
                    while time.monotonic() < deadline and proc.poll() is None:
                        if marker.exists() and (mode == 'clean' or 'FAKE_DELAY' in marker.read_text()):
                            break
                        time.sleep(.01)
                    else:
                        self.fail('check did not reach the compiler')
                    dep.write_text(DEP_NEGATIVE)
                    out, err = proc.communicate(timeout=15)
                    self.assertEqual(proc.returncode, 2, out + err)
                    result = json.loads(out)
                    self.assertEqual(result['verdict'], 'stale')
                    self.assertTrue(result.get('retryable'))
                finally:
                    if proc.poll() is None:
                        proc.kill()
                    proc.communicate()
                    self.run_cli('stop')


if __name__ == '__main__':
    unittest.main(verbosity=2)
