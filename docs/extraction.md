# F* to OCaml build graph

Run `make extraction-bench > /tmp/extraction.json` in the development shell. Set `SAMPLES=1` for the CI regression. The benchmark copies `src/`, the Dune project files and the Makefile to a fresh temporary project per sample. It does not edit the checkout or replace the developer's `norma` binary. A failed regression exits nonzero. The expected intermediate failure appears in the JSON even on a successful run.

## What depends on what

Make delegates to Dune. [The checker rules](../src/check/dune) run F* with `--report_assumes error --cache_checked_modules` and make extraction depend on both `Fold.fst` and `Fold.fst.checked`. The checked file and extracted `Fold.ml` stay in `_build/default/src/check/`. [The native build](../src/dune) compiles the library and links `src/main.exe`. The [root rule](../dune) promotes that executable to `./norma` for existing scripts and Docker. `dune build @check` typechecks without requesting a link. Use `make clean` after replacing tools or libraries outside the tracked graph.

The OCaml dependency scan shows these direct local dependencies:

| Module | Imports |
|---|---|
| Fold, Config, Project | None |
| Clean | Config, Fold, Project |
| Check | Clean, Config, Fold, Project |
| Main | Check |

In the original Make-only build at `ab41a1cc`, every source edit ran both F* commands, copied handwritten modules to `build/`, then compiled and linked everything via `ocamlfind ocamlopt`. Dune can now rebuild a caller without regenerating its dependencies.

## Regression

1. Build from scratch and rebuild unchanged. Edit the OCaml help text and confirm the new executable prints it.
2. Add a boolean parameter to `Fold.reuse_manifest` and use it to guard manifest equality. Update the F* lemma to supply `true`. F* still verifies and extracts the module.
3. The unchanged OCaml calls now return `bool -> bool` where `bool` is required. Dune reports the source path `src/check/clean.ml` rather than the old `build/clean.ml` copy. The test checks the diagnostic and call, not a fixed line number.
4. Pass `true` at all three call sites in `clean.ml` and `check.ml`. Require a rebuilt executable. Run project-mode clean checks on valid and invalid refinements so the repaired snapshot comparison executes. The invalid check must return error 19.

5. Outside the timed scenarios, restore the original F* definition while leaving the modified callers in place. Run the newly built `norma check src/check/clean.ml --trust-project --json` on the temporary copy. Require F* verification and extraction, a diagnostic on the affected source line, then a successful module check after restoring just `clean.ml` without another F* launch. `check.ml` remains intentionally incompatible to distinguish the requested module from a project build.

## December 2026 Make-only baseline

Linux arm64 under OrbStack on Apple M4 Pro, GNU Make 4.4.1, F* 2026.12.06, OCaml 5.3.0. Each cell of samples is in milliseconds, measured from starting `make norma` through its exit, excluding fixture setup and smoke checks. The temporary compiler wrappers log argv and enable `--query_stats`, so compare future builds using the same instrumentation. Cold means no project artifacts, not an empty OS cache.

| Change | Five samples, ms | Median, ms | F* launches | Query-stat lines | Native compile/link commands |
|---|---|---:|---:|---:|---:|
| Clean | 961.9, 946.6, 972.2, 972.5, 973.9 | 972.2 | 2 | 57 | 1 |
| Unchanged | 4.9, 5.0, 5.0, 5.0, 1.9 | 5.0 | 0 | 0 | 0 |
| OCaml help edit | 469.1, 468.3, 466.4, 477.3, 488.3 | 469.1 | 2 | 0 | 1 |
| F* signature edit, expected failure | 818.2, 866.0, 828.5, 841.4, 839.6 | 839.6 | 2 | 57 | 1 |
| OCaml caller repair | 477.6, 476.5, 470.4, 482.4, 483.2 | 477.6 | 2 | 0 | 1 |

The OCaml-only edit did not produce new query-stat lines. In a separate file-level probe the checked artifact retained its timestamp, but `Fold.ml` and `Fold.cmx` were rewritten with identical hashes.

## Dune 3.17.2 on the same Linux arm64 host

The benchmark still times `make norma` through exit. It logs F* argv through the same wrapper and reads compiler commands from Dune verbose output rather than wrapping `ocamlfind`. The shared Dune cache is disabled for the benchmark; the local build directory persists across edits within each sample.

| Change | Five samples, ms | Median, ms | F* launches | Query-stat lines |
|---|---|---:|---:|---:|
| Clean | 1905.5, 1861.8, 1854.3, 1761.4, 1823.1 | 1854.3 | 2 | 57 |
| Unchanged | 25.0, 19.7, 25.7, 20.9, 20.8 | 20.9 | 0 | 0 |
| OCaml help edit | 209.0, 198.5, 208.8, 218.2, 214.8 | 209.0 | 0 | 0 |
| F* signature edit, expected failure | 1378.8, 1297.6, 1325.0, 1286.1, 1304.0 | 1304.0 | 2 | 57 |
| OCaml caller repair | 472.9, 446.4, 471.9, 470.1, 468.0 | 470.1 | 0 | 0 |

Only `main.ml` and the native link ran for the help edit. That median improved by 55%. The repair saved two F* launches but changed little in wall time. The cold, unchanged and signature-edit medians increased. These are separate runs with different instrumentation, not a controlled attribution of the overhead. CI gates correctness and zero F* launches on unchanged and OCaml-only builds, not timing.
