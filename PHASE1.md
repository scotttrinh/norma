# Norma Phase 1: handoff and exit criteria

**Status: Phase 1 in progress; Milestone 4 evaluation and release evidence remain open.** Project-level checking, environment fingerprinting, a multi-file gate and project benchmarks have been implemented. This document describes the checkout as of December 2026; check the working-tree status and history for later work. Implementation and test coverage are not themselves evidence that the Phase 1 exit criteria have passed.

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

## Project-level checking: implemented scope and evidence still needed

`norma check` without a file finds the nearest `dune-project` and requires a trusted project and a version 1 `norma-project.json`. The manifest declares nonempty verification and native Dune targets and the project inputs to snapshot. Norma builds verification targets first, then native targets, reports both stages and rereads declared inputs; changed inputs are inconclusive. A verification failure skips the native stage. Exit 0 means the declared targets were accepted, 1 a recognized source rejection, and 2 an error or stale check.

The manifest is a **trusted declaration**, not an independently discovered build plan: the project owner must include all relevant inputs and ensure Dune rules actually enforce the stated `report_assumes_error` policy and produce the intended artifacts. Norma cannot establish that an omitted target or external dependency was checked. A declared native executable can link, but the project check does not automatically run tests; `dune build @check` also does not imply verification or linking. Unsupported layouts, missing trust, tools or declarations must not become successes. Continue using independent project builds and policy review.

Norma's [manifest](norma-project.json) declares `Fold.fst` and its checked target, `src/main.exe`, and the listed input trees. The public CLI regression tests in [tests/test_project_check.py](tests/test_project_check.py), [tests/test_project_check_race.py](tests/test_project_check_race.py) and [tests/test_project_check_norma.py](tests/test_project_check_norma.py) exercise the contract, including temporary-project proof and extracted-caller failures and repair. These tests are in `make test`; their presence is not a substitute for recording a successful run. CI is configured to run a project check, but a workflow definition alone does not confirm the current revision passed on Linux.

For the remaining acceptance evidence, compare text and JSON project checks against `make self-check`, `dune build @check` and a clean build; run the failure, repair, trust, stale-input and file-check regressions. Confirm a representative upstream project using its own independent build as well. The pinned upstream projects tested here are non-Dune layouts and are covered by multi-root **file** checking, not no-file Dune mode. [tests/project_corpus.py](tests/project_corpus.py) compares selected upstream examples with direct F* and, where applicable, their Make-based builds; it does not establish whole-project coverage.

## What already works and where to change it

