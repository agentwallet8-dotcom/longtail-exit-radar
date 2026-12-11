"""Exit Score: can you actually get out of this position?

Pure functions, no I/O. The formula is deliberately transparent so a judge
(or a user about to sell) can audit every point.

Components (100 total)
-----------------------
Depth vs. your position   40  constant-product slippage estimate
Absolute pool reserve     15  log scale: $1k -> 0, $1M -> 15
24h volume health         15  turnover = volume24h / reserve
24h price stability       10  large moves either way = unstable exit
Authority risk            15  mint authority / freeze authority on-chain
Pool age                   5  brand-new pools are unproven

Hard caps (override the sum)
----------------------------
* No pool / zero reserve            -> 0   (TRAP: no exit at all)
* Freeze authority still live       -> capped at 39 (TRAP: issuer can
  freeze your token account; the exit can be switched off)
* Estimated slippage > 35%          -> capped at 39 (TRAP: selling
  destroys more than a third of the position's quoted value)
* Mint authority still live         -> capped at 69 (never SAFE: supply
  can be inflated under you)

Bands:  >= 70 SAFE   40-69 WATCH   < 40 TRAP
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field


def estimate_slippage(position_usd: float, reserve_usd: float) -> float:
    """Fraction of quoted value lost selling `position_usd` in one swap.

    Constant-product approximation. `reserve_in_usd` from CoinGecko is the
    whole pool (both sides), so the quote side you sell into is ~reserve/2.
    Selling tokens worth V into quote reserve Q returns Q*V/(Q+V), i.e. a
    slippage fraction of V/(Q+V). Selling a position equal to the entire
    quote side loses 50%. Concentrated-liquidity pools differ in detail;
    this is a conservative, comparable estimate, not a quote.
    """
    if position_usd <= 0:
        return 0.0
    if reserve_usd <= 0:
        return 1.0
    quote_side = reserve_usd / 2.0
    return position_usd / (quote_side + position_usd)


def band_for(score: float) -> str:
    if score >= 70:
        return "SAFE"
    if score >= 40:
        return "WATCH"
    return "TRAP"


@dataclass
class ExitScore:
    score: int
    band: str
    slippage_pct: float
    est_proceeds_usd: float
    components: dict
    reasons: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "score": self.score,
            "band": self.band,
            "slippage_pct": round(self.slippage_pct, 2),
            "est_proceeds_usd": round(self.est_proceeds_usd, 2),
            "components": {k: round(v, 1) for k, v in self.components.items()},
            "reasons": self.reasons,
        }


def _clamp(x: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


def exit_score(
    position_usd: float,
    reserve_usd: float,
    volume24h_usd: float = 0.0,
    price_change24h_pct: float | None = None,
    mint_authority: str | None = None,
    freeze_authority: str | None = None,
    pool_age_hours: float | None = None,
    authority_known: bool = True,
) -> ExitScore:
    """Score one position. Authorities are pubkey strings or None (revoked).

    `authority_known=False` means the mint account could not be read; the
    authority component is scored neutrally and flagged, never assumed safe.
    """
    reasons: list[str] = []
    position_usd = max(0.0, float(position_usd or 0.0))
    reserve_usd = max(0.0, float(reserve_usd or 0.0))
    volume24h_usd = max(0.0, float(volume24h_usd or 0.0))

    if reserve_usd <= 0:
        return ExitScore(
            score=0, band="TRAP", slippage_pct=100.0, est_proceeds_usd=0.0,
            components={"depth": 0, "reserve": 0, "volume": 0,
                        "stability": 0, "authority": 0, "age": 0},
            reasons=["No liquid pool found — no market exit at any price."],
        )

    slippage = estimate_slippage(position_usd, reserve_usd)
    proceeds = position_usd * (1.0 - slippage)

    # 1. Depth vs. position (40)
    depth = 40.0 * math.exp(-8.0 * slippage)
    if position_usd > 0:
        reasons.append(
            f"Position ${position_usd:,.2f} vs pool reserve ${reserve_usd:,.0f}: "
            f"estimated exit slippage {slippage * 100:.1f}% "
            f"(~${proceeds:,.2f} realised in one swap)."
        )
    if slippage > 0.35:
        reasons.append("Slippage above 35% — a single exit destroys over a "
                       "third of quoted value. Sell in tranches or not at all.")
    elif slippage > 0.10:
        reasons.append("Slippage above 10% — exit in tranches.")
    elif slippage <= 0.02 and position_usd > 0:
        reasons.append("Position is small relative to pool depth — clean exit.")

    # 2. Absolute reserve (15), log scale $1k..$1M
    reserve_pts = 15.0 * _clamp(math.log10(reserve_usd / 1_000.0) / 3.0)
    if reserve_usd < 10_000:
        reasons.append(f"Thin pool: only ${reserve_usd:,.0f} total reserve.")
    elif reserve_usd >= 250_000:
        reasons.append(f"Deep pool: ${reserve_usd:,.0f} total reserve.")

    # 3. Volume health (15): turnover relative to reserve
    turnover = volume24h_usd / reserve_usd if reserve_usd else 0.0
    volume_pts = 15.0 * (turnover / (turnover + 0.5)) if turnover > 0 else 0.0
    if volume24h_usd <= 0:
        reasons.append("Zero 24h volume — nobody is trading this pool.")
    elif turnover < 0.05:
        reasons.append(f"Dead pool: 24h volume is only {turnover * 100:.1f}% "
                       "of reserve.")
    elif turnover > 3.0:
        reasons.append(f"Very high turnover ({turnover:.1f}x reserve/day) — "
                       "active, but check for wash trading / churn.")

    # 4. Price stability (10)
    if price_change24h_pct is None:
        stability = 5.0
        reasons.append("No 24h price-change data — stability scored neutrally.")
    else:
        stability = 10.0 * math.exp(-abs(price_change24h_pct) / 50.0)
        if abs(price_change24h_pct) >= 50:
            reasons.append(f"Violent 24h move ({price_change24h_pct:+.0f}%) — "
                           "the exit price is a moving target.")

    # 5. Authority risk (15)
    if not authority_known:
        authority = 7.5
        reasons.append("Mint/freeze authority could not be verified on-chain "
                       "— scored neutrally, not assumed safe.")
    else:
        authority = 15.0
        if mint_authority:
            authority -= 8.0
            reasons.append("Mint authority LIVE — supply can be inflated; "
                           "score capped below SAFE.")
        if freeze_authority:
            authority -= 7.0
            reasons.append("Freeze authority LIVE — issuer can freeze your "
                           "token account; exit can be switched off. TRAP cap.")
        if not mint_authority and not freeze_authority:
            reasons.append("Mint and freeze authorities both revoked.")

    # 6. Pool age (5)
    if pool_age_hours is None:
        age_pts = 2.5
    else:
        age_pts = 5.0 * _clamp(math.log10(max(pool_age_hours, 0.0) + 1.0) / 2.0)
        if pool_age_hours < 1:
            reasons.append("Pool is under 1 hour old — completely unproven.")
        elif pool_age_hours < 24:
            reasons.append(f"Pool is only {pool_age_hours:.0f}h old.")

    components = {
        "depth": depth, "reserve": reserve_pts, "volume": volume_pts,
        "stability": stability, "authority": authority, "age": age_pts,
    }
    total = sum(components.values())

    # Hard caps
    if authority_known and freeze_authority:
        total = min(total, 39.0)
    if slippage > 0.35:
        total = min(total, 39.0)
    if authority_known and mint_authority:
        total = min(total, 69.0)

    score = int(round(_clamp(total, 0.0, 100.0)))
    return ExitScore(
        score=score, band=band_for(score),
        slippage_pct=slippage * 100.0, est_proceeds_usd=proceeds,
        components=components, reasons=reasons,
    )
