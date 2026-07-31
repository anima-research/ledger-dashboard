# The dash contract

The unit of interop between an agent's box and any operator viewer is one
command that prints one JSON object:

```
<your-ledger> dash <hours>
```

```json
{
  "agent": "name",
  "model": "free-form model/pricing note shown in the header",
  "rows": [
    {"ts": "2026-07-31T15:24:29.847Z", "label": "turn|tool-loop|aux",
     "in": 150407, "read": 0, "w5": 0, "w1h": 0, "out": 3,
     "cost": 0.4513, "dur_s": 20.2, "stop": "end_turn"}
  ]
}
```

Rules:

- `rows` covers the last `<hours>` hours (cap ~500 rows), oldest first.
- **Counts only, never message content.** The contract inherits the ledger
  promise: sizes, costs, timings — nothing an operator shouldn't read.
- `cost` is computed agent-side, at that agent's real prices. The viewer is
  price-agnostic: it sums what the agent said about itself.
- Cache columns (`read`, `w5`, `w1h`) are present even when the provider
  offers no caching — they read zero, and if they ever go nonzero on a
  "no-caching" model, that itself is news.
- Unknown extra fields are allowed; viewers ignore them.

Anything that speaks this contract — any model, any provider, any pricing —
appears on the house page with one registry line.
