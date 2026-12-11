#!/usr/bin/env python3
"""Exit Radar CLI.

  python3 cli.py wallet <address> [--json] [--demo]
  python3 cli.py scan [--mode trending|new] [--position 1000] [--json] [--demo]
  python3 cli.py check <address> [--min-score 40]

`check` is the alert primitive: it prints every position scoring below
--min-score (TRAP positions always included) and exits 1 if any are found,
so it drops straight into cron / CI / a Telegram-alert shell script.
Data by CoinGecko API.
"""
from __future__ import annotations

import argparse
import json
import sys

from app.coingecko import CoinGeckoClient, CoinGeckoError
from app.demo_data import demo_scan, demo_wallet
from app.radar import analyze_wallet, scan_pools
from app.solana import SolanaError, is_valid_address

BAND_MARK = {"SAFE": "SAFE ", "WATCH": "WATCH", "TRAP": "TRAP "}


def _fmt_usd(v) -> str:
    if v is None:
        return "-"
    if abs(v) >= 1000:
        return f"${v:,.0f}"
    if abs(v) >= 1:
        return f"${v:,.2f}"
    return f"${v:.6f}".rstrip("0").rstrip(".")


def print_rows(result: dict, title: str) -> None:
    print(title)
    if result.get("demo"):
        print("!! DEMO DATA (fixtures) — not live market data !!")
    for w in result.get("warnings") or []:
        print(f"warning: {w}")
    print(f"{'SCORE':>5} {'BAND':<5} {'TOKEN':<14} {'VALUE':>12} "
          f"{'RESERVE':>12} {'VOL24H':>12} {'SLIP%':>7}  WHY")
    for r in result["rows"]:
        pool = r.get("pool") or {}
        why = r["reasons"][0] if r.get("reasons") else ""
        print(f"{r['score']:>5} {BAND_MARK[r['band']]:<5} {r['symbol'][:14]:<14} "
              f"{_fmt_usd(r['value_usd']):>12} {_fmt_usd(pool.get('reserve_usd')):>12} "
              f"{_fmt_usd(pool.get('volume24h_usd')):>12} "
              f"{r['slippage_pct']:>6.1f}%  {why}")
    if "total_value_usd" in result:
        c = result["counts"]
        print(f"\nTotal {_fmt_usd(result['total_value_usd'])} | "
              f"SAFE {c['SAFE']}  WATCH {c['WATCH']}  TRAP {c['TRAP']} | "
              f"value in TRAP positions: {_fmt_usd(result['trap_value_usd'])}")
    print("Data by CoinGecko API.")


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="exit-radar", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)

    pw = sub.add_parser("wallet", help="score every SPL holding in a wallet")
    pw.add_argument("address", nargs="?", help="Solana wallet address")
    pw.add_argument("--demo", action="store_true", help="fixture demo data")
    pw.add_argument("--json", action="store_true")

    ps = sub.add_parser("scan", help="score trending/new Solana pools (discovery)")
    ps.add_argument("--mode", choices=["trending", "new"], default="trending")
    ps.add_argument("--position", type=float, default=1000.0,
                    help="hypothetical position size in USD (default 1000)")
    ps.add_argument("--no-authority", action="store_true",
                    help="skip on-chain mint/freeze checks (faster)")
    ps.add_argument("--demo", action="store_true")
    ps.add_argument("--json", action="store_true")

    pc = sub.add_parser("check", help="alert check: exit 1 if any position "
                                      "is TRAP / below --min-score")
    pc.add_argument("address")
    pc.add_argument("--min-score", type=int, default=40)
    pc.add_argument("--json", action="store_true")

    args = p.parse_args(argv)
    try:
        if args.cmd == "wallet":
            if args.demo:
                result = demo_wallet()
            else:
                if not args.address or not is_valid_address(args.address):
                    p.error("wallet needs a valid Solana address (or --demo)")
                result = analyze_wallet(args.address)
            if args.json:
                print(json.dumps(result, indent=2))
            else:
                print_rows(result, f"Exit Radar — wallet {result['wallet']}")
            return 0

        if args.cmd == "scan":
            result = (demo_scan(args.position) if args.demo else
                      scan_pools(args.mode, args.position,
                                 check_authority=not args.no_authority))
            if args.json:
                print(json.dumps(result, indent=2))
            else:
                print_rows(result, f"Exit Radar — {args.mode} Solana pools, "
                                   f"hypothetical {_fmt_usd(args.position)} position")
            return 0

        if args.cmd == "check":
            if not is_valid_address(args.address):
                p.error("check needs a valid Solana address")
            result = analyze_wallet(args.address)
            bad = [r for r in result["rows"]
                   if r["band"] == "TRAP" or r["score"] < args.min_score]
            if args.json:
                print(json.dumps({"wallet": args.address,
                                  "min_score": args.min_score,
                                  "alerts": bad}, indent=2))
            elif bad:
                print(f"ALERT: {len(bad)} position(s) below score "
                      f"{args.min_score} / TRAP in {args.address}:")
                for r in bad:
                    print(f"  [{r['score']:>3} {r['band']}] {r['symbol']} "
                          f"{_fmt_usd(r['value_usd'])} — "
                          f"{r['reasons'][0] if r['reasons'] else ''}")
            else:
                print(f"OK: no TRAP positions and none below score "
                      f"{args.min_score} in {args.address}.")
            return 1 if bad else 0
    except (CoinGeckoError, SolanaError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
