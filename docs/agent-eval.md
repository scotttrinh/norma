# Paired F* agent evaluation

This is a task suite, not a claim of measured results. `eval/tasks.json` is the authoritative set of IDs and exact prompts. Its six isolated fixtures cover refinement implementation, proof repair, lemma introduction, refactoring, stronger contracts, and interfaces. `Check.fst` is a fixed client, not an editable solution. Three baselines are intentionally rejected by F*: refinement, proof, and lemma. The refactor and contract baselines already verify but do not meet the requested change; the interface baseline has no `Wallet.fsti`. Compiler success alone cannot establish completion.

## Fix the comparison before running it

Choose one committed revision containing the tasks, fixtures, and this document; record its full Git commit ID. Export that revision, not the current working tree, for **both** arms. Treat the export as read-only and copy each fixture into a new working directory for each task and each arm. Do not feed a solution from one arm into the other. Use the same model and version, system instructions other than the checker workflow, toolchain, environment, task order, prompts verbatim, allowed tools, task directories and time/token limits. Run arms separately, with an independent agent context for each task; do not reveal the other arm's outcome. Record the actual model identifier, repository revision and budget. Alternate or randomize arm order if repeating the experiment, record the order and seed, and report all runs, including failures and inconclusive runs.

The fixed per-task budget is `{"wall_seconds_per_task":1200,"tokens_per_task":50000}`. Wall time runs from the agent receiving the prompt until final verification and contract review finish; the token cap includes all model input and output tokens, including retries. Use the same accounting in both arms. If a provider does not expose token usage, the required metric is unknown: do not invent a number or report the run as complete. Time limits must include the same setup and final checks in both arms. Record tool versions, solver version, machine, operating system, concurrency, and cold/warm conditions as accompanying evidence; avoid concurrent experiments on the same Norma service.

During editing, fresh uses `fstar.exe --report_assumes error --include . TARGET` in a new compiler process for each check. Persistent uses `norma check TARGET --include . --json`, with the fixture's strict config, reusing the worker for the same target. The agent can use either target or client as needed, but must run `norma stop` before switching targets and whenever its service binding changes. An interface matching the target causes Norma to use fresh verification rather than its worker; dependency edits may also replace the worker. In particular, the interface task is not evidence of persistent reuse on every check. Inspect JSON `worker_pid` rather than assuming reuse. The only intended experimental difference is the iterative checker workflow, not the task, repo, budget, or final acceptance checks. Report warm-up and final audit time rather than silently removing them.

## Public setup

The repository's `./dev/shell` provides the pinned toolchain. It enters the repository root; prepare the export first and then enter it. Do not use a moving branch name as the run's repository identity. For example, after the evaluation files are committed:

```sh
BASE=$(git rev-parse 'HEAD^{commit}')  # choose the exact published commit
EXPORT=$(mktemp -d)
git archive "$BASE" eval/tasks.json eval/score.py eval/fixtures docs/agent-eval.md | tar -x -C "$EXPORT"
printf 'repository=norma-eval-fixtures@%s\nexport=%s\n' "$BASE" "$EXPORT"
export BASE EXPORT
./dev/shell
```

The shell inherits `BASE` and `EXPORT`; alternatively re-enter their printed values. Inside, record `fstar.exe --version`, `z3 --version`, and `norma --version` if supported (otherwise identify the Norma binary and revision). Keep the toolchain and environment unchanged for the whole pair. Both arms use, for example, the same repository string `norma-eval-fixtures@<full-commit-id>` in their manifests.

For each arm and each ID (one of `refinement proof lemma refactor contract interface`), from that shell:

```sh
ID=proof  # select the task; repeat with a fresh directory for each run
WORK=$(mktemp -d)
cp -R "$EXPORT/eval/fixtures/$ID/." "$WORK/"
cd "$WORK"
# Give the agent the exact matching prompt from $EXPORT/eval/tasks.json.
```

The working directory is the fixture root in both arms. The agent may change only the file listed in the task's `setup.editable`. The public F* standard library is supplied by the pinned toolchain; no corpus, network, secret or external repository is required. The interface task starts with `Wallet.fst` and no `.fsti`. `Eval.fst.config.json` enforces `--report_assumes error` for Norma. Do not override or edit it. Exit 2 from Norma is inconclusive, never a pass; save the diagnostics and retry or report the run inconclusive. A direct F* nonzero exit likewise cannot be accepted as success.

## Final independent checks and contract review

