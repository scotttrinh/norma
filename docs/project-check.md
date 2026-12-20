# Project check benchmark

From a trusted checkout, build the current CLI and run:

```sh
./dev/shell -c make
./dev/shell -c python3 tests/project_bench.py --samples 3
```

Each sample copies Norma's declared project inputs into a new temporary directory, disables the shared Dune cache, and checks the project with the checkout's CLI. The first check has no project build artifacts; the second is unchanged; the third changes the OCaml help text. Each timed command is `norma check --json` from process start to exit, including both Dune stages and snapshot checks. The script requires both stages to succeed, records F* calls using a wrapper, requires no F* calls on either warm check, and verifies the edit is visible in the rebuilt executable. It does not modify the checkout. The operating system's filesystem caches are not cleared.

Peak RSS is the maximum reported by `wait4` for the check and its reaped descendants, converted to KiB; it is not the aggregate memory of concurrent processes. Timings include wrapper overhead. Results are observations, not performance thresholds.

## Measurements: December 2026

Checkout revision `bc83d2fe9473`, macOS 27.3 arm64, Apple M4 Pro, 48 GiB RAM; Dune 3.23.1, OCaml 5.5.2, F* 2026.12.06 (built with OCaml 5.3.0). Three independent temporary projects, with the shared Dune cache disabled. All checks accepted.

| Scenario | Wall ms, samples | Median wall ms | Peak RSS KiB, samples | Median RSS KiB | F* calls each |
|---|---|---:|---|---:|---:|
| Cold | 1894.784, 1947.342, 2124.180 | 1947.342 | 150528, 148240, 150304 | 150304 | 2 |
| Warm no-op | 287.263, 170.344, 183.541 | 183.541 | 27088, 27056, 27104 | 27088 | 0 |
| Warm OCaml edit | 679.820, 576.773, 580.620 | 580.620 | 45888, 45744, 45728 | 45744 | 0 |

Warm means Dune artifacts from the preceding accepted check are retained, not a persistent project-check worker. Zero F* calls reflects Dune's incremental build graph. It does not narrow Norma's snapshot: conservative whole-tree invalidation for the declared project inputs is preserved, and the before/after checks still cover the entire declared input tree.
