import hashlib
import json
import subprocess
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
examples = root / 'corpus/FStar/examples/algorithms'
files = ['BinarySearch', 'Coincidence', 'GenericSort', 'Huffman', 'IntSort']


def run(*args):
    return subprocess.run(args, cwd=work, text=True, capture_output=True, timeout=90)


for module in files:
    name = module + '.fst'
    original = (examples / name).read_bytes()
    with tempfile.TemporaryDirectory() as work:
        target = Path(work, name)
        target.write_bytes(original)
        cli = root / 'fstcheck'
        run(cli, 'start', name).check_returncode()
        try:
            pid = None
            for suffix, expected in [(b'', 0), (b'', 0), (b'\nlet corpus_probe : x:int{x > 0} = 0\n', 1), (b'\nlet corpus_probe : x:int{x > 0} = 1\n', 0), (b'', 0)]:
                source = original + suffix
                target.write_bytes(source)
                result = run(cli, 'check', name, '--json')
                fresh = run('fstar.exe', name)
                report = json.loads(result.stdout)
                pid = pid or report['worker_pid']
                if (result.returncode != expected or fresh.returncode != expected or
                        not pid or report['worker_pid'] != pid or
                        report['sha256'] != hashlib.sha256(source).hexdigest() or
                        target.read_bytes() != source):
                    raise RuntimeError(name, result, fresh)
                print(name, pid, report['verdict'], flush=True)
        finally:
            run(cli, 'stop').check_returncode()
