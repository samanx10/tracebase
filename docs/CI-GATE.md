# Gate a pull request on a Tracebase eval

A pull request that changes an agent's prompt, model or tools can run the same release
gate the web app runs: save the change as a new version, evaluate it against the live
version on the agent's cases, and fail the check when the gate says no. Nothing goes
live from CI unless you add the promote step yourself.

## 1. Create a token

Settings → **API tokens** → Create token (admins only). For the gate, tick **Read** and
**Evals and versions** (`read`, `evals:write`). Copy the token when it's shown: it
appears once. Store it as a repository secret named `TRACEBASE_TOKEN`.

| Scope | Lets the token |
| --- | --- |
| `read` | read agents, runs, traces, evals and metrics |
| `runs:write` | start, cancel and rerun runs |
| `evals:write` | create versions, cases and evals; promote and roll back when Settings → Release access lets members, otherwise only with `admin` too |
| `admin` | all of the above, plus agents and workspace settings |

Every scope can read. No token can manage tokens or decide approvals. A token is bound
to the project it was created in, ranks as a member (an admin with `admin`), and is
refused (401) once it is revoked or expired. Its requests are recorded with the actor
`apitoken:<id>` (runs, evals, and the settings log).

Also note the agent's id (`agt_...`, in its page URL) and your API's address
(`TRACEBASE_API_URL`, for example `https://api.tracebase.example`).

**Already saved the version in the app?** The [`tracebase` command](../cli/README.md) is
enough: `tracebase eval it-triage@v7` evaluates it against live and exits 0 when the gate
passes, 1 when it blocks. The rest of this page also creates the version from files in
the pull request.

## 2. Keep the prompt in the repo

The example reads the system prompt from `agents/triage/prompt.md` and the rest of the
version from `agents/triage/version.json`:

```json
{ "model": "anthropic:claude-sonnet-5-6", "tools": ["search_runbooks"], "max_steps": 6 }
```

## 3. The workflow

`.github/workflows/tracebase-gate.yml`:

```yaml
name: tracebase gate
on:
  pull_request:
    paths: ["agents/triage/**"]

jobs:
  gate:
    runs-on: ubuntu-latest
    timeout-minutes: 30
    env:
      TRACEBASE_API_URL: ${{ vars.TRACEBASE_API_URL }}
      TRACEBASE_AGENT_ID: ${{ vars.TRACEBASE_AGENT_ID }}
      TRACEBASE_TOKEN: ${{ secrets.TRACEBASE_TOKEN }}
    steps:
      - uses: actions/checkout@v4
      - name: Eval the change against live
        run: scripts/tracebase-gate.sh agents/triage
```

`scripts/tracebase-gate.sh` (needs `curl` and `jq`, both on GitHub's runners):

```bash
#!/usr/bin/env bash
# Usage: tracebase-gate.sh <dir with prompt.md and version.json>
# Exits 0 when the gate passes (or nothing changed), 1 when it blocks, 2 on errors.
set -euo pipefail
dir=$1
api=${TRACEBASE_API_URL%/}
agent=$TRACEBASE_AGENT_ID
auth=(-H "Authorization: Bearer $TRACEBASE_TOKEN" -H "Content-Type: application/json")

body=$(jq -n --rawfile prompt "$dir/prompt.md" --slurpfile v "$dir/version.json" \
  '$v[0] + {system_prompt: $prompt}')

# 1. Save the change as a new version (it doesn't serve traffic).
out=$(mktemp)
code=$(curl -sS -o "$out" -w '%{http_code}' -X POST "${auth[@]}" \
  "$api/agents/$agent/versions" -d "$body")
if [ "$code" = 409 ]; then
  echo "No new version: $(jq -r .detail "$out")"   # identical to an existing version
  exit 0
fi
[ "$code" = 201 ] || { echo "Creating the version failed ($code): $(cat "$out")"; exit 2; }
version=$(jq -r .id "$out")
echo "Created v$(jq -r .number "$out") ($version)"

# 2. Evaluate it against the live version on the agent's cases.
code=$(curl -sS -o "$out" -w '%{http_code}' -X POST "${auth[@]}" \
  "$api/agents/$agent/evals" -d "{\"candidate_version_id\": \"$version\"}")
[ "$code" = 202 ] || { echo "Starting the eval failed ($code): $(cat "$out")"; exit 2; }
eval_id=$(jq -r .id "$out")
echo "Eval $eval_id started"

# 3. Poll until it finishes.
while :; do
  curl -sS --fail-with-body "${auth[@]}" "$api/evals/$eval_id" > "$out"
  status=$(jq -r .status "$out")
  case $status in
    queued|running) sleep 10 ;;
    *) break ;;
  esac
done

# 4. Report the verdict and the gate's reasons.
verdict=$(jq -r '.verdict // empty' "$out")
echo "Status: $status  Verdict: ${verdict:-none}"
echo "Candidate $(jq -r .candidate_score "$out") vs live $(jq -r .baseline_score "$out")"
jq -r '.reasons[]? | "- " + .' "$out"
if [ "$status" = done ] && [ "$verdict" = pass ]; then
  echo "Gate passed. Promote v$(jq -r .candidate_version "$out") in Tracebase when you merge."
  exit 0
fi
[ "$status" = done ] || echo "The eval ended with $status: $(jq -r '.error_message // ""' "$out")"
exit 1
```

The eval runs on the project's workspace model key (a token has no personal keys), so
add one in Settings → Model keys first, or use `fake:triage` while you try this out.
An eval runs every case three times on both versions; with a real model, expect a few
minutes and the cost of those calls.

## 4. Promote from CI (optional)

To move the live pointer when the gate passes, on merge to `main`, use a token that also
has `admin` (or turn on Settings → Release access, "Members may promote"):

```bash
curl -sS --fail-with-body -X POST "${auth[@]}" "$api/agents/$agent/promote" \
  -d "{\"eval_id\": \"$eval_id\"}"
```

Promotion still needs that eval to be finished, passing, against the version that is
live right now, on the current cases, and not used before. Otherwise it answers 409
with the reason.

## Errors

| Status | `code` | Meaning |
| --- | --- | --- |
| 401 | | Missing, wrong, revoked or expired token (the `detail` says which, once the secret matches) |
| 403 | `token_scope` | The token lacks the scope this route needs (`detail` names it) |
| 403 | `token_not_allowed` | Tokens can't do this at all (managing tokens, deciding approvals) |
| 403 | `promote_not_allowed` | Promotion needs `admin`, or Release access for members |
| 404 | | The agent, version or eval isn't in the token's project |
| 409 | | A precondition failed (identical version, no cases yet, stale eval); `detail` says which |
| 429 | | A rate or quota limit; retry after the `Retry-After` header |
