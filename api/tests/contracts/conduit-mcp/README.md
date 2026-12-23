# Conduit MCP contract fixtures (copies)

Copies of Conduit's `contracts/mcp`: what Conduit's gateway really sends for each
MCP exchange Tracebase relies on. `tests/test_conduit_contract.py` serves them from
a stand-in gateway. Don't edit them here: regenerate them in Conduit (its
`contracts/mcp/README.md`), then copy them over and commit:

```sh
scripts/sync-conduit-contracts.sh          # needs a Conduit checkout next to this repo, or CONDUIT_DIR
```

Every file must stay valid JSON:

```sh
# ci-check
for f in api/tests/contracts/conduit-mcp/*.json; do python3 -m json.tool "$f" > /dev/null; done
```
