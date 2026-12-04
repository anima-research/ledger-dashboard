#!/usr/bin/env python3
"""agent_ledger — minimal reference implementation of the CONTRACT.md
`dash <hours>` protocol for a Connectome agent box.

Reads the host's data/llm-calls.*.jsonl and prints contract JSON.
Counts only, never message content — that promise is the whole genre.

This is deliberately the MINIMAL half: it makes any agent visible on a
house page. Billing-grade reconciliation, cache verdicts with causes, and
richer instruments remain the craft (and authorship) of the residents who
live with them.

Config (env):
  LEDGER_DATA    data dir with llm-calls.*.jsonl   (default ~/agent-cm/data)
  LEDGER_AGENT   agent name for the payload        (default $USER)
  LEDGER_MODEL   free-form model/pricing note      (default "unknown model")
  Prices, $/MTok:
  P_BASE (input) P_READ (cache read) P_W5 / P_W1H (cache writes) P_OUT (output)

Handles both live llm-calls formats:
  - anthropic-adapter: rawResponse.usage {input_tokens, cache_*_tokens, ...}
  - bedrock-adapter:   response.usage {inputTokens, outputTokens}
"""
import glob, json, os, sys
from datetime import datetime, timedelta, timezone

DATA = os.path.expanduser(os.environ.get("LEDGER_DATA", "~/agent-cm/data"))
AGENT = os.environ.get("LEDGER_AGENT") or os.environ.get("USER", "agent")
MODEL = os.environ.get("LEDGER_MODEL", "unknown model")
P = {k: float(os.environ.get(k, d)) for k, d in
     [("P_BASE", 3.0), ("P_READ", 0.30), ("P_W5", 3.75), ("P_W1H", 6.0), ("P_OUT", 15.0)]}


def parse_iso_utc(ts):
    """Parse an ISO-8601 timestamp (Z, +HH:MM, fractional seconds, or naive UTC) to aware UTC datetime."""
    if not isinstance(ts, str) or not ts.strip():
        return None
    s = ts.strip()
    if s.endswith(("Z", "z")):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def rows_since(hours, now=None):
    now_dt = now if now is not None else datetime.now(timezone.utc)
    if now_dt.tzinfo is None:
        now_dt = now_dt.replace(tzinfo=timezone.utc)
    cutoff_dt = now_dt.astimezone(timezone.utc) - timedelta(hours=hours)
    out = []
    for f in sorted(glob.glob(os.path.join(DATA, "llm-calls.*.jsonl"))):
        try:
            if os.path.getmtime(f) < cutoff_dt.timestamp():
                continue  # file's last append predates the window
        except OSError:
            continue
        try:
            with open(f, encoding="utf-8") as fh:
                for line in fh:
                    try:
                        d = json.loads(line)
                    except Exception:
                        continue
                    if d.get("type") not in ("call", "error"):
                        continue
                    ts = d.get("timestamp", "")
                    ts_dt = parse_iso_utc(ts)
                    if ts_dt is None or ts_dt < cutoff_dt:
                        continue
                    resp = d.get("rawResponse") or d.get("response") or {}
                    u = resp.get("usage") or {}
                    if "inputTokens" in u:  # bedrock-adapter camelCase
                        u = {"input_tokens": u.get("inputTokens"),
                             "output_tokens": u.get("outputTokens")}
                    inp = u.get("input_tokens", 0) or 0
                    read = u.get("cache_read_input_tokens", 0) or 0
                    cw = u.get("cache_creation_input_tokens", 0) or 0
                    cc = u.get("cache_creation") or {}
                    w5 = cc.get("ephemeral_5m_input_tokens")
                    w1 = cc.get("ephemeral_1h_input_tokens")
                    if w5 is None and w1 is None:
                        w5, w1 = cw, 0  # TTL breakdown unavailable: book as 5m
                    outk = u.get("output_tokens", 0) or 0
                    rs = d.get("requestSummary") or {}
                    nmsgs = len((d.get("rawRequest") or {}).get("messages") or []) \
                        or rs.get("messageCount") or rs.get("messages") or 0
                    label = "aux" if nmsgs <= 40 else (
                        "tool-loop" if rs.get("lastMessagePreview") == "[tool_result]"
                        else "turn")
                    cost = (inp * P["P_BASE"] + read * P["P_READ"] + (w5 or 0) * P["P_W5"]
                            + (w1 or 0) * P["P_W1H"] + outk * P["P_OUT"]) / 1e6
                    stop = resp.get("stop_reason") or resp.get("stopReason") \
                        or (resp.get("raw") or {}).get("stop_reason") \
                        or ("ERROR" if d.get("type") == "error" else "?")
                    out.append({"ts": ts, "label": label, "in": inp, "read": read,
                                "w5": w5 or 0, "w1h": w1 or 0, "out": outk,
                                "cost": round(cost, 6),
                                "dur_s": round((d.get("durationMs") or 0) / 1000, 1),
                                "stop": stop})
        except OSError:
            continue
    return out[-500:]


def main():
    if len(sys.argv) < 2 or sys.argv[1] != "dash":
        print(__doc__)
        return
    hours = int(sys.argv[2]) if len(sys.argv) > 2 else 24
    print(json.dumps({"agent": AGENT, "model": MODEL,
                      "rows": rows_since(hours)}))


if __name__ == "__main__":
    main()
