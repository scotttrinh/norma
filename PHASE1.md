# Phase 1: norma for coding agents

An agent saves a standalone F* file, runs `norma check File.fst` in a new shell, and gets a trustworthy answer about those bytes. No editor, startup command or protocol knowledge required. Before finishing it runs `norma check File.fst --clean` and the project's normal verification command.

The baseline on the supplied 300-rule Rules.fst was 21.2 ms median through CLI exit for rule299, 861.1 ms for rule150 and 1721.3 ms for rule0 on Linux arm64. Keep the warm last-rule median below 100 ms on that machine. Correctness takes priority. Don't promise speedups for early edits.

## 1. Daily-driver CLI

Build and test one behavior at a time. Keep explicit `start`, `check FILE --no-start --json`, `status` and `stop` for scripts. `norma check` is the default for agents.

- [x] `norma check FILE [--json]` checks first, starting a worker only when the service is absent. Concurrent cold clients converge on one worker. Never retry a request after an ambiguous send. Reject a different target. Recover from a dead worker on the next request.
- [x] `norma check FILE --clean [--json]` verifies independently with a fresh non-IDE compiler, even without a service. Check identical bytes, confirm the disk snapshot before returning and leave any warm worker untouched. Do not interpret compiler startup failure or timeout as proof failure.
- [x] Print one short success line or located diagnostics with error code, obligation and context. Keep full structured diagnostics in JSON. Exit 0 for accepted, 1 for rejected, 2 for inconclusive. No stale success.
- [x] Reap idle workers after ten minutes by default. Make the timeout configurable. Never expire an active check. `doctor` reports toolchain, solver, protocol and runtime problems with actionable messages.
- [x] Package a native CLI for Linux arm64 and x86_64 with pinned runtime requirements. Smoke test each in a clean sandbox without build tools. Check that separate shell commands retain the same PID. Document a persistent-process fallback for sandboxes that kill background children.
- [x] Ship concise agent instructions. Dogfood changes to Fold.fst with the installed CLI, then run clean verification and the full test suite. Record wall time and memory on the supplied fixture.

Start differential testing here. The first build slice covers automatic startup, readable output, independent clean checks and a public edit-sequence test. It does not require a new daemon protocol.

## 2. Correctness gate

