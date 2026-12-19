#!/usr/bin/env python3

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time


ROOT = Path(__file__).resolve().parents[1]
HELP_MARKER = "Extraction benchmark: OCaml edit is live."


def replace_once(path, old, new):
    text = path.read_text()
    if text.count(old) != 1:
        raise RuntimeError(f"Expected one occurrence of {old!r} in {path.name}")
    path.write_text(text.replace(old, new))


def wrapper(path, executable, log):
    path.write_text(
        "#!/usr/bin/env python3\n"
        "import json, os, sys\n"
        f"exe = {executable!r}\n"
        f"log = {str(log)!r}\n"
        "args = ['--query_stats'] + sys.argv[1:]\n"
        "with open(log, 'a') as f:\n"
        "    f.write(json.dumps([exe, *args]) + '\\n')\n"
        "os.execv(exe, [exe, *args])\n"
    )
    path.chmod(0o755)


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def compiler_invocations(log, fstar_calls, fstar_wrapper):
    calls = []
    fstar_iter = iter(fstar_calls)
    for line in log.splitlines():
        command = re.match(r'Running\[\d+\]: (.*)', line)
        if not command:
            continue
        try:
            lexer = shlex.shlex(command[1], posix=True, punctuation_chars='()')
            lexer.whitespace_split = True
            lexer.commenters = ''
            words = list(lexer)
        except ValueError:
            continue
        for index, word in enumerate(words):
            if word == str(fstar_wrapper):
                call = next(fstar_iter, None)
                if call is not None:
                    calls.append(call)
                break
            if Path(word).name in ('ocamlc', 'ocamlc.opt', 'ocamlopt', 'ocamlopt.opt'):
                calls.append([arg for arg in words[index:] if arg not in ('(', ')')])
                break
    require(next(fstar_iter, None) is None, 'Dune verbose output did not record every F* invocation')
    return calls


def require_pipeline(case):
    calls = case['compiler_invocations']
    verifies = [c for c in calls if '--report_assumes' in c
                and c[c.index('--report_assumes') + 1:c.index('--report_assumes') + 2] == ['error']
                and any(Path(arg).name == 'Fold.fst' for arg in c)]
    extracts = [c for c in calls if '--codegen' in c and 'OCaml' in c
                and any(Path(arg).name == 'Fold.fst' for arg in c)]
    fold_compiles = [c for c in calls if Path(c[0]).name in ('ocamlc', 'ocamlc.opt', 'ocamlopt', 'ocamlopt.opt')
                     and '-c' in c and any(Path(arg).name == 'Fold.ml' for arg in c)]
    require(verifies and extracts and fold_compiles and
            calls.index(verifies[0]) < calls.index(extracts[0]) < calls.index(fold_compiles[0]),
            f"{case['scenario']}: strict verification, extraction and Fold compilation were not invoked in order")


def require_native_link(case):
    require(any(Path(c[0]).name in ('ocamlopt', 'ocamlopt.opt') and '-o' in c
                and any(Path(arg).name == 'main.exe' for arg in c)
                and '-c' not in c and '-a' not in c for c in case['compiler_invocations']),
            f"{case['scenario']}: native executable was not linked")


