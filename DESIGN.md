# What authorizes a pass?

Run `fstcheck start Rules.fst`, then `fstcheck check Rules.fst --json` after each save. `fstcheck stop` ends the session. The caller never interprets progress events.

The fourth query in `fixtures/events` reuses two fragments without a response. The fifth reuses the same fragments before reporting a syntax error. Returning on either fragment would give a false green.

The intended boundary is `advance(active, event) -> continue | reread | discard`, followed by a decision on the current snapshot. The active request owns the generation, query identity, source digest, progress and accumulated failures. Only the adapter sees JSON and file descriptors. Serializing clients trades queue time for one unambiguous stream owner.

Both reviews chose candidate C, the pure fold with explicit worker disposal. A contributed request identity, but its finish alone could seal a result. B contributed explicit effects. Its streaming updates would expose protocol timing to the client. D converged on the same fold but left snapshot identity to the caller. No candidates dropped out. The key test is whether a matching finish can ever erase an earlier failure or authorize a changed snapshot.
