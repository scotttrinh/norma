# fcheck

`fcheck` keeps a private F* IDE worker for feedback on one standalone `.fst` file. Each request checks a full-file snapshot. It is not a watcher, an LSP server, or a replacement for project verification. The verified F* fold is extracted and linked into the native executable; OCaml handles process, socket, JSON, and filesystem boundaries.

## Build and demo

Run `make` in the pinned Linux environment described in [SETUP.md](SETUP.md). For example:

```sh
mkdir -p /tmp/fcheck-demo
cp fixtures/Rules.fst /tmp/fcheck-demo/Rules.fst
cd /tmp/fcheck-demo
/path/to/fcheck Rules.fst          # starts a worker if absent
# Edit Rules.fst, then check again.
/path/to/fcheck Rules.fst
/path/to/fcheck Rules.fst --clean  # fresh compiler, independent of the worker
/path/to/fcheck status
/path/to/fcheck doctor             # toolchain, solver, protocol and runtime checks
/path/to/fcheck stop
```

Add `--json` to either check for structured output; `--clean` and `--json` can appear in either order after the file. Text output gives a short success or diagnostics. JSON includes the verdict, canonical path, snapshot SHA-256 and structured diagnostics; warm checks also report request ID, worker PID and generation, and timings. Exit status is 0 for compiler acceptance, 1 for rejection, and 2 for inconclusive results such as stale snapshots, unavailable services, compiler or solver startup failures, or timeouts. A stale result means the file or resolution of the supplied path changed during checking; run another check on the desired bytes. A transport failure after a request may have been sent is not retried automatically.

The first shorthand check starts the service only if it is absent. Concurrent cold clients converge on one service; it rejects checks for a different target. After ten minutes without a request, the service exits and reaps its worker; a running request is never expired, and the next shorthand check starts a new service. `--clean` runs a fresh non-IDE compiler on a temporary copy of the captured bytes, confirms the original file still matches before reporting a verdict, and neither starts nor changes the warm service. `doctor` independently probes the compiler version, solver, IDE protocol and private runtime without connecting to the service. It reports actionable failures and exits 0 if all checks pass, otherwise 2; add `--json` for structured results. For scripts, `start FILE`, `check FILE --json`, `status` and `stop` remain available. Run `make test` for the suite or `make demo` for a demonstration.

## Scope and safety

This prototype assumes one trusted Linux project, one standalone UTF-8 `.fst` target, the pinned F* standard library, and a stable project/toolchain environment. The worker and fresh compiler run outside the project directory; project-local imports and other project dependencies are unsupported. It does not track dependency changes. The executable path and environment are captured at service start and reused for worker restarts; clean checks use the current environment. Do not change the toolchain or libraries during a session; stop and restart after changing them. A verified result describes only the reported snapshot, not later edits, and compiler acceptance alone does not establish an assumption-free proof policy. Run your project's normal verification command as well.

The per-user, per-project local service serializes checks. It uses F* IDE protocol v3 `full-buffer` and treats a finished event—not a response or fragment count—as the completion boundary. Failures remain sticky. Protocol errors, malformed or truncated output, worker exit, and timeout fail closed; the affected worker is discarded rather than returning partial success. Diagnostics are forwarded from F*, and may contain source ranges and error codes.

`FCHECK_FSTAR` chooses the verifier executable (default `fstar.exe`) and `FCHECK_TIMEOUT_MS` sets the timeout in milliseconds (100–600000, default 120000). `FCHECK_IDLE_TIMEOUT_MS` sets service idle time in milliseconds (100–86400000, default 600000). Set them before starting the service; clean checks and doctor read their applicable settings for each invocation. Doctor limits each compiler probe to the smaller of `FCHECK_TIMEOUT_MS` and ten seconds. The override executes the named program directly, not through a shell; use only a trusted executable. Deadlines and timings use the system wall clock, so clock adjustments can affect them.

## Proof and trust boundary

`make verify` checks `Fold.fst` with `--report_assumes error`. The lemmas show failure is sticky, a finish cannot turn failure into success, entering the reread phase requires a matching running request with no open fragment, and entering success requires a matching reread of the original source. The extracted fold chooses when to reread or discard.

These are transition proofs, not a proof of the verifier or the Unix service. They assume the OCaml adapter faithfully decodes IDs, severities and fragments, sends the same bytes it read, binds the reread to the active request, isolates worker streams, and performs the requested actions. F*, Z3, extraction, OCaml and the OS are trusted. A write after the final read can still supersede the result.

## License

fcheck is licensed under the [Apache License, Version 2.0](LICENSE). The upstream F* test corpus and third-party runtime components retain their own licenses.