| Area | Implementation and contract |
|---|---|
| CLI and configuration | `src/main.ml` dispatches commands. `src/config.ml` discovers and parses the nearest `*.fst.config.json`. `src/check/check.ml` applies checker policy. `norma config FILE --json` explains requested and effective settings without starting F* or a worker. `doctor` probes the installed environment. |
| Incremental F* | `src/check/check.ml` owns Unix sockets, subprocesses, JSON and snapshots. One worker per working-directory service, one active target, serialized checks, automatic startup and ten-minute default idle expiry. `start`, `status`, `stop` and `check FILE --no-start` remain available. |
| Verified decisions | `src/check/Fold.fst` is verified and extracted. Failure stays sticky. A matching finish triggers a reread, not a pass. Success requires the active request and matching source. Reuse requires equal dependency manifests. These proofs assume faithful decoding, snapshot capture, worker isolation and execution of requested actions by the adapter. |
| Dependencies and clean checks | `src/check/project.ml` stages private copies of ordered roots, hierarchical `.fst`/`.fsti` files and `fstar.include`. `src/check/clean.ml` runs fresh verification independently. Revalidate all roots together. Changes anywhere in the captured trees invalidate reuse. Never copy project `.checked` files into snapshots. |
| OCaml consumers | `src/check/ocaml_check.ml` resolves `.ml`/`.mli` ownership through Dune and builds the exact `.cmt`/`.cmti`. Requires `--trust-project` or an exact trusted root. Checks source identity, not a snapshot of the entire Dune graph. `--clean`, `--include` and `--no-start` are F*-only. |
| Declared project | `src/check/project_check.ml` snapshots manifest inputs and invokes Dune for the declared verification and native stages. Scope and policy depend on the trusted manifest and build rules, not automatic whole-project discovery. |
| Session environment | `src/check/check.ml` fingerprints the compiler and solver identities and selected environment variables and rejects mismatches. It does not snapshot the contents of every external library or prove the toolchain immutable; maintain a stable installation and restart after changes. |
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
make multi-file-gate
python3 tests/project_bench.py --samples 3
python3 bench.py fixtures/workload/Rules.fst > /tmp/norma-benchmark.jsonl
```

`make test` runs proof/build and CLI regressions. The other commands cover bootstrap recovery, cross-language failure and repair, pinned upstream examples and correctness gates. `make gate` compares 1,000 seeded sequences, five snapshots each, using persistent and fresh checks: five upstream modules and 995 generated examples. `make multi-file-gate` separately compares persistent file checks with fresh direct F* processes across multi-file edits, interfaces, root ordering and policy changes; it does not test Dune project mode. Any unexplained disagreement blocks release. Replay saved cases using the corresponding script as described in [gate details](docs/gate.md).

The recorded December 2026 macOS Apple Silicon multi-file run had 24 sequences and no failures or disagreements; [project measurements](docs/project-check.md) report three macOS samples. In a current macOS run, `tests/corpus.py` passed 25 checks across five files. The initial `tests/project_corpus.py` run had five passes and two failures on `/tmp` versus `/private/tmp` string comparisons before verification. A rerun with `./dev/shell -c env TMPDIR=/private/tmp python3 tests/project_corpus.py` passed all seven tests in 24.554 seconds. The rerun does not fix the original path sensitivity. These are local observations, not Linux confirmation or general performance guarantees.

In the current macOS validation, `./dev/shell -c make self-check` passed. A targeted project-check run, `./dev/shell -c sh -c 'python3 tests/test_project_check.py && python3 tests/test_project_check_race.py && python3 tests/test_project_check_norma.py'`, passed 41, 2 and 2 tests respectively in 17.4 seconds. This supplies project-check regression evidence but does not establish full-suite or Linux success.

`./dev/shell -c make test` failed in `tests/test_project.py`: 22 tests ran with two failures and one error. The reported causes were a case-insensitive filesystem collision, a following hardlink subcase that lost `Dep.fst`, and a `/tmp` versus `/private/tmp` diagnostic-path comparison. The suite stopped there; later recipes were not completed as part of that run.

CI is configured on `ubuntu-24.04` to run both gates and corpus scripts; run [`50650220950`](https://github.com/scotttrinh/norma/actions/runs/50650220950) (`dd77213c`) passed all steps in 18m12s. Linux remains the reference platform. Apple Silicon is supported by the Nix shell, and macOS results should still be identified separately from Linux CI.

The 300-rule benchmark checks 26 snapshots against fresh F*. Keep warm last-rule median below 100 ms on the reference Linux arm64 machine; correctness takes priority. Do not assume similar gains for early edits or enforce local timing thresholds on hosted runners. See [measurements](SETUP.md), [extraction measurements](docs/extraction.md) and [CI](.github/workflows/ci.yml) for evidence and configuration.

## Milestone implementation and remaining validation

Checked items describe work present in the checkout or a specific recorded observation, not Phase 1 completion.

### Project checking and reliability

- [x] Implement declared Dune project checks with trust, stages and input-change detection; add public CLI regression cases ([implementation](src/check/project_check.ml), [tests](tests/test_project_check_norma.py)). The three targeted project-check suites passed on macOS as recorded above.
- [x] Implement session fingerprinting and mismatch regression cases for selected compiler, solver and environment changes ([implementation](src/check/check.ml), [tests](tests/test_env_fingerprint.py)).
- [x] Implement the multi-file differential gate and record a 24-sequence macOS run ([gate details](docs/gate.md)). It compares file checks with fresh F*, not Dune project checks.
- [x] Run `make self-check` on macOS.
- [x] Run the upstream file-check corpus on macOS; the project-corpus rerun passed with canonical `TMPDIR`, as detailed above.
- [x] Measure cold, warm unchanged and warm OCaml-edit project checks on macOS ([results](docs/project-check.md)).
- [x] Resolve the macOS test filesystem and diagnostic-path failures, including the original project-corpus path sensitivity, and rerun the full `make test` suite (`5dcfae18`: 221 tests, 14 skipped, 0 failures; `tests/project_corpus.py`: 7/7 without `TMPDIR` override).
- [x] Confirm a successful Linux CI run for the relevant revision: [`50650220950`](https://github.com/scotttrinh/norma/actions/runs/50650220950) on `dd77213c` passed all steps on `ubuntu-24.04` in 18m12s, and [`50655008869`](https://github.com/scotttrinh/norma/actions/runs/50655008869) on `2cf651a5` (Milestone 7 auto-replace and concise output) passed in 12m45s.
- [ ] Validate the fingerprint contract for supported compiler, solver, flags and libraries. It does not detect all in-place external library changes; restart the worker after toolchain changes and keep the installation stable.
- [ ] Expand the bounded multi-file comparisons and compare project-mode results against independent project builds. Save reproducible failures and confirm the relevant Linux CI run.
- [ ] Extend project-level latency and memory measurements to the reference Linux platform. Keep conservative whole-tree invalidation unless a compiler-derived dependency closure can be shown equally safe.

### Agent evaluation

- [x] Publish task definitions and fixtures covering refinement implementation, proof repair, lemma introduction, refactoring, stronger contracts and interfaces, plus a paired-manifest scorer and instructions ([tasks](eval/tasks.json), [instructions](docs/agent-eval.md), [scorer](eval/score.py)). `./dev/shell -c python3 tests/test_eval_harness.py` passed seven tests. The scorer consumes reported attestations; it does not itself run verification or review contracts.
- [x] Run paired fresh-only and persistent evaluations with the same model, repository, tasks, prompts and budget; publish completion, wall time, verification wait, attempts, tokens, invalid intermediate states and proof escapes. Require independent clean verification and contract review for every counted success.
  - **Run 1 (`openai/gpt-6.1-terra`, `f9f4f90b`, old UX, 50k cap)** — [manifests](eval/results/run1-terra-f9f4f90b/): fresh 6/6 (96.9 s wall, 19.6 s verify wait, 190,098 tok); persistent 2/6 within 50k cap (6/6 contract-approved, 140.1 s wall, 31.8 s verify wait, 310,039 tok, 0 escapes). Manual `norma stop` + `--json` added orchestration overhead on 1-edit tasks.
  - **Run 2 (`openai/gpt-6-luna`, `2cf651a5`, Milestone 7 UX, 150k cap)** — [manifests](eval/results/run2-luna-2cf651a5/): fresh 6/6 (91.3 s wall, 23.6 s verify wait, 267,762 tok); persistent 6/6 (133.0 s wall, 25.2 s verify wait, 345,081 tok, 0 escapes, 0 `norma stop` or `--json` calls). Verify-wait overhead dropped to +6.6% (faster on 3/6 tasks; cheaper on tokens for `contract`).
  - **Multi-edit iterative benchmark (`fixtures/workload/Rules.fst`, 10 sequential strict edits)** — [script](eval/multi_edit_bench.py), [results](eval/results/multi-edit-rules.json): fresh 15,592.7 ms total (1,542.6 ms warm median) vs persistent 2,052.5 ms total (42.8 ms warm median, 1 worker PID) — **7.6× total / 36.0× warm median speedup**, 10/10 verdict match including `admit ()` rejection.
  - **10-trial paired agentic multi-edit eval (`fixtures/workload/Rules.fst`, 6 sequential strict steps, `openai/gpt-6-luna` medium)** — [results](eval/results/agentic-10t-rules.json): 10/10 pass in both arms (0 escapes); inner verify median 9.39 s fresh (1,564.5 ms warm median) vs 2.06 s persistent (93.0 ms warm median, **4.57× total / 16.8× warm median speedup**); outer verify wait 17.08 s vs 9.86 s (**1.73× faster**); median wall time 48.82 s vs 47.03 s (−3.7%); median tool calls 18.0 vs 17.5; median tokens 156,493 vs 172,032 (+9.9%).

### Deferred unless a concrete project needs it

Generic task execution, Python checking, language plugins, LSP integration, watchers, custom solver caches, speculative invalidation and worker pools are not Phase 1 requirements. Let Dune and native build tools own their graphs. Do not expand into a general polyglot task runner.

## Phase 1 exit criteria

Phase 1 is complete when the project-level acceptance cases pass on Norma and a representative upstream project, the reliability checks have no unexplained disagreements, and the paired agent evaluation is reproducible. Record the supported scope and limitations with the results. Until then, treat Norma as fast feedback alongside the project's independent verification process.
