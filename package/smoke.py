import json
import subprocess
import sys
from pathlib import Path

source = (Path(__file__).resolve().parents[1] / 'fixtures/Rules.fst').read_bytes()
arch = sys.argv[1]
container = subprocess.check_output(['docker', 'run', '--init', '--rm', '-d', '--network=none',
    '--platform', 'linux/' + arch, '--user', '10001:10001', '-w', '/tmp',
    'fstcheck:local-' + arch, 'sleep', 'infinity'], text=True).strip()


def run(*args, data=None, expected=0):
    p = subprocess.run(['docker', 'exec', '-i', container, *args], input=data,
                       capture_output=True, timeout=120)
    if p.returncode != expected:
        raise RuntimeError(p)
    return p.stdout


try:
    run('sh', '-c', '! command -v ocamlopt && ! command -v make')
    run('fstcheck', 'doctor', '--json')
    pid = None
    for text, status in [(source, 0), (source.replace(b'then cap', b'then x'), 1), (source, 0)]:
        run('tee', 'Rules.fst', data=text)
        result = json.loads(run('fstcheck', 'Rules.fst', '--json', expected=status))
        pid = pid or result['worker_pid']
        if not pid or pid != result['worker_pid'] or (status and 19 not in [d['code'] for d in result['diagnostics']]):
            raise RuntimeError(result)
        print(arch, pid, result['verdict'])
    run('fstcheck', 'Rules.fst', '--clean')
    run('fstcheck', 'stop')
    run('test', '!', '-e', f'/proc/{pid}')
    fold = (Path(__file__).resolve().parents[1] / 'Fold.fst').read_bytes()
    for snapshot, status in [(fold, 0), (fold + b'\nlet package_probe : n:int{n > 0} = 0\n', 1), (fold, 0)]:
        run('tee', 'Fold.fst', data=snapshot)
        run('fstcheck', 'Fold.fst', expected=status)
        run('fstcheck', 'Fold.fst', '--clean', expected=status)
    run('fstcheck', 'stop')
finally:
    subprocess.run(['docker', 'stop', '-t', '1', container], check=True)
