"""Fixture demo data — CLEARLY LABELLED, never mixed with live results.

Fictional tokens with realistic long-tail shapes, run through the exact
same scoring code as live data, so the demo shows real score maths on
illustrative inputs. Used by `?demo=1`, `cli.py --demo`, and tests.
"""
from __future__ import annotations

from .score import exit_score

# symbol, amount, price, reserve, vol24, change24, mint_auth, freeze_auth, age_h
_DEMO_HOLDINGS = [
    ("DEMO-BLUE", 12_000, 0.42, 1_850_000, 640_000, 3.2, None, None, 4_300),
    ("DEMO-MID", 85_000, 0.031, 210_000, 58_000, -12.0, None, None, 720),
    ("DEMO-MINTY", 40_000, 0.018, 95_000, 41_000, 22.0,
     "DemoMintAuthority1111111111111111111111111", None, 300),
    ("DEMO-THIN", 900_000, 0.0011, 6_400, 210, -38.0, None, None, 96),
    ("DEMO-FROZEN", 250_000, 0.0042, 180_000, 90_000, 8.0, None,
     "DemoFreezeAuthority11111111111111111111111", 500),
    ("DEMO-GHOST", 5_000_000, 0.0, 0, 0, None, None, None, None),
]

_DEMO_SCAN = [
    ("DEMO-TREND / SOL", 0.0021, 420_000, 1_900_000, 64.0, None, None, 30),
    ("DEMO-FRESH / SOL", 0.00004, 18_000, 260_000, 410.0,
     "DemoMintAuthority1111111111111111111111111", None, 0.6),
    ("DEMO-STEADY / USDC", 1.84, 2_400_000, 310_000, 1.8, None, None, 8_700),
    ("DEMO-DEAD / SOL", 0.0007, 3_100, 40, -71.0, None, None, 2_100),
]


def demo_wallet() -> dict:
    rows = []
    for sym, amount, price, reserve, vol, chg, mint_a, freeze_a, age in _DEMO_HOLDINGS:
        value = amount * price
        s = exit_score(value, reserve, vol, chg, mint_a, freeze_a, age)
        rows.append({
            "symbol": sym, "mint": f"DEMO-{sym}-mint (fixture)",
            "amount": amount, "price_usd": price, "value_usd": round(value, 2),
            "pool": {"name": f"{sym} / SOL", "dex": "demo-dex",
                     "reserve_usd": reserve, "volume24h_usd": vol,
                     "price_change24h_pct": chg},
            "mint_authority": mint_a, "freeze_authority": freeze_a,
            **s.to_dict(),
        })
    rows.sort(key=lambda r: r["score"], reverse=True)
    return _summarise("DEMO wallet (fixture)", rows, demo=True)


def demo_scan(position_usd: float = 1000.0) -> dict:
    rows = []
    for name, price, reserve, vol, chg, mint_a, freeze_a, age in _DEMO_SCAN:
        s = exit_score(position_usd, reserve, vol, chg, mint_a, freeze_a, age)
        rows.append({
            "symbol": name.split(" /")[0], "mint": "DEMO fixture",
            "amount": position_usd / price if price else 0,
            "price_usd": price, "value_usd": position_usd,
            "pool": {"name": name, "dex": "demo-dex", "reserve_usd": reserve,
                     "volume24h_usd": vol, "price_change24h_pct": chg},
            "mint_authority": mint_a, "freeze_authority": freeze_a,
            **s.to_dict(),
        })
    rows.sort(key=lambda r: r["score"], reverse=True)
    return {"mode": "demo-scan", "demo": True, "position_usd": position_usd,
            "rows": rows, "alerts": [r for r in rows if r["band"] == "TRAP"]}


def _summarise(label: str, rows: list, demo: bool = False) -> dict:
    total = sum(r["value_usd"] for r in rows)
    trap = [r for r in rows if r["band"] == "TRAP"]
    return {
        "wallet": label, "demo": demo, "rows": rows,
        "total_value_usd": round(total, 2),
        "trap_value_usd": round(sum(r["value_usd"] for r in trap), 2),
        "counts": {b: sum(1 for r in rows if r["band"] == b)
                   for b in ("SAFE", "WATCH", "TRAP")},
        "alerts": trap,
    }