def run_sample(result, directory, fstar):
    work = directory / 'project'
    work.mkdir()
    for name in ('Makefile', 'dune-project', 'dune'):
        source = ROOT / name
        if source.is_file():
            destination = work / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)
    shutil.copytree(ROOT / 'src', work / 'src')
    tmp = directory / 'tmp'
    tmp.mkdir()
    log = directory / 'invocations.jsonl'
    env = os.environ.copy()
    for variable in ('MAKEFLAGS', 'MFLAGS', 'MAKELEVEL', 'MAKEOVERRIDES', 'GNUMAKEFLAGS',
                     'MAKEFILES', 'NORMA_FSTAR'):
        env.pop(variable, None)
    env['DUNE_CACHE'] = 'disabled'
    env['DUNE_COLOR'] = 'never'
    env['TMPDIR'] = str(tmp)
    env['HOME'] = str(directory)
    env['XDG_RUNTIME_DIR'] = str(directory)
    tool = directory / 'wrapped-fstar'
    wrapper(tool, fstar, log)
    env['FSTAR'] = str(tool)

    def sanitize(text):
        return text.replace(str(directory), '<sample>').replace(str(ROOT), '<checkout>')

    def build(name, expected):
        log.write_text('')
        start = time.monotonic()
        completed = subprocess.run(['make', 'norma', 'DUNE_FLAGS=--display=verbose'], cwd=work, env=env,
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                   text=True, errors='replace', timeout=180)
        elapsed = time.monotonic() - start
        fstar_calls = [json.loads(line) for line in log.read_text().splitlines()]
        if name in ('unchanged', 'ocaml_edit', 'ocaml_callers_repaired'):
            require(not fstar_calls, f'{name}: unexpectedly launched F*')
        invocations = compiler_invocations(completed.stdout, fstar_calls, tool)
        invocations = [[sanitize(arg) for arg in argv] for argv in invocations]
        case = {'scenario': name, 'wall_seconds': elapsed,
                'exit_code': completed.returncode, 'compiler_invocations': invocations,
                'query_stats_count': sum('Query-stats (' in line for line in completed.stdout.splitlines())}
        result['scenarios'].append(case)
        output = sanitize(completed.stdout)
        if (completed.returncode == 0) != expected:
            raise RuntimeError(f"{name}: unexpected exit {completed.returncode}:\n{output[-6000:]}")
        return case, output

    def cli(*args):
        completed = subprocess.run([str(work / 'norma'), *args], cwd=work, env=env,
                                   capture_output=True, text=True, errors='replace', timeout=120)
        return completed

    clean, _ = build('clean', True)
    require_pipeline(clean)
    require_native_link(clean)
    require((work / '_build/default/src/check/Fold.ml').is_file(), 'extracted Fold.ml missing')
    before_help = cli('--help')
    require(before_help.returncode == 0 and HELP_MARKER not in before_help.stdout,
            'baseline help did not run or already contained the marker')
    build('unchanged', True)

    main = work / 'src/main.ml'
    replace_once(main, 'Norma: opinionated tools for F* development',
                 'Norma: opinionated tools for F* development\n' + HELP_MARKER)
    build('ocaml_edit', True)
    after_help = cli('--help')
    require(after_help.returncode == 0 and HELP_MARKER in after_help.stdout,
            'OCaml edit was not visible in rebuilt --help')

    previous_binary = hashlib.sha256((work / 'norma').read_bytes()).digest()
    fold = work / 'src/check/Fold.fst'
    replace_once(fold,
                 'let reuse_manifest (previous current:manifest) : Tot bool =\n  previous = current',
                 'let reuse_manifest (previous current:manifest) (enabled:bool) : Tot bool =\n  enabled && previous = current')
    replace_once(fold, '(requires reuse_manifest previous current)',
                 '(requires reuse_manifest previous current true)')
    broken, output = build('fstar_signature_edit', False)
    require_pipeline(broken)
    require((work / '_build/default/src/check/Fold.ml').is_file(), 'extracted Fold.ml missing')
    diagnostic = re.search(r'File "(?:[^"]*/)?(?:check|clean)\.ml", line \d+.*', output, re.DOTALL)
    require(diagnostic is not None and 'Fold.reuse_manifest' in diagnostic.group()
            and re.search(r'Error:.*bool\s*->\s*bool', diagnostic.group(), re.DOTALL)
            and 'expected' in diagnostic.group(),
            'native failure was not the expected Fold.reuse_manifest caller type error:\n' + output[-6000:])
    caller = re.search(r'File "(?:[^"]*/)?(check|clean)\.ml"', diagnostic.group()).group(1) + '.ml'
    require(any(Path(c[0]).name in ('ocamlc', 'ocamlc.opt', 'ocamlopt', 'ocamlopt.opt')
                and '-c' in c and any(Path(arg).name == caller for arg in c)
                for c in broken['compiler_invocations']),
            f'expected compiler invocation for failing caller {caller}')
    broken['diagnostic_evidence'] = diagnostic.group()[:3000]
    broken['verification_policy'] = '--report_assumes error'
    broken['extracted_module'] = '_build/default/src/check/Fold.ml'

    for name, changes in {
        'src/check/check.ml': [
            ('Fold.reuse_manifest previous current', 'Fold.reuse_manifest previous current true'),
            ('Fold.reuse_manifest before after', 'Fold.reuse_manifest before after true'),
        ],
        'src/check/clean.ml': [
            ('Fold.reuse_manifest before (Project.capture_roots ~roots:include_dirs ~target:path)',
             'Fold.reuse_manifest before (Project.capture_roots ~roots:include_dirs ~target:path) true'),
        ],
    }.items():
        path = work / name
        for old, new in changes:
            replace_once(path, old, new)
    require(not re.search(r'Fold\.reuse_manifest[^\n]*', '\n'.join(
        p.read_text() for p in (work / 'src').rglob('*.ml') if p.name not in ('check.ml', 'clean.ml'))),
        'unexpected additional native caller')
    repaired, _ = build('ocaml_callers_repaired', True)
    require_native_link(repaired)

    require(hashlib.sha256((work / 'norma').read_bytes()).digest() != previous_binary,
            'repair left the old executable in place')
    probe = work / 'probe/ExtractionSmoke.fst'
    probe.parent.mkdir()
    smoke = []
    for label, source, code in [
        ('valid', 'module ExtractionSmoke\nlet answer : nat = 1\n', 0),
        ('invalid', 'module ExtractionSmoke\nlet answer : nat = -1\n', 1),
    ]:
        probe.write_text(source)
        completed = cli('check', str(probe), '--include', str(probe.parent), '--clean', '--json')
        require(completed.returncode == code,
                f"smoke {label}: exit {completed.returncode}: {sanitize(completed.stdout + completed.stderr)}")
        report = json.loads(completed.stdout)
        verdict = 'verified' if code == 0 else 'failed'
        require(report.get('verdict') == verdict, f'smoke {label}: unexpected verdict {report}')
        require(report.get('sha256') == hashlib.sha256(source.encode()).hexdigest(),
                f'smoke {label}: checked the wrong bytes')
        codes = [d['code'] for d in report.get('diagnostics', [])]
        require(label != 'invalid' or 19 in codes, 'smoke invalid: missing F* refinement error')
        smoke.append({'case': label, 'exit_code': completed.returncode, 'verdict': verdict,
                      'diagnostic_codes': codes})
    consumer = Path('src/check/clean.ml')
    shutil.copyfile(ROOT / 'src/check/Fold.fst', fold)
    log.write_text('')
    rejected = cli('check', str(consumer), '--trust-project', '--json')
    require(rejected.returncode == 1, f'expected stale OCaml caller rejection: {rejected}')
    issue = json.loads(rejected.stdout)['diagnostics'][0]
    location = issue['range']
    require(Path(location['fname']) == (work / consumer).resolve(), 'wrong caller diagnostic path')
    line = location['beg'][0]
    require('Fold.reuse_manifest' in (work / consumer).read_text().splitlines()[line - 1],
            'wrong extracted function failure location')
    require('--report_assumes' in log.read_text() and '--codegen' in log.read_text(),
            'checking an OCaml consumer did not rebuild its changed F* dependency')
    shutil.copyfile(ROOT / consumer, work / consumer)
    log.write_text('')
    accepted = cli('check', str(consumer), '--trust-project', '--json')
    require(accepted.returncode == 0, f'expected repaired caller acceptance: {accepted}')
    require(not log.read_text(), 'repairing the OCaml caller reran F*')
    result['native_check'] = {'caller': str(consumer), 'line': line, 'repair_exit': accepted.returncode}
    result['smoke'] = smoke
    result['help_marker'] = HELP_MARKER
    return result


