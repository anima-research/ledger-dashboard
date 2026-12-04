#!/usr/bin/env python3
"""house_ledger — one page for every agent's spend and turns, across boxes.

Multi-agent operator viewer for the CONTRACT.md dash protocol. Each registry
line is (name, ssh host, command); the viewer is price- and provider-agnostic
— it renders what each agent's own ledger said about itself.

Run:  HOUSE_REGISTRY=agents.json python3 house_ledger.py         # port 7360
Demo: HOUSE_DEMO=1 python3 house_ledger.py                       # no ssh, canned data
Env:  HOUSE_PORT, HOUSE_REGISTRY, HOUSE_CACHE_TTL (seconds, default 150)

Dry surface: numbers only, no prescriptions."""
import html, http.server, json, subprocess, urllib.parse
from collections import defaultdict
from datetime import datetime, timezone

import os
PORT = int(os.environ.get("HOUSE_PORT", "7360"))
DEMO = os.environ.get("HOUSE_DEMO") == "1"
REG = os.path.expanduser(os.environ.get("HOUSE_REGISTRY", "agents.json"))
LABEL_COLOR = {"turn": "#2e7d32", "tool-loop": "#546e7a", "aux": "#8d6e63"}
HOURS_CHOICES = [6, 12, 24, 72]

import threading, time
from concurrent.futures import ThreadPoolExecutor

def _fetch_one(a, hours):
    try:
        r = subprocess.run(["ssh", a["host"], a["cmd"].format(hours=hours)],
                           capture_output=True, text=True, timeout=60)
        return json.loads(r.stdout.strip())
    except Exception as e:
        return {"agent": a["name"], "error": f"unreachable: {type(e).__name__}",
                "rows": [], "model": "?"}

def fetch(hours):
    if DEMO:
        with open(os.path.join(os.path.dirname(__file__) or ".", "sample_house.json"), encoding="utf-8") as fh:
            return json.load(fh)
    with open(REG, encoding="utf-8") as fh:
        agents = json.load(fh)["agents"]
    with ThreadPoolExecutor(max_workers=6) as ex:
        return list(ex.map(lambda a: _fetch_one(a, hours), agents))

# Snapshot cache: pages render instantly from the last snapshot; a background
# thread keeps the default window warm, other windows refresh on demand.
CACHE = {}          # hours -> (unix_ts, data)
CACHE_TTL = int(os.environ.get("HOUSE_CACHE_TTL", "150"))
_LOCK = threading.Lock()
_REFRESHING = set()

def get_data(hours):
    now = time.time()
    with _LOCK:
        hit = CACHE.get(hours)
    if hit and now - hit[0] < CACHE_TTL:
        return hit[1], hit[0]
    if hit:
        _kick_refresh(hours)
        return hit[1], hit[0]
    data = fetch(hours)
    with _LOCK:
        CACHE[hours] = (time.time(), data)
        return data, CACHE[hours][0]

def _kick_refresh(hours):
    with _LOCK:
        if hours in _REFRESHING: return
        _REFRESHING.add(hours)
    def run():
        try:
            data = fetch(hours)
            with _LOCK:
                CACHE[hours] = (time.time(), data)
        finally:
            with _LOCK:
                _REFRESHING.discard(hours)
    threading.Thread(target=run, daemon=True).start()

def _warm_loop():
    while True:
        try:
            data = fetch(24)
            with _LOCK:
                CACHE[24] = (time.time(), data)
        except Exception:
            pass
        time.sleep(120)

threading.Thread(target=_warm_loop, daemon=True).start()

def rollup(rows):
    return {"calls": len(rows),
            "cost": sum(r["cost"] for r in rows),
            "in": sum(r["in"] for r in rows),
            "read": sum(r.get("read", 0) for r in rows),
            "write": sum((r.get("w5", 0) or 0) + (r.get("w1h", 0) or 0) for r in rows),
            "out": sum(r["out"] for r in rows)}

def render_rows(rows, local_tz, limit=40):
    out = ""
    for r in list(reversed(rows))[:limit]:
        try:
            ts = datetime.fromisoformat(str(r["ts"]).replace("Z", "+00:00"))
            tl = ts.astimezone(local_tz).strftime("%m-%d %H:%M:%S")
        except Exception:
            tl = "?"
        c = LABEL_COLOR.get(r["label"], "#555")
        out += (f"<tr><td>{tl}</td>"
                f"<td style='color:{c}'>{html.escape(str(r['label']))}</td>"
                f"<td class=n>{r['in']:,}</td><td class=n>{r.get('read',0):,}</td>"
                f"<td class=n>{(r.get('w5',0) or 0)+(r.get('w1h',0) or 0):,}</td>"
                f"<td class=n>{r['out']:,}</td><td class=n>${r['cost']:.3f}</td>"
                f"<td class=n>{r['dur_s']}</td><td>{html.escape(str(r['stop']))}</td></tr>")
    return out

