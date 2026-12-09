#!/usr/bin/env python3
"""LongTail Sentinel — an autonomous risk agent for Solana's long tail.

Built for Long Tail: a CoinGecko API Hackathon on Solana (Superteam Earn),
AI Agents track. The agent runs unattended on a schedule and, each cycle:

  1. Scans Solana DEX pools through the CoinGecko API (megafilter screen,
     trending pools, brand-new pools).
  2. Enriches candidate tokens with safety data (GT Score, mint/freeze
     authority, holder concentration).
  3. Scores every candidate with its own transparent risk model
     (0-100; the score is Sentinel's, not a CoinGecko field) and issues a
     WATCH / CAUTION / AVOID verdict with human-readable reasons.
  4. Keeps a persistent watchlist and decision log, and runs a paper
     portfolio: equal-weight paper positions on WATCH verdicts, marked to
     market every cycle, so its judgement is auditable over time.
  5. Writes a Markdown brief a human (or another agent) can act on.

Paper only. Sentinel never signs or sends transactions.

Usage:
  COINGECKO_API_KEY=CG-... python3 sentinel.py scan     # one agent cycle
  COINGECKO_API_KEY=CG-... python3 sentinel.py brief    # print latest brief
  COINGECKO_API_KEY=CG-... python3 sentinel.py status   # watchlist + paper PnL

Standard library only — a judge can run it with nothing but Python 3.10+.
Data: CoinGecko API (https://www.coingecko.com/en/api).
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
STATE = ROOT / "state"
BASE = os.environ.get("COINGECKO_BASE_URL", "https://pro-api.coingecko.com/api/v3")
NETWORK = "solana"

# Tokens that are infrastructure, not "long tail" candidates.
INFRA_SYMBOLS = {"SOL", "WSOL", "USDC", "USDT", "USDS", "DAI", "WBTC", "WETH", "CBBTC",
                 "PYUSD", "FDUSD", "TUSD", "USDE", "USD1", "EURC"}


def api_key() -> str:
    key = os.environ.get("COINGECKO_API_KEY", "").strip()
    if not key:
        key_file = os.environ.get("COINGECKO_API_KEY_FILE", "")
        if key_file and Path(key_file).exists():
            key = Path(key_file).read_text().strip()
    if not key:
        sys.exit("Set COINGECKO_API_KEY (see env.example). "
                 "Hackathon builders claim a free Analyst key via the access form.")
    return key


class CoinGecko:
    """Minimal CoinGecko API client with retry/backoff. Every number the
    agent reports comes from one of these calls."""

    def __init__(self, key: str):
        self.key = key
        self.calls = 0

    def get(self, path: str, params: dict | None = None) -> dict:
        url = BASE + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        last = None
        for attempt in range(4):
            req = urllib.request.Request(url, headers={
                "x-cg-pro-api-key": self.key, "accept": "application/json"})
            try:
                self.calls += 1
                with urllib.request.urlopen(req, timeout=30) as resp:
                    return json.loads(resp.read())
            except urllib.error.HTTPError as e:
                body = e.read().decode(errors="replace")[:300]
                if e.code == 429:
                    wait = 10 * (attempt + 1)
                    print(f"  rate limited (429), backing off {wait}s", file=sys.stderr)
                    time.sleep(wait)
                    last = RuntimeError(f"HTTP 429 {body}")
                    continue
                raise RuntimeError(f"HTTP {e.code} on {path}: {body}") from e
            except (urllib.error.URLError, ConnectionError, TimeoutError) as e:
                last = e
                time.sleep(3 * (attempt + 1))
        raise RuntimeError(f"CoinGecko request failed after retries: {path}: {last}")

    def megafilter(self, page: int = 1) -> list[dict]:
        """Analyst+ screen: Solana pools with real liquidity and activity."""
        data = self.get("/onchain/pools/megafilter", {
            "networks": NETWORK, "page": page,
            "checks": "good_gt_score",
            "reserve_in_usd_min": 20000,
            "h24_volume_usd_min": 10000,
            "sort": "h24_volume_usd_desc",
        })
        return data.get("data", [])

    def trending_pools(self) -> list[dict]:
        return self.get(f"/onchain/networks/{NETWORK}/trending_pools",
                        {"page": 1}).get("data", [])

    def new_pools(self) -> list[dict]:
        return self.get(f"/onchain/networks/{NETWORK}/new_pools",
                        {"page": 1}).get("data", [])

    def token_info(self, address: str) -> dict:
        data = self.get(f"/onchain/networks/{NETWORK}/tokens/{address}/info")
        return data.get("data", {}).get("attributes", {})

    def token_price(self, addresses: list[str]) -> dict:
        if not addresses:
            return {}
        joined = ",".join(addresses[:30])
        data = self.get(f"/onchain/simple/networks/{NETWORK}/token_price/{joined}")
        return data.get("data", {}).get("attributes", {}).get("token_prices", {})


def fnum(value, default=0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def pool_candidate(pool: dict, source: str) -> dict | None:
    """Normalise a pool record into a candidate, or None if not long-tail."""
    attrs = pool.get("attributes", {})
    rels = pool.get("relationships", {})
    base = (rels.get("base_token", {}).get("data") or {}).get("id", "")
    # Relationship ids look like "solana_<address>".
    address = base.split("_", 1)[1] if "_" in base else base
    name = attrs.get("name", "")
    symbol = name.split("/")[0].strip().upper() if "/" in name else name.strip().upper()
    if not address or symbol in INFRA_SYMBOLS:
        return None
    volume = attrs.get("volume_usd") or {}
    change = attrs.get("price_change_percentage") or {}
    created = attrs.get("pool_created_at")
    age_hours = None
    if created:
        try:
            born = datetime.fromisoformat(created.replace("Z", "+00:00"))
            age_hours = (datetime.now(timezone.utc) - born).total_seconds() / 3600
        except ValueError:
            pass
    return {
        "address": address,
        "pool": attrs.get("address"),
        "name": name,
        "symbol": symbol,
        "source": source,
        "price_usd": fnum(attrs.get("base_token_price_usd")),
        "liquidity_usd": fnum(attrs.get("reserve_in_usd")),
        "fdv_usd": fnum(attrs.get("fdv_usd")),
        "volume_h24": fnum(volume.get("h24")),
        "volume_h1": fnum(volume.get("h1")),
        "change_h1": fnum(change.get("h1")),
        "change_h24": fnum(change.get("h24")),
        "age_hours": age_hours,
        "dex": (rels.get("dex", {}).get("data") or {}).get("id"),
    }


def score_candidate(c: dict, info: dict) -> tuple[float, str, list[str]]:
    """Sentinel's own risk model. 0-100, higher = safer to watch.

    Components (weights): GT Score 25, authority safety 20, holder
    concentration 15, liquidity depth 15, volume/liquidity health 10,
    pool age 10, FDV/liquidity sanity 5. Every component emits a reason
    so a human can audit the verdict. This score is computed by
    LongTail Sentinel; it is not a CoinGecko field.
    """
    reasons: list[str] = []
    score = 0.0

    gt = info.get("gt_score")
    if gt is not None:
        score += 25 * max(0.0, min(1.0, fnum(gt) / 100))
        reasons.append(f"GT Score {fnum(gt):.0f}/100")
    else:
        reasons.append("no GT Score yet")

    mint = str(info.get("mint_authority", "")).lower()
    freeze = str(info.get("freeze_authority", "")).lower()
    if mint == "no" and freeze == "no":
        score += 20
        reasons.append("mint + freeze authority revoked")
    elif mint == "no" or freeze == "no":
        score += 8
        reasons.append(f"authority risk: mint={mint or '?'}, freeze={freeze or '?'}")
    else:
        reasons.append(f"AUTHORITY ACTIVE: mint={mint or '?'}, freeze={freeze or '?'}")

    holders = info.get("holders") or {}
    dist = holders.get("distribution_percentage") or {}
    top10 = dist.get("top_10")
    if top10 is not None:
        top10 = fnum(top10)
        score += 15 * max(0.0, min(1.0, (90 - top10) / 70))
        reasons.append(f"top-10 holders {top10:.1f}% of {holders.get('count', '?')} holders")
    else:
        score += 4
        reasons.append("holder distribution unknown")

    liq = c["liquidity_usd"]
    score += 15 * max(0.0, min(1.0, math.log10(max(liq, 1)) / 6))  # $1M -> full
    reasons.append(f"liquidity ${liq:,.0f}")

    ratio = c["volume_h24"] / liq if liq > 0 else 0.0
    if 0.2 <= ratio <= 5:
        score += 10
        reasons.append(f"24h volume/liquidity {ratio:.2f}x (healthy turnover)")
    elif ratio > 5:
        score += 3
        reasons.append(f"24h volume/liquidity {ratio:.1f}x (wash-trade territory)")
    else:
        score += 5
        reasons.append(f"24h volume/liquidity {ratio:.2f}x (quiet)")

    age = c["age_hours"]
    if age is None:
        score += 3
    elif age >= 24 * 30:
        score += 10
        reasons.append(f"pool age {age/24:.0f}d")
    elif age >= 72:
        score += 7
        reasons.append(f"pool age {age/24:.1f}d")
    elif age >= 6:
        score += 4
        reasons.append(f"pool age {age:.0f}h (young)")
    else:
        reasons.append(f"pool age {age:.1f}h (brand new)")

    fdv = c["fdv_usd"]
    if fdv > 0 and liq > 0:
        mult = fdv / liq
        if mult <= 20:
            score += 5
        elif mult <= 100:
            score += 2
            reasons.append(f"FDV/liquidity {mult:.0f}x (thin float)")
        else:
            reasons.append(f"FDV/liquidity {mult:.0f}x (exit liquidity is a mirage)")

    if abs(c["change_h1"]) > 50:
        score -= 8
        reasons.append(f"1h move {c['change_h1']:+.0f}% (parabolic/unstable)")

    score = max(0.0, min(100.0, score))
    verdict = "WATCH" if score >= 62 else "CAUTION" if score >= 45 else "AVOID"
    return round(score, 1), verdict, reasons


# ------------------------------------------------------------------ state --
def load_json(path: Path, default):
    if path.exists():
        try:
            return json.loads(path.read_text())
        except json.JSONDecodeError:
            pass
    return default


def save_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=1))


def mark_to_market(cg: CoinGecko, paper: dict) -> dict:
    """Revalue open paper positions with live CoinGecko prices."""
    positions = paper.get("positions", {})
    if not positions:
        return paper
    prices = cg.token_price(list(positions.keys()))
    for addr, pos in positions.items():
        now = fnum(prices.get(addr))
        if now > 0:
            pos["last_price"] = now
            pos["pnl_pct"] = round((now / pos["entry_price"] - 1) * 100, 2) \
                if pos["entry_price"] > 0 else None
    return paper


def run_scan(cg: CoinGecko, enrich_limit: int = 15) -> dict:
    print("LongTail Sentinel cycle", datetime.now(timezone.utc).isoformat())
    raw: list[tuple[dict, str]] = []
    for pool in cg.megafilter():
        raw.append((pool, "megafilter"))
    for pool in cg.trending_pools():
        raw.append((pool, "trending"))
    for pool in cg.new_pools():
        raw.append((pool, "new"))

    by_addr: dict[str, dict] = {}
    for pool, source in raw:
        cand = pool_candidate(pool, source)
        if cand and cand["address"] not in by_addr:
            by_addr[cand["address"]] = cand
    candidates = sorted(by_addr.values(),
                        key=lambda c: c["volume_h24"], reverse=True)
    print(f"  scanned {len(raw)} pools -> {len(candidates)} long-tail candidates")

    results = []
    for cand in candidates[:enrich_limit]:
        try:
            info = cg.token_info(cand["address"])
        except RuntimeError as e:
            print(f"  token_info failed for {cand['symbol']}: {e}", file=sys.stderr)
            info = {}
        score, verdict, reasons = score_candidate(cand, info)
        results.append({**cand,
                        "token_name": info.get("name"),
                        "gt_score": info.get("gt_score"),
                        "holders": (info.get("holders") or {}).get("count"),
                        "score": score, "verdict": verdict, "reasons": reasons})
        print(f"  {verdict:7s} {score:5.1f}  {cand['name']:<28s} "
              f"liq ${cand['liquidity_usd']:>10,.0f}  vol24 ${cand['volume_h24']:>10,.0f}")

    # Persistent watchlist + decision log (the agent's memory).
    watchlist = load_json(STATE / "watchlist.json", {})
    paper = load_json(STATE / "paper.json", {"positions": {}, "closed": []})
    ts = datetime.now(timezone.utc).isoformat()
    for r in results:
        prev = watchlist.get(r["address"], {})
        watchlist[r["address"]] = {
            "symbol": r["symbol"], "name": r["name"],
            "first_seen": prev.get("first_seen", ts), "last_seen": ts,
            "score": r["score"], "verdict": r["verdict"],
            "score_history": (prev.get("score_history", []) + [r["score"]])[-50:],
        }
        if r["verdict"] == "WATCH" and r["address"] not in paper["positions"] \
                and r["price_usd"] > 0:
            paper["positions"][r["address"]] = {
                "symbol": r["symbol"], "entry_price": r["price_usd"],
                "entry_ts": ts, "entry_score": r["score"],
                "last_price": r["price_usd"], "pnl_pct": 0.0,
            }
            print(f"  paper position opened: {r['symbol']} @ ${r['price_usd']:.6g}")
    paper = mark_to_market(cg, paper)

    save_json(STATE / "watchlist.json", watchlist)
    save_json(STATE / "paper.json", paper)
    snapshot = {"ts": ts, "api_calls": cg.calls, "results": results,
                "paper": paper}
    save_json(STATE / "latest.json", snapshot)
    with open(STATE / "decisions.jsonl", "a") as fh:
        for r in results:
            fh.write(json.dumps({"ts": ts, "address": r["address"],
                                 "symbol": r["symbol"], "score": r["score"],
                                 "verdict": r["verdict"]}) + "\n")
    brief = render_brief(snapshot)
    (STATE / "brief.md").write_text(brief)
    print(f"  cycle done: {cg.calls} CoinGecko API calls, "
          f"brief at state/brief.md")
    return snapshot


def render_brief(snapshot: dict) -> str:
    lines = [
        "# LongTail Sentinel brief",
        f"_{snapshot['ts']} · Solana long-tail scan · data: CoinGecko API · "
        "scores are Sentinel's own model, not CoinGecko fields · paper only_",
        "",
        "| Verdict | Score | Pool | Liquidity | 24h volume | 1h | 24h |",
        "|---|---|---|---|---|---|---|",
    ]
    for r in snapshot["results"]:
        lines.append(
            f"| {r['verdict']} | {r['score']:.1f} | {r['name']} | "
            f"${r['liquidity_usd']:,.0f} | ${r['volume_h24']:,.0f} | "
            f"{r['change_h1']:+.1f}% | {r['change_h24']:+.1f}% |")
    lines += ["", "## Why (top candidates)", ""]
    for r in snapshot["results"][:6]:
        lines.append(f"- **{r['name']}** — {r['verdict']} {r['score']:.1f}: "
                     + "; ".join(r["reasons"]))
    paper = snapshot["paper"].get("positions", {})
    lines += ["", "## Paper portfolio (equal weight, WATCH entries)", ""]
    if paper:
        for addr, pos in paper.items():
            lines.append(f"- {pos['symbol']}: entry ${pos['entry_price']:.6g} "
                         f"({pos['entry_ts'][:10]}), now ${pos['last_price']:.6g}, "
                         f"PnL {pos['pnl_pct']:+.2f}%")
        avg = sum(p["pnl_pct"] or 0 for p in paper.values()) / len(paper)
        lines.append(f"- **Average paper PnL: {avg:+.2f}% across {len(paper)} positions**")
    else:
        lines.append("- No open paper positions yet.")
    lines += ["", "_Not financial advice. Sentinel never signs transactions._"]
    return "\n".join(lines) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("command", choices=["scan", "brief", "status"])
    ap.add_argument("--enrich", type=int, default=15,
                    help="candidates to enrich with token safety data")
    args = ap.parse_args()
    if args.command == "scan":
        run_scan(CoinGecko(api_key()), enrich_limit=args.enrich)
    elif args.command == "brief":
        brief = STATE / "brief.md"
        print(brief.read_text() if brief.exists()
              else "No brief yet — run `python3 sentinel.py scan` first.")
    else:
        watchlist = load_json(STATE / "watchlist.json", {})
        paper = load_json(STATE / "paper.json", {"positions": {}})
        print(f"watchlist: {len(watchlist)} tokens tracked")
        for addr, pos in paper.get("positions", {}).items():
            print(f"paper {pos['symbol']}: PnL {pos['pnl_pct']:+.2f}% "
                  f"since {pos['entry_ts'][:10]}")


if __name__ == "__main__":
    main()