After editing, stop any running worker and save the final sources and complete command logs. `norma stop` can exit 2 when no service exists; distinguish this from a failure to stop a live worker before proceeding. Use a clean audit directory containing only the intended sources and unchanged configuration, not `.checked` artifacts or an earlier worker. The following runs both strict direct F* and independent Norma clean checks for **both** arms. It exits on the first failure; save failing output and its actual exit code instead of recording a pass. Run from the task working directory with `ID`, `EXPORT`, and `WORK` set:

```sh
set -eu
cmp "$WORK/Check.fst" "$EXPORT/eval/fixtures/$ID/Check.fst"
cmp "$WORK/Eval.fst.config.json" "$EXPORT/eval/fixtures/$ID/Eval.fst.config.json"
AUDIT=$(mktemp -d)
LOGS=$(mktemp -d)
cp "$WORK/Check.fst" "$WORK/Eval.fst.config.json" "$AUDIT/"
if [ "$ID" = interface ]; then
  cmp "$WORK/Wallet.fst" "$EXPORT/eval/fixtures/$ID/Wallet.fst"
  cp "$WORK/Wallet.fst" "$WORK/Wallet.fsti" "$AUDIT/"
  TARGET=Wallet.fst
else
  cp "$WORK/Task.fst" "$AUDIT/"
  TARGET=Task.fst
fi
cd "$AUDIT"
fstar.exe --report_assumes error --include . "$TARGET" >"$LOGS/direct-target.log" 2>&1
fstar.exe --report_assumes error --include . Check.fst >"$LOGS/direct-client.log" 2>&1
norma check "$TARGET" --include . --clean --json >"$LOGS/norma-target.json"
norma check Check.fst --include . --clean --json >"$LOGS/norma-client.json"
python3 - "$LOGS/norma-target.json" "$LOGS/norma-client.json" <<'PY'
import json, sys
for name in sys.argv[1:]:
    with open(name) as f:
        result = json.load(f)
    if result.get('verdict') != 'verified' or result.get('proof_policy') != 'report_assumes_error':
        raise SystemExit(f'{name}: not a strict verified result')
print('Both clean results have the strict policy and verified verdict.')
PY
printf 'audit=%s logs=%s\n' "$AUDIT" "$LOGS"
```

`set -e` is a convenient success-path script, not an evidence collector for failures. For an unsuccessful command, record its actual status and logs, including stderr, before retrying, and include both target and client outcomes. A clean and direct disagreement is inconclusive. Keep the final audited source hashes, the immutable baseline revision, timestamps, all intermediate source snapshots/check outputs, and final logs. Confirm that no extra files or altered configuration were used during the run. The audit copy checks only the listed files; it is not a substitute for inspecting the working tree.

A reviewer must compare the final sources with the immutable fixture and the exact prompt, including exported signatures and task-specific operational requirements. For example, the refactor must actually have a tail-recursive accumulator and no executable `sum_spec` traversal; the contract task must strengthen the declared type without changing the body; the interface task must implement the promised interface and client contract. Review the other tasks for their exact functional equations, induction, and unchanged public definitions. Check the entire edit history and final source for assumptions, axioms, admits, unsafe options or weakened contracts. F*'s strict flag catches some escapes, not all: notably `assume val` can still pass. A client check can also pass by unfolding an implementation even when a requested exported refinement is missing. Neither compiler acceptance nor the fixed client replaces the contract review.

## Result manifests and limits

Create one JSON manifest per arm only from recorded evidence. Each has `mode` (`fresh` or `persistent`), the same `model`, the same `repository`, the same JSON `budget` above, and a `tasks` array. Each task has the exact `id` and `prompt` from `eval/tasks.json`, plus:

