#!/usr/bin/env python3
"""Compare persistent multi-file checks with independent fresh F* project builds."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import copy
import hashlib
import json
import os
from pathlib import Path
import random
import re
import tempfile
import uuid

from gate import command, versions

ROOT = Path(__file__).resolve().parents[1]
FILES = {'first/Dep.fst', 'first/Dep.fsti', 'second/Dep.fst', 'Target.fst'}


def sequence(seed, index):
    rng = random.Random(f'{seed}:{index}')
    n = rng.randrange(1, 1000000)
    base = {'first/Dep.fst': f'module Dep\nlet value : nat = {n}\n',
            'second/Dep.fst': 'module Dep\nlet value : int = -1\n',
            'Target.fst': 'module Target\nlet answer : nat = Dep.value\n'}
    def step(label, files, roots=('first', 'second'), strict=False):
        return {'label': label, 'files': copy.deepcopy(files), 'roots': list(roots), 'strict': strict}
    edited = copy.deepcopy(base)
    edited['first/Dep.fst'] = f'module Dep\nlet value : x:int{{x < 0}} = -{n}\n'
    edited['Target.fst'] = 'module Target\nlet answer : x:int{x < 0} = Dep.value\n'
    interface = copy.deepcopy(base)
    interface['first/Dep.fsti'] = 'module Dep\nval value : nat\n'
    changed_interface = copy.deepcopy(interface)
    changed_interface['first/Dep.fsti'] = 'module Dep\nval value : int\n'
    admit = copy.deepcopy(base)
    admit['Target.fst'] = 'module Target\nlet answer : nat = admit ()\n'
    # Each case covers one family with undo; all include both roots and shadowing.
    family = index % 4
    if family == 0:
        return [step('initial', base, ('second', 'first')), step('multi-edit', edited, ('second', 'first')),
                step('undo', base, ('second', 'first'))]
    if family == 1:
        return [step('interface', interface), step('interface-edit', changed_interface), step('undo', interface)]
    if family == 2:
        return [step('shadowed', base), step('reordered', base, ('second', 'first')), step('undo-shadowed', base)]
    return [step('default-policy', admit), step('strict-policy', admit, strict=True),
            step('default-again', admit)]


def validate(steps):
    if not isinstance(steps, list) or not 1 <= len(steps) <= 20:
        raise ValueError('invalid steps')
    for step in steps:
        if not isinstance(step, dict) or set(step) != {'label', 'files', 'roots', 'strict'}:
            raise ValueError('invalid step')
        if not isinstance(step['label'], str) or not step['label'].replace('-', '').isalnum() or len(step['label']) > 40:
            raise ValueError('invalid label')
        files = step['files']
        if not isinstance(files, dict) or not {'first/Dep.fst', 'second/Dep.fst', 'Target.fst'} <= files.keys() or not files.keys() <= FILES:
            raise ValueError('invalid file set')
        if any(not isinstance(s, str) or len(s) > 100000 for s in files.values()):
            raise ValueError('invalid source')
        if step['roots'] not in (['first', 'second'], ['second', 'first']) or type(step['strict']) is not bool:
            raise ValueError('invalid configuration')


def write_snapshot(root, step):
    for directory in ('first', 'second'):
        (root / directory).mkdir(exist_ok=True)
    for path in FILES:
        target = root / path
        if path in step['files']:
            target.write_text(step['files'][path])
        else:
            target.unlink(missing_ok=True)
    config = {'include_dirs': step['roots']}
    if step['strict']:
        config['options'] = ['--report_assumes', 'error']
    (root / 'project.fst.config.json').write_text(json.dumps(config))
    for directory in ('first', 'second'):
        (root / directory / 'project.fst.config.json').write_text(json.dumps(
            {'options': ['--report_assumes', 'error']} if step['strict'] else {}))


def execute(seed, index, steps, cli, artifacts, metadata):
    transcript, reasons = [], []
    with tempfile.TemporaryDirectory(prefix='norma-multigate-') as tmp:
        work = Path(tmp).resolve()
        live = work / 'live'
        live.mkdir()
        env = os.environ.copy()
        env.update(HOME=str(work), XDG_RUNTIME_DIR=str(work), NORMA_TIMEOUT_MS='30000')
        env.pop('NORMA_FSTAR', None)
        env.pop('NORMA_FAKE_START', None)
        previous = None
        try:
            for number, step in enumerate(steps):
                identity = (step['roots'], step['strict'])
                if previous is not None and previous != identity:
                    for cwd in (live, live / 'first', live / 'second'):
                        stopped = command([str(cli), 'stop'], cwd, env, transcript)
                        if stopped['exit'] != 0:
                            reasons.append(f'{step["label"]}: worker stop failed')
                previous = identity
                write_snapshot(live, step)
                with tempfile.TemporaryDirectory(prefix='fresh-', dir=work) as fresh_dir:
                    fresh = Path(fresh_dir)
                    write_snapshot(fresh, step)
                    flags = ['--report_assumes', 'error'] if step['strict'] else []
                    # Ambiguous duplicate targets are intentionally rejected by Norma. Check each
                    # implementation in its own one-root service, and the consumer against both.
                    for target in ('first/Dep.fst', 'second/Dep.fst', 'Target.fst'):
                        dependency = '/' in target
                        roots = [target.split('/')[0]] if dependency else step['roots']
                        includes = [item for root in roots for item in ('--include', str(fresh / root))]
                        direct = command(['fstar.exe', *includes, *flags, str(fresh / target)], fresh, env, transcript)
                        cwd = live / roots[0] if dependency else live
                        overrides = ['--include', str(live / roots[0])] if dependency else []
                        warm = command([str(cli), 'check', str(live / target), '--json', *overrides], cwd, env, transcript)
                        label = f'{step["label"]} {target}'
                        output = (direct['stdout'] or '') + (direct['stderr'] or '')
                        if direct['exit'] == 1 and not re.search(r'\* Error \d+ at [^\n]+', output):
                            reasons.append(f'{label}: fresh failure lacks a source diagnostic')
                        if direct['exit'] == 0 and 'Verified module:' not in output:
                            reasons.append(f'{label}: fresh success lacks verification confirmation')
                        try:
                            report = json.loads(warm['stdout'])
                            if direct['exit'] not in (0, 1) or warm['exit'] not in (0, 1):
                                reasons.append(f'{label}: inconclusive exit fresh={direct["exit"]} norma={warm["exit"]}')
                            elif direct['exit'] != warm['exit']:
                                reasons.append(f'{label}: fresh/norma disagreement fresh={direct["exit"]} norma={warm["exit"]}')
                            expected = int(target == 'Target.fst' and step['label'] in
                                           ('shadowed', 'undo-shadowed', 'interface-edit', 'strict-policy'))
                            if direct['exit'] in (0, 1) and direct['exit'] != expected:
                                reasons.append(f'{label}: fresh build expected exit {expected}')
                            if warm['exit'] in (0, 1) and report.get('verdict') != {0: 'verified', 1: 'failed'}[warm['exit']]:
                                reasons.append(f'{label}: verdict/exit mismatch')
                            if report.get('proof_policy') != ('report_assumes_error' if step['strict'] else 'not_checked'):
                                reasons.append(f'{label}: policy mismatch')
                            if report.get('sha256') != hashlib.sha256(step['files'][target].encode()).hexdigest():
                                reasons.append(f'{label}: source digest mismatch')
                        except (ValueError, TypeError, AttributeError) as exc:
                            reasons.append(f'{label}: invalid JSON: {exc}')
                if reasons:
                    break
        except Exception as exc:
            reasons.append(f'harness error: {exc!r}')
        finally:
            for cwd in (live, live / 'first', live / 'second'):
                if cwd.is_dir():
                    command([str(cli), 'stop'], cwd, env, transcript)
    if reasons:
        artifacts.mkdir(parents=True, exist_ok=True)
        dest = artifacts / f'multi-seed-{seed}-case-{index}-{uuid.uuid4().hex[:12]}'
        dest.mkdir()
        payload = json.dumps(steps, sort_keys=True, separators=(',', ':')).encode()
        manifest = {'seed': seed, 'index': index, 'steps': steps, 'steps_sha256': hashlib.sha256(payload).hexdigest(),
                    'versions': metadata, 'reason': reasons, 'transcript': transcript}
        (dest / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
        return str(dest), reasons
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--seed', type=int, default=12)
    parser.add_argument('--count', type=int, default=24)
    parser.add_argument('--jobs', type=int, default=1)
    parser.add_argument('--cli', type=Path, default=ROOT / 'norma')
    parser.add_argument('--artifacts', type=Path, default=ROOT / 'gate-artifacts')
    parser.add_argument('--replay', type=Path)
    args = parser.parse_args()
    if args.count < 1 or not 1 <= args.jobs <= 64:
        parser.error('count must be positive and jobs must be between 1 and 64')
    cli = args.cli.resolve()
    try:
        if args.replay:
            manifest = json.loads((args.replay / 'manifest.json').read_text())
            seed, index, steps = manifest['seed'], manifest['index'], manifest['steps']
            if type(seed) is not int or type(index) is not int or index < 0:
                raise ValueError('invalid seed or index')
            validate(steps)
            payload = json.dumps(steps, sort_keys=True, separators=(',', ':')).encode()
            if hashlib.sha256(payload).hexdigest() != manifest['steps_sha256']:
                raise ValueError('snapshot digest mismatch')
            cases = [(index, steps)]
        else:
            seed = args.seed
            cases = [(i, sequence(seed, i)) for i in range(args.count)]
        metadata = versions(cli)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        parser.error(str(exc))
    failures = []
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        futures = [pool.submit(execute, seed, i, steps, cli, args.artifacts, metadata) for i, steps in cases]
        for n, future in enumerate(as_completed(futures), 1):
            result = future.result()
            if result:
                failures.append(result)
                print(f'FAIL {result[0]}: {"; ".join(result[1])}', flush=True)
            print(f'{n}/{len(cases)} sequences completed; {len(failures)} failures', flush=True)
    return 1 if failures else 0


if __name__ == '__main__':
    raise SystemExit(main())
