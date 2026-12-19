# Developing Norma

Work from the repository root. In a trusted checkout, enter `./dev/shell` or prefix commands with `./dev/shell -c`. The shell puts this checkout's `norma` on PATH and authorizes Dune only for this project. Do not grant that trust to unrelated repositories.

- After changing F* or OCaml under `src/`, run `norma check <file>`. For `src/check/Fold.fst`, confirm `--json` reports `report_assumes_error`. Don't weaken a proof or policy to make it pass.
- The first invocation builds Norma if missing. Subsequent checks use the last working binary. Run `make` to exercise CLI changes, and `norma stop` before restarting a worker after daemon changes. If bootstrap fails, fix the build with `make` or `dune build @check`.
- Exit 2 is inconclusive, not success. See [agent instructions](docs/agent-instructions.md) for diagnostics and check scope.
- Before finishing code changes, run `make self-check` and `make test`. For changes crossing the extraction boundary, also run `make extraction-bench SAMPLES=1`. Keep `make` usable without a preinstalled Norma.