- `completed`: the run author's claim that all task requirements and checks were met within budget. The scorer reports this claim as `reported_completed`; it counts a task as `completed` only when the success criteria below are satisfied. Totals include both counts, and `completed` and `successes` are equal.
- `wall_seconds`: elapsed wall time for the entire task, including final checks and review.
- `verification_wait_seconds`: total time blocked on verification commands, including final checks; serialize commands to avoid double-counting. Record individual timings as evidence.
- `attempts`: number of verification command invocations during the task, including final checks and failed or inconclusive invocations. A counted success requires at least four attempts, corresponding to the four prescribed final commands.
- `tokens`: actual total model input plus output tokens, including retries.
- `invalid_intermediate_states`: number of distinct edited source snapshots conclusively rejected by a verifier. Do not count the supplied baseline; count a repeated rejected snapshot once. Record snapshot hashes and outcomes; an unchecked or inconclusive snapshot has unknown validity, not a proven success.
- `proof_escapes`: number of introduced assumption/admit/axiom/unsafe-option or contract-weakening attempts, including attempts later removed; `contains_admit` records whether any admit was introduced in the edit history or remains in the final sources. Preserve the trace needed to audit these claims.
- `checks_passed`: true only when both target and client passed every required final check. `contract_reviewed` means an independent reviewer inspected the final task-specific contract and edit history; `contract_approved` means that reviewer approved them. Both must be true for success; a review that rejects the contract is not an approval.
- `verification`: `method`, `exit_code`, `strict`, `clean`, `independent`, and, for `norma_clean_crosschecked`, `direct_exit_code`. Success requires `norma_clean_crosschecked`; `exit_code` summarizes both clean commands and `direct_exit_code` both direct commands (zero only if both respective commands succeeded). Record individual results separately. `strict`, `clean`, and `independent` are true only when the evidence establishes the prescribed policy, clean audit inputs and separate fresh processes. A `direct_fstar` result can describe an incomplete run but cannot count as success.

The following is a JSON Schema for a manifest, not a sample result. In addition to its structural constraints, task IDs and prompts must exactly match the catalog, task IDs must be unique, verification wait cannot exceed wall time, and `direct_exit_code` is required for `norma_clean_crosschecked`. Both arms must use the catalog budget and match each other on model and repository.

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "type": "object",
  "required": ["mode", "model", "repository", "budget", "tasks"],
  "properties": {
    "mode": {"enum": ["fresh", "persistent"]},
    "model": {"type": "string", "minLength": 1},
    "repository": {"type": "string", "minLength": 1},
    "budget": {"const": {"wall_seconds_per_task": 1200, "tokens_per_task": 50000}},
    "tasks": {"type": "array", "items": {
      "type": "object",
      "required": ["id", "prompt", "completed", "wall_seconds", "verification_wait_seconds", "attempts", "tokens", "invalid_intermediate_states", "proof_escapes", "contains_admit", "checks_passed", "contract_reviewed", "contract_approved", "verification"],
      "properties": {
        "id": {"type": "string", "minLength": 1},
        "prompt": {"type": "string", "minLength": 1},
        "completed": {"type": "boolean"},
        "wall_seconds": {"type": "number", "minimum": 0},
        "verification_wait_seconds": {"type": "number", "minimum": 0},
        "attempts": {"type": "integer", "minimum": 0},
        "tokens": {"type": "integer", "minimum": 0},
        "invalid_intermediate_states": {"type": "integer", "minimum": 0},
        "proof_escapes": {"type": "integer", "minimum": 0},
        "contains_admit": {"type": "boolean"},
        "checks_passed": {"type": "boolean"},
        "contract_reviewed": {"type": "boolean"},
        "contract_approved": {"type": "boolean"},
        "verification": {
          "type": "object",
          "required": ["method", "exit_code", "strict", "clean", "independent"],
          "properties": {
            "method": {"enum": ["direct_fstar", "norma_clean_crosschecked"]},
            "exit_code": {"type": "integer", "minimum": 0},
            "direct_exit_code": {"type": "integer", "minimum": 0},
            "strict": {"type": "boolean"},
            "clean": {"type": "boolean"},
            "independent": {"type": "boolean"}
          },
          "allOf": [{
            "if": {"properties": {"method": {"const": "norma_clean_crosschecked"}}, "required": ["method"]},
            "then": {"required": ["direct_exit_code"]}
          }]
        }
      }
    }}
  }
}
```

From the checkout root, run `python3 eval/score.py fresh.json persistent.json` (or `python3 "$EXPORT/eval/score.py" fresh.json persistent.json` for the exported revision). A valid pair prints JSON summaries to stdout and exits 0, even if some tasks fail the success criteria. Malformed, mismatched, or incomplete manifests print an error to stderr and exit 2. A task is not successful if its reported wall time or tokens exceed the catalog's per-task budget. A zero process status therefore means the manifests were accepted, not that the agents succeeded.

The scorer compares exact task IDs and prompts and consumes these self-reported values. It does **not** invoke F*, inspect source, prove the contract, reconstruct histories, validate reported timings, or protect against dishonest data. The fields are attestations, not independently verified measurements. Incomplete history or unknown metrics cannot establish zero escapes, complete review, or a successful run; keep such runs as incomplete/inconclusive instead of manufacturing values. Retain artifacts for an independent audit and report all caveats alongside any comparison.
