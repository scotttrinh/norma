# Checking an F* target

Run `norma check File.fst` after each meaningful edit, from the same working directory. The first check starts F*. Later commands reuse the worker. Use `--json` when you need source ranges or a snapshot digest.

- Exit 0 means the compiler accepted the reported snapshot. This does not establish that the source is free of assumptions.
- Exit 1 means verification failed. Start with the first diagnostic and preserve the intended contract. Do not add admits, assumptions or weaker verification options to get a pass.
- Exit 2 means the result is inconclusive. Retry a stale snapshot. For other errors, inspect the message and `norma status`. Stop the worker before switching targets or changing toolchain settings.

Look for `config_path` in `norma check File.fst --json`. Norma selects the nearest `*.fst.config.json` and rejects unsupported settings rather than searching past it. Without a config it checks a standalone UTF-8 `.fst` against the pinned standard library. Inspect `norma config File.fst` before overriding include roots. Repeat `--include DIR` in the intended order on every check, including `--clean`. Use `--include .` for sibling sources. For Norma’s own `src/check/Fold.fst`, confirm `proof_policy` is `report_assumes_error`. A matching target interface selects fresh verification. Stop the previous service before switching configurations. For custom build flags, use the project's build instead.

Before finishing, repeat the check with `--clean` and run the normal project checks. If the verdicts disagree, stop and save the source and diagnostics. Do not count the task as verified.

## Checking native consumers

For a trusted project with Dune installed, run `norma check File.ml --trust-project` or the corresponding `.mli` check after an OCaml edit. Only opt in when authorized to execute the project’s build rules. A module check does not link the executable or check other consumers. After changing an F* signature, check the OCaml callers and run the normal build. Do not use `--clean` for native targets.
