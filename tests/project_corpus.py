import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / 'norma'
EXAMPLES = ROOT / 'corpus/FStar/examples'


class ProjectCorpus(unittest.TestCase):
    def project(self, directory, target, dependency):
        project = tempfile.TemporaryDirectory(prefix='norma-upstream-')
        self.addCleanup(project.cleanup)
        self.work = Path(project.name).resolve()
        self.addCleanup(self.command, CLI, 'stop')
        self.makefile = EXAMPLES / directory / 'Makefile'
        self.target = self.work / target
        self.dependency = self.work / dependency
        for file in (self.target, self.dependency):
            file.write_bytes((EXAMPLES / directory / file.name).read_bytes())

    def command(self, *args):
        return subprocess.run(args, cwd=self.work, capture_output=True, text=True, timeout=90)

    def compare(self, expected):
        with tempfile.TemporaryDirectory() as build:
            for file in (self.makefile, self.target, self.dependency):
                shutil.copyfile(file, Path(build) / file.name)
            project = self.command('make', '-C', build, 'verify', 'ADMIT=',
                                   f'FSTAR_ROOT={EXAMPLES.parent}',
                                   f'FSTAR_EXE={shutil.which("fstar.exe")}')
            self.assertEqual(project.returncode, 2 if expected else 0, project)
            if expected:
                self.assertIn('Error ', project.stdout + project.stderr)
        direct = self.command('fstar.exe', self.target.name)
        self.assertEqual(direct.returncode, expected, direct)
        for flags in [('--clean',), ()]:
            result = self.command(CLI, 'check', self.target.name, '--include', '.', '--json', *flags)
            self.assertEqual(result.returncode, expected, result)
            report = json.loads(result.stdout)
            self.assertEqual(report['verdict'], ('verified', 'failed')[expected])
            self.assertEqual(report['sha256'], hashlib.sha256(self.target.read_bytes()).hexdigest())
        return report

    def hierarchical(self, kind):
        upstream = EXAMPLES.parent / 'tests/incl'
        project = tempfile.TemporaryDirectory(prefix='norma-hierarchy-')
        self.addCleanup(project.cleanup)
        self.work = Path(project.name).resolve() / ('hierarchical.' + kind)
        shutil.copytree(upstream / self.work.name, self.work)
        shutil.copyfile(upstream / 'Makefile.sub', self.work.parent / 'Makefile.sub')
        self.addCleanup(self.command, CLI, 'stop')
        self.command('make', 'check-' + kind, 'ADMIT=', f'FSTAR_ROOT={EXAMPLES.parent}',
                     f'FSTAR_EXE={shutil.which("fstar.exe")}').check_returncode()

    def check_hierarchy(self, expected):
        direct = self.command('fstar.exe', '--include', '.', 'Test.fst')
        self.assertEqual(direct.returncode, expected, direct)
        for flags in [('--clean',), ()]:
            result = self.command(CLI, 'check', 'Test.fst', '--include', '.', '--json', *flags)
            self.assertEqual(result.returncode, expected, result)
            report = json.loads(result.stdout)
            self.assertEqual(report['verdict'], ('verified', 'failed')[expected])
        return report

    def test_upstream_ordered_roots_and_cross_directory_imports(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.work = Path(tmp).resolve()
            project = self.work / 'dsls'
            shutil.copytree(EXAMPLES / 'dsls', project)
            target = 'dsls/stlc/STLC.Infer.fst'
            config = project / 'DSL.fst.config.json'
            roots = json.loads(config.read_text())['include_dirs']
            flags = [arg for root in roots for arg in ('--include', str(project / root))]
            result = self.command(CLI, 'config', target, '--json')
            self.assertEqual(result.returncode, 0, result)
            report = json.loads(result.stdout)
            self.assertEqual(report['config_path'], str(config))
            self.assertEqual(report['configured_include_dirs'], roots)
            self.assertEqual(report['include_roots'], [str(project / root) for root in roots])

            def compare_import(expected):
                direct = self.command('fstar.exe', *flags, target)
                self.assertEqual(direct.returncode, expected, direct)
                for mode in [('--clean',), ()]:
                    check = self.command(CLI, 'check', target, '--json', *mode)
                    self.assertEqual(check.returncode, expected, check)
                    data = json.loads(check.stdout)
                    self.assertEqual(data['verdict'], ('verified', 'failed')[expected])
                    self.assertEqual(data['config_path'], str(config))
                self.assertTrue(data['worker_pid'])
                return data

            try:
                baseline = compare_import(0)
                dep = project / roots[0] / 'STLC.Core.fst'
                (project / 'stlc/STLC.Core.fst').rename(dep)
                moved = compare_import(0)
                self.assertNotEqual(moved['worker_pid'], baseline['worker_pid'])
                original = dep.read_bytes()
                dep.write_bytes(original.replace(b'index', b'changed_index'))
                rejected = compare_import(1)
                self.assertNotEqual(rejected['worker_pid'], moved['worker_pid'])
                self.assertIn(72, [d['code'] for d in rejected['diagnostics']])
                dep.write_bytes(original)
                self.assertNotEqual(compare_import(0)['worker_pid'], rejected['worker_pid'])
            finally:
                self.command(CLI, 'stop')

    def test_hacl_editor_config_and_sibling_interface(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.work = Path(tmp).resolve()
            project = self.work / 'hacl'
            shutil.copytree(EXAMPLES.parent / 'tests/hacl', project)
            target = 'hacl/Lib.LoopCombinators.fst'
            inspection = self.command(CLI, 'config', target, '--json')
            inspection.check_returncode()
            settings = json.loads(inspection.stdout)
            self.assertEqual(settings['include_roots'], [str(project)])
            self.assertEqual(settings['source'], 'discovery')
            direct = self.command('fstar.exe', '--include', 'hacl', target)
            direct.check_returncode()
            try:
                for flags in [(), ('--clean',)]:
                    result = self.command(CLI, 'check', target, '--json', *flags)
                    self.assertEqual(result.returncode, 0, result)
                    report = json.loads(result.stdout)
                    self.assertEqual(report['config_path'], str(project / 'HaclTests.fst.config.json'))
                    self.assertIsNone(report['worker_pid'])
                    self.assertEqual(report['verdict'], 'verified')
            finally:
                self.command(CLI, 'stop')

    def test_upstream_editor_compiler_requires_explicit_override(self):
        self.hierarchical('pos')
        for flags in [(), ('--clean',)]:
            result = self.command(CLI, 'check', 'Test.fst', '--json', *flags)
            self.assertEqual(result.returncode, 2, result)
            self.assertIn('fstar_exe', json.loads(result.stdout)['message'])
        self.check_hierarchy(0)

    def test_hierarchical_import_ignores_stale_checked_artifact(self):
        self.hierarchical('pos')
        self.assertTrue((self.work / '_cache/A.B.C.fst.checked').exists())
        initial = self.check_hierarchy(0)
        self.assertTrue(initial['worker_pid'])
        dep = self.work / 'A/B/C.fst'
        original = dep.read_bytes()
        dep.write_bytes(original.replace(b'let x = 18', b'let x = false'))
        broken = self.check_hierarchy(1)
        self.assertNotEqual(initial['worker_pid'], broken['worker_pid'])
        dep.write_bytes(original)
        self.assertNotEqual(broken['worker_pid'], self.check_hierarchy(0)['worker_pid'])

    def test_short_name_does_not_resolve_to_nested_module(self):
        self.hierarchical('neg')
        self.check_hierarchy(1)

    def test_imported_lemma_rename(self):
        self.project('algorithms', 'InsertionSort.fst', 'IntSort.fst')
        initial = self.compare(0)
        self.assertTrue(initial['worker_pid'])
        self.target.write_text(self.target.read_text().replace('if i <= hd', 'if hd >= i'))
        self.assertEqual(self.compare(0)['worker_pid'], initial['worker_pid'])
        original = self.dependency.read_bytes()
        self.dependency.write_bytes(original.replace(b'sorted_smaller', b'sorted_renamed'))
        broken = self.compare(1)
        self.assertIn(72, [d['code'] for d in broken['diagnostics']])
        self.assertNotEqual(initial['worker_pid'], broken['worker_pid'])
        self.dependency.write_bytes(original)
        self.assertNotEqual(self.compare(0)['worker_pid'], broken['worker_pid'])

    def test_implementation_checked_against_its_interface(self):
        self.project('data_structures', 'LeftistHeap.fst', 'LeftistHeap.fsti')
        self.assertIsNone(self.compare(0)['worker_pid'])
        original = self.dependency.read_bytes()
        self.dependency.write_bytes(original.replace(b'to_list s = [k]', b'to_list s = []'))
        broken = self.compare(1)
        self.assertIn(19, [d['code'] for d in broken['diagnostics']])
        self.dependency.write_bytes(original)
        self.assertIsNone(self.compare(0)['worker_pid'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
