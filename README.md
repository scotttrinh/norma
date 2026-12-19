# Norma

Norma is an opinionated toolkit for F* development, named after the constellation. Its first command, `norma check`, gives developers and coding agents fast verification feedback between edits. Formatting and linting are planned, not yet implemented.

`norma check` keeps a private F* worker alive across shell commands. Every check sends a fresh snapshot of one `.fst` target. Norma discovers a supported F* editor configuration or uses an explicit `--include DIR` to snapshot local dependencies. Without either, checks are standalone. Use `norma check FILE --clean` to verify independently before running the project's normal build.

## Build and demo

Use Nix with flakes enabled. Run `nix develop` or, with direnv hooked into your shell, review `.envrc` and run `direnv allow` once. The shell supplies F*, its bundled solver, OCaml and Dune. Make delegates to the [Dune build graph](docs/extraction.md); use `dune build @check` to typecheck native consumers without linking. See [development and CI](SETUP.md) for the full test and benchmark commands, or [Linux images](package/README.md) for a runtime without build tools.

```sh
make
./norma doctor
./norma check fixtures/Rules.fst
./norma check fixtures/Rules.fst --clean
./norma status
./norma stop
make demo
```

Add `--json` to either check for structured output; `--clean` and `--json` can appear in either order after the file. Text output gives a short success or diagnostics. JSON includes the verdict, canonical path, snapshot SHA-256 and structured diagnostics; warm checks also report request ID, worker PID and generation, and timings. Exit status is 0 for compiler acceptance, 1 for rejection, and 2 for inconclusive results such as stale snapshots, unavailable services, compiler or solver startup failures, or timeouts. A stale result means the file or resolution of the supplied path changed during checking; run another check on the desired bytes. A transport failure after a request may have been sent is not retried automatically.

The first check starts the service only if it is absent. Concurrent cold clients converge on one service; it rejects checks for a different target. After ten minutes without a request, the service exits and reaps its worker; a running request is never expired, and the next check starts a new service. `--clean` runs a fresh non-IDE compiler on a temporary copy of the captured bytes, confirms the original file still matches before reporting a verdict, and neither starts nor changes the warm service. `doctor` independently probes the compiler version, solver, IDE protocol and private runtime without connecting to the service. It reports actionable failures and exits 0 if all checks pass, otherwise 2; add `--json` for structured results. For scripts, `start FILE`, `check FILE --no-start --json`, `status` and `stop` remain available. Run `make test` for the suite or `make demo` for a demonstration.

## Developing Norma with Norma

In a trusted checkout, run `./dev/shell` or review `.envrc` and use `direnv allow`. Both add this checkout's `dev/bin` to PATH and authorize its Dune rules by setting `NORMA_TRUSTED_ROOT` to the physical project root. Plain `nix develop` supplies only the toolchain and does not grant trust. For a single command, use `./dev/shell -c norma check src/main.ml`.

```sh
./dev/shell
norma check src/check/Fold.fst --json
norma check src/check/clean.ml
make self-check
```

The launcher builds `./norma` if missing, sending build logs to stderr. It does not rebuild on every check: a broken edit should still be diagnosable with the last working binary. Run `make` after pulling changes or to try a new checker. Stop an existing worker with `norma stop` when changing the daemon. `make clean` removes the last working binary as well as Dune's artifacts.

`make self-check` runs independent F* verification and checks each handwritten OCaml module under `src/` through Norma. It does not replace `make test`, which also builds the executable and runs the tests. For a fresh checkout whose sources don't build yet, use `make` and `dune build @check` directly.

## Checking OCaml consumers

In a **trusted** Dune project, use the same CLI to check a handwritten `.ml` or `.mli` file:

```sh
./norma check src/check/clean.ml --trust-project
./norma check src/check/check.ml --trust-project --json
```

Dune can execute arbitrary build rules, including during project discovery. Review the project first. `--trust-project` authorizes this invocation only. For a trusted development shell, set `NORMA_TRUSTED_ROOT` to the absolute canonical path of the Dune project, for example `export NORMA_TRUSTED_ROOT="$(pwd -P)"` from its root. Do not set it globally or derive it from an untrusted checkout.

Norma asks Dune which module owns the file and requests its typed implementation (`.cmt`) or interface (`.cmti`). Dune builds the dependencies needed by that target, including F* extraction rules. A successful module check does not imply that downstream callers compile or that the executable links. Use `dune build @check` for broader typechecking and `make` to link. The F* worker is not involved in native checks.

