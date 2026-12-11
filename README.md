# Exit Radar 📡

**Price is vanity. Exit is sanity.**

A Solana long-tail position exit-risk agent for the Superteam × CoinGecko
**"Long Tail"** hackathon (Trading & Financial Markets track).

Every long-tail dashboard tells you what your bag is *worth*. Almost none
tell you whether you can actually **get out**. A position quoted at $5,000
in a pool with $6,400 of reserve is not $5,000 — selling it in one swap
realises a fraction of that, and if the freeze authority is still live, the
issuer can switch your exit off entirely.

Exit Radar pastes a Solana wallet, reads its SPL holdings on-chain, prices
each one through CoinGecko's onchain pool data, checks mint/freeze
authority directly from the mint account bytes, and computes an
**Exit Score (0–100)**: *can you actually get out, and what will it cost?*
Safest exits first; trap positions flagged red with the reason in plain
English. A scan mode runs the same scoring over trending/new Solana pools
for discovery: *"if I buy $1,000 here, can I exit?"*

> **Built during the hackathon.** All code in this repository is new,
> written for this entry. Python 3 standard library only — zero pip
> dependencies, so a judge can run it from a clean checkout in seconds.
>
> **Data by CoinGecko API.**

---

## Quickstart (60 seconds, no keys, no installs)

Requires Python 3.10+.

```bash
# Dashboard
python3 server.py
# → http://localhost:8000          (paste any Solana wallet)
# → http://localhost:8000/?demo=1  (fixture demo, clearly labelled)

# CLI
python3 cli.py wallet <solana-address>        # score a wallet's holdings
python3 cli.py scan                            # trending pools, $1,000 hypothetical
python3 cli.py scan --mode new --position 250  # new pools, $250 hypothetical
python3 cli.py check <solana-address> --min-score 40   # alert check (see below)
python3 cli.py wallet --demo                   # offline fixture demo
python3 cli.py scan --demo --json              # machine-readable

# Tests (37 tests, fixture-based, offline)
python3 -m unittest discover -s tests -v
```

