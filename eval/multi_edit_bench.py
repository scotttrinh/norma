#!/usr/bin/env python3
"""Compare fresh strict fstar.exe vs persistent strict norma check over 10 sequential edits."""
import json
import os
from pathlib import Path
import shutil
import statistics
import subprocess
import tempfile
import time

REPO = Path(__file__).resolve().parents[1]
SOURCE = REPO / "fixtures" / "workload" / "Rules.fst"


def make_edits(base_text: str):
    """Return 10 (label, expected_exit, content) sequential snapshots on the last rule."""
    marker = "let rule_300"
    idx = base_text.rfind(marker)
    if idx == -1:
        # Fall back to appending a small tail rule
        prefix = base_text.rstrip() + "\n\n"
        def make(body):
            return prefix + body
        return [
            ("baseline", 0, make("let tail_check (x:nat) : y:nat{y >= x} = x\n")),
            ("valid-1", 0, make("let tail_check (x:nat) : y:nat{y >= x} = x + 1\n")),
            ("broken-1", 1, make("let tail_check (x:nat) : y:nat{y > x} = x\n")),
            ("repair-1", 0, make("let tail_check (x:nat) : y:nat{y > x} = x + 1\n")),
            ("valid-2", 0, make("let tail_check (x:nat) : y:nat{y >= x + 2} = x + 2\n")),
            ("admit-reject", 1, make("let tail_check (x:nat) : y:nat{y > x + 10} = admit ()\n")),
            ("repair-2", 0, make("let tail_check (x:nat) : y:nat{y >= x + 3} = x + 3\n")),
            ("valid-3", 0, make("let tail_check (x:nat) : y:nat{y == x + 4} = x + 4\n")),
            ("broken-2", 1, make("let tail_check (x:nat) : y:nat{y == x + 5} = x + 4\n")),
            ("final", 0, make("let tail_check (x:nat) : y:nat{y == x + 5} = x + 5\n")),
        ]
    prefix = base_text[:idx]
    return [
        ("baseline", 0, base_text),
        ("valid-1", 0, prefix + "let rule_300 (x:nat) : y:nat{y >= x} = x + 301\n"),
        ("broken-1", 1, prefix + "let rule_300 (x:nat) : y:nat{y > x + 500} = x + 300\n"),
        ("repair-1", 0, prefix + "let rule_300 (x:nat) : y:nat{y > x + 300} = x + 301\n"),
        ("valid-2", 0, prefix + "let rule_300 (x:nat) : y:nat{y >= x + 302} = x + 302\n"),
        ("admit-reject", 1, prefix + "let rule_300 (x:nat) : y:nat{y > x + 999} = admit ()\n"),
        ("repair-2", 0, prefix + "let rule_300 (x:nat) : y:nat{y >= x + 303} = x + 303\n"),
        ("valid-3", 0, prefix + "let rule_300 (x:nat) : y:nat{y == x + 304} = x + 304\n"),
        ("broken-2", 1, prefix + "let rule_300 (x:nat) : y:nat{y == x + 305} = x + 304\n"),
        ("final", 0, prefix + "let rule_300 (x:nat) : y:nat{y == x + 305} = x + 305\n"),
    ]


def run_arm(mode: str, work: Path, edits, norma: str, fstar: str):
    env = os.environ.copy()
    env["NO_COLOR"] = "1"
    target = work / "Rules.fst"
    (work / "Bench.fst.config.json").write_text(json.dumps({
        "options": ["--report_assumes", "error"],
        "include_dirs": ["."],
    }))
    if mode == "persistent":
        subprocess.run([norma, "stop"], cwd=work, env=env, capture_output=True)
    steps = []
    worker_pids = set()
    try:
        for label, expected, content in edits:
            target.write_text(content)
            t0 = time.monotonic()
            if mode == "fresh":
                p = subprocess.run(
                    [fstar, "--report_assumes", "error", "--include", ".", "Rules.fst"],
                    cwd=work, env=env, text=True, capture_output=True, timeout=120,
                )
            else:
                p = subprocess.run(
                    [norma, "check", "Rules.fst", "--json"],
                    cwd=work, env=env, text=True, capture_output=True, timeout=120,
                )
            dt_ms = (time.monotonic() - t0) * 1000.0
            step = {
                "label": label,
                "expected_exit": expected,
                "exit_code": p.returncode,
                "wall_ms": round(dt_ms, 2),
            }
            if mode == "persistent":
                data = json.loads(p.stdout)
                step["verdict"] = data.get("verdict")
                step["worker_pid"] = data.get("worker_pid")
                step["worker_ms"] = data.get("worker_ms")
                step["proof_policy"] = data.get("proof_policy")
                if data.get("worker_pid"):
                    worker_pids.add(data["worker_pid"])
                assert data.get("proof_policy") == "report_assumes_error"
            assert p.returncode == expected, f"{mode} {label}: got {p.returncode}, expected {expected}: {p.stdout}{p.stderr}"
            steps.append(step)
    finally:
        if mode == "persistent":
            subprocess.run([norma, "stop"], cwd=work, env=env, capture_output=True)
    warm_ms = [s["wall_ms"] for s in steps[1:]]
    return {
        "mode": mode,
        "total_ms": round(sum(s["wall_ms"] for s in steps), 2),
        "cold_ms": steps[0]["wall_ms"],
        "warm_median_ms": round(statistics.median(warm_ms), 2),
        "warm_mean_ms": round(statistics.mean(warm_ms), 2),
        "unique_worker_pids": len(worker_pids) if mode == "persistent" else None,
        "steps": steps,
    }


def main():
    norma = shutil.which("norma")
    fstar = shutil.which("fstar.exe")
    assert norma and fstar, f"missing norma={norma} or fstar={fstar}"
    edits = make_edits(SOURCE.read_text())
    with tempfile.TemporaryDirectory(prefix="norma-multi-edit-") as tmp:
        base = Path(tmp).resolve()
        fresh_dir, pers_dir = base / "fresh", base / "persistent"
        fresh_dir.mkdir()
        pers_dir.mkdir()
        fresh = run_arm("fresh", fresh_dir, edits, norma, fstar)
        persistent = run_arm("persistent", pers_dir, edits, norma, fstar)
    speedup_total = round(fresh["total_ms"] / persistent["total_ms"], 2)
    speedup_warm = round(fresh["warm_median_ms"] / persistent["warm_median_ms"], 2)
    result = {
        "fixture": "fixtures/workload/Rules.fst",
        "edits": len(edits),
        "fresh": fresh,
        "persistent": persistent,
        "speedup_total_x": speedup_total,
        "speedup_warm_median_x": speedup_warm,
    }
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
