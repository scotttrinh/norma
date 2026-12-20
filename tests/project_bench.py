#!/usr/bin/env python3
"""Measure project checks in isolated copies of Norma's declared project."""

import argparse
import json
import os
from pathlib import Path
import shutil
import statistics
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / 'norma'
MARKER = 'Project benchmark: OCaml edit is live.'


def measured_check(work, env, log):
    log.write_text('')
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        start = time.perf_counter_ns()
        process = subprocess.Popen([str(CLI), 'check', '--json'], cwd=work, env=env,
                                   stdout=out, stderr=err)
        _, status, usage = os.wait4(process.pid, 0)
        elapsed_ms = (time.perf_counter_ns() - start) / 1e6
        process.returncode = os.waitstatus_to_exitcode(status)
        out.seek(0)
        err.seek(0)
        stdout = out.read().decode(errors='replace')
        stderr = err.read().decode(errors='replace')
    if process.returncode != 0:
        raise RuntimeError(f'project check exited {process.returncode}:\n{stdout}\n{stderr}')
    report = json.loads(stdout)
    if (report.get('scope') != 'project' or report.get('verdict') != 'accepted' or
            [stage.get('verdict') for stage in report.get('stages', [])] != ['accepted', 'accepted']):
        raise RuntimeError(f'project check did not accept both stages: {stdout}')
    # Linux reports KiB; Darwin reports bytes. This is the largest individual
    # process RSS reported by wait4, not the sum of concurrent process memory.
    rss_kib = usage.ru_maxrss / 1024 if sys.platform == 'darwin' else usage.ru_maxrss
    return {'wall_ms': round(elapsed_ms, 3), 'peak_rss_kib': round(rss_kib, 1),
            'fstar_invocations': len(log.read_text().splitlines())}


def sample(directory, fstar):
    work = directory / 'project'
    work.mkdir()
    for name in ('dune', 'dune-project', 'norma-project.json', 'tests/dune'):
        dest = work / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, dest)
    shutil.copytree(ROOT / 'src', work / 'src')
    log = directory / 'fstar.log'
    wrapper = directory / 'fstar-wrapper'
    wrapper.write_text('#!/usr/bin/env python3\n'
                       'import os, sys\n'
                       f'log = {str(log)!r}\n'
                       f'exe = {fstar!r}\n'
                       "with open(log, 'a') as f: f.write('call\\n')\n"
                       'os.execv(exe, [exe, *sys.argv[1:]])\n')
    wrapper.chmod(0o755)
    env = os.environ.copy()
    env.update(FSTAR=str(wrapper), NORMA_TRUSTED_ROOT=str(work), DUNE_CACHE='disabled',
               DUNE_COLOR='never', HOME=str(directory))
    env.pop('NORMA_FSTAR', None)

    cold = measured_check(work, env, log)
    if cold['fstar_invocations'] == 0:
        raise RuntimeError('cold check did not invoke F*')
    noop = measured_check(work, env, log)
    if noop['fstar_invocations'] != 0:
        raise RuntimeError('warm no-op unexpectedly invoked F*')
    main = work / 'src/main.ml'
    text = main.read_text()
    original = 'Norma: opinionated tools for F* development'
    if text.count(original) != 1:
        raise RuntimeError('cannot locate unique OCaml edit point')
    main.write_text(text.replace(original, original + '\n' + MARKER))
    edit = measured_check(work, env, log)
    if edit['fstar_invocations'] != 0:
        raise RuntimeError('warm OCaml edit unexpectedly invoked F*')
    help_result = subprocess.run([str(work / '_build/default/src/main.exe'), '--help'],
                                 env=env, capture_output=True, text=True, timeout=30, check=True)
    if MARKER not in help_result.stdout:
        raise RuntimeError('the OCaml edit was not present in the rebuilt executable')
    return {'cold': cold, 'warm_noop': noop, 'warm_ocaml_edit': edit}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--samples', type=int, default=3)
    args = parser.parse_args()
    if args.samples < 1:
        parser.error('--samples must be positive')
    fstar = shutil.which('fstar.exe')
    if not fstar or not CLI.is_file():
        parser.error('build ./norma with make and run in the development shell with fstar.exe on PATH')
    results = []
    for _ in range(args.samples):
        with tempfile.TemporaryDirectory(prefix='norma-project-bench-') as temp:
            results.append(sample(Path(temp).resolve(), fstar))
    summary = {scenario: {metric: statistics.median(row[scenario][metric] for row in results)
                          for metric in ('wall_ms', 'peak_rss_kib', 'fstar_invocations')}
               for scenario in ('cold', 'warm_noop', 'warm_ocaml_edit')}
    print(json.dumps({'samples': results, 'median': summary}, indent=2))


if __name__ == '__main__':
    main()
