#!/usr/bin/env python3
"""Differential edit-sequence gate using only the public norma CLI."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
import os
from pathlib import Path
import random
import re
import shutil
import subprocess
import tempfile
import traceback
import uuid

ROOT = Path(__file__).resolve().parents[1]
CORPUS = ROOT / 'corpus/FStar/examples/algorithms'
UPSTREAM = {
    'BinarySearch': ('let rec bsearch_rec t a i j =', 'let rec bsearch_rec t a i j =\n  assert false;'),
    'Coincidence': ('| [] -> false', '| [] -> true'),
    'GenericSort': ('| [] | [_] -> true', '| [] | [_] -> false'),
    'Huffman': ('weight t1 <= weight t2', 'weight t1 < weight t2'),
    'IntSort': ('| [] | [_] -> true', '| [] | [_] -> false'),
}
CATEGORIES = ('body', 'refinement', 'signature', 'deletion', 'rename', 'reorder', 'syntax')


def generated(seed, index):
    rng = random.Random(f'{seed}:{index}')
    name = f'item_{index}'
    value = rng.randrange(101, 1000000)
    first = f'let {name} : x:int{{x > 0}} = {value}\n'
    operator = rng.choice(('+', '-', '*'))
    second = f'let next_{index} : int = {name} {operator} {rng.randrange(1, 20)}\n'
    third = f'let spare_{index} : int = {rng.randrange(0, 100)}\n'
    declarations = rng.choice(([first, second, third], [third, first, second], [first, third, second]))
    initial = 'module GateCase\n' + ''.join(declarations)
    category = CATEGORIES[(index + seed) % len(CATEGORIES)]
    reordered = list(declarations)
    a, b = reordered.index(first), reordered.index(second)
    reordered[a], reordered[b] = reordered[b], reordered[a]
    body_value = rng.choice((-1, 0, value + 1))
    threshold = rng.choice((value, value + 1, value - 1))
    edits = {
        'body': initial.replace(f'= {value}\n', f'= {body_value}\n', 1),
        'refinement': initial.replace('x > 0', f'x > {threshold}'),
        'signature': initial.replace(' : int =', ' : bool =', 1),
        'deletion': initial.replace(first, ''),
        'rename': initial.replace(f'let {name} ', f'let renamed_{index} ', 1),
        'reorder': 'module GateCase\n' + ''.join(reordered),
        'syntax': initial.replace(first, f'let {name} : int =\n'),
    }
    changed = edits[category]
    expected = int(body_value <= 0) if category == 'body' else (
        int(value <= threshold) if category == 'refinement' else 1)
    return 'GateCase.fst', [('initial', initial, 0), (category, changed, expected),
                            ('undo', initial, 0), ('redo', changed, expected), ('undo-again', initial, 0)]


def sequence(seed, index):
    if 1 <= index <= len(UPSTREAM):
        module = list(UPSTREAM)[index - 1]
        original = (CORPUS / (module + '.fst')).read_text()
        old, new = UPSTREAM[module]
        if original.count(old) != 1:
            raise ValueError(f'{module}: expected exactly one declaration mutation anchor')
        changed = original.replace(old, new, 1)
        return module + '.fst', [('initial', original, 0), ('body', changed, None),
                                 ('undo', original, 0), ('redo', changed, None), ('undo-again', original, 0)]
    return generated(seed, index)


def command(args, cwd, env, transcript):
    try:
        p = subprocess.run(args, cwd=cwd, env=env, capture_output=True, text=True,
                           errors='replace', timeout=180)
        record = {'argv': list(map(str, args)), 'cwd': str(cwd), 'exit': p.returncode,
                  'stdout': p.stdout, 'stderr': p.stderr}
    except (OSError, subprocess.TimeoutExpired) as exc:
        record = {'argv': list(map(str, args)), 'cwd': str(cwd), 'exit': None,
                  'stdout': getattr(exc, 'stdout', None), 'stderr': str(exc)}
        if isinstance(record['stdout'], bytes):
            record['stdout'] = record['stdout'].decode(errors='replace')
    transcript.append(record)
    return record


def versions(cli):
    compiler = shutil.which('fstar.exe')
    data = {'cli_path': str(cli), 'cli_sha256': hashlib.sha256(cli.read_bytes()).hexdigest(),
            'reference_corpus': 'FStarLang/FStar 0d8280a1334fbb451565ec9936b718e430631d51 (expected)',
            'compiler_path': compiler,
            'environment': {key: os.environ[key] for key in
                            ('PATH', 'NORMA_TIMEOUT_MS', 'NORMA_IDLE_TIMEOUT_MS') if key in os.environ}}
    if compiler:
        data['compiler_sha256'] = hashlib.sha256(Path(compiler).read_bytes()).hexdigest()
    try:
        p = subprocess.run(['fstar.exe', '--version'], capture_output=True, text=True, timeout=15)
        data['fstar_version'] = {'exit': p.returncode, 'stdout': p.stdout, 'stderr': p.stderr}
    except (OSError, subprocess.TimeoutExpired) as exc:
        data['fstar_version'] = {'error': str(exc)}
    return data


def execute(seed, index, filename, steps, cli, artifacts, version_info):
    transcript, reasons = [], []
    with tempfile.TemporaryDirectory(prefix='norma-gate-') as tmp:
        work = Path(tmp)
        env = os.environ.copy()
        env.update(HOME=tmp, XDG_RUNTIME_DIR=tmp)
        env.pop('NORMA_FSTAR', None)
        env.pop('NORMA_FAKE_START', None)
        pid = None
        try:
            for label, source, expected in steps:
                target = work / filename
                target.write_text(source)
                expected_digest = hashlib.sha256(source.encode()).hexdigest()
                warm = command([str(cli), 'check', filename, '--json'], work, env, transcript)
                clean = command([str(cli), 'check', filename, '--json', '--clean'], work, env, transcript)
                try:
                    a, b = json.loads(warm['stdout']), json.loads(clean['stdout'])
                    for kind, result, report in [('warm', warm, a), ('clean', clean, b)]:
                        if result['exit'] not in (0, 1):
                            reasons.append(f'{label}: {kind} inconclusive exit {result["exit"]}')
                        elif report.get('verdict') != {0: 'verified', 1: 'failed'}[result['exit']]:
                            reasons.append(f'{label}: {kind} verdict/exit mismatch')
                        if report.get('sha256') != expected_digest:
                            reasons.append(f'{label}: {kind} snapshot digest mismatch')
                    if a.get('verdict') != b.get('verdict') or warm['exit'] != clean['exit']:
                        reasons.append(f'{label}: warm/clean disagreement')
                    if expected is not None and (warm['exit'] != expected or clean['exit'] != expected):
                        reasons.append(f'{label}: expected exit {expected}')
                    current_pid = a.get('worker_pid')
                    if not isinstance(current_pid, int) or isinstance(current_pid, bool) or current_pid <= 0:
                        reasons.append(f'{label}: missing worker PID')
                    elif pid is not None and current_pid != pid:
                        reasons.append(f'{label}: worker PID changed')
                    else:
                        pid = current_pid
                    if target.read_text() != source:
                        reasons.append(f'{label}: source changed on disk')
                except (ValueError, TypeError, AttributeError, OSError) as exc:
                    reasons.append(f'{label}: invalid result: {exc}')
                if reasons:
                    break
            if pid:
                status = command([str(cli), 'status'], work, env, transcript)
                try:
                    if status['exit'] != 0 or json.loads(status['stdout']).get('worker_pid') != pid:
                        reasons.append('worker status changed after clean check')
                except (ValueError, TypeError, AttributeError):
                    reasons.append('invalid worker status')
        except Exception:
            reasons.append(traceback.format_exc())
        finally:
            stopped = command([str(cli), 'stop'], work, env, transcript)
            if pid and stopped['exit'] != 0:
                reasons.append('worker stop failed')
    if reasons:
        artifacts.mkdir(parents=True, exist_ok=True)
        dest = artifacts / f'seed-{seed}-case-{index}-{uuid.uuid4().hex[:12]}'
        dest.mkdir()
        saved = []
        for i, (label, source, expected) in enumerate(steps):
            path = f'{i:02d}-{label}.fst'
            (dest / path).write_text(source)
            saved.append({'label': label, 'snapshot': path, 'expected_exit': expected,
                          'sha256': hashlib.sha256(source.encode()).hexdigest()})
        manifest = {'seed': seed, 'index': index, 'filename': filename, 'steps': saved,
                    'versions': version_info, 'reason': reasons, 'transcript': transcript}
        (dest / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
        return str(dest), reasons
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--seed', type=int, default=1)
    parser.add_argument('--count', type=int, default=1000)
    parser.add_argument('--jobs', type=int, default=1)
    parser.add_argument('--cli', type=Path, default=ROOT / 'norma')
    parser.add_argument('--artifacts', type=Path, default=ROOT / 'gate-artifacts')
    parser.add_argument('--replay', type=Path)
    args = parser.parse_args()
    if args.count < 1 or args.jobs < 1 or args.jobs > 64:
        parser.error('--count must be positive and --jobs must be between 1 and 64')
    cli = args.cli.resolve()
    version_info = versions(cli)
    if args.replay:
        try:
            manifest = json.loads((args.replay / 'manifest.json').read_text())
            seed, index, filename = manifest['seed'], manifest['index'], manifest['filename']
            if type(seed) is not int or type(index) is not int or index < 0:
                raise ValueError('invalid seed or index')
            if not isinstance(filename, str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*\.fst', filename):
                raise ValueError('invalid filename')
            entries = manifest['steps']
            if not isinstance(entries, list) or not 1 <= len(entries) <= 100:
                raise ValueError('invalid steps')
            steps = []
            for step in entries:
                label, snapshot, expected = step['label'], step['snapshot'], step['expected_exit']
                if not isinstance(label, str) or not re.fullmatch(r'[a-z][a-z0-9-]*', label):
                    raise ValueError('invalid label')
                if not isinstance(snapshot, str) or not re.fullmatch(r'[0-9]{2}-[a-z][a-z0-9-]*\.fst', snapshot):
                    raise ValueError('invalid snapshot path')
                if expected is not None and (type(expected) is not int or expected not in (0, 1)):
                    raise ValueError('invalid expected exit')
                path = args.replay / snapshot
                if path.is_symlink():
                    raise ValueError('snapshot is a symlink')
                source = path.read_text()
                if hashlib.sha256(source.encode()).hexdigest() != step['sha256']:
                    raise ValueError(f'snapshot digest mismatch: {snapshot}')
                steps.append((label, source, expected))
            cases = [(index, filename, steps)]
        except (OSError, ValueError, TypeError, KeyError) as exc:
            parser.error(f'invalid replay manifest: {exc}')
    else:
        seed = args.seed
        cases = [(i, *sequence(seed, i)) for i in range(args.count)]
    failures = []
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        futures = [pool.submit(execute, seed, i, filename, steps, cli, args.artifacts, version_info)
                   for i, filename, steps in cases]
        for n, future in enumerate(as_completed(futures), 1):
            result = future.result()
            if result:
                failures.append(result)
                print(f'FAIL {result[0]}: {"; ".join(result[1])}', flush=True)
            if n % 25 == 0 or n == len(cases):
                print(f'{n}/{len(cases)} sequences completed; {len(failures)} failures', flush=True)
    return 1 if failures else 0


if __name__ == '__main__':
    raise SystemExit(main())
