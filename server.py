#!/usr/bin/env python3
"""Exit Radar dashboard — stdlib http.server, no dependencies.

  python3 server.py            # http://localhost:8000
  PORT=8080 python3 server.py

Routes: / (dashboard), /api/wallet?address=..., /api/scan?mode=trending|new
&position=1000, /api/demo, /api/health.  ?demo=1 on / loads fixture data,
clearly labelled DEMO DATA. Data by CoinGecko API.
"""
from __future__ import annotations

import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from app.coingecko import CoinGeckoClient, CoinGeckoError
from app.demo_data import demo_scan, demo_wallet
from app.radar import analyze_wallet, scan_pools
from app.solana import SolanaClient, SolanaError, is_valid_address

# One shared client so the 60s response cache protects keyless rate limits.
CG = CoinGeckoClient()
SOL = SolanaClient()

PAGE = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Exit Radar — can you actually get out?</title>
<style>
:root{--bg:#070b10;--panel:#0d141c;--line:#1c2a38;--txt:#d7e3ee;--dim:#7d93a8;
--safe:#2ee6a8;--watch:#ffb02e;--trap:#ff4d5e;--accent:#38bdf8}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--txt);
font:14px/1.45 ui-monospace,SFMono-Regular,Menlo,Consolas,monospace}
header{padding:18px 22px 10px;border-bottom:1px solid var(--line)}
h1{margin:0;font-size:26px;letter-spacing:2px}h1 span{color:var(--accent)}
.sub{color:var(--dim);margin-top:4px}
main{padding:16px 22px;max-width:1280px;margin:0 auto}
.bar{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:12px}
input,select,button{background:var(--panel);color:var(--txt);
border:1px solid var(--line);border-radius:6px;padding:10px 12px;font:inherit}
input{flex:1;min-width:280px}button{cursor:pointer}button.primary{
background:var(--accent);color:#04222f;font-weight:700;border-color:var(--accent)}
.tabs button.on{border-color:var(--accent);color:var(--accent)}
#banner{display:none;background:#3a2a05;border:1px solid var(--watch);
color:var(--watch);padding:8px 12px;border-radius:6px;margin-bottom:12px;font-weight:700}
#summary{display:flex;gap:10px;flex-wrap:wrap;margin-bottom:12px}
.card{background:var(--panel);border:1px solid var(--line);border-radius:8px;
padding:10px 16px;min-width:150px}.card b{font-size:20px;display:block}
.card small{color:var(--dim);text-transform:uppercase;letter-spacing:1px}
table{width:100%;border-collapse:collapse;background:var(--panel);
border:1px solid var(--line);border-radius:8px;overflow:hidden}
th,td{padding:9px 10px;text-align:right;border-bottom:1px solid var(--line);
vertical-align:top}th{color:var(--dim);font-size:11px;letter-spacing:1px}
td.l,th.l{text-align:left}
.score{font-size:20px;font-weight:800}
.SAFE{color:var(--safe)}.WATCH{color:var(--watch)}.TRAP{color:var(--trap)}
tr.trap{background:rgba(255,77,94,.07)}
.band{font-size:11px;font-weight:700;letter-spacing:1px}
.meter{height:5px;background:#16222e;border-radius:3px;margin-top:4px;width:74px}
.meter i{display:block;height:100%;border-radius:3px}
.reasons{color:var(--dim);font-size:12px;text-align:left;max-width:430px}
.mint{color:var(--dim);font-size:11px;word-break:break-all}
#status{color:var(--dim);margin:10px 0;min-height:20px}
footer{color:var(--dim);padding:16px 22px;border-top:1px solid var(--line);font-size:12px}
@media(max-width:820px){.reasons{display:none}}
</style></head><body>
<header><h1>EXIT<span>RADAR</span></h1>
<div class="sub">Solana long-tail exit-risk agent — price is vanity, exit is sanity.
Paste a wallet: every SPL holding scored 0–100 on whether you can actually get out.</div></header>
<main>
<div id="banner">DEMO DATA — fixture tokens, real scoring maths. Not live market data.</div>
<div class="bar tabs">
<button id="tab-wallet" class="on" onclick="tab('wallet')">Wallet radar</button>
<button id="tab-scan" onclick="tab('scan')">Pool scan (discovery)</button>
<button onclick="loadDemo()">Load demo</button>
</div>
<div class="bar" id="wallet-bar">
<input id="addr" placeholder="Solana wallet address…" spellcheck="false">
<button class="primary" onclick="loadWallet()">Scan wallet</button>
</div>
<div class="bar" id="scan-bar" style="display:none">
<select id="mode"><option value="trending">Trending pools</option>
<option value="new">New pools</option></select>
<input id="position" type="number" value="1000" min="1" style="flex:0 0 170px"
 title="Hypothetical position size in USD">
<button class="primary" onclick="loadScan()">Scan pools</button>
<span style="color:var(--dim);align-self:center">hypothetical position $ — “if I buy this much, can I exit?”</span>
</div>
<div id="status"></div><div id="summary"></div><div id="out"></div>
</main>
<footer>Data by CoinGecko API (Onchain pools: reserve, 24h volume, price change) ·
Solana JSON-RPC (token accounts, mint/freeze authority) · Exit Score = depth/slippage 40 +
reserve 15 + volume 15 + stability 10 + authority 15 + age 5, with hard TRAP caps for
live freeze authority and &gt;35% slippage. Estimate, not financial advice.</footer>
<script>
const $=id=>document.getElementById(id);
const esc=s=>String(s??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const usd=v=>v==null?"—":Math.abs(v)>=1000?"$"+v.toLocaleString(undefined,{maximumFractionDigits:0})
 :Math.abs(v)>=1?"$"+v.toFixed(2):"$"+Number(v).toPrecision(3);
const color=b=>b==="SAFE"?"var(--safe)":b==="WATCH"?"var(--watch)":"var(--trap)";
function tab(t){$("tab-wallet").classList.toggle("on",t==="wallet");
 $("tab-scan").classList.toggle("on",t==="scan");
 $("wallet-bar").style.display=t==="wallet"?"flex":"none";
 $("scan-bar").style.display=t==="scan"?"flex":"none";}
async function get(url){$("status").textContent="Scanning… (CoinGecko + Solana RPC)";
 const r=await fetch(url);const j=await r.json();
 if(!r.ok)throw new Error(j.error||r.status);$("status").textContent="";return j;}
function render(j){
 $("banner").style.display=j.demo?"block":"none";
 const rows=j.rows||[];
 let cards="";
 if(j.counts){cards=`<div class="card"><small>Total value</small><b>${usd(j.total_value_usd)}</b></div>
 <div class="card"><small>Safe / Watch / Trap</small><b><span class="SAFE">${j.counts.SAFE}</span> /
 <span class="WATCH">${j.counts.WATCH}</span> / <span class="TRAP">${j.counts.TRAP}</span></b></div>
 <div class="card"><small>Value in TRAP positions</small><b class="TRAP">${usd(j.trap_value_usd)}</b></div>`;}
 else if(j.position_usd){cards=`<div class="card"><small>Hypothetical position</small><b>${usd(j.position_usd)}</b></div>
 <div class="card"><small>Pools scored</small><b>${rows.length}</b></div>
 <div class="card"><small>TRAP pools</small><b class="TRAP">${(j.alerts||[]).length}</b></div>`;}
 $("summary").innerHTML=cards;
 if(!rows.length){$("out").innerHTML="<p>No positions found.</p>";return;}
 $("out").innerHTML=`<table><thead><tr><th class="l">Exit score</th><th class="l">Token</th>
 <th>Value</th><th>Pool reserve</th><th>Vol 24h</th><th>Δ24h</th><th>Est. slippage</th>
 <th>Est. proceeds</th><th class="l">Why</th></tr></thead><tbody>`+rows.map(r=>{
 const p=r.pool||{};const chg=p.price_change24h_pct;
 return `<tr class="${r.band==="TRAP"?"trap":""}">
 <td class="l"><span class="score ${r.band}">${r.score}</span> <span class="band ${r.band}">${r.band}</span>
 <div class="meter"><i style="width:${r.score}%;background:${color(r.band)}"></i></div></td>
 <td class="l"><b>${esc(r.symbol)}</b><div class="mint">${esc(p.name||"no pool")}${p.dex?" · "+esc(p.dex):""}</div>
 <div class="mint">${esc(r.mint||"")}</div></td>
 <td>${usd(r.value_usd)}</td><td>${usd(p.reserve_usd)}</td><td>${usd(p.volume24h_usd)}</td>
 <td class="${chg==null?"":chg>=0?"SAFE":"TRAP"}">${chg==null?"—":(chg>=0?"+":"")+chg.toFixed(1)+"%"}</td>
 <td>${r.slippage_pct.toFixed(1)}%</td><td>${usd(r.est_proceeds_usd)}</td>
 <td class="reasons">${(r.reasons||[]).map(esc).join("<br>")}</td></tr>`;}).join("")
 +"</tbody></table>"+(j.warnings||[]).map(w=>`<p>⚠ ${esc(w)}</p>`).join("");}
async function run(fn){try{render(await fn());}
 catch(e){$("status").textContent="Error: "+e.message;}}
function loadWallet(){const a=$("addr").value.trim();
 if(!a){$("status").textContent="Paste a Solana wallet address first — or Load demo.";return;}
 run(()=>get("/api/wallet?address="+encodeURIComponent(a)));}
function loadScan(){run(()=>get("/api/scan?mode="+$("mode").value+
 "&position="+encodeURIComponent($("position").value||1000)));}
function loadDemo(){run(()=>get("/api/demo"));}
if(new URLSearchParams(location.search).get("demo")==="1")loadDemo();
</script></body></html>"""


class Handler(BaseHTTPRequestHandler):
    server_version = "ExitRadar/1.0"

    def log_message(self, fmt, *args):  # quieter logs
        print(f"{self.address_string()} {fmt % args}")

    def _send(self, code: int, body: bytes, ctype: str):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, obj: dict):
        self._send(code, json.dumps(obj).encode(), "application/json")

    def do_GET(self):
        parsed = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(parsed.query).items()}
        try:
            if parsed.path == "/":
                self._send(200, PAGE.encode(), "text/html; charset=utf-8")
            elif parsed.path == "/api/health":
                self._json(200, {"ok": True, "data_mode": CG.mode,
                                 "attribution": "Data by CoinGecko API"})
            elif parsed.path == "/api/demo":
                self._json(200, demo_wallet())
            elif parsed.path == "/api/demo-scan":
                self._json(200, demo_scan(float(q.get("position") or 1000)))
            elif parsed.path == "/api/wallet":
                address = (q.get("address") or "").strip()
                if not is_valid_address(address):
                    self._json(400, {"error": "invalid Solana address"})
                    return
                self._json(200, analyze_wallet(address, cg=CG, sol=SOL))
            elif parsed.path == "/api/scan":
                mode = q.get("mode") if q.get("mode") in ("trending", "new") else "trending"
                if q.get("demo") == "1":
                    self._json(200, demo_scan(float(q.get("position") or 1000)))
                else:
                    self._json(200, scan_pools(mode, float(q.get("position") or 1000),
                                               cg=CG, sol=SOL))
            else:
                self._json(404, {"error": "not found"})
        except (CoinGeckoError, SolanaError, ValueError) as e:
            self._json(502, {"error": str(e)})


def main():
    port = int(os.environ.get("PORT") or 8000)
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"Exit Radar on http://localhost:{port}  (data mode: {CG.mode})")
    print("Demo: http://localhost:%d/?demo=1   Data by CoinGecko API." % port)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
