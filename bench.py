import hashlib
import json
import re
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

cli = Path(__file__).resolve().with_name('fstcheck')
original = Path(sys.argv[1]).read_bytes()


def edit(index, change):
    match = re.search(rb'(?ms)^let\s+rule' + str(index).encode() + rb'\b.*?(?=^let\s|\Z)', original)
    if not match or match[0].count(b'else x - 1') != 1:
        raise ValueError(f'Expected one else x - 1 in rule{index}')
    pos = match.start() + match[0].index(b'else x - 1')
    return original[:pos] + b'else x ' + change.encode() + original[pos + len(b'else x - 1'):]


def run(*args):
    start = time.perf_counter_ns()
    p = subprocess.run(args, cwd=work, capture_output=True, timeout=180)
    return p, (time.perf_counter_ns() - start) / 1e6


def emit(**fields):
    print(json.dumps(fields), flush=True)


def sample(label, source, expected=0):
    global pid
    target.write_bytes(source)
    p, wall = run(cli, 'check', target.name, '--json')
    fresh, cold = run('fstar.exe', target.name)
    data = json.loads(p.stdout)
    if pid is None:
        pid = data['worker_pid']
    if (p.returncode != expected or fresh.returncode != expected or
            pid != data['worker_pid'] or data['sha256'] != hashlib.sha256(source).hexdigest()
            or target.read_bytes() != source):
        raise RuntimeError(p, fresh)
    times = dict(cli_ms=wall, worker_ms=data['worker_ms'], fresh_ms=cold)
    emit(label=label, pid=pid, sha256=data['sha256'], exit=expected, **times)
    return times


series = {f'rule{i}': [edit(i, f'- {n}') for n in range(2, 7)] for i in (299, 150, 0)}
series['unchanged'] = [original] * 5
pid = None
with tempfile.TemporaryDirectory() as work:
    target = Path(work, 'Rules.fst')
    target.write_bytes(original)
    started, ms = run(cli, 'start', target.name)
    started.check_returncode()
    try:
        emit(start_ms=ms)
        for label, variants in series.items():
            sample('initial' if pid is None else 'reset', original)
            rows = [sample(label, variant) for variant in variants]
            summary = {}
            for key in rows[0]:
                values = [row[key] for row in rows]
                summary[key] = dict(median=statistics.median(values), low=min(values), high=max(values))
            emit(series=label, summary=summary)
        sample('failure', edit(299, '+ 1'), 1)
        sample('repair', original)
    finally:
        run(cli, 'stop')[0].check_returncode()