def page(hours, selected):
    data, snap_ts = get_data(hours)
    snap_age = int(time.time() - snap_ts)
    local_tz = datetime.now().astimezone().tzinfo
    tz_name = datetime.now().astimezone().strftime("%Z")
    total = sum(rollup(d["rows"])["cost"] for d in data)

    def qs(h, ag): return f"?hours={h}&agent={urllib.parse.quote(ag)}"
    hours_nav = " &middot; ".join(
        f"<b>{h}h</b>" if h == hours else f"<a href='{qs(h, selected)}'>{h}h</a>"
        for h in HOURS_CHOICES)
    names = ["all"] + [d["agent"] for d in data]
    agent_nav = " &middot; ".join(
        f"<b>{html.escape(n)}</b>" if n == selected else f"<a href='{qs(hours, n)}'>{html.escape(n)}</a>"
        for n in names)

    chips = ""
    for d in data:
        ru = rollup(d["rows"])
        err = f" <span style='color:#c62828'>({html.escape(d['error'])})</span>" if d.get("error") else ""
        chips += (f"<span class=chip><a href='{qs(hours, d['agent'])}'>"
                  f"{html.escape(d['agent'])}</a> ${ru['cost']:.2f} / {ru['calls']}c{err}</span> ")

    sections = ""
    shown = data if selected == "all" else [d for d in data if d["agent"] == selected]
    for d in shown:
        ru = rollup(d["rows"])
        sections += f"""
        <section><h2>{html.escape(d['agent'])}
          <span class=roll>{html.escape(d.get('model','?'))} &middot; last {hours}h:
          {ru['calls']} calls &middot; ${ru['cost']:.2f} &middot;
          in {ru['in']:,} / read {ru['read']:,} / write {ru['write']:,} / out {ru['out']:,}</span></h2>
        <table><tr><th>{tz_name}</th><th>label</th><th>in</th><th>read</th><th>write</th>
        <th>out</th><th>cost</th><th>dur s</th><th>stop</th></tr>
        {render_rows(d['rows'], local_tz)}</table></section>"""

    now = f"snapshot {snap_age}s old" if snap_age > 5 else "live"
    return f"""<!doctype html><meta charset=utf-8>
<title>house ledger</title>
<style>
 body{{font:14px/1.5 ui-monospace,Menlo,monospace;margin:24px auto;max-width:960px;
      background:#fbfaf7;color:#222;padding:0 16px}}
 h1{{font-size:17px}} h2{{font-size:15px;margin:26px 0 6px}}
 .roll{{font-weight:400;color:#666;font-size:12.5px;margin-left:10px}}
 .nav{{color:#666;margin:6px 0}} .nav a{{color:#2a5db0;text-decoration:none}}
 .chip{{display:inline-block;border:1px solid #ddd8cc;border-radius:999px;
       padding:2px 10px;margin:2px 4px 2px 0;font-size:12.5px}}
 .chip a{{color:#2a5db0;text-decoration:none}}
 table{{border-collapse:collapse;width:100%}}
 td,th{{text-align:left;padding:3px 9px 3px 0;border-bottom:1px solid #e5e2da;font-size:12.5px}}
 th{{color:#999;font-weight:600}} .n{{text-align:right;font-variant-numeric:tabular-nums}}
 @media(prefers-color-scheme:dark){{body{{background:#151412;color:#d9d6cc}}
   td,th{{border-color:#2c2a26}} .chip{{border-color:#3a372f}}}}
</style>
<h1>house ledger <span class=roll>{now} &middot; <a href="">reload</a></span></h1>
<div class=nav>window: {hours_nav} &nbsp;&nbsp; agent: {agent_nav}</div>
<p><b>house total, last {hours}h: ${total:.2f}</b></p>
<p>{chips}</p>
{sections}
"""

class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
        hours = int(q.get("hours", ["24"])[0])
        hours = hours if hours in HOURS_CHOICES else 24
        selected = q.get("agent", ["all"])[0]
        body = page(hours, selected).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def log_message(self, *a): pass

if __name__ == "__main__":
    print(f"house ledger on http://localhost:{PORT}")
    http.server.ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