def positive_int(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError('must be a positive integer')
    return number


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--samples', type=positive_int, default=1)
    args = parser.parse_args()
    report = {'status': 'ok', 'samples': args.samples,
              'measurement': 'monotonic wall time through make exit; includes F* wrapper and --query_stats',
              'runs': []}
    try:
        name = os.environ.get('FSTAR', 'fstar.exe')
        fstar = shutil.which(name)
        require(fstar is not None, f'{name} not found on PATH')
        for index in range(1, args.samples + 1):
            result = {'sample': index, 'scenarios': []}
            report['runs'].append(result)
            with tempfile.TemporaryDirectory(prefix='norma-extraction-') as temp:
                try:
                    run_sample(result, Path(temp), os.path.abspath(fstar))
                except (OSError, RuntimeError, subprocess.TimeoutExpired, ValueError) as exc:
                    raise RuntimeError(str(exc).replace(temp, '<sample>').replace(str(ROOT), '<checkout>')) from exc
    except (OSError, RuntimeError, subprocess.TimeoutExpired, ValueError) as exc:
        report['status'] = 'failed'
        report['error'] = str(exc)
    print(json.dumps(report, indent=2))
    return 0 if report['status'] == 'ok' else 1


if __name__ == '__main__':
    sys.exit(main())
