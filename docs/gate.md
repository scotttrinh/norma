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
