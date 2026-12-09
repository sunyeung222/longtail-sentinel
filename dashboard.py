#!/usr/bin/env python3
"""LongTail Sentinel dashboard — stdlib-only web view of the agent's state.

  python3 dashboard.py            # http://localhost:8765
  python3 dashboard.py --port 9000

Serves state/latest.json (written by `sentinel.py scan`) as a live table.
Data: CoinGecko API. Scores are Sentinel's own model, not CoinGecko fields.
"""

import argparse
import html
import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

STATE = Path(__file__).resolve().parent / "state"

PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>LongTail Sentinel — Solana long-tail risk agent</title>
<style>
body{font-family:system-ui,sans-serif;background:#0b1020;color:#e6e9f2;margin:2rem}
h1{font-size:1.4rem} .sub{color:#9aa3b8}
table{border-collapse:collapse;width:100%;margin-top:1rem}
th,td{padding:.45rem .6rem;border-bottom:1px solid #26304d;text-align:left}
.WATCH{color:#4ade80;font-weight:700}.CAUTION{color:#facc15;font-weight:700}
.AVOID{color:#f87171;font-weight:700}
.bar{height:8px;background:#26304d;border-radius:4px;min-width:90px}
.fill{height:8px;border-radius:4px;background:#38bdf8}
small{color:#9aa3b8}
</style></head><body>
<h1>🛡 LongTail Sentinel</h1>
<p class="sub">Autonomous risk agent for Solana's long tail · scan at __TS__ ·
__CALLS__ CoinGecko API calls · data: CoinGecko API ·
scores are Sentinel's own model, not CoinGecko fields · paper only</p>
<table><tr><th>Verdict</th><th>Score</th><th>Pool</th><th>Liquidity</th>
<th>24h volume</th><th>1h</th><th>24h</th><th>Why</th></tr>
__ROWS__</table>
<h2>Paper portfolio</h2>__PAPER__
<p><small>Not financial advice. Sentinel never signs transactions.</small></p>
</body></html>"""


def render() -> str:
    snap_path = STATE / "latest.json"
    if not snap_path.exists():
        return ("<h1>LongTail Sentinel</h1><p>No scan yet — run "
                "<code>python3 sentinel.py scan</code> first.</p>")
    snap = json.loads(snap_path.read_text())
    rows = ""
    for r in snap["results"]:
        rows += (
            f"<tr><td class='{r['verdict']}'>{r['verdict']}</td>"
            f"<td>{r['score']:.1f}<div class='bar'><div class='fill' "
            f"style='width:{r['score']:.0f}%'></div></div></td>"
            f"<td>{html.escape(r['name'])}</td>"
            f"<td>${r['liquidity_usd']:,.0f}</td>"
            f"<td>${r['volume_h24']:,.0f}</td>"
            f"<td>{r['change_h1']:+.1f}%</td><td>{r['change_h24']:+.1f}%</td>"
            f"<td><small>{html.escape('; '.join(r['reasons'][:3]))}</small></td></tr>")
    positions = snap["paper"].get("positions", {})
    if positions:
        paper = "<ul>" + "".join(
            f"<li>{html.escape(p['symbol'])}: PnL {p['pnl_pct']:+.2f}% "
            f"since {p['entry_ts'][:10]}</li>" for p in positions.values()) + "</ul>"
    else:
        paper = "<p>No open paper positions yet.</p>"
    return (PAGE.replace("__TS__", snap["ts"])
                .replace("__CALLS__", str(snap["api_calls"]))
                .replace("__ROWS__", rows)
                .replace("__PAPER__", paper))


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/api/latest":
            body = (STATE / "latest.json").read_bytes() \
                if (STATE / "latest.json").exists() else b"{}"
            ctype = "application/json"
        else:
            body = render().encode()
            ctype = "text/html; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    args = ap.parse_args()
    print(f"LongTail Sentinel dashboard: http://localhost:{args.port}")
    HTTPServer(("127.0.0.1", args.port), Handler).serve_forever()
