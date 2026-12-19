# F* to OCaml build baseline

Run `make extraction-bench > /tmp/extraction.json` in the development shell. Set `SAMPLES=1` for the CI regression. The benchmark copies `src/` and the Makefile to a fresh temporary project per sample. It does not edit the checkout or replace the developer's `norma` binary. A failed regression exits nonzero. The expected intermediate failure appears in the JSON even on a successful run.

## What depends on what

The Makefile runs F* with `--report_assumes error --cache_checked_modules` on `src/check/Fold.fst`, writing `build/Fold.fst.checked`. A second F* invocation reads that cache and extracts `build/Fold.ml` with `--codegen OCaml --custard_entry_module Fold --custard_split`. Make copies the handwritten modules to `build/` and invokes `ocamlfind ocamlopt` once to compile and link the entire executable.

`ocamldep -modules build/*.ml` shows these direct local dependencies:

| Module | Imports |
|---|---|
| Fold, Config, Project | None |
| Clean | Config, Fold, Project |
| Check | Clean, Config, Fold, Project |
| Main | Check |

`norma` depends on all these sources and the Makefile. Any source edit triggers the same recipe, including both F* commands. An unchanged `make norma` runs neither. Calling `make verify` or `make extract` directly is different: both targets are phony.

## Regression

1. Build from scratch and rebuild unchanged. Edit the OCaml help text and confirm the new executable prints it.
2. Add a boolean parameter to `Fold.reuse_manifest` and use it to guard manifest equality. Update the F* lemma to supply `true`. F* still verifies and extracts the module.
3. The unchanged OCaml calls now return `bool -> bool` where `bool` is required. The first failure is `build/clean.ml:207` in this revision, copied from `src/check/clean.ml`. The test checks the diagnostic and call, not a fixed line number.
4. Pass `true` at all three call sites in `clean.ml` and `check.ml`. Require a rebuilt executable. Run project-mode clean checks on valid and invalid refinements so the repaired snapshot comparison executes. The invalid check must return error 19.

## December 2026 measurements

Linux arm64 under OrbStack on Apple M4 Pro, GNU Make 4.4.1, F* 2026.12.06, OCaml 5.3.0. Each cell of samples is in milliseconds, measured from starting `make norma` through its exit, excluding fixture setup and smoke checks. The temporary compiler wrappers log argv and enable `--query_stats`, so compare future builds using the same instrumentation. Cold means no project artifacts, not an empty OS cache.

| Change | Five samples, ms | Median, ms | F* launches | Query-stat lines | Native compile/link commands |
|---|---|---:|---:|---:|---:|
| Clean | 961.9, 946.6, 972.2, 972.5, 973.9 | 972.2 | 2 | 57 | 1 |
| Unchanged | 4.9, 5.0, 5.0, 5.0, 1.9 | 5.0 | 0 | 0 | 0 |
| OCaml help edit | 469.1, 468.3, 466.4, 477.3, 488.3 | 469.1 | 2 | 0 | 1 |
| F* signature edit, expected failure | 818.2, 866.0, 828.5, 841.4, 839.6 | 839.6 | 2 | 57 | 1 |
| OCaml caller repair | 477.6, 476.5, 470.4, 482.4, 483.2 | 477.6 | 2 | 0 | 1 |

The OCaml-only edit did not produce new query-stat lines. In a separate file-level probe the checked artifact retained its timestamp, but `Fold.ml` and `Fold.cmx` were rewritten with identical hashes. The Dune comparison should therefore measure avoided extraction and recompilation rather than assume every F* launch replays proofs. Require an OCaml-only edit to launch no F* processes, and retain the cross-language failure and repair test when replacing the Make-specific instrumentation.