Native JSON identifies the checker as `ocaml` and the scope as `module`. Exit 0 means Dune accepted the target, 1 means a source diagnostic, and 2 means inconclusive, including missing trust, missing tools or an unowned file. The F* options `--include`, `--clean` and `--no-start` do not apply. Norma compares the requested source with the staged copy and rereads it before reporting a verdict. Dune manages the rest of the build graph; this is not an isolated snapshot of every dependency. Use the development shell, not the minimal F* runtime image, for native checks.

## Checker correctness gate

After `git submodule update --init --depth 1 corpus/FStar`, run `make gate` to compare persistent `norma check` with `--clean` over 1,000 seeded edit sequences. See [reproducing disagreements](docs/gate.md). `make test` runs the shorter regression suite without needing the corpus.

`verified` means F* accepted these bytes with the active options. By default both modes report `"proof_policy":"not_checked"`. `--clean` changes how F* runs, not which assumptions it permits.

To match Norma's `make verify` policy, set `"options": ["--report_assumes", "error"]` as in [Norma's checker config](src/check/Norma.fst.config.json). Run `./norma check src/check/Fold.fst --json` and check for `"proof_policy":"report_assumes_error"`. Both incremental and fresh F* then reject `admit ()` and `#push-options "--lax"` with error 335. F* 2026.12.06 still accepts `assume val x : int` even when followed by `let y = x`. The field identifies a compiler setting, **not** an assumption-free proof. Run the project's policy checks separately.

## Project configuration discovery

Inspect the settings a new check would use without starting F* or contacting a running worker:

```sh
./norma config src/check/Fold.fst
./norma config src/check/Fold.fst --json
./norma config Target.fst --include deps --json
```

`configured_include_dirs` preserves the order and spelling from the editor file. `include_roots` gives the absolute roots Norma would use. For example, run `./norma config corpus/FStar/examples/dsls/stlc/STLC.Infer.fst` after initializing the corpus. The upstream DSL configuration lists three roots. Norma preserves their order. Use `reason` to diagnose rejection and `warning` to see what an explicit override bypassed. `project_root` is the working directory used to identify the service; `project_boundary` limits the search for configuration.

Exit 0 means the settings resolved, **not** that the file verified. `norma doctor` checks the installed toolchain, `norma status` describes the running worker, and `norma check` verifies a snapshot.

`norma check` and `norma start` look for `*.fst.config.json` starting beside the canonical target. The nearest directory containing a matching file wins. The search stops at the nearest Git or Jujutsu root, including that directory. Outside a repository it stops at the working directory, or only checks the target directory if the file is outside the working tree. Two matches in the same directory are an error. `--clean` and `--no-start` use the same discovery rules.

For example, put this in `Demo.fst.config.json` beside `Target.fst` if it imports `lib/Dep.fst`:

```json
{
  "include_dirs": ["lib"],
  "options": [],
  "fstar_exe": "fstar.exe"
}
```

Run `norma check Target.fst --json` and look for `config_path`. Include paths are relative to the configuration file, not the shell. Omit `include_dirs` or use `[]` for sibling sources. Otherwise, use distinct, non-overlapping relative directories without symlinks or `..`. The target must be directly in a root or outside all roots. Norma does not implicitly include siblings of an outside target.

Norma does not execute a compiler named by the project. `fstar_exe` may be absent or the literal `fstar.exe`; the configured Norma toolchain still applies. `options` must be absent, empty, or exactly `["--report_assumes", "error"]`. A string `_comment` is allowed. Use a regular UTF-8 JSON file up to 1 MiB with no duplicate or unknown fields. During automatic discovery, unsupported, ambiguous or malformed configuration produces exit 2, not a standalone verification. If a config changes during a check, retry the stale result. Stop the service before switching include roots or verification policies.

## Experimental dependency snapshots

Repeat `--include DIR` to override the entire configured list, in command-line order. It does not disable the supported `--report_assumes error` policy. It can bypass unsupported editor settings, but ambiguous or unreadable configs still fail. Only use an override when the selected tree and reported policy match the intended verification settings. It does not reproduce custom build flags:

```sh
norma check Target.fst --include base --include local --json
norma check Target.fst --include base --include local --clean
# Alternatively, start explicitly and require the service:
norma start Target.fst --include base --include local
norma check Target.fst --include base --include local --no-start --json
```

