import hashlib
import json
import os
import subprocess
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
cli = os.environ.get('NORMA_CLI', str(root / 'norma'))
source = (root / 'src/check/Fold.fst').read_bytes()
claim = b'observed == s.active.snapshot /\\ not s.failed'
if source.count(claim) != 1:
    raise RuntimeError('Update the mutation for pass_requires_matching_finish_and_snapshot')
broken = source.replace(claim, b'observed == s.active.snapshot /\\ s.failed')

with tempfile.TemporaryDirectory() as project:
    target = Path(project, 'Fold.fst')
    config = root / 'src/check/Norma.fst.config.json'
    Path(project, config.name).write_bytes(config.read_bytes())
    admitted = source + b'\nlet policy_probe : int = admit ()\n'
    pid = None
    try:
        for text, expected in [(source, 0), (broken, 1), (source, 0), (admitted, 1), (source, 0)]:
            target.write_bytes(text)
            for flags in [[], ['--clean']]:
                result = subprocess.run([cli, 'check', target.name, '--json', *flags], cwd=project,
                                        capture_output=True, text=True, timeout=90)
                if result.returncode != expected:
                    raise RuntimeError(result)
                report = json.loads(result.stdout)
                if report['sha256'] != hashlib.sha256(text).hexdigest():
                    raise RuntimeError(report)
                if report['proof_policy'] != 'report_assumes_error':
                    raise RuntimeError(report)
                if text == admitted and 335 not in [d['code'] for d in report['diagnostics']]:
                    raise RuntimeError(report)
                if not flags:
                    pid = pid or report['worker_pid']
                    if not pid or report['worker_pid'] != pid:
                        raise RuntimeError(report)
                print('clean' if flags else f'persistent {pid}', report['verdict'])
    finally:
        subprocess.run([cli, 'stop'], cwd=project, timeout=15, capture_output=True)
