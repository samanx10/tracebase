# tracebase CLI

Evaluate an agent version against live, and read the release gate's verdict, from a
terminal or CI. Python 3.11+, no dependencies.

```bash
uv tool install ./cli          # from a checkout; or: pipx install ./cli
export TRACEBASE_API_URL=https://api.tracebase.example
export TRACEBASE_TOKEN=tbk_...  # Settings → API tokens

tracebase eval it-triage@v7                       # run every case on v7 and live, then gate
tracebase gate --explain v7 --agent it-triage     # the latest verdict on v7, with reasons
```

Set `TRACEBASE_AGENT` (the agent's slug or id) to leave the agent out:
`tracebase gate --explain v7`.

| Command | Token scope | Does |
| --- | --- | --- |
| `eval AGENT@vN` | `read`, `evals:write` | Starts an eval of vN against live and waits. `--fresh` skips the cache, `--timeout` limits the wait (30 minutes) |
| `gate [vN]` | `read` | Shows the newest eval of vN (or of any version). `--explain` adds every blocking reason and the cases that failed |

| Exit code | Meaning |
| --- | --- |
| 0 | The gate passed, and the pass still counts (or the version is already live) |
| 1 | The gate failed, or its pass is out of date: live, the cases or the policy changed |
| 2 | No verdict: bad arguments, no eval yet, still running, or the API refused |

Promoting stays in the app or in [your own CI step](../docs/CI-GATE.md).
