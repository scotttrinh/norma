#!/usr/bin/env python3
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

CLI = Path(__file__).resolve().parents[1] / 'norma'


class ProjectCheck(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='norma-project-check-')
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        (self.root / 'dune-project').write_text('(lang dune 3.11)\n')
        (self.root / 'dune').write_text('''\
(rule
 (target Demo.fst.checked)
 (deps Demo.fst)
 (action (run %{env:FSTAR=fstar.exe} --report_assumes error --cache_checked_modules --cache_dir . Demo.fst)))
(rule
 (target Demo.ml)
 (deps Demo.fst Demo.fst.checked)
 (action (run %{env:FSTAR=fstar.exe} --cache_dir . --codegen OCaml --custard_entry_module Demo --custard_split --odir . Demo.fst)))
(library (name consumer) (wrapped false) (modules Demo Use))
''')
        (self.root / 'Demo.fst').write_text('module Demo\nlet value : bool = true\n')
        (self.root / 'use.ml').write_text('let value : bool = Demo.value\n')
        (self.root / 'norma-project.json').write_text(json.dumps({
            'version': 1,
            'inputs': ['dune', 'dune-project', 'Demo.fst', 'use.ml'],
            'verification': [{'source': 'Demo.fst', 'target': 'Demo.fst.checked',
                              'policy': 'report_assumes_error'}],
            'native': ['consumer.cma'],
        }))
        self.tools = tempfile.TemporaryDirectory(prefix='norma-project-tools-')
        self.addCleanup(self.tools.cleanup)
        self.tools_dir = Path(self.tools.name)
        self.calls = self.tools_dir / 'fstar-calls'
        fstar = shutil.which('fstar.exe')
        self.assertIsNotNone(fstar)
        wrapper = self.tools_dir / 'fstar-wrapper'
        wrapper.write_text('#!/bin/sh\nprintf "called\\n" >> ' + str(self.calls) + '\nexec ' + fstar + ' "$@"\n')
        wrapper.chmod(0o755)
        self.env = os.environ.copy()
        self.env['FSTAR'] = str(wrapper)
        self.env['NORMA_TRUSTED_ROOT'] = str(self.root)
        self.env['DUNE_CACHE'] = 'disabled'

    def check(self, *args, env=None):
        return subprocess.run([str(CLI), 'check', '--json', *args], cwd=self.root,
                              env=env or self.env, text=True, capture_output=True, timeout=180)

    def report(self, expected, *args, env=None):
        result = self.check(*args, env=env)
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        return json.loads(result.stdout)

    def test_verification_extraction_and_native_consumer(self):
        result = self.check()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report['verdict'], 'accepted')
        self.assertEqual(report['root'], str(self.root))
        self.assertEqual(report['scope'], 'project')
        self.assertTrue((self.root / '_build/default/Demo.ml').is_file())
        self.assertTrue((self.root / '_build/default/consumer.cma').is_file())

    def test_verification_target_cannot_be_the_source(self):
        path = self.root / 'norma-project.json'
        manifest = json.loads(path.read_text())
        manifest['verification'][0]['target'] = 'Demo.fst'
        path.write_text(json.dumps(manifest))
        self.assertEqual(self.report(2)['verdict'], 'error')

    def test_verification_target_cannot_be_another_source_file(self):
        path = self.root / 'norma-project.json'
        manifest = json.loads(path.read_text())
        manifest['verification'][0]['target'] = 'use.ml'
        path.write_text(json.dumps(manifest))
        self.assertEqual(self.report(2)['verdict'], 'error')

    def test_native_target_cannot_be_a_source_file(self):
        path = self.root / 'norma-project.json'
        manifest = json.loads(path.read_text())
        manifest['native'] = ['use.ml']
        path.write_text(json.dumps(manifest))
        self.assertEqual(self.report(2)['verdict'], 'error')

    def test_native_target_cannot_be_an_undeclared_source_file(self):
        (self.root / 'unlisted.txt').write_text('not a build artifact\n')
        path = self.root / 'norma-project.json'
        manifest = json.loads(path.read_text())
        manifest['native'] = ['unlisted.txt']
        path.write_text(json.dumps(manifest))
        self.assertEqual(self.report(2)['verdict'], 'error')

    def test_target_created_in_source_tree_during_build_is_inconclusive(self):
        real = shutil.which('dune')
        self.assertIsNotNone(real)
        wrapper = self.tools_dir / 'dune'
        wrapper.write_text('#!/bin/sh\n' + real + ' "$@" || exit $?\n' +
                           'if [ "$2" = consumer.cma ]; then printf source > consumer.cma; fi\n')
        wrapper.chmod(0o755)
        env = self.env.copy()
        env['PATH'] = str(self.tools_dir) + ':' + env['PATH']
        self.assertEqual(self.report(2, env=env)['verdict'], 'stale')

    def test_ocaml_constant_type_error_is_rejected(self):
        (self.root / 'use.ml').write_text('let value : int = "bad"\n')
        self.assertEqual(self.report(1)['verdict'], 'failed')

    def test_ocaml_multiline_error_reports_full_source_range(self):
        (self.root / 'use.ml').write_text('let x : int =\n  [ 1;\n    2 ]\n')
        report = self.report(1)
        self.assertEqual(report['verdict'], 'failed')
        self.assertTrue(any(d.get('range') == {'fname': str(self.root / 'use.ml'),
                                              'beg': [2, 2], 'end': [3, 7]}
                            for d in report['diagnostics']), report)

    def test_ocaml_multiline_fatal_warning_reports_source_range(self):
        (self.root / 'use.ml').write_text('let f = function\n  | true ->\n      ()\n')
        report = self.report(1)
        self.assertEqual(report['verdict'], 'failed')
        self.assertTrue(any(d.get('range') == {'fname': str(self.root / 'use.ml'),
                                              'beg': [1, 8], 'end': [3, 8]}
                            for d in report['diagnostics']), report)

    def test_infrastructure_words_in_source_do_not_hide_rejection(self):
        (self.root / 'use.ml').write_text('let value : int = "internal error"\n')
        report = self.report(1)
        self.assertEqual(report['verdict'], 'failed')
        self.assertTrue(any(d.get('range', {}).get('fname') == str(self.root / 'use.ml')
                            for d in report['diagnostics']), report)

    def test_error_marker_in_source_does_not_hide_rejection(self):
        (self.root / 'use.ml').write_text('let value : int = "Error: not source code"\n')
        report = self.report(1)
        self.assertEqual(report['verdict'], 'failed')

    def test_ocaml_function_type_error_is_rejected(self):
        (self.root / 'use.ml').write_text('let f x = x + 1\nlet value = f 1 2\n')
        self.assertEqual(self.report(1)['verdict'], 'failed')

    def assert_interleaved_ocaml_failure(self, source, diagnostic, expected_range, *, with_success=True):
        (self.root / 'use.ml').write_text(source)
        wrapper = self.tools_dir / 'dune'
        wrapper.write_text('''\
#!/bin/sh
if [ "$2" = Demo.fst.checked ]; then
  mkdir -p _build/default
  : > _build/default/Demo.fst.checked
  exit 0
fi
cat >&2 <<'EOF'
''' + diagnostic + ('\n' + '''\
fstar-wrapper Demo.ml
(cd _build/default && /tmp/fstar-wrapper --codegen OCaml Demo.fst)
Verified module: Demo
All verification conditions discharged successfully
    ocamldep .consumer.objs/demo.impl.d
      ocamlc .consumer.objs/byte/demo.{cmi,cmo,cmt}''' if with_success else '') + '''
EOF
exit 1
''')
        wrapper.chmod(0o755)
        env = self.env.copy()
        env['PATH'] = str(self.tools_dir) + ':' + env['PATH']
        report = self.report(1, env=env)
        self.assertEqual(report['verdict'], 'failed')
        self.assertEqual(len(report['diagnostics']), 1, report)
        found = report['diagnostics'][0]
        self.assertEqual(found['range'], {'fname': str(self.root / 'use.ml'),
                                          'beg': expected_range[0], 'end': expected_range[1]})
        for text in ('fstar-wrapper', 'Verified module:', 'ocamldep', 'ocamlc .consumer'):
            self.assertNotIn(text, found['message'])

    def test_interleaved_single_line_ocaml_error_with_secondary_location(self):
        diagnostic = '''\
      ocamlc .consumer.objs/byte/use.{cmi,cmo,cmt} (exit 2)
(cd _build/default && /usr/bin/ocamlc -c use.ml)
File "use.ml", line 2, characters 12-17:
2 | let value = f 1 2
                ^^^^^
Error: The function f has type int -> int
       It is applied to too many arguments
File "use.ml", line 2, characters 16-17:
2 | let value = f 1 2
                    ^
  This extra argument is not expected.'''
        for with_success in (False, True):
            with self.subTest(with_success=with_success):
                self.assert_interleaved_ocaml_failure('let f x = x + 1\nlet value = f 1 2\n',
                                                      diagnostic, ([2, 12], [2, 17]),
                                                      with_success=with_success)

    def test_interleaved_multiline_ocaml_error(self):
        self.assert_interleaved_ocaml_failure('let x : int =\n  [ 1;\n    2 ]\n', '''\
      ocamlc .consumer.objs/byte/use.{cmi,cmo,cmt} (exit 2)
(cd _build/default && /usr/bin/ocamlc -c use.ml)
File "use.ml", lines 2-3, characters 2-7:
2 |   [ 1;
3 |     2 ]
Error: This expression has type int list but an expression was expected of type int''',
                                              ([2, 2], [3, 7]))

    def test_signaled_action_after_success_is_inconclusive(self):
        (self.root / 'use.ml').write_text('let value : int = "bad"\n')
        wrapper = self.tools_dir / 'dune'
        env = self.env.copy()
        env['PATH'] = str(self.tools_dir) + ':' + env['PATH']
        for signal in ('KILL', 'TERM'):
            for extra in ('', 'File "use.ml", line 1, characters 18-23:\nError: wrong type\n'):
                with self.subTest(signal=signal, extra_diagnostic=bool(extra)):
                    wrapper.write_text('''\
#!/bin/sh
if [ "$2" = Demo.fst.checked ]; then
  mkdir -p _build/default
  : > _build/default/Demo.fst.checked
  exit 0
fi
cat >&2 <<'EOF'
      ocamlc .consumer.objs/byte/use.cmo (exit 2)
File "use.ml", line 1, characters 18-23:
Error: wrong type
fstar-wrapper Demo.ml
Verified module: Demo
      ocamlc .consumer.objs/byte/other.cmo (got signal ''' + signal + ''')
(cd _build/default && /usr/bin/ocamlc -c other.ml)
''' + extra + '''EOF
exit 1
''')
                    wrapper.chmod(0o755)
                    report = self.report(2, env=env)
                    self.assertEqual(report['verdict'], 'error')
                    self.assertTrue(any(d.get('range', {}).get('fname') == str(self.root / 'use.ml')
                                        for d in report['diagnostics']), report)

    def test_ocaml_unterminated_string_is_rejected(self):
        (self.root / 'use.ml').write_text('let value = "unterminated\n')
        self.assertEqual(self.report(1)['verdict'], 'failed')

    def test_ocaml_fatal_warning_is_rejected(self):
        (self.root / 'use.ml').write_text('let f = function true -> ()\n')
        self.assertEqual(self.report(1)['verdict'], 'failed')

    def test_ocaml_infrastructure_error_is_inconclusive(self):
        wrapper = self.tools_dir / 'dune'
        wrapper.write_text('''\
#!/bin/sh
if [ "$2" = Demo.fst.checked ]; then
  mkdir -p _build/default
  : > _build/default/Demo.fst.checked
  exit 0
fi
printf '%s\\n' 'ocamlc .consumer.objs/byte/use.cmo (exit 2)' \
  'File "use.ml", line 1, characters 0-1:' \
  'Error: I/O error: network is down' >&2
exit 1
''')
        wrapper.chmod(0o755)
        env = self.env.copy()
        env['PATH'] = str(self.tools_dir) + ':' + env['PATH']
        self.assertEqual(self.report(2, env=env)['verdict'], 'error')

    def test_unattached_source_like_tool_failure_is_inconclusive(self):
        wrapper = self.tools_dir / 'dune'
        wrapper.write_text('''\
#!/bin/sh
if [ "$2" = Demo.fst.checked ]; then
  mkdir -p _build/default
  : > _build/default/Demo.fst.checked
  exit 0
fi
printf '%s\\n' 'ocamlc .consumer.objs/byte/use.cmo (exit 2)' \
  'File "use.ml", line 1, characters 0-1:' \
  'Error: This expression has the wrong type' \
  '1 | internal error: disk failure' >&2
exit 1
''')
        wrapper.chmod(0o755)
        env = self.env.copy()
        env['PATH'] = str(self.tools_dir) + ':' + env['PATH']
        self.assertEqual(self.report(2, env=env)['verdict'], 'error')

    def test_false_source_excerpt_tool_failure_is_inconclusive(self):
        wrapper = self.tools_dir / 'dune'
        wrapper.write_text('''\
#!/bin/sh
if [ "$2" = Demo.fst.checked ]; then
  mkdir -p _build/default
  : > _build/default/Demo.fst.checked
  exit 0
fi
printf '%s\\n' 'ocamlc .consumer.objs/byte/use.cmo (exit 2)' \
  'File "use.ml", line 1, characters 0-1:' \
  '1 | internal error: disk failure' \
  'Error: This expression has the wrong type' >&2
exit 1
''')
        wrapper.chmod(0o755)
        env = self.env.copy()
        env['PATH'] = str(self.tools_dir) + ':' + env['PATH']
        self.assertEqual(self.report(2, env=env)['verdict'], 'error')

    def test_oversized_source_like_failure_preserves_diagnostics(self):
        wrapper = self.tools_dir / 'dune'
        wrapper.write_text('''\
#!/bin/sh
if [ "$2" = Demo.fst.checked ]; then
  mkdir -p _build/default
  : > _build/default/Demo.fst.checked
  exit 0
fi
printf '%s\\n' 'ocamlc .consumer.objs/byte/use.cmo (exit 2)' \
  'File "use.ml", line 1, characters 0-1:' \
  '999999999999999999999999 | internal error: disk failure' \
  'Error: This expression has the wrong type' >&2
exit 1
''')
        wrapper.chmod(0o755)
        env = self.env.copy()
        env['PATH'] = str(self.tools_dir) + ':' + env['PATH']
        report = self.report(2, env=env)
        self.assertIn('internal error', report['message'])
        self.assertTrue(any(d.get('range', {}).get('fname') == str(self.root / 'use.ml')
                            for d in report['diagnostics']), report)

    def test_indented_ocaml_tool_failure_is_inconclusive(self):
        wrapper = self.tools_dir / 'dune'
        wrapper.write_text('''\
#!/bin/sh
if [ "$2" = Demo.fst.checked ]; then
  mkdir -p _build/default
  : > _build/default/Demo.fst.checked
  exit 0
fi
printf '%s\\n' 'ocamlc .consumer.objs/byte/use.cmo (exit 2)' \
  'File "use.ml", line 1, characters 0-1:' \
  'Error: This expression has type string but an expression was expected of type int' \
  '    solver terminated unexpectedly' >&2
exit 1
''')
        wrapper.chmod(0o755)
        env = self.env.copy()
        env['PATH'] = str(self.tools_dir) + ':' + env['PATH']
        self.assertEqual(self.report(2, env=env)['verdict'], 'error')

    def test_broken_proof_reports_source_range(self):
        (self.root / 'Demo.fst').write_text('module Demo\nlet value : b:bool{b} = false\n')
        report = self.report(1)
        self.assertIn('verification', str(report['stages']))
        self.assertTrue(any(d.get('range', {}).get('fname') == str(self.root / 'Demo.fst')
                            for d in report['diagnostics']), report)

    def test_broken_proof_with_default_fstar_executable_is_rejected(self):
        (self.root / 'Demo.fst').write_text('module Demo\nlet value : b:bool{b} = false\n')
        env = self.env.copy()
        env.pop('FSTAR')
        self.assertEqual(self.report(1, env=env)['verdict'], 'failed')

    def test_nested_fstar_diagnostic_uses_original_source(self):
        proof = self.root / 'proof'
        proof.mkdir()
        (proof / 'Demo.fst').write_text('module Demo\nlet value : b:bool{b} = false\n')
        (proof / 'dune').write_text('''\
(rule (target Demo.fst.checked) (deps Demo.fst)
 (action (run %{env:FSTAR=fstar.exe} --report_assumes error --cache_checked_modules --cache_dir . Demo.fst)))
''')
        (self.root / 'dune').write_text('(library (name consumer) (modules Use))\n')
        (self.root / 'norma-project.json').write_text(json.dumps({
            'version': 1, 'inputs': ['dune', 'dune-project', 'proof', 'use.ml'],
            'verification': [{'source': 'proof/Demo.fst', 'target': 'proof/Demo.fst.checked',
                              'policy': 'report_assumes_error'}],
            'native': ['consumer.cma'],
        }))
        report = self.report(1)
        self.assertTrue(any(d.get('range', {}).get('fname') == str(proof / 'Demo.fst')
                            for d in report['diagnostics']), report)

    def test_strict_proof_under_github_actions(self):
        (self.root / 'Demo.fst').write_text('module Demo\nlet value : bool = admit ()\n')
        env = self.env.copy()
        env['GITHUB_ACTIONS'] = 'true'
        report = self.report(1, env=env)
        self.assertEqual(report['verdict'], 'failed')
        self.assertTrue(any(d.get('range', {}).get('fname') == str(self.root / 'Demo.fst')
                            for d in report['diagnostics']), report)

    def test_strict_proof_and_repair(self):
        target = self.root / 'Demo.fst'
        target.write_text('module Demo\nlet value : bool = admit ()\n')
        report = self.report(1)
        self.assertEqual(report['verdict'], 'failed')
        self.assertIn('verification', str(report['stages']))
        self.assertIn('Demo.fst', str(report['diagnostics']))
        target.write_text('module Demo\nlet value : bool = true\n')
        self.assertEqual(self.report(0)['verdict'], 'accepted')

    def test_changed_extraction_breaks_caller_and_repair_reuses_fstar(self):
        self.report(0)
        (self.root / 'Demo.fst').write_text('module Demo\nlet value (_:bool) : Tot bool = true\n')
        report = self.report(1)
        self.assertIn('native', str(report['stages']))
        self.assertIn(str(self.root / 'use.ml'), str(report['diagnostics']))
        (self.root / 'use.ml').write_text('let value : bool = Demo.value true\n')
        self.calls.write_text('')
        self.assertEqual(self.report(0)['verdict'], 'accepted')
        self.assertEqual(self.calls.read_text(), '')

    def test_file_checks_reuse_worker_without_building_native_code(self):
        (self.root / 'use.ml').write_text('let invalid : int = "broken"\n')
        self.addCleanup(subprocess.run, [str(CLI), 'stop'], cwd=self.root,
                        env=self.env, text=True, capture_output=True, timeout=30)
        results = []
        for _ in range(2):
            completed = subprocess.run([str(CLI), 'check', 'Demo.fst', '--json'], cwd=self.root,
                                       env=self.env, text=True, capture_output=True, timeout=30)
            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            results.append(json.loads(completed.stdout))
        self.assertEqual(results[0]['worker_pid'], results[1]['worker_pid'])
        self.assertFalse((self.root / '_build').exists())

    def test_trust_gates_dune_including_discovery(self):
        log = self.tools_dir / 'dune-calls'
        wrapper = self.tools_dir / 'dune'
        wrapper.write_text('#!/bin/sh\nprintf "called\\n" >> ' + str(log) + '\nexit 99\n')
        wrapper.chmod(0o755)
        env = self.env.copy()
        env.pop('NORMA_TRUSTED_ROOT')
        env['PATH'] = str(self.tools_dir) + ':' + env['PATH']
        self.assertEqual(self.report(2, env=env)['verdict'], 'error')
        self.assertFalse(log.exists())

    def test_explicit_trust_and_text_report(self):
        env = self.env.copy()
        env.pop('NORMA_TRUSTED_ROOT')
        result = subprocess.run([str(CLI), 'check', '--trust-project'], cwd=self.root,
                                env=env, text=True, capture_output=True, timeout=180)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(str(self.root), result.stdout)
        self.assertIn('verification', result.stdout)
        self.assertIn('native', result.stdout)
        self.assertIn('report_assumes_error', result.stdout)

    def test_missing_tool_is_inconclusive(self):
        env = self.env.copy()
        env['PATH'] = '/nonexistent'
        self.assertEqual(self.report(2, env=env)['verdict'], 'error')

    def test_source_rejection_mixed_with_tool_failure_is_inconclusive(self):
        wrapper = self.tools_dir / 'dune'
        wrapper.write_text('''\
#!/bin/sh
printf '%s\\n' '* Error 19 at Demo.fst(2,0-2,1):' \
  '  - The SMT solver could not prove the query.' \
  'Error: Program "missing-tool" not found' >&2
exit 1
''')
        wrapper.chmod(0o755)
        env = self.env.copy()
        env['PATH'] = str(self.tools_dir) + ':' + env['PATH']
        self.assertEqual(self.report(2, env=env)['verdict'], 'error')

    def test_source_rejection_and_unmarked_action_failure_are_inconclusive(self):
        wrapper = self.tools_dir / 'dune'
        wrapper.write_text('''\
#!/bin/sh
printf '%s\\n' 'fstar-wrapper Demo.fst.checked (exit 1)' '* Error 19 at Demo.fst(2,0-2,1):' \
  '  - The SMT solver could not prove the query.' \
  'sh: missing-tool: command not found' 'Command exited with code 127.' >&2
exit 1
''')
        wrapper.chmod(0o755)
        env = self.env.copy()
        env['PATH'] = str(self.tools_dir) + ':' + env['PATH']
        self.assertEqual(self.report(2, env=env)['verdict'], 'error')

    def test_source_rejection_and_unrecognized_failure_output_are_inconclusive(self):
        wrapper = self.tools_dir / 'dune'
        wrapper.write_text('''\
#!/bin/sh
printf '%s\\n' 'fstar-wrapper Demo.fst.checked (exit 1)' \
  '* Error 19 at Demo.fst(2,0-2,1):' '  - The SMT solver could not prove the query.' \
  '  an unexpected tool failure' >&2
exit 1
''')
        wrapper.chmod(0o755)
        env = self.env.copy()
        env['PATH'] = str(self.tools_dir) + ':' + env['PATH']
        self.assertEqual(self.report(2, env=env)['verdict'], 'error')

    def test_indented_fstar_tool_failure_is_inconclusive(self):
        wrapper = self.tools_dir / 'dune'
        wrapper.write_text('''\
#!/bin/sh
printf '%s\\n' 'fstar-wrapper Demo.fst.checked (exit 1)' \
  '* Error 19 at Demo.fst(2,0-2,1):' '  - The SMT solver could not prove the query.' \
  '    solver terminated unexpectedly' >&2
exit 1
''')
        wrapper.chmod(0o755)
        env = self.env.copy()
        env['PATH'] = str(self.tools_dir) + ':' + env['PATH']
        self.assertEqual(self.report(2, env=env)['verdict'], 'error')

    def test_source_rejection_and_separate_failed_dune_action_are_inconclusive(self):
        (self.root / 'Demo.fst').write_text('module Demo\nlet value : b:bool{b} = false\n')
        (self.root / 'Other.fst').write_text('module Other\n')
        with (self.root / 'dune').open('a') as dune:
            dune.write('''\
(rule (target broken.checked)
 (action (run sh -c "echo separate-action-failed >&2; exit 1")))
''')
        path = self.root / 'norma-project.json'
        manifest = json.loads(path.read_text())
        manifest['inputs'].append('Other.fst')
        manifest['verification'].append({'source': 'Other.fst', 'target': 'broken.checked',
                                         'policy': 'report_assumes_error'})
        path.write_text(json.dumps(manifest))
        report = self.report(2)
        self.assertEqual(report['verdict'], 'error')
        self.assertIn('separate-action-failed', report['message'])

    def test_source_rejection_and_silent_failed_dune_action_are_inconclusive(self):
        (self.root / 'Demo.fst').write_text('module Demo\nlet value : b:bool{b} = false\n')
        (self.root / 'Other.fst').write_text('module Other\n')
        with (self.root / 'dune').open('a') as dune:
            dune.write('(rule (target broken.checked) (action (run sh -c "exit 7")))\n')
        path = self.root / 'norma-project.json'
        manifest = json.loads(path.read_text())
        manifest['inputs'].append('Other.fst')
        manifest['verification'].append({'source': 'Other.fst', 'target': 'broken.checked',
                                         'policy': 'report_assumes_error'})
        path.write_text(json.dumps(manifest))
        self.assertEqual(self.report(2)['verdict'], 'error')

    def test_missing_fstar_is_inconclusive_even_when_artifacts_are_cached(self):
        self.report(0)
        Path(self.env['FSTAR']).unlink()
        report = self.report(2)
        self.assertEqual(report['verdict'], 'error')
        self.assertEqual([s['verdict'] for s in report['stages']], ['skipped', 'skipped'])

    def test_symlinked_input_is_inconclusive(self):
        target = self.root / 'use.ml'
        original = self.root / 'original.ml'
        target.rename(original)
        target.symlink_to(original.name)
        self.assertEqual(self.report(2)['verdict'], 'error')

    def test_missing_declaration_is_inconclusive(self):
        (self.root / 'norma-project.json').unlink()
        self.assertEqual(self.report(2)['verdict'], 'error')

    def test_missing_declared_input_is_not_retryable_stale(self):
        path = self.root / 'norma-project.json'
        manifest = json.loads(path.read_text())
        manifest['inputs'].append('missing.ml')
        path.write_text(json.dumps(manifest))
        report = self.report(2)
        self.assertEqual(report['verdict'], 'error')
        self.assertFalse(report['retryable'])

    def test_empty_scope_is_inconclusive(self):
        (self.root / 'norma-project.json').write_text('{"version":1,"verification":[],"native":[]}')
        self.assertEqual(self.report(2)['verdict'], 'error')

    def test_unsupported_configuration_is_inconclusive(self):
        (self.root / 'norma-project.json').write_text('{"version":42}')
        self.assertEqual(self.report(2)['verdict'], 'error')

    def test_mid_check_source_edit_is_inconclusive(self):
        real = shutil.which('dune')
        self.assertIsNotNone(real)
        wrapper = self.tools_dir / 'dune'
        wrapper.write_text('#!/bin/sh\nprintf "let value : bool = false\\n" > ' +
                           str(self.root / 'use.ml') + '\nexec ' + real + ' "$@"\n')
        wrapper.chmod(0o755)
        env = self.env.copy()
        env['PATH'] = str(self.tools_dir) + ':' + env['PATH']
        report = self.report(2, env=env)
        self.assertIn(report['verdict'], ('stale', 'error'))


if __name__ == '__main__':
    unittest.main()
