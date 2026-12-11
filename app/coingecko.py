"""CoinGecko Onchain API client (the data core of Exit Radar).

Three modes, selected by environment:

* COINGECKO_API_KEY set + COINGECKO_API_PLAN=demo (default)
    base  https://api.coingecko.com/api/v3/onchain
    header x-cg-demo-api-key: <key>
* COINGECKO_API_KEY set + COINGECKO_API_PLAN=pro
    base  https://pro-api.coingecko.com/api/v3/onchain
    header x-cg-pro-api-key: <key>
* No key (judge-friendly default)
    GeckoTerminal public API — CoinGecko's onchain data layer —
    https://api.geckoterminal.com/api/v2 , no key required, rate-limited.

All three expose the same /networks/solana/... pool endpoints and the same
JSON:API response shape (verified live against the keyless API during the
hackathon), so one parser serves every mode.

Data by CoinGecko API.
"""
from __future__ import annotations

import json
import os
import time
import http.client
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone

# Well-known quote mints: a long-tail token paired against one of these is
# the pool you would actually exit through.
WSOL = "So11111111111111111111111111111111111111112"
USDC = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
USDT = "Es9vMFrzaCERmJfrF4H2FYD4KCoNkY11McCe8BenwNYB"
KNOWN_QUOTES = {WSOL, USDC, USDT}

DEMO_BASE = "https://api.coingecko.com/api/v3/onchain"
PRO_BASE = "https://pro-api.coingecko.com/api/v3/onchain"
KEYLESS_BASE = "https://api.geckoterminal.com/api/v2"


class CoinGeckoError(RuntimeError):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


def _f(value) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _strip_network(token_id: str | None) -> str | None:
    """'solana_<mint>' -> '<mint>'."""
    if not token_id:
        return None
    return token_id.split("_", 1)[1] if "_" in token_id else token_id


def pool_age_hours(created_at: str | None, now: datetime | None = None) -> float | None:
    if not created_at:
        return None
    try:
        created = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
    except ValueError:
        return None
    now = now or datetime.now(timezone.utc)
    return max(0.0, (now - created).total_seconds() / 3600.0)


@dataclass
class Pool:
    address: str
    name: str
    base_mint: str | None
    quote_mint: str | None
    dex: str | None
    base_price_usd: float
    quote_price_usd: float
    reserve_usd: float
    volume24h_usd: float
    price_change24h_pct: float | None
    created_at: str | None
    fdv_usd: float
    market_cap_usd: float | None
    buys24h: int
    sells24h: int

    def price_for(self, mint: str) -> float:
        """USD price of `mint` in this pool (base or quote side)."""
        if mint == self.quote_mint and mint != self.base_mint:
            return self.quote_price_usd
        return self.base_price_usd

    def symbol_for(self, mint: str) -> str:
        """Best-effort symbol from the pool name ('ABC / SOL')."""
        parts = [p.strip() for p in self.name.split("/")]
        if len(parts) == 2:
            return parts[1] if mint == self.quote_mint and mint != self.base_mint else parts[0]
        return self.name or "?"

    def to_dict(self) -> dict:
        return {
            "address": self.address, "name": self.name,
            "base_mint": self.base_mint, "quote_mint": self.quote_mint,
            "dex": self.dex, "base_price_usd": self.base_price_usd,
            "quote_price_usd": self.quote_price_usd,
            "reserve_usd": self.reserve_usd,
            "volume24h_usd": self.volume24h_usd,
            "price_change24h_pct": self.price_change24h_pct,
            "created_at": self.created_at, "fdv_usd": self.fdv_usd,
            "market_cap_usd": self.market_cap_usd,
            "buys24h": self.buys24h, "sells24h": self.sells24h,
        }


def parse_pool(item: dict) -> Pool:
    """Parse one JSON:API pool object (CoinGecko Onchain / GeckoTerminal)."""
    attrs = item.get("attributes") or {}
    rel = item.get("relationships") or {}

    def rel_id(key):
        return _strip_network(((rel.get(key) or {}).get("data") or {}).get("id"))

    change = (attrs.get("price_change_percentage") or {}).get("h24")
    txns = ((attrs.get("transactions") or {}).get("h24") or {})
    return Pool(
        address=attrs.get("address") or _strip_network(item.get("id")) or "",
        name=attrs.get("name") or "?",
        base_mint=rel_id("base_token"),
        quote_mint=rel_id("quote_token"),
        dex=((rel.get("dex") or {}).get("data") or {}).get("id"),
        base_price_usd=_f(attrs.get("base_token_price_usd")),
        quote_price_usd=_f(attrs.get("quote_token_price_usd")),
        reserve_usd=_f(attrs.get("reserve_in_usd")),
        volume24h_usd=_f((attrs.get("volume_usd") or {}).get("h24")),
        price_change24h_pct=None if change is None else _f(change),
        created_at=attrs.get("pool_created_at"),
        fdv_usd=_f(attrs.get("fdv_usd")),
        market_cap_usd=None if attrs.get("market_cap_usd") is None
        else _f(attrs.get("market_cap_usd")),
        buys24h=int(txns.get("buys") or 0),
        sells24h=int(txns.get("sells") or 0),
    )


