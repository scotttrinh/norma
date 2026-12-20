# Checking an F* target

Run `norma check File.fst` after each meaningful edit, from the same working directory. The first check starts F*. Later checks on the same target reuse the worker; switching targets, include roots, policy, or toolchain/environment replaces the worker automatically. Use `--json` when you need structured metadata such as source ranges, snapshot digest, or `worker_pid`.

- Exit 0 means the compiler accepted the reported snapshot. This does not establish that the source is free of assumptions.
- Exit 1 means verification failed. Start with the first diagnostic and preserve the intended contract. Do not add admits, assumptions or weaker verification options to get a pass.
- Exit 2 means the result is inconclusive. Retry a stale snapshot. For other errors, inspect the message and `norma status`.

Look for `config_path` in `norma check File.fst --json`. Norma selects the nearest `*.fst.config.json` and rejects unsupported settings rather than searching past it. Without a config it checks a standalone UTF-8 `.fst` against the installed standard library. Inspect `norma config File.fst` before overriding include roots. Repeat `--include DIR` in the intended order on every check, including `--clean`. Use `--include .` for sibling sources. For Norma’s own `src/check/Fold.fst`, confirm `proof_policy` is `report_assumes_error`. A matching target interface selects fresh verification.

File checks support only `include_dirs`, `fstar_exe` (absent or `fstar.exe`), `_comment`, and `options` (empty or exactly `['--report_assumes', 'error']`) in the discovered config. Explicit `--include` may bypass an unsupported editor config, except one requesting the strict proof policy; inspect the warning in `norma config` first. Other compiler flags and `FSTAR_OPTIONS`, `FSTAR_FLAGS`, and `FSTAR_ARGS` are unsupported; use the project's build for custom flags.

A service is bound to its target, ordered include roots, proof policy, compiler identity, solver candidates, and environment. Norma fingerprints the resolved compiler, executable `z3`/`z3-*` candidates on PATH, and bundled solver candidates whether executable or not, using file identity and metadata. It records `PATH`, `HOME`, `OCAMLPATH`, and `FSTAR*`, `Z3*`, `LD_*`, and `DYLD_*` variables. Default `norma check FILE` automatically stops and replaces a mismatched service; `--no-start`, `start`, and `status` fail closed (exit 2) on mismatch without replacing the service. Norma does not expose environment values in the fingerprint.

PATH, FSTAR_LIB, OCAMLPATH, LD_LIBRARY_PATH, and DYLD_LIBRARY_PATH entries must be absolute and nonempty when set. The contract requires a stable toolchain and libraries during a session: metadata is not a content integrity check, and library files, interpreter and wrapper dependencies, and custom solver discovery are not tracked. Stop the service after any in-place library or toolchain change, and use the project's build for configurations with custom solver selection or mutable wrapper dependencies.

Before finishing, repeat the check with `--clean` and run the normal project checks. If the verdicts disagree, stop and save the source and diagnostics. Do not count the task as verified.

## Checking a declared project

For a trusted Dune project, run `norma check --json` from the project root (or use `--trust-project` to opt in explicitly). This executes project build rules: authorize it only for a project you trust. `NORMA_TRUSTED_ROOT` can instead authorize its canonical absolute root; `./dev/shell` sets it for this checkout.

A version-1 `norma-project.json` explicitly declares the scope. Its `inputs` array lists every project file or directory that can affect the declared targets; directory entries include their entire trees. Its `verification` array lists each F* `source`, its Dune verification `target`, and `policy`; its `native` array lists Dune targets for native consumers. Paths and targets are relative to the project root. For example:

```json
{
  "version": 1,
  "inputs": ["dune", "dune-project", "src", "tests/dune"],
  "verification": [
    {
      "source": "src/check/Fold.fst",
      "target": "src/check/Fold.fst.checked",
      "policy": "report_assumes_error"
    }
  ],
  "native": ["src/main.exe"]
}
```

The declaration is a trusted assertion of the intended scope, not a discovery mechanism. Norma does not infer project scope from editor configuration or Dune's `@check` alias, and does not prove that a declared target verifies its named source or enforces its declared policy. In particular, `report_assumes_error` is a claim about the project's Dune rule, not independent enforcement by Norma. The input list is likewise a trusted assertion: Norma cannot infer every dependency of arbitrary Dune actions. Review the rules and declaration together; a successful result covers only the declared targets and inputs, not the entire repository. Symlinked inputs, inputs outside the project root, and build rules that read undeclared project files are unsupported.

Both stages and the input list must be nonempty. This contract supports concrete relative Dune file targets, not aliases; each target must produce a regular file in `_build/default` and must not exist in the source tree. Only `report_assumes_error` is supported. For conclusive source rejections, Dune must report each failing action as a direct F* or OCaml compiler invocation; unknown actions or output are inconclusive. Compiler wrappers must not hide separate failures. Project checking builds the declared verification targets and then the declared native targets. Dune's dependencies perform any required extraction between those stages. It does not implicitly run tests or link targets that are not declared. Exit 0 means the declared stages succeeded; exit 1 means a conclusive source rejection; exit 2 is inconclusive or invalid. If results mix failures and inconclusive outcomes, exit 2 takes precedence: do not count the check as verified. Project mode supports only `--json` and `--trust-project`; file-check options such as `--include`, `--clean`, and `--no-start` are not supported. Projects requiring external inputs are not supported by project checking.

## Checking native consumers

For a trusted project with Dune installed, run `norma check File.ml --trust-project` or the corresponding `.mli` check after an OCaml edit. Only opt in when authorized to execute the project’s build rules. A module check does not link the executable or check other consumers. After changing an F* signature, check the OCaml callers and run the normal build. Do not use `--clean` for native targets.
