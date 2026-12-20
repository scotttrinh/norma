---
name: norma
description: Use Norma (`norma check`) for fast, trustworthy iterative F*, OCaml consumer, and declared Dune project verification.
---

# Checking F* projects with Norma

Use `norma check` for fast verification feedback between edits instead of invoking `fstar.exe` from scratch every time.

## Iterative F* workflow

Run plain `norma check` after each meaningful edit, from the same working directory:

```sh
norma check File.fst
```

- Norma starts a private F* worker automatically and reuses it across checks on the same target.
- Switching targets, include roots, proof policy, or toolchain/environment **replaces the worker automatically**—do **not** run `norma stop` between targets.
- Prefer plain text output during normal editing (one line on pass, concise diagnostics on failure). Use `--json` only when a script needs structured fields (`proof_policy`, `range`, `sha256`, `worker_pid`).
- Repeat `--include DIR` in the intended order if there is no `*.fst.config.json` (use `--include .` for sibling sources).
- Targets with a matching `.fsti` interface automatically use fresh verification.

## Interpreting exit codes

- **Exit 0**: compiler accepted the reported snapshot. Does not prove freedom from all assumptions (`assume val` may still pass).
- **Exit 1**: conclusive source rejection. Fix the root cause while preserving the intended contract. Never add `admit`, `assume`, axioms, or weaker options.
- **Exit 2**: **inconclusive, never a pass.** Retry on stale snapshots. For environment/config/tool errors, inspect the message and `norma doctor`.

## Before finishing

Run an independent clean check and the project's normal build/tests:

```sh
norma check File.fst --clean
```

If persistent and `--clean` disagree, stop and report the source and diagnostics—do not count the task as verified.

## OCaml consumers and declared Dune projects

Only authorize Dune execution for **trusted** projects (either `--trust-project` for one call or `NORMA_TRUSTED_ROOT="$(pwd -P)"` in a trusted dev shell):

- Single OCaml module/interface: `norma check File.ml --trust-project` (do not pass `--clean`, `--include`, or `--no-start`).
- Whole declared Dune project (requires `norma-project.json`): `norma check --trust-project` (add `--json` for structured stage reporting).

## Nix flake consumption

```nix
inputs.norma.url = "github:scotttrinh/norma";
# Add to devShell packages alongside your F* toolchain:
# inputs.norma.packages.${system}.default
# (or inputs.norma.packages.${system}.fstar for pinned F* 2026.12.06)
```
