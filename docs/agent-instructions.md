# Checking standalone F* files

Run `norma check File.fst` after each meaningful edit, from the same working directory. The first check starts F*. Later commands reuse the worker. Use `--json` when you need source ranges or a snapshot digest.

- Exit 0 means the compiler accepted the reported snapshot. This does not establish that the source is free of assumptions.
- Exit 1 means verification failed. Start with the first diagnostic and preserve the intended contract. Do not add admits, assumptions or weaker verification options to get a pass.
- Exit 2 means the result is inconclusive. Retry a stale snapshot. For other errors, inspect the message and `norma status`. Stop the worker before switching targets or changing toolchain settings.

Use this only for one standalone UTF-8 `.fst` file importing the pinned standard library. For project imports, interfaces or custom flags, use the project's build instead.

Before finishing, run `norma check File.fst --clean` and the normal project checks. If the verdicts disagree, stop and save the source and diagnostics. Do not count the task as verified.
