# Norma command layout

[src/main.ml](src/main.ml) owns argument parsing, help and command dispatch. The checker lives in [src/check/](src/check/): `check.ml` owns the service and F* IDE adapter, `clean.ml` runs independent verification, and `Fold.fst` proves the verdict rules. The build extracts Fold into `build/` and links one `norma` executable.

Future `norma format` and `norma lint` implementations belong alongside `src/check/`. They should not need to start an F* worker just to parse a command. Share source locations or diagnostic rendering once a second command needs them.

## What authorizes a pass?

Run `norma start Rules.fst`, then `norma check Rules.fst --json` after each save. `norma stop` ends the session. The caller never interprets progress events.

The fourth query in `fixtures/events` reuses two fragments without a response. The fifth reuses the same fragments before reporting a syntax error. Returning on either fragment would give a false green.

The intended boundary is `advance(active, event) -> continue | reread | discard`, followed by a decision on the current snapshot. The active request owns the generation, query identity, source digest, progress and accumulated failures. Only the adapter sees JSON and file descriptors. Serializing clients trades queue time for one unambiguous stream owner.

Both reviews chose candidate C, the pure fold with explicit worker disposal. A contributed request identity, but its finish alone could seal a result. B contributed explicit effects. Its streaming updates would expose protocol timing to the client. D converged on the same fold but left snapshot identity to the caller. No candidates dropped out. The key test is whether a matching finish can ever erase an earlier failure or authorize a changed snapshot.
