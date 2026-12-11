import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.coingecko import (CoinGeckoClient, best_pool_for_token, parse_pool,
                           parse_pools, pool_age_hours)

# Shape verified live against the keyless GeckoTerminal API during the
# hackathon (values trimmed / fictionalised).
POOL_ITEM = {
    "id": "solana_PoolAddr1111111111111111111111111111111111",
    "type": "pool",
    "attributes": {
        "base_token_price_usd": "0.0011815845",
        "quote_token_price_usd": "57.5967",
        "address": "PoolAddr1111111111111111111111111111111111",
        "name": "TWO / SOL",
        "pool_created_at": "2026-12-09T12:10:13Z",
        "fdv_usd": "1133083.23",
        "market_cap_usd": None,
        "price_change_percentage": {"h24": "40.638"},
        "transactions": {"h24": {"buys": 24305, "sells": 20482}},
        "volume_usd": {"h24": "3123122.96"},
        "reserve_in_usd": "85610.5545",
    },
    "relationships": {
        "base_token": {"data": {"id": "solana_BaseMint111111111111111111111111111111111",
                                "type": "token"}},
        "quote_token": {"data": {"id": "solana_So11111111111111111111111111111111111111112",
                                 "type": "token"}},
        "dex": {"data": {"id": "pumpswap", "type": "dex"}},
    },
}
BASE = "BaseMint111111111111111111111111111111111"
WSOL = "So11111111111111111111111111111111111111112"
USDC = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"


class TestParsePool(unittest.TestCase):
    def test_fields_and_prefix_stripping(self):
        p = parse_pool(POOL_ITEM)
        self.assertEqual(p.base_mint, BASE)
        self.assertEqual(p.quote_mint, WSOL)
        self.assertEqual(p.dex, "pumpswap")
        self.assertAlmostEqual(p.reserve_usd, 85610.5545)
        self.assertAlmostEqual(p.volume24h_usd, 3123122.96)
        self.assertAlmostEqual(p.price_change24h_pct, 40.638)
        self.assertIsNone(p.market_cap_usd)
        self.assertEqual(p.buys24h, 24305)

    def test_price_and_symbol_by_side(self):
        p = parse_pool(POOL_ITEM)
        self.assertAlmostEqual(p.price_for(BASE), 0.0011815845)
        self.assertAlmostEqual(p.price_for(WSOL), 57.5967)  # quote side
        self.assertEqual(p.symbol_for(BASE), "TWO")
        self.assertEqual(p.symbol_for(WSOL), "SOL")

    def test_parse_pools_list_and_single(self):
        self.assertEqual(len(parse_pools({"data": [POOL_ITEM, POOL_ITEM]})), 2)
        self.assertEqual(len(parse_pools({"data": POOL_ITEM})), 1)
        self.assertEqual(parse_pools({}), [])

    def test_missing_attributes_degrade_to_zero(self):
        p = parse_pool({"id": "solana_X", "attributes": {}, "relationships": {}})
        self.assertEqual(p.reserve_usd, 0.0)
        self.assertIsNone(p.price_change24h_pct)


class TestBestPool(unittest.TestCase):
    def _pool(self, base, quote, reserve, volume=0):
        item = {"attributes": {"name": "A / B", "reserve_in_usd": str(reserve),
                               "volume_usd": {"h24": str(volume)}},
                "relationships": {
                    "base_token": {"data": {"id": f"solana_{base}"}},
                    "quote_token": {"data": {"id": f"solana_{quote}"}}}}
        return parse_pool(item)

    def test_prefers_known_quote_pair_over_deeper_fake(self):
        fake = self._pool(BASE, "ScamQuote", reserve=50_000_000)
        real = self._pool(BASE, WSOL, reserve=120_000)
        self.assertIs(best_pool_for_token([fake, real], BASE), real)

    def test_deepest_within_tier(self):
        a = self._pool(BASE, WSOL, reserve=10_000)
        b = self._pool(BASE, USDC, reserve=90_000)
        self.assertIs(best_pool_for_token([a, b], BASE), b)

    def test_quote_side_token_uses_volume(self):
        a = self._pool("Other1", USDC, reserve=9_000_000, volume=10)
        b = self._pool("Other2", USDC, reserve=100_000, volume=5_000_000)
        self.assertIs(best_pool_for_token([a, b], USDC), b)

    def test_empty(self):
        self.assertIsNone(best_pool_for_token([], BASE))


class TestClientModes(unittest.TestCase):
    def test_keyless_default(self):
        c = CoinGeckoClient(api_key="", plan="demo")
        self.assertEqual(c.base_url, "https://api.geckoterminal.com/api/v2")
        self.assertNotIn("x-cg-demo-api-key", c.headers())

    def test_demo_key(self):
        c = CoinGeckoClient(api_key="TESTKEY", plan="demo")
        self.assertEqual(c.base_url, "https://api.coingecko.com/api/v3/onchain")
        self.assertEqual(c.headers()["x-cg-demo-api-key"], "TESTKEY")

    def test_pro_key(self):
        c = CoinGeckoClient(api_key="TESTKEY", plan="pro")
        self.assertEqual(c.base_url, "https://pro-api.coingecko.com/api/v3/onchain")
        self.assertEqual(c.headers()["x-cg-pro-api-key"], "TESTKEY")


class TestPoolAge(unittest.TestCase):
    def test_age_hours(self):
        from datetime import datetime, timezone
        now = datetime(2026, 12, 10, 12, 10, 13, tzinfo=timezone.utc)
        self.assertAlmostEqual(
            pool_age_hours("2026-12-09T12:10:13Z", now=now), 24.0)

    def test_bad_timestamp(self):
        self.assertIsNone(pool_age_hours("not-a-date"))
        self.assertIsNone(pool_age_hours(None))


if __name__ == "__main__":
    unittest.main()
