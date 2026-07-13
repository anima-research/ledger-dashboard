#!/usr/bin/env python3
"""ledger dashboard — one local page to watch a Connectome agent's expenses,
turns, and cache behavior. Pulls over ssh from the agent's box; renders
per-call rows with cache verdicts and causes. Numbers, no prescriptions.

Config (env):
  DASH_SSH_HOST     ssh alias/host of the agent box (default: agent)
  DASH_PORT         local port (default 7350)
  DASH_SCOPE_CMD    remote command producing cachescope dash JSON
                    (default: python3 ~/instruments/cachescope.py dash 30)
  DASH_BEACON_CMD   remote command for the status block (optional)

Instance-side instruments (cachescope.py: per-call cache verdicts with
causes; ledger.py: billing-grade accounting) were built by the resident
agent who lives with them and arrive in this repo under his own name."""
import html
import http.server
import json
import subprocess
from datetime import datetime, timezone

import os
SSH_HOST = os.environ.get("DASH_SSH_HOST", "agent")
PORT = int(os.environ.get("DASH_PORT", "7350"))
SCOPE_CMD = os.environ.get("DASH_SCOPE_CMD", "python3 ~/instruments/cachescope.py dash 30")
BEACON_CMD = os.environ.get("DASH_BEACON_CMD", "true")


def sh(cmd, timeout=25):
    try:
        r = subprocess.run(["ssh", SSH_HOST, cmd], capture_output=True, text=True, timeout=timeout)
        return r.stdout
    except Exception as e:
        return f"(unavailable: {e})"


VERDICT_COLOR = {
    "HIT": "#2e7d32", "hit+extend": "#558b2f", "uncached": "#8d6e63",
    "rewrite:expired": "#e65100", "rewrite:prefix-mutated": "#c62828",
    "rewrite:prefix-truncated": "#c62828", "rewrite:unexplained": "#6a1b9a",
    "first-write": "#546e7a", "ERROR": "#b71c1c", "empty": "#777",
}


