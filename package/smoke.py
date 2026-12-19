import json
import subprocess
import sys
from pathlib import Path

source = (Path(__file__).resolve().parents[1] / 'fixtures/Rules.fst').read_bytes()
arch = sys.argv[1]
container = subprocess.check_output(['docker', 'run', '--init', '--rm', '-d', '--network=none',
    '--platform', 'linux/' + arch, '--user', '10001:10001', '-w', '/tmp',
    'norma:local-' + arch, 'sleep', 'infinity'], text=True).strip()


def run(*args, data=None, expected=0):
    p = subprocess.run(['docker', 'exec', '-i', container, *args], input=data,
                       capture_output=True, timeout=120)
    if p.returncode != expected:
        raise RuntimeError(p)
    return p.stdout


try:
    run('sh', '-c', '! command -v ocamlopt && ! command -v make')
    run('test', '-r', '/opt/fstar/lib/fstar/ulib.checked/Prims.fst.checked')
    run('norma', 'doctor', '--json')
    pid = None
    for text, status in [(source, 0), (source.replace(b'then cap', b'then x'), 1), (source, 0)]:
        run('tee', 'Rules.fst', data=text)
        result = json.loads(run('norma', 'check', 'Rules.fst', '--json', expected=status))
        pid = pid or result['worker_pid']
        if not pid or pid != result['worker_pid'] or (status and 19 not in [d['code'] for d in result['diagnostics']]):
            raise RuntimeError(result)
        print(arch, pid, result['verdict'])
    run('norma', 'check', 'Rules.fst', '--clean')
    run('norma', 'stop')
    run('test', '!', '-e', f'/proc/{pid}')
    check = Path(__file__).resolve().parents[1] / 'src/check'
    fold = (check / 'Fold.fst').read_bytes()
    run('mkdir', 'checker')
    run('tee', 'checker/Norma.fst.config.json', data=(check / 'Norma.fst.config.json').read_bytes())
    run('tee', 'checker/Fold.fst', data=fold)
    settings = json.loads(run('norma', 'config', 'checker/Fold.fst', '--json'))
    if settings.get('proof_policy') != 'report_assumes_error' or settings.get('include_roots') != ['/tmp/checker']:
        raise RuntimeError(settings)
    run('norma', 'status', expected=2)
    for snapshot, status in [(fold, 0), (fold + b'\nlet package_probe : n:int{n > 0} = 0\n', 1),
                             (fold + b'\nlet policy_probe : int = admit ()\n', 1), (fold, 0)]:
        run('tee', 'checker/Fold.fst', data=snapshot)
        for mode in [(), ('--clean',)]:
            result = json.loads(run('norma', 'check', 'checker/Fold.fst', '--json', *mode, expected=status))
            if result.get('proof_policy') != 'report_assumes_error':
                raise RuntimeError(result)
    run('norma', 'stop')
    run('mkdir', '-p', 'project/lib')
    run('tee', 'project/Example.fst.config.json', data=b'{"include_dirs":["lib"]}')
    run('tee', 'project/DepUser.fst', data=b'module DepUser\nlet x : nat = Dep.value\n')
    for value, status in [(b'1', 0), (b'-1', 1)]:
        run('tee', 'project/lib/Dep.fst', data=b'module Dep\nlet value : int = ' + value + b'\n')
        for mode in [(), ('--clean',)]:
            report = json.loads(run('norma', 'check', 'project/DepUser.fst', '--json', *mode, expected=status))
            if report.get('config_path') != '/tmp/project/Example.fst.config.json':
                raise RuntimeError(report)
    run('norma', 'stop')
    run('mkdir', 'project/other')
    run('tee', 'project/other/Dep.fst', data=b'module Dep\nlet value : int = 1\n')
    for first, last, status in [('lib', 'other', 0), ('other', 'lib', 1)]:
        roots = ['--include', 'project/' + first, '--include', 'project/' + last]
        for mode in [(), ('--clean',)]:
            run('norma', 'check', 'project/DepUser.fst', *roots, *mode, expected=status)
        run('norma', 'stop')
finally:
    subprocess.run(['docker', 'stop', '-t', '1', container], check=True)