Use [FStarLang/FStar](https://github.com/FStarLang/FStar/tree/0d8280a1334fbb451565ec9936b718e430631d51) as the reference corpus. Pin `corpus/FStar` to the compiler revision, currently `v2026.12.06`. Initialize with `git submodule update --init --depth 1 corpus/FStar`, build with `make`, then run `python3 tests/corpus.py` in Linux. For bind-mounted containers initialize on the host.

The first cohort is BinarySearch, Coincidence, GenericSort, Huffman and IntSort from `examples/algorithms`. Test temporary copies only. Compare original, unchanged, appended false refinement, repaired refinement and undo with fresh F* while retaining one worker per file. This is a smoke test, not coverage of upstream's build. Keep expected failures, project-dependent modules and option-sensitive examples separate from standalone positive cases.


- [x] Compare persistent and clean verdicts over seeded sequences of body, refinement, signature, deletion, rename, reorder, syntax, undo and redo edits. Save the seed, snapshots, versions and transcript for every disagreement. Include real standalone modules as well as generated examples.
- [x] Exercise races, stale reads, concurrent startup, crashes, malformed events, timeouts and resource limits. Keep the F* proofs for failure persistence and request/snapshot matching. Keep reuse and verdict decisions in F*, with Unix and JSON at the trusted boundary.
- [x] Distinguish compiler acceptance from policy compliance. Test admits, assumptions and changed verification options. Never claim assumption-free proofs from compiler exit status alone.

Run [the correctness gate](docs/gate.md) with `make gate`. Any false green blocks release. Keep the 300-rule benchmark paired with fresh F* on every measured snapshot.

Local result on Linux arm64, F* 2026.12.06, seed 12, six jobs: 1,000 sequences passed with zero disagreements across 5,000 paired snapshots. The five upstream modules contributed one sequence each. The other 995 used generated modules. Each sequence tested one change followed by undo, redo and undo. This does not cover arbitrary histories or project dependencies.

All 26 [benchmark samples](docs/gate-benchmark.jsonl) agreed with fresh verification. End-to-end medians were 24.3 ms at rule299, 1017.8 ms at rule150, 1724.2 ms at rule0 and 15.8 ms unchanged.

## 3. Real projects

- [x] Choose a representative project. The pinned F* examples use `mk/test.mk`, `--dep full` and per-module checked files. Test `InsertionSort` with `IntSort`, and `LeftistHeap` against its own interface.
- [ ] Pin compiler, flags, include paths, library environment and interfaces. Obtain dependency information from F* where possible.

The checker discovers the nearest `*.fst.config.json` or accepts ordered `--include DIR` overrides. See [discovery and restrictions](README.md#project-configuration-discovery). Stage the tree of `.fst`, `.fsti` and `fstar.include` files, never caller-supplied checked files. Treat every source in that tree as relevant. This can cost an extra restart but handles added files and name resolution changes without trusting an incomplete import scan. `examples/Cfg.fst.config.json` names an in-tree compiler and `src/fstar.include` lists many directories. Do not silently run a project-supplied executable or assume this slice reproduces those configurations.

Run `python3 tests/project_corpus.py` after building. It copies the selected sources and their upstream Makefile into temporary directories, runs the upstream `make verify` with a fresh cache, and compares direct F*, Norma clean and default checks. Renaming `sorted_smaller` in `IntSort` must break `InsertionSort` with error 72. Requiring `singleton` to return an empty list must break `LeftistHeap` with error 19. With the original `LeftistHeap.fsti`, F* 2026.12.06 accepted the fresh build but `--ide` reported spurious error 19 in the interface itself. Targets with their own interface therefore need independent verification.

The upstream `tests/incl/hierarchical.pos` and `.neg` cases check path-derived module names. Verify that `A/B/C.fst` supplies `A.B.C` but not `C`, and that a stale `A.B.C.fst.checked` cannot hide a source edit.

- [x] Invalidate conservatively on relevant changes. When identity cannot be established, use a supported clean build or return inconclusive. Test dependency edits and `.fsti` changes against the project build.

Done when the representative project works without weakening its build policy. Keep one worker until memory measurements justify a bounded pool. No LSP, watcher, custom solver cache or speculative invalidation.

## Priorities for the rest of Phase 1

Norma understands F* development and the code that consumes its artifacts. It does not need a generic language plugin system, a Python checker or a replacement for the project's build graph. Reuse discovery, process execution and diagnostics where needed. Let each toolchain own its semantics.

### 3a. Finish F* discovery and verification policy

- [x] Discover the nearest editor config and snapshot hierarchical sources and `fstar.include` under one root. Reject ambiguity, unsafe paths and unsupported settings.
- [x] Start with Norma's `make verify` policy: support exactly `--report_assumes error` in editor config. Compare warm and clean checks with direct F*, expose the effective policy, and prevent reuse across policy changes. Test `admit`, permissive directives and recovery. This flag alone does not rule out every assumption.
- [x] Explain requested and effective settings with `norma config FILE` without launching a verifier. Never execute a compiler selected by an untrusted config.
- [x] Resolve ordered include roots for checks. Preserve root order in worker identity and compare against direct F* using `examples/dsls/DSL.fst.config.json`. With F* 2026.12.06, the last of two `--include` roots won for competing `Dep.fst` files. When one root supplied `Dep.fsti` and the other `Dep.fst`, a consumer used the interface in both orders. The project tests exercise both cases and move `STLC.Core` between roots before breaking and restoring the import. A successful consumer check does not validate the implementation against the interface.

### 4. Understand extraction before changing the build

- [x] Trace Norma's `.fst` → checked module → extracted OCaml → native consumer pipeline. Measure clean builds, no-op rebuilds and F*-only and OCaml-only edits. Record which commands rerun.
- [x] Demonstrate an F* signature change that verifies but breaks an OCaml caller. Keep it as a regression for the native build. Keep generated code out of source control.

Run `make extraction-bench` for the [build graph, regression and baseline](docs/extraction.md). OCaml-only edits rerun both F* commands but produce no new query-stat lines with a warm checked cache.

### 5. Use Dune for native F* development

- [x] Model verification, extraction and compilation as Dune rules. Compare with the baseline before replacing Makefile internals. Preserve proof flags and the existing CI and packaging entry points.
- [x] Check OCaml consumers in F* projects via Dune. Prove that an OCaml-only edit does not rerun F* and an extracted interface change rebuilds its consumers. Keep `norma check File.fst` fast and independent of a native rebuild.

### 6. Check a project end to end

- [ ] Make `norma check` without a file verify configured F* targets and typecheck their native consumers. Report the failing stage, source location and actual scope. Distinguish rejection from tool failure. Running project build rules requires trust in the project.
- [x] Dogfood on Norma: break a caller with a verified F* edit, locate the OCaml error, repair it, and pass without replaying unchanged proofs. Keep a clean bootstrap path that does not require an existing Norma binary. `make extraction-bench SAMPLES=1` checks the cross-language repair; `make self-check` checks the checkout's own sources, and `python3 tests/dev_shell.py` exercises bootstrap and failed-build recovery. The repo-specific Make target does not replace general project discovery for `norma check` without a file.

### 7. Delegate external tasks only when needed

- [ ] When a real project requires it, invoke an explicitly configured task by argv with bounded execution and clear status. Leave Python tests, Nix checks and other external tools to their native runners. Do not infer language support or execute discovered tasks automatically.

## 8. Agent evaluation

- [ ] Pair fresh-only and persistent runs with the same model, repository, prompts and budget. Cover implementing refinements, repairing proofs, introducing lemmas, refactoring, strengthening contracts and implementing interfaces.
- [ ] Report completion rate, wall time, verification wait, attempts, tokens, invalid intermediate states and proof escapes. Require independent clean project verification and contract review for every counted success.

Done when the paired results and task definitions are reproducible. Faster checks alone do not establish better agent outcomes.

## Decisions to revisit

No decision blocks the first slice. The first packaging target is a persistent Linux container, tested offline on arm64 and emulated amd64. The only supported editor flag is `--report_assumes error`. The upstream compiler configuration selects a stage-specific executable and enables `--lax`; do not inherit these automatically. Keep all builds local until publication is explicitly requested.