def page():
    # one ssh round-trip for all three instruments
    if os.environ.get("DASH_DEMO"):
        import pathlib
        demo = pathlib.Path(__file__).parent / "sample_data.json"
        combined = demo.read_text() + "=====SPLIT=====\n(demo beacon: sample data, no live agent)"
    else:
        combined = sh(f"{SCOPE_CMD}; echo '=====SPLIT====='; {BEACON_CMD}", timeout=40)
    parts = combined.split("=====SPLIT=====")
    HINT = ("(no data — the instance-side instruments aren't reachable. "
            "This repo ships the VIEWER only; cachescope.py / ledger.py / "
            "beacon.py run on the agent's box and arrive under their author's "
            "name. Point DASH_SCOPE_CMD / DASH_BEACON_CMD at your copy, or set "
            "DASH_DEMO=1 to render bundled sample data.)")
    beacon = parts[1].strip() if len(parts) > 1 and parts[1].strip() else HINT
    try:
        payload = json.loads(parts[0])
        rows = payload["rows"]
        summary = json.dumps(payload["summary"], indent=1, ensure_ascii=False)
    except Exception:
        rows, summary = [], HINT

    today = datetime.now(timezone.utc).date().isoformat()
    cost_today = sum(r["cost"] for r in rows if str(r["ts"]).startswith(today))
    local_tz = datetime.now().astimezone().tzinfo
    local_tz_name = datetime.now().astimezone().strftime("%Z")
    tr = ""
    for r in reversed(rows):
        c = VERDICT_COLOR.get(r["verdict"], "#555")
        # local-time column: parse the UTC ts, render in the laptop's zone
        try:
            ts_utc = datetime.fromisoformat(str(r["ts"]).replace("Z", "+00:00"))
            if ts_utc.tzinfo is None:
                ts_utc = ts_utc.replace(tzinfo=timezone.utc)
            t_local = ts_utc.astimezone(local_tz).strftime("%H:%M:%S")
        except Exception:
            t_local = "?"
        # origin~ column: CLASS ESTIMATE from kind/stop (marked ~ per the
        # no-silent-fallbacks law: estimate shown AS estimate). The honest
        # per-call origin (heartbeat / message:channel / compression /
        # parent-turn linkage) lands with the P2 trigger-plumbing.
        stop = str(r.get("stop") or "")
        kind = str(r.get("kind") or "")
        if stop == "tool_use":
            origin = "tool-step~"
        elif kind == "stream":
            origin = "turn~"
        elif kind == "complete":
            origin = "aux~"
        else:
            origin = "?~"
        tr += (f"<tr><td>{html.escape(str(r['ts'])[11:19])}</td>"
               f"<td>{html.escape(t_local)}</td>"
               f"<td>{html.escape(origin)}</td>"
               f"<td>{html.escape(r['kind'] or '?')}</td>"
               f"<td class='n'>{r['nmsgs']}</td><td class='n'>{r['in']:,}</td>"
               f"<td class='n'>{r['read']:,}</td><td class='n'>{r['w']:,}</td>"
               f"<td class='n'>{r['out']:,}</td><td class='n'>${r['cost']:.3f}</td>"
               f"<td>{html.escape(r['flags'])}</td>"
               f"<td style='color:{c};font-weight:600'>{html.escape(r['verdict'])}</td>"
               f"<td class='cause'>{html.escape(r['cause'])}</td></tr>")

    return f"""<!doctype html><html><head><meta charset="utf-8">
<title>ledger dashboard</title><meta http-equiv="refresh" content="90">
<style>
body{{font:14px/1.5 -apple-system,sans-serif;margin:24px;background:#111;color:#ddd}}
h1{{font-size:18px}} h2{{font-size:15px;margin-top:28px;color:#aaa}}
table{{border-collapse:collapse;width:100%;font-size:12.5px}}
td,th{{padding:3px 8px;border-bottom:1px solid #2a2a2a;text-align:left;white-space:nowrap}}
td.n{{text-align:right;font-variant-numeric:tabular-nums}}
td.cause{{color:#999;white-space:normal}}
pre{{background:#1a1a1a;padding:12px;border-radius:6px;font-size:12.5px;overflow-x:auto}}
.stat{{display:inline-block;margin-right:28px;font-size:22px}}
.stat small{{display:block;font-size:11px;color:#888}}
</style></head><body>
<h1>ledger dashboard <small style="color:#666;font-size:12px">refreshed {datetime.now().strftime('%H:%M:%S')} local · auto 90s</small></h1>
<div>
 <span class="stat">${cost_today:.2f}<small>cost today (last-30-call window)</small></span>
 <span class="stat">{len(rows)}<small>calls shown</small></span>
</div>
<h2>last calls — cache verdicts</h2>
<table><tr><th>time UTC</th><th>time {local_tz_name}</th><th>origin~</th><th>kind</th><th>msgs</th><th>in</th><th>read</th><th>write</th><th>out</th><th>cost</th><th>flags</th><th>verdict</th><th>cause</th></tr>{tr}</table>
<div style="color:#777;font-size:11.5px;margin-top:4px">origin~ — call-class estimate from kind/stop (~ marks an estimate); true per-call origin (heartbeat / message:channel / compression / parent turn) arrives with trigger plumbing (P2)</div>
<h2>summary (last 200 calls)</h2><pre>{html.escape(summary)}</pre>
<h2>beacon</h2><pre>{html.escape(beacon)}</pre>
</body></html>"""


_CACHE = {"body": b"<html><body style='background:#111;color:#888;font-family:sans-serif'>warming up, reload in a few seconds...</body></html>"}


def _refresher():
    import time
    while True:
        try:
            _CACHE["body"] = page().encode()
        except Exception:
            pass
        time.sleep(60)


class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        body = _CACHE["body"]
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    import threading
    threading.Thread(target=_refresher, daemon=True).start()
    print(f"ledger dashboard on http://localhost:{PORT} (agent: {SSH_HOST})")
    http.server.ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