No API key is required to run: without one, Exit Radar uses the keyless
GeckoTerminal public API (CoinGecko's onchain data layer). For higher rate
limits, set a free CoinGecko demo key (see Configuration).

### Alert mode

`check` is the automation primitive — cron it, wire it to Telegram, gate a
trading bot on it:

```bash
python3 cli.py check <address> --min-score 40
# ALERT: 2 position(s) below score 40 / TRAP in <address>: ...
# exit code 1 if any TRAP (or below --min-score), 0 if clean, 2 on error
```

---

## How it works

```
Solana wallet ──► JSON-RPC getTokenAccountsByOwner (Token + Token-2022)
                       │  mint, amount per holding
                       ▼
              CoinGecko Onchain API ──► best pool per mint
                       │  reserve_in_usd, volume_usd.h24,
                       │  price_change_percentage.h24, pool_created_at, price
                       ▼
              Solana JSON-RPC getAccountInfo (mint account, raw bytes)
                       │  mintAuthority / freezeAuthority (parsed locally)
                       ▼
              Exit Score ──► ranked dashboard / CLI / alert exit code
```

### CoinGecko API — the data core

CoinGecko Onchain pool data is not decoration here; it *is* the product.
The three inputs that decide whether an exit is real — **pool reserve
depth, 24h volume, and price movement** — all come from CoinGecko:

| Endpoint | Used for |
|---|---|
| `GET /networks/solana/tokens/{mint}/pools` | Price + reserve + volume + Δ24h for each wallet holding; best-exit pool selection |
| `GET /networks/solana/trending_pools` | Discovery scan |
| `GET /networks/solana/new_pools` | New-pool scan (highest trap density) |
| `GET /search/pools?query=…&network=solana` | Client search support |

Three modes, one parser (identical JSON:API shape, verified live):

| Mode | Base URL | Auth |
|---|---|---|
| Demo key | `https://api.coingecko.com/api/v3/onchain` | `x-cg-demo-api-key` |
| Pro key | `https://pro-api.coingecko.com/api/v3/onchain` | `x-cg-pro-api-key` |
| Keyless (default) | `https://api.geckoterminal.com/api/v2` | none (rate-limited) |

Responses are cached for 60s in-process to respect rate limits, and a 429
surfaces as a clear message telling you to add a free demo key — never a
silent wrong answer.

**Best-pool selection** is deliberately not "deepest reserve wins":
fake-reserve pools are a real long-tail hazard. Preference tiers:
(1) token is base + quote is SOL/USDC/USDT → deepest reserve;
(2) token is base, any quote → deepest reserve;
(3) token is quote (e.g. you hold USDC) → highest 24h volume.

### Solana integration

- `getTokenAccountsByOwner` (jsonParsed) against both the SPL Token and
  Token-2022 programs; holdings merged by mint, zero balances dropped.
- `getAccountInfo` on each mint; the 82-byte SPL mint layout is parsed
  locally (authority option tags at offsets 0/46, pubkeys at 4/50, supply
  at 36, decimals at 44), with hand-rolled base58 encode/decode. No SDK.
- If a mint account can't be read, authority is scored **neutrally and
  flagged "could not be verified"** — never assumed safe.

### The Exit Score (transparent by design)

| Component | Points | Formula |
|---|---|---|
| Depth vs. your position | 40 | `40·e^(−8·slippage)` |
| Absolute pool reserve | 15 | log scale, $1k → 0, $1M → 15 |
| 24h volume health | 15 | turnover = vol24h / reserve; `15·t/(t+0.5)` |
| 24h price stability | 10 | `10·e^(−\|Δ24h\|/50)` |
| Authority risk | 15 | −8 live mint authority, −7 live freeze authority |
| Pool age | 5 | log scale, ~100h → full points |

**Slippage model:** constant-product approximation. CoinGecko's
`reserve_in_usd` is the whole pool, so the quote side you sell into is
≈ reserve/2. Selling value *V* into quote reserve *Q* returns
*Q·V/(Q+V)* — slippage fraction *V/(Q+V)*. A position equal to the entire
quote side loses 50%. The dashboard shows estimated proceeds next to the
quoted value, so the gap is impossible to miss.

**Hard caps** (override the sum — some risks aren't averaged away):

- No pool / zero reserve → **0** (no exit at any price)
- Freeze authority live → capped at **39, TRAP** (exit can be switched off)
- Estimated slippage > 35% → capped at **39, TRAP**
- Mint authority live → capped at **69** (never SAFE)

**Bands:** ≥ 70 **SAFE** · 40–69 **WATCH** · < 40 **TRAP**.
Every row carries plain-English reasons with the actual numbers.

---

## Configuration

Copy `.env.example` values into your environment (the app reads real
environment variables; no dotenv dependency):

```bash
export COINGECKO_API_KEY=...        # optional; free demo key raises limits
export COINGECKO_API_PLAN=demo      # demo | pro
export SOLANA_RPC_URL=https://api.mainnet-beta.solana.com   # default
export PORT=8000                    # dashboard port
```

Keys are never committed; `.env` is gitignored.

## Project layout

```
server.py            dashboard (stdlib http.server, dark HUD, ?demo=1)
cli.py               wallet / scan / check (alert exit codes)
app/coingecko.py     CoinGecko Onchain client (demo/pro/keyless) + pool parser
app/solana.py        Solana JSON-RPC client + mint-layout parser + base58
app/score.py         pure Exit Score functions (the formula above)
app/radar.py         orchestration: holdings + pools + authorities → ranking
app/demo_data.py     labelled fixture data, scored by the same code
tests/               37 unittest tests (score, mint parsing, pool parsing)
demo/DEMO-SCRIPT.md  3-minute demo narration with timestamps
```

## Demo

`demo/DEMO-SCRIPT.md` is a timed 3-minute walkthrough. Short version:
open `/?demo=1` (trap positions in red, freeze-authority cap, ghost token
with no pool), then paste a real wallet, then run the pool scan and the
`check` alert command.

## Limitations (honest list)

- **Slippage is an estimate, not a quote.** Constant-product approximation;
  concentrated-liquidity pools (Raydium CLMM, Orca Whirlpools) have
  tick-level depth this model smooths over. It is comparable across
  positions, which is what a ranking needs — always simulate the actual
  swap before selling.
- **One pool per token.** Exit routing across multiple pools (Jupiter-style
  splitting) would improve real exits; the score reflects the single best
  pool, so it is conservative.
- **Keyless rate limits are tight.** A wallet with 25 holdings needs ~25
  CoinGecko calls; keyless mode may 429 mid-scan (rows degrade to flagged
  errors, the scan doesn't crash). A free demo key fixes this.
- **Public Solana RPC** is also rate-limited; set `SOLANA_RPC_URL` to a
  dedicated endpoint for heavy use. Authority checks degrade to
  "unverified" rather than failing the row.
- **Volume can be wash-traded.** Turnover is capped in influence (15 pts)
  and extreme turnover is flagged in the reasons, but no score can fully
  distinguish real demand from churn.
- Scores are a risk signal, **not financial advice** and not a prediction
  of price direction. A SAFE exit score on a token going to zero still
  means you can leave — which is the point.

## Licence

MIT. Data by CoinGecko API.