def parse_pools(payload: dict) -> list[Pool]:
    data = payload.get("data") or []
    if isinstance(data, dict):
        data = [data]
    return [parse_pool(item) for item in data]


def best_pool_for_token(pools: list[Pool], mint: str) -> Pool | None:
    """Pick the pool you'd actually exit through.

    Preference tiers (fake-reserve pools are a real hazard on long-tail
    listings, so raw reserve alone is not trusted):
      1. token is base, quote is SOL/USDC/USDT  -> deepest reserve
      2. token is base, any quote               -> deepest reserve
      3. token is quote (e.g. holding USDC)     -> highest 24h volume
    """
    if not pools:
        return None
    tier1 = [p for p in pools if p.base_mint == mint and p.quote_mint in KNOWN_QUOTES]
    tier2 = [p for p in pools if p.base_mint == mint]
    if tier1:
        return max(tier1, key=lambda p: p.reserve_usd)
    if tier2:
        return max(tier2, key=lambda p: p.reserve_usd)
    return max(pools, key=lambda p: (p.volume24h_usd, p.reserve_usd))


class CoinGeckoClient:
    def __init__(self, api_key: str | None = None, plan: str | None = None,
                 timeout: float = 20.0, cache_ttl: float = 60.0):
        self.api_key = api_key if api_key is not None else os.environ.get("COINGECKO_API_KEY")
        self.plan = (plan or os.environ.get("COINGECKO_API_PLAN") or "demo").lower()
        self.timeout = timeout
        self.cache_ttl = cache_ttl
        self._cache: dict[str, tuple[float, dict]] = {}
        if self.api_key and self.plan == "pro":
            self.base_url, self.mode = PRO_BASE, "pro"
        elif self.api_key:
            self.base_url, self.mode = DEMO_BASE, "demo"
        else:
            self.base_url, self.mode = KEYLESS_BASE, "keyless (GeckoTerminal)"

    def headers(self) -> dict:
        h = {"Accept": "application/json", "User-Agent": "ExitRadar/1.0 (hackathon)"}
        if self.api_key and self.plan == "pro":
            h["x-cg-pro-api-key"] = self.api_key
        elif self.api_key:
            h["x-cg-demo-api-key"] = self.api_key
        return h

    def _get(self, path: str) -> dict:
        url = self.base_url + path
        hit = self._cache.get(url)
        if hit and time.time() - hit[0] < self.cache_ttl:
            return hit[1]
        req = urllib.request.Request(url, headers=self.headers())
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")[:300]
            hint = (" Rate limit hit — set COINGECKO_API_KEY (free demo key) "
                    "for higher limits." if e.code == 429 else "")
            raise CoinGeckoError(
                f"CoinGecko Onchain HTTP {e.code} for {path}: {body}{hint}",
                status=e.code) from e
        except (urllib.error.URLError, TimeoutError, OSError,
                http.client.HTTPException, json.JSONDecodeError) as e:
            raise CoinGeckoError(f"CoinGecko Onchain request failed for {path}: {e}") from e
        self._cache[url] = (time.time(), payload)
        return payload

    # -- endpoints ---------------------------------------------------------
    def trending_pools(self, page: int = 1) -> list[Pool]:
        return parse_pools(self._get(f"/networks/solana/trending_pools?page={page}"))

    def new_pools(self, page: int = 1) -> list[Pool]:
        return parse_pools(self._get(f"/networks/solana/new_pools?page={page}"))

    def pools_for_token(self, mint: str, page: int = 1) -> list[Pool]:
        mint_q = urllib.parse.quote(mint, safe="")
        return parse_pools(self._get(f"/networks/solana/tokens/{mint_q}/pools?page={page}"))

    def best_pool(self, mint: str) -> Pool | None:
        return best_pool_for_token(self.pools_for_token(mint), mint)

    def search_pools(self, query: str) -> list[Pool]:
        q = urllib.parse.quote(query, safe="")
        return parse_pools(self._get(f"/search/pools?query={q}&network=solana"))
