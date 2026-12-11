# Exit Radar — 3-minute demo script

Setup before recording: `python3 server.py` running; browser on
`http://localhost:8000/?demo=1`; terminal ready in the project folder.
If live network is flaky on the day, the demo-data segment carries the
whole story — say so honestly rather than faking a live result.

---

**[0:00–0:25] The problem**
"Every long-tail dashboard tells you what your bag is worth. None of them
tell you if you can actually get out. A $5,000 position in a $6,400 pool
is not $5,000 — and if the freeze authority is live, the issuer can switch
your exit off. Exit Radar scores exactly that: can you get out, and what
will it cost?"

**[0:25–1:10] Demo wallet (fixture data, labelled on screen)**
"This is fixture data — banner says so — run through the real scoring code.
Safest exits first. DEMO-BLUE: 89, SAFE, half a percent slippage.
Scroll down: DEMO-FROZEN has a deep pool and good volume, but it's capped
at 39, TRAP — freeze authority is still live, so the exit can be switched
off. DEMO-THIN: quoted $990, estimated proceeds about $756 — 24% slippage.
DEMO-GHOST: no pool at all, score zero. The header totals the value sitting
in TRAP positions — that's the number that matters."

**[1:10–1:55] Live wallet**
*(Paste a real Solana wallet, click Scan wallet.)*
"Now live. Holdings come from Solana JSON-RPC — Token and Token-2022.
Each holding is priced through the CoinGecko Onchain API: pool reserve,
24h volume, price change. Mint and freeze authority are parsed straight
from the mint account bytes on-chain. Every row explains itself in plain
English with the actual numbers — no black box."

**[1:55–2:30] Pool scan (discovery)**
*(Pool scan tab → Trending → Scan pools; then bump the position to $5,000
and re-scan.)*
"Same scoring, pointed at discovery. Trending Solana pools from
CoinGecko, scored for a hypothetical position. Watch what happens when I
raise the position size — thin pools fall into TRAP because *your* size is
part of the risk. That's the long-tail question nobody else asks before
you buy."

**[2:30–2:50] Alert mode**
*(Terminal: `python3 cli.py check <address> --min-score 40; echo $?`)*
"And it's an agent primitive, not just a dashboard: the check command
exits 1 when any position is TRAP or below your threshold. Cron it, wire
it to Telegram, gate a bot on it."

**[2:50–3:00] Close**
"Python standard library only — judges can run it from a clean checkout
with no keys and no installs: `python3 server.py`. Data by CoinGecko API.
Price is vanity. Exit is sanity."
