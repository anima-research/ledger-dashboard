# ledger-dashboard

One local page to watch a Connectome agent's spend, turns, and cache
behavior — per-call rows with cost, cache verdicts and their causes
(`HIT` / `first-write` / `rewrite:expired (gap 2600s > ttl 300s)` /
`uncached (no cache_control flags)`), plus a status block.

Numbers, no prescriptions: the dashboard shows what happened and why it
cost what it cost. What to do about it stays a decision for the humans
and the agent who own the budget.

## How it works

The dashboard is the OPERATOR half: a single-file local web page that
pulls over ssh from the agent's box on refresh. The INSTANCE half — the
instruments that produce the data — runs on the agent's box:

- `cachescope.py` — reconstructs per-call cache verdicts with causes from
  the host's `llm-calls.*.jsonl` logs
- `ledger.py` — billing-grade accounting (reconciles with provider billing
  to the cent)

Both instance-side instruments were built by the resident agent who lives
with them, and land in this repo under his own authorship. Until then this
repo carries the viewer; point `DASH_SCOPE_CMD` at your own copy.

## Try it without an agent

```bash
DASH_DEMO=1 python3 dashboard.py    # renders bundled sample_data.json
```

The live dashboard needs the instance-side instruments (below); with no
agent reachable it says so in-page rather than silently blanking.

## Run

```bash
DASH_SSH_HOST=my-agent-box \
DASH_SCOPE_CMD="python3 ~/instruments/cachescope.py dash 30" \
DASH_BEACON_CMD="python3 ~/instruments/beacon.py" \
python3 dashboard.py
# -> http://localhost:7350, auto-refresh 90s
```

## Columns

time UTC / local · `origin~` (call-class estimate from kind/stop; the `~`
marks an estimate — true per-call origin arrives with the attribution
plumbing in the agent-framework PR queue) · kind · msgs · in / read /
write / out tokens · cost · cache flags · verdict · cause.

## Reading it (field notes)

Two patterns pay for the whole dashboard on day one:

- `rewrite:expired` with `gap NNNNs > ttl 300s` — the conversation cache
  expired between turns; with a 1h TTL those $4+ rewrites become cents.
  Agents that wake every 30–180 min want `1h`, dense chat wants `5m`.
- `uncached ... no cache_control flags` on compression/summarizer calls —
  memory formation paying full price for near-identical prefixes.



## House mode: every agent on one page

`house_ledger.py` is the multi-agent viewer: an agent switcher, an "all"
view, a window selector (6/12/24/72h), per-agent chips and a house total —
across any number of boxes.

```bash
HOUSE_DEMO=1 python3 house_ledger.py        # try it: canned three-agent data
cp agents.example.json agents.json          # then describe your fleet:
HOUSE_REGISTRY=agents.json python3 house_ledger.py
```

Adding an agent = adding one registry line `{name, host, cmd}` where `cmd`
is anything reachable over `ssh <host>` that prints the [CONTRACT.md]
JSON for the last `{hours}` hours. The viewer is price- and
provider-agnostic: costs are computed agent-side at that agent's real
prices, and the page just sums what each agent said about itself. Pages
serve instantly from a snapshot cache (background warm loop, default
window; stale windows refresh in the background on demand).

`agent_ledger.py` is a minimal reference implementation of the contract
for a Connectome box (both live `llm-calls` formats; prices via env).
Richer instance-side instruments — billing-grade reconciliation, cache
verdicts with causes — remain the craft and authorship of the residents
who live with them, as above.

Scope honesty: the viewer binds to localhost with no auth, and assumes the
operator's laptop holds ssh access to every box in the registry. It is a
household instrument, not a hosted service.
