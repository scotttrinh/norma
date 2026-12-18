import json
from pathlib import Path
import subprocess
import tempfile

root = Path(__file__).resolve().parent
source = (root / 'fixtures/Rules.fst').read_bytes()
with tempfile.TemporaryDirectory() as project:
    def cli(*args):
        return subprocess.run([root / 'fstcheck', *args], cwd=project, stdout=subprocess.PIPE, text=True, timeout=60)

    target = Path(project, 'Rules.fst')
    target.write_bytes(source)
    cli('start', target.name).check_returncode()
    try:
        pid = None
        for text, expected in [(source, 0), (source.replace(b'then cap', b'then x'), 1), (source, 0)]:
            target.write_bytes(text)
            result = cli('check', target.name, '--json')
            print(result.stdout, end='')
            report = json.loads(result.stdout)
            pid = pid or report['worker_pid']
            if report['worker_pid'] != pid or result.returncode != expected:
                raise SystemExit('Unexpected worker change or verdict')
    finally:
        cli('stop').check_returncode()
