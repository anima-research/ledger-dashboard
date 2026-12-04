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


import threading
import time

_CACHE_LOCK = threading.Lock()
_CACHE = {
    "body": b"<html><body style='background:#111;color:#888;font-family:sans-serif'>warming up, reload in a few seconds...</body></html>",
    "last_success_ts": None,
    "last_error": None,
    "last_error_ts": None,
    "consecutive_errors": 0,
}


def refresh_once(page_fn=None, now_fn=None):
    """Run a single cache refresh, recording success timestamp or error metadata."""
    render = page_fn if page_fn is not None else page
    clock = now_fn if now_fn is not None else time.time
    try:
        body = render().encode()
        now = clock()
        with _CACHE_LOCK:
            _CACHE["body"] = body
            _CACHE["last_success_ts"] = now
            _CACHE["last_error"] = None
            _CACHE["last_error_ts"] = None
            _CACHE["consecutive_errors"] = 0
        return True
    except Exception as e:
        now = clock()
        with _CACHE_LOCK:
            _CACHE["last_error"] = f"{type(e).__name__}: {e}"
            _CACHE["last_error_ts"] = now
            _CACHE["consecutive_errors"] += 1
        return False


def cache_status(now=None):
    """Return structured freshness/error metadata for the cached dashboard page."""
    ts_now = time.time() if now is None else now
    with _CACHE_LOCK:
        last_ok = _CACHE["last_success_ts"]
        last_err = _CACHE["last_error"]
        last_err_ts = _CACHE["last_error_ts"]
        errs = _CACHE["consecutive_errors"]
    return {
        "ok": last_err is None and last_ok is not None,
        "stale": last_err is not None or last_ok is None,
        "last_success_ts": last_ok,
        "age_s": None if last_ok is None else round(max(0.0, ts_now - last_ok), 3),
        "last_error": last_err,
        "last_error_ts": last_err_ts,
        "consecutive_errors": errs,
    }


def _refresher():
    while True:
        refresh_once()
        time.sleep(60)


def _render_cached_html():
    with _CACHE_LOCK:
        body = _CACHE["body"]
        last_err = _CACHE["last_error"]
        last_ok = _CACHE["last_success_ts"]
    if last_err:
        since = (
            datetime.fromtimestamp(last_ok, timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
            if last_ok is not None else "never"
        )
        banner = (
            f"<div id='stale-banner' style='background:#3a1c1c;color:#ffb4a2;padding:8px 12px;"
            f"border:1px solid #8c2d19;border-radius:6px;margin-bottom:16px;font-size:12.5px'>"
            f"stale data (last refresh: {html.escape(since)}) — refresh error: {html.escape(last_err)}</div>"
        ).encode()
        if b"<body>" in body:
            body = body.replace(b"<body>", b"<body>" + banner, 1)
        else:
            body = banner + body
    return body


class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path in ("/status", "/status.json"):
            payload = json.dumps(cache_status()).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        st = cache_status()
        body = _render_cached_html()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("X-Ledger-Stale", "1" if st["stale"] else "0")
        if st["last_success_ts"] is not None:
            self.send_header("X-Ledger-Last-Success-Ts", str(st["last_success_ts"]))
        if st["last_error"]:
            self.send_header("X-Ledger-Last-Error", st["last_error"].replace("\n", " ")[:200])
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    threading.Thread(target=_refresher, daemon=True).start()
    print(f"ledger dashboard on http://localhost:{PORT} (agent: {SSH_HOST})")
    http.server.ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
