"""Offline tests for Sentinel's risk model and pool normalisation.
Fixtures are clearly-labelled synthetic records shaped like CoinGecko API
responses; no live calls, no real market data claimed."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from sentinel import pool_candidate, score_candidate  # noqa: E402


def cand(**kw):
    base = {"address": "X", "pool": "P", "name": "TEST / SOL", "symbol": "TEST",
            "source": "megafilter", "price_usd": 0.01, "liquidity_usd": 500_000,
            "fdv_usd": 5_000_000, "volume_h24": 800_000, "volume_h1": 40_000,
            "change_h1": 2.0, "change_h24": 5.0, "age_hours": 24 * 90,
            "dex": "raydium"}
    base.update(kw)
    return base


SAFE_INFO = {"gt_score": 85, "mint_authority": "no", "freeze_authority": "no",
             "holders": {"count": 5000,
                         "distribution_percentage": {"top_10": "25.0"}}}
RUG_INFO = {"gt_score": 20, "mint_authority": "yes", "freeze_authority": "yes",
            "holders": {"count": 120,
                        "distribution_percentage": {"top_10": "88.0"}}}


def test_safe_token_watches():
    score, verdict, reasons = score_candidate(cand(), SAFE_INFO)
    assert verdict == "WATCH" and score >= 62 and reasons


def test_rug_shape_avoids():
    score, verdict, _ = score_candidate(
        cand(liquidity_usd=8_000, fdv_usd=4_000_000, volume_h24=300_000,
             age_hours=2, change_h1=180), RUG_INFO)
    assert verdict == "AVOID" and score < 45


def test_score_bounds():
    for info in (SAFE_INFO, RUG_INFO, {}):
        score, verdict, _ = score_candidate(cand(), info)
        assert 0 <= score <= 100
        assert verdict in {"WATCH", "CAUTION", "AVOID"}


def test_pool_candidate_filters_infra():
    pool = {"attributes": {"name": "SOL / USDC", "address": "P1",
                           "reserve_in_usd": "1000000"},
            "relationships": {"base_token": {"data": {"id": "solana_abc"}},
                              "dex": {"data": {"id": "orca"}}}}
    assert pool_candidate(pool, "trending") is None


def test_pool_candidate_parses():
    pool = {"attributes": {"name": "FOO / SOL", "address": "P2",
                           "base_token_price_usd": "0.5",
                           "reserve_in_usd": "250000", "fdv_usd": "2000000",
                           "volume_usd": {"h24": "100000", "h1": "5000"},
                           "price_change_percentage": {"h1": "1.5", "h24": "-3"},
                           "pool_created_at": "2026-01-01T00:00:00Z"},
            "relationships": {"base_token": {"data": {"id": "solana_FooAddr"}},
                              "dex": {"data": {"id": "raydium"}}}}
    c = pool_candidate(pool, "megafilter")
    assert c["address"] == "FooAddr" and c["symbol"] == "FOO"
    assert c["liquidity_usd"] == 250000 and c["age_hours"] > 24 * 300


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
    print("all tests passed")