Norma snapshots each tree's regular `.fst`, `.fsti`, and `fstar.include` files, excluding the target itself, and runs F* against private copies rather than live project files. It keeps roots separate and passes each staged directory to F* with `--include`. With the pinned compiler, `local/Dep.fst` shadows `base/Dep.fst` in the example above. If one directory contains `Dep.fsti` and the other contains `Dep.fst`, a consumer uses the interface in either order. Stop the service before changing root order. `norma status` and `norma start` expose `include_roots` as an ordered array. The older `include` field is null for standalone checks, a string for one root and an array for multiple roots. Without a `fstar.include`, F* can resolve hierarchical modules such as `A.B.C` from `A/B/C.fst`. A `fstar.include` makes its directory flat and lists relative subdirectories to expand, following F*'s rules; nested manifests are supported. Checked artifacts are never copied. The `.git` and `.jj` directories are excluded.

A dependency or manifest change, addition or removal replaces the worker; editing only the target can reuse it. When any staged interface could match the target, checks conservatively use an independent fresh compiler instead; check JSON has `"worker_pid": null` in this case. A matching `.fsti` beside a target outside all roots is unsupported and rejected. The same snapshot rules apply to clean checks, which leave the warm service untouched. A service started with one configuration cannot be reused for standalone checks or a different ordered set of include roots, or vice versa. If the target or dependency snapshot changes during a check, the result is inconclusive and retryable.

This is **not project-wide verification**. It does not reproduce arbitrary build flags or track a minimal dependency graph. Manifest entries must be existing, relative descendant directories without `.` or `..`; absolute paths, symlinks, duplicate or overlapping roots and ambiguous module aliases within a root are rejected. The entire tree is inspected, including unlisted directories; unrelated unsafe entries can therefore cause rejection. Use at most 128 roots. Traversal is limited to 32 levels and 8,192 entries across the roots, and snapshots to 1,024 source files, 8 MiB per file and 64 MiB total, including the target and manifests. It does not validate checked artifacts or track libraries outside that snapshot. F* may use an interface when checking a target without checking the corresponding implementation as part of that target check; run the normal project build to verify implementations and project policy.

## Scope and safety

This prototype assumes a trusted Linux project, one UTF-8 `.fst` target, the pinned F* standard library, and a stable project/toolchain environment. Without a discovered config or `--include`, workers and fresh compilers run outside the project directory and project-local imports are unsupported. The executable path and environment are captured at service start and reused for worker restarts; clean checks use the current environment. Do not change the toolchain or libraries during a session; stop and restart after changing them. A verified result describes only the reported snapshot, not later edits, and compiler acceptance alone does not establish an assumption-free proof policy. Run your project's normal verification command as well.

The per-user, per-project local service serializes checks. It uses F* IDE protocol v3 `full-buffer` and treats a finished event—not a response or fragment count—as the completion boundary. Failures remain sticky. Protocol errors, malformed or truncated output, worker exit, and timeout fail closed; the affected worker is discarded rather than returning partial success. Diagnostics are forwarded from F*, and may contain source ranges and error codes.

`NORMA_FSTAR` chooses the verifier executable (default `fstar.exe`) and `NORMA_TIMEOUT_MS` sets the timeout in milliseconds (100–600000, default 120000). `NORMA_IDLE_TIMEOUT_MS` sets service idle time in milliseconds (100–86400000, default 600000). Set them before starting the service; clean checks and doctor read their applicable settings for each invocation. Doctor limits each compiler probe to the smaller of `NORMA_TIMEOUT_MS` and ten seconds. The override executes the named program directly, not through a shell; use only a trusted executable. Deadlines and timings use the system wall clock, so clock adjustments can affect them.

## Proof and trust boundary

`make verify` checks [src/check/Fold.fst](src/check/Fold.fst) with `--report_assumes error`. The lemmas show failure is sticky, a finish cannot turn failure into success, entering the reread phase requires a matching running request with no open fragment, and entering success requires a matching reread of the original source. The extracted fold chooses when to reread or discard.

These are transition proofs, not a proof of the verifier or the Unix service. They assume the OCaml adapter faithfully decodes IDs, severities and fragments, sends the same bytes it read, binds the reread to the active request, isolates worker streams, and performs the requested actions. F*, Z3, extraction, OCaml and the OS are trusted. A write after the final read can still supersede the result.

## License

Norma is licensed under the [Apache License, Version 2.0](LICENSE). The upstream F* test corpus and third-party runtime components retain their own licenses.
