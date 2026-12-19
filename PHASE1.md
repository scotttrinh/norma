# Norma Phase 1: handoff and exit criteria

**Status: in progress. Next task: project-level `norma check`.** The implementation through `23f617ce` is on `main`. Its [CI run](https://github.com/scotttrinh/norma/actions/runs/50551681392) passed. This document describes that baseline as of December 2026. Check `jj st` and `jj log` for later work before starting.

Norma gives developers and coding agents fast, trustworthy feedback on F* projects and the native code that consumes their extracted artifacts. File checks should stay cheap enough to run after each edit. A project check should tell the caller exactly what passed, what failed, and what could not be checked. A fast false green blocks release.

## Start here in a fresh checkout

Work from the repository root. Use Nix with flakes enabled. Linux is the reference platform; the development shell also supports Apple Silicon. No preinstalled Norma is required.

```sh
git submodule update --init --depth 1 corpus/FStar
./dev/shell
# Inside the shell:
make
norma doctor
norma config src/check/Fold.fst --json
norma check src/check/Fold.fst --json
norma check src/check/Fold.fst --clean --json
norma stop
norma check src/main.ml --json
make self-check
```

Only enter `./dev/shell` in a trusted checkout. It puts `dev/bin/norma` on PATH and sets `NORMA_TRUSTED_ROOT` to this checkout's canonical root. Dune rules can execute project code. For a single command use `./dev/shell -c norma check src/main.ml`. Plain `nix develop` supplies the tools without granting project trust. The minimal runtime images lack the OCaml development tools.

The launcher runs `make` if `./norma` is missing. Otherwise it uses the last working binary so a broken edit remains diagnosable. **Run `make` to test changes to Norma itself.** Stop the worker before changing the daemon, target, toolchain, include order or verification policy. If bootstrap fails, use `dune build @check` and `make` directly. `make clean` removes the last working binary.

Expected results: `doctor` passes, `Fold.fst` reports `verified` with `proof_policy: report_assumes_error`, and `main.ml` reports `accepted` with `scope: module`. `make self-check` checks the F* and OCaml sources under `src/` and `src/check/`. It is a repository-specific Make recipe, not a general project checker.

## Next task: implement project-level checking

**Reproduce the gap:** `norma check --json` currently prints usage and exits 2. `src/main.ml` requires a file. Do not change the meaning or cost of `norma check FILE` to fix this.

1. **Start with a failing public CLI test.** Create a temporary trusted Dune project with an F* module, an extraction rule and an OCaml consumer. Use `tests/extraction.py` for the proven cross-language mutation and `tests/test_native.py` for trust and diagnostic examples. Add the test to `make test`. Do not mutate the user's checkout to simulate a failure.
2. **Define the first supported project contract.** Use Norma itself as the reference. Identify the project root, verification targets, policy and native consumers before claiming coverage. Existing `*.fst.config.json` files describe compiler settings, not a list of required targets. An include tree is not a build plan. Decide how a project declares coverage before adding a new config format. Prefer existing Dune rules where they are sufficient. Document unsupported layouts.
3. **Implement the no-file path.** Check trust before invoking Dune, including discovery. Use argv, bounded subprocesses and the existing checker adapters. Do not assume `@check` verifies every `.fst`, links an executable or runs tests. Never return success for an empty, unknown or incomplete scope. Do not silently skip a required stage.
4. **Report useful results.** Support text and `--json`. Report project root, actual scope, stages, checked targets, effective policy, diagnostics with original source locations, and any skipped or inconclusive work. Exit 0 only if every required check accepts; 1 for a conclusive source rejection; 2 for invalid arguments, missing trust, tool failures, stale inputs or unresolved coverage. Specify how mixed failures are reported.
5. **Prove it end to end.** Exercise the cases below, run the regression commands, update help and docs, and add a project check to CI. Keep `make`, `make self-check` and fresh verification as independent controls while developing the new command.

### Acceptance cases for this task

- [ ] In the trusted Norma checkout, `norma check` and `norma check --json` cover the declared F* and OCaml targets. Cross-check against `make self-check`, `dune build @check` and a clean build. No hardcoded Norma paths in the general command.
- [ ] A broken F* proof identifies the verification stage and source range. An `admit` in a strict target is rejected. Restore it and pass.
- [ ] Change `Fold.reuse_manifest` so F* still verifies but an OCaml caller no longer typechecks. Locate the caller under `src/check/`, not a generated copy. Repair the callers and pass without launching F* again for unchanged inputs.
- [ ] Test an untrusted checkout, a missing tool, no declared targets, an unsupported configuration and a mid-check edit. None may report success. A project that requires trust must not run build rules before authorization.
- [ ] Existing F* file checks still reuse one worker and do not trigger a native build. An OCaml module check still works when an unrelated module is broken.

## What already works and where to change it

| Area | Implementation and contract |
|---|---|
| CLI and configuration | `src/main.ml` dispatches commands. `src/config.ml` discovers and parses the nearest `*.fst.config.json`. `src/check/check.ml` applies checker policy. `norma config FILE --json` explains requested and effective settings without starting F* or a worker. `doctor` probes the installed environment. |
| Incremental F* | `src/check/check.ml` owns Unix sockets, subprocesses, JSON and snapshots. One worker per working-directory service, one active target, serialized checks, automatic startup and ten-minute default idle expiry. `start`, `status`, `stop` and `check FILE --no-start` remain available. |
| Verified decisions | `src/check/Fold.fst` is verified and extracted. Failure stays sticky. A matching finish triggers a reread, not a pass. Success requires the active request and matching source. Reuse requires equal dependency manifests. These proofs assume faithful decoding, snapshot capture, worker isolation and execution of requested actions by the adapter. |
| Dependencies and clean checks | `src/check/project.ml` stages private copies of ordered roots, hierarchical `.fst`/`.fsti` files and `fstar.include`. `src/check/clean.ml` runs fresh verification independently. Revalidate all roots together. Changes anywhere in the captured trees invalidate reuse. Never copy project `.checked` files into snapshots. |
| OCaml consumers | `src/check/ocaml_check.ml` resolves `.ml`/`.mli` ownership through Dune and builds the exact `.cmt`/`.cmti`. Requires `--trust-project` or an exact trusted root. Checks source identity, not a snapshot of the entire Dune graph. `--clean`, `--include` and `--no-start` are F*-only. |
| Build and self-hosting | `src/check/dune` verifies with `--report_assumes error` before extraction. `src/dune` builds consumers; root `dune` promotes `./norma`. Generated artifacts stay under `_build/`. OCaml-only edits and caller repairs must launch **zero** F* processes. The old Make-only behavior is historical. |

### Correctness constraints to preserve

- Exit 2 is never a pass. Check the exact bytes sent to F*, then reread before reporting. Return retryable stale results on detected changes. Never retry an ambiguously sent request. Discard a worker on timeout, EOF, malformed protocol or desynchronization. A `full-buffer-finished` event alone proves nothing.
- Pin the [F* corpus](https://github.com/FStarLang/FStar/tree/0d8280a1334fbb451565ec9936b718e430631d51) to the compiler revision, currently `v2026.12.06`. Never run a compiler named by an untrusted project config. The only supported nonempty editor option list is `["--report_assumes", "error"]`. Explicit `--include` overrides roots, not a supported strict policy. Strict and default workers are not interchangeable. Error 335 catches `admit` and `--lax`, but this compiler still accepts some `assume val` declarations. Do not claim assumption-free verification.
- Preserve include order. Later roots can shadow earlier implementations. A consumer can use an interface without validating its implementation. Targets with a matching interface use fresh verification because the pinned IDE disagreed with fresh F* on upstream `LeftistHeap`. Preserve that fallback until there is evidence it is safe to remove.
- File checks do not establish project validity. `--clean` starts a new F* process, not a clean build of the whole project. Never weaken contracts, add admits, or turn a tool failure into source acceptance to make a test pass.

## Validation checklist

Run these from the development shell. After each meaningful edit, check the changed file with `norma check FILE`. Use `make` before testing new CLI behavior. Run builds that write `_build/` or `./norma` sequentially; a concurrent `make clean` can invalidate a running test.

```sh
make self-check
make test
make extraction-bench SAMPLES=1 > /tmp/norma-extraction.json
python3 tests/dev_shell.py
python3 tests/dogfood.py
python3 tests/corpus.py
python3 tests/project_corpus.py
make gate
python3 bench.py fixtures/workload/Rules.fst > /tmp/norma-benchmark.jsonl
```

`make test` runs proof/build and CLI regressions. The other commands cover bootstrap recovery, cross-language failure and repair, the pinned upstream projects and the longer correctness gate. `make gate` compares 1,000 seeded sequences, five snapshots each, using persistent and fresh checks. Five sequences use upstream modules and 995 use generated examples. This is **not** a multi-file differential gate. Any unexplained disagreement blocks release. Replay a saved case with `python3 tests/gate.py --replay gate-artifacts/CASE`.

The 300-rule benchmark checks 26 snapshots against fresh F*. Keep warm last-rule median below 100 ms on the reference Linux arm64 machine; correctness takes priority. Do not assume similar gains for early edits or enforce local timing thresholds on hosted runners. See [measurements](SETUP.md), [gate details](docs/gate.md), [extraction measurements](docs/extraction.md) and [CI](.github/workflows/ci.yml) for supporting evidence.

## Remaining Phase 1 work after project checking

### Reliability

- [ ] Detect incompatible changes to the compiler, solver, flags and library environment across sessions. Today the service assumes a stable installation; restart it after changes. Define the supported configuration contract and fail closed outside it.
- [ ] Extend seeded comparisons to multi-file edits, interface changes, root reordering, shadowing and policy changes. Compare against independent project builds, not only two Norma modes. Save reproducible failures.
- [ ] Measure cold and warm project-level latency and memory. Keep conservative whole-tree invalidation unless a compiler-derived dependency closure can be shown equally safe.

### Agent evaluation

- [ ] Pair fresh-only and persistent runs with the same model, repository, tasks, prompts and budget. Include refinement implementation, proof repair, lemma introduction, refactoring, stronger contracts and interfaces.
- [ ] Publish reproducible task definitions and results in the repository. Report completion, wall time, verification wait, attempts, tokens, invalid intermediate states and proof escapes. Require independent clean verification and contract review for every counted success.

### Deferred unless a concrete project needs it

Generic task execution, Python checking, language plugins, LSP integration, watchers, custom solver caches, speculative invalidation and worker pools are not Phase 1 requirements. Let Dune and native build tools own their graphs. Do not expand into a general polyglot task runner.

## Phase 1 exit criteria

Phase 1 is complete when the project-level acceptance cases pass on Norma and a representative upstream project, the reliability checks have no unexplained disagreements, and the paired agent evaluation is reproducible. Record the supported scope and limitations with the results. Until then, treat Norma as fast feedback alongside the project's independent verification process.
