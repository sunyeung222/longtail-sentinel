# 🛡 LongTail Sentinel

**An autonomous risk agent for Solana's long tail.** Sentinel runs unattended:
every cycle it scans Solana DEX pools through the CoinGecko API, scores each
candidate token with a transparent risk model, issues WATCH / CAUTION / AVOID
verdicts with auditable reasons, keeps a persistent watchlist and decision
log, and runs a paper portfolio so its judgement can be graded over time.

Built during **Long Tail: a CoinGecko API Hackathon on Solana** (Superteam
Earn, 1–15 Dec 2026), **AI Agents** track. Paper only — Sentinel never signs
or sends transactions.

![Scan scores](screenshots/scan-scores.png)
![Paper portfolio](screenshots/paper-pnl.png)

## Why

Solana's long tail is where the opportunity and the rugs both live. A human
can't watch thousands of pools; a naive screener just sorts by volume — which
is exactly what wash traders and honeypots game. Sentinel is an agent with
memory and skin in the game (paper skin): it remembers every token it has
seen, logs every decision, and marks its own paper positions to market each
cycle. If its WATCH calls are bad, the PnL says so, in public.

## Run it (2 minutes, Python 3.10+, no dependencies)

```bash
git clone <this-repo> && cd longtail-sentinel
cp env.example .env        # put your CoinGecko API key in .env, or:
export COINGECKO_API_KEY=CG-your-key-here

python3 sentinel.py scan   # one full agent cycle (live CoinGecko data)
python3 sentinel.py brief  # the Markdown brief it wrote
python3 sentinel.py status # watchlist size + paper PnL
python3 dashboard.py       # web dashboard at http://localhost:8765
python3 tests/test_scoring.py   # offline tests
```

Hackathon builders get a free Analyst-plan key (until 31 Dec 2026) from the
access form linked on the hackathon page. Schedule it like an agent should
run — e.g. cron every 30 minutes:

```cron
*/30 * * * * cd longtail-sentinel && COINGECKO_API_KEY=CG-... python3 sentinel.py scan >> state/agent.log 2>&1
```

## How the agent works

1. **Scan** — three CoinGecko onchain feeds: the Analyst `megafilter` screen
   (Solana, `good_gt_score`, liquidity ≥ $20k, 24h volume ≥ $10k), trending
   pools, and brand-new pools. Infrastructure tokens (SOL, stables, wrapped
   majors) are filtered out; what remains is the long tail.
2. **Enrich** — top candidates by volume get token-safety data: GT Score,
   mint/freeze authority, holder count and top-10 concentration.
3. **Score** — Sentinel's own 0–100 risk model (higher = safer):
   GT Score 25 · authority revoked 20 · holder concentration 15 · liquidity
   depth 15 · volume/liquidity health 10 · pool age 10 · FDV/liquidity
   sanity 5 · parabolic-move penalty. Every component emits a plain-English
   reason. **The score and verdicts are computed by LongTail Sentinel; they
   are not CoinGecko fields.**
4. **Remember** — `state/watchlist.json` (score history per token),
   `state/decisions.jsonl` (append-only decision log), `state/latest.json`
   (dashboard snapshot), `state/brief.md` (human/agent-readable brief).
5. **Paper-trade its own calls** — equal-weight paper positions open on
   WATCH verdicts and are marked to market with live CoinGecko prices every
   cycle. No real funds, no signing, ever.

## How CoinGecko API is used

CoinGecko API data is the product's core — every number shown comes from it:

| Endpoint | Use |
|---|---|
| `GET /onchain/pools/megafilter` (Analyst) | Screen Solana pools by liquidity, volume, GT Score checks |
| `GET /onchain/networks/solana/trending_pools` | Momentum feed |
| `GET /onchain/networks/solana/new_pools` | Brand-new pool feed (highest rug risk, watched closely) |
| `GET /onchain/networks/solana/tokens/{address}/info` | GT Score, mint/freeze authority, holder distribution |
| `GET /onchain/simple/networks/solana/token_price/{addresses}` | Mark paper positions to market |

Auth: `x-cg-pro-api-key` header against `https://pro-api.coingecko.com/api/v3`.
The client retries with backoff and respects 429s. Data attribution: CoinGecko
API (https://www.coingecko.com/en/api) is credited in the CLI, brief and
dashboard wherever data is shown.

## How Solana is used

Sentinel is Solana-native: it reads Solana onchain DEX data (Raydium, Orca,
Pump.fun and other Solana venues surfaced by CoinGecko's onchain endpoints),
tracks Solana token mints by address, and evaluates Solana-specific safety
signals (mint authority, freeze authority, holder distribution). The paper
portfolio is denominated in Solana long-tail tokens and revalued from live
Solana pool prices.

## Project layout

```
sentinel.py        the agent (scan → score → remember → paper-trade → brief)
dashboard.py       stdlib web dashboard over state/latest.json
tests/             offline tests for the risk model (labelled fixtures)
screenshots/       charts from a real scan (CoinGecko API data)
env.example        configuration template
state/             agent memory (gitignored; created on first scan)
```

## Honest limitations

- Paper PnL over days proves little; it is an audit trail, not a track record.
- The risk model is a heuristic. It will miss clever rugs and flag some
  honest tokens. Reasons are shown so a human can override it.
- Megafilter's `no_honeypot` check is not supported on Solana; Sentinel
  compensates with authority + holder-concentration checks.

Not financial advice.
