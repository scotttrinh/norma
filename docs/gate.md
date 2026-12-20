# Differential correctness gate

Use the Linux development environment from [SETUP.md](../SETUP.md). Initialize the pinned corpus on the host. `make gate` builds Norma if needed, then runs seed 12 with two concurrent sequences by default. CI runs this target and retains failure artifacts for seven days.

```sh
git submodule update --init --depth 1 corpus/FStar
make gate
```

For a shorter run covering every mutation category and all five upstream examples, run `python3 tests/gate.py --seed 12 --count 13 --jobs 2` after `make`. `make test` exercises the harness itself, including forced disagreements and replay.

`--seed` and `--count` select a reproducible sequence set; `--jobs` bounds concurrent sequences (1–64; default 1). Choose a limit appropriate for available compiler and solver resources. Each sequence uses its own temporary project and one warm worker. It checks each snapshot through public `norma check --json` and `norma check --clean --json`, comparing verdict and exit status, source digest, and worker PID. Inconclusive results, mismatched exits/verdicts/digests, worker changes and failed baseline checks fail the gate. Initial and undo snapshots must verify; generated edits have known expected outcomes. Upstream mutation outcomes are compared but not presumed. The gate exits nonzero on failures.

Case 0 is generated; cases 1–5 use temporary copies of BinarySearch, Coincidence, GenericSort, Huffman and IntSort, mutating actual upstream declarations. Subsequent cases are distinct generated modules with varied declaration order, expressions and values. Their short sequences cover body, refinement, signature, deletion, rename, reorder and syntax mutations, with undo and redo. The five upstream cases are included once per run, not a substitute for upstream's build or full project verification. Compiler acceptance alone does not establish assumption-free proofs or policy compliance.

On failure, `--artifacts` receives a unique directory containing all planned snapshots and `manifest.json`: seed, case index, expected exits, hashes, CLI/compiler identification, environment settings, reasons and CLI transcripts (arguments, working directory, stdout, stderr and exit status). Snapshots and transcripts can contain source code; protect the artifact directory accordingly. The expected corpus revision in metadata is a reference, not an independently verified checkout revision; verify the corpus checkout separately on the host.

Replay the saved bytes in a new temporary project with the current tools:

```sh
python3 tests/gate.py --replay gate-artifacts/CASE
```

Replay verifies snapshot hashes and rejects unsafe filenames, labels and paths before execution. It retains the saved expected exits and records a new artifact if the problem recurs. It does not restore the old toolchain or environment; compare the recorded metadata when investigating a non-reproduction. `--cli PATH` can select a different public CLI binary for investigation.

## Multi-file differential gate

`make multi-file-gate` runs 24 sequences with seed 12 and `GATE_JOBS=2` by default. Override with `python3 tests/multi_file_gate.py --seed 12 --count 24 --jobs 2`; use `--artifacts` to change the output directory. CI runs the bounded target, while `make test` runs the fast harness tests. A local Apple Silicon macOS run (December 2026, F* 2026.12.06) completed 24 sequences with zero failures or disagreements.

Each three-snapshot sequence has two dependency implementations in ordered include roots and a consumer. The four families exercise simultaneous dependency/consumer edits, interface edits, root reordering with shadowing, and changes between `not_checked` and `report_assumes_error`, including undo. The edited consumer requires a negative value that the original dependency's `nat` type cannot satisfy, so reusing that stale dependency changes the verdict. The strict policy rejects an `admit`; the default policy does not claim assumption-freedom. Known expected results guard against both sides agreeing incorrectly. Seeds change the dependency value; cases cycle through all four families.

For each snapshot, the gate creates a fresh source tree and runs direct `fstar.exe` processes without checked-module caches. It compares their verdicts with Norma's persistent checks, exit statuses, policy and source digests. Each dependency implementation is checked independently with its own single include root because Norma rejects an ambiguous duplicate target. The consumer is checked against both roots in the specified order. The direct compiler uses the same roots and policy as the corresponding Norma check. The harness restarts services when include order or policy changes, as required by the session contract. These are file-level persistent checks across a multi-file project, not `norma check`'s Dune project mode; the gate does not establish arbitrary build-graph coverage.

Failures (including inconclusive results) save the full snapshot sequence, configuration, digest, tool versions, reasons and transcripts to `gate-artifacts/`. The real sequences run by `make test` use the same directory, and CI uploads it if either the integration tests or the dedicated gates fail. Replay with `python3 tests/multi_file_gate.py --replay gate-artifacts/CASE`; replay validates the saved digest and accepted filenames before writing temporary files. As with the original gate, artifacts contain source and command output and do not restore the old toolchain or environment.
