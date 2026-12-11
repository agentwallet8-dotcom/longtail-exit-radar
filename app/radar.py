"""Orchestration: Solana holdings + CoinGecko pools + Exit Score."""
from __future__ import annotations

from .coingecko import CoinGeckoClient, CoinGeckoError, pool_age_hours
from .demo_data import _summarise
from .score import exit_score
from .solana import SolanaClient, SolanaError


def analyze_wallet(address: str, cg: CoinGeckoClient | None = None,
                   sol: SolanaClient | None = None,
                   max_holdings: int = 25) -> dict:
    """Score every SPL holding in a wallet, safest exit first.

    Per-holding failures (no pool, RPC hiccup on one mint) degrade that row
    to a flagged TRAP/unknown instead of failing the whole scan — a partial
    radar beats no radar when a position is bleeding.
    """
    cg = cg or CoinGeckoClient()
    sol = sol or SolanaClient()
    holdings = sol.get_token_accounts(address)
    truncated = len(holdings) > max_holdings
    rows, warnings = [], []
    if truncated:
        warnings.append(f"Wallet has {len(holdings)} token accounts; "
                        f"scoring the first {max_holdings} (largest balances).")
    for h in holdings[:max_holdings]:
        mint = h["mint"]
        pool, pool_err = None, None
        try:
            pool = cg.best_pool(mint)
        except CoinGeckoError as e:
            pool_err = str(e)
        mint_info, authority_known = None, False
        try:
            mint_info = sol.get_mint_info(mint)
            authority_known = mint_info is not None
        except (SolanaError, ValueError):
            authority_known = False

        if pool is None:
            s = exit_score(0, 0)
            reasons = list(s.reasons)
            if pool_err:
                reasons = [f"CoinGecko lookup failed: {pool_err}"]
            rows.append({
                "symbol": mint[:6] + "…", "mint": mint, "amount": h["amount"],
                "price_usd": 0.0, "value_usd": 0.0, "pool": None,
                "mint_authority": (mint_info or {}).get("mint_authority"),
                "freeze_authority": (mint_info or {}).get("freeze_authority"),
                **s.to_dict(), "reasons": reasons,
            })
            continue

        price = pool.price_for(mint)
        value = h["amount"] * price
        s = exit_score(
            value, pool.reserve_usd, pool.volume24h_usd,
            pool.price_change24h_pct,
            (mint_info or {}).get("mint_authority"),
            (mint_info or {}).get("freeze_authority"),
            pool_age_hours(pool.created_at),
            authority_known=authority_known,
        )
        rows.append({
            "symbol": pool.symbol_for(mint), "mint": mint,
            "amount": h["amount"], "price_usd": price,
            "value_usd": round(value, 2), "pool": pool.to_dict(),
            "mint_authority": (mint_info or {}).get("mint_authority"),
            "freeze_authority": (mint_info or {}).get("freeze_authority"),
            **s.to_dict(),
        })
    rows.sort(key=lambda r: r["score"], reverse=True)
    out = _summarise(address, rows)
    out["warnings"] = warnings
    out["data_mode"] = cg.mode
    return out


def scan_pools(mode: str = "trending", position_usd: float = 1000.0,
               cg: CoinGeckoClient | None = None,
               sol: SolanaClient | None = None,
               check_authority: bool = True, limit: int = 20) -> dict:
    """Discovery mode: score trending/new Solana pools for a hypothetical
    position of `position_usd` — 'if I buy $X here, can I get out?'"""
    cg = cg or CoinGeckoClient()
    pools = cg.new_pools() if mode == "new" else cg.trending_pools()
    rows = []
    for pool in pools[:limit]:
        mint_info, authority_known = None, False
        if check_authority and pool.base_mint:
            sol = sol or SolanaClient()
            try:
                mint_info = sol.get_mint_info(pool.base_mint)
                authority_known = mint_info is not None
            except (SolanaError, ValueError):
                authority_known = False
        s = exit_score(
            position_usd, pool.reserve_usd, pool.volume24h_usd,
            pool.price_change24h_pct,
            (mint_info or {}).get("mint_authority"),
            (mint_info or {}).get("freeze_authority"),
            pool_age_hours(pool.created_at),
            authority_known=authority_known if check_authority else False,
        )
        rows.append({
            "symbol": pool.symbol_for(pool.base_mint or ""),
            "mint": pool.base_mint, "amount": None,
            "price_usd": pool.base_price_usd, "value_usd": position_usd,
            "pool": pool.to_dict(),
            "mint_authority": (mint_info or {}).get("mint_authority"),
            "freeze_authority": (mint_info or {}).get("freeze_authority"),
            **s.to_dict(),
        })
    rows.sort(key=lambda r: r["score"], reverse=True)
    return {"mode": mode, "demo": False, "position_usd": position_usd,
            "data_mode": cg.mode, "rows": rows,
            "alerts": [r for r in rows if r["band"] == "TRAP"]}
