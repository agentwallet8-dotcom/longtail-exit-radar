"""Solana JSON-RPC client (stdlib only).

Reads a wallet's SPL token accounts (Token + Token-2022 programs) and
parses mint accounts directly from raw bytes to recover mint/freeze
authority — the on-chain facts behind the authority-risk component.

SPL mint layout (82 bytes):
  offset 0   mintAuthorityOption  u32 LE (0 = none, 1 = some)
  offset 4   mintAuthority        32-byte pubkey
  offset 36  supply               u64 LE
  offset 44  decimals             u8
  offset 45  isInitialized        u8
  offset 46  freezeAuthorityOption u32 LE
  offset 50  freezeAuthority      32-byte pubkey
Token-2022 mints share this prefix layout.
"""
from __future__ import annotations

import base64
import json
import os
import http.client
import urllib.error
import urllib.request

DEFAULT_RPC = "https://api.mainnet-beta.solana.com"
TOKEN_PROGRAM = "TokenkegQfeZyiNwAJbNbGKPFXCWuBvf9Ss623VQ5DA"
TOKEN_2022_PROGRAM = "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb"

_B58_ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


class SolanaError(RuntimeError):
    pass


def b58encode(data: bytes) -> str:
    if not data:
        return ""
    zeros = len(data) - len(data.lstrip(b"\x00"))
    n = int.from_bytes(data, "big")
    out = ""
    while n > 0:
        n, r = divmod(n, 58)
        out = _B58_ALPHABET[r] + out
    return "1" * zeros + out


def b58decode(text: str) -> bytes:
    if not text or any(c not in _B58_ALPHABET for c in text):
        raise ValueError(f"invalid base58: {text!r}")
    zeros = len(text) - len(text.lstrip("1"))
    n = 0
    for c in text:
        n = n * 58 + _B58_ALPHABET.index(c)
    body = n.to_bytes((n.bit_length() + 7) // 8, "big") if n else b""
    return b"\x00" * zeros + body


def is_valid_address(text: str) -> bool:
    try:
        return len(b58decode(text.strip())) == 32
    except (ValueError, AttributeError):
        return False


def parse_mint_account(data: bytes) -> dict:
    """Parse raw SPL mint account bytes -> authority/supply/decimals."""
    if len(data) < 82:
        raise ValueError(f"mint account too short: {len(data)} bytes (need >= 82)")
    mint_opt = int.from_bytes(data[0:4], "little")
    freeze_opt = int.from_bytes(data[46:50], "little")
    if mint_opt not in (0, 1) or freeze_opt not in (0, 1):
        raise ValueError("invalid authority option tag in mint account")
    return {
        "mint_authority": b58encode(data[4:36]) if mint_opt == 1 else None,
        "freeze_authority": b58encode(data[50:82]) if freeze_opt == 1 else None,
        "supply_raw": int.from_bytes(data[36:44], "little"),
        "decimals": data[44],
        "is_initialized": bool(data[45]),
    }


def parse_token_accounts(result: dict) -> list[dict]:
    """Parse a getTokenAccountsByOwner (jsonParsed) result into holdings."""
    holdings = []
    for entry in (result or {}).get("value") or []:
        info = (((entry.get("account") or {}).get("data") or {})
                .get("parsed") or {}).get("info") or {}
        amount = info.get("tokenAmount") or {}
        ui = amount.get("uiAmount")
        if ui is None:
            raw, dec = amount.get("amount"), amount.get("decimals")
            ui = (int(raw) / (10 ** int(dec))) if raw is not None and dec is not None else 0.0
        holdings.append({
            "token_account": entry.get("pubkey"),
            "mint": info.get("mint"),
            "owner": info.get("owner"),
            "amount": float(ui or 0.0),
            "amount_raw": amount.get("amount"),
            "decimals": amount.get("decimals"),
            "state": info.get("state"),
        })
    return [h for h in holdings if h["mint"]]


class SolanaClient:
    def __init__(self, rpc_url: str | None = None, timeout: float = 20.0):
        self.rpc_url = rpc_url or os.environ.get("SOLANA_RPC_URL") or DEFAULT_RPC
        self.timeout = timeout
        self._id = 0

    def _rpc(self, method: str, params: list):
        self._id += 1
        body = json.dumps({"jsonrpc": "2.0", "id": self._id,
                           "method": method, "params": params}).encode()
        req = urllib.request.Request(
            self.rpc_url, data=body,
            headers={"Content-Type": "application/json",
                     "User-Agent": "ExitRadar/1.0 (hackathon)"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            raise SolanaError(f"Solana RPC HTTP {e.code} on {method}") from e
        except (urllib.error.URLError, TimeoutError, OSError,
                http.client.HTTPException, json.JSONDecodeError) as e:
            raise SolanaError(f"Solana RPC request failed on {method}: {e}") from e
        if payload.get("error"):
            raise SolanaError(f"Solana RPC error on {method}: {payload['error']}")
        return payload.get("result")

    def get_token_accounts(self, owner: str) -> list[dict]:
        """All non-zero SPL holdings (Token + Token-2022), merged by mint."""
        if not is_valid_address(owner):
            raise SolanaError(f"not a valid Solana address: {owner!r}")
        merged: dict[str, dict] = {}
        errors = []
        for program in (TOKEN_PROGRAM, TOKEN_2022_PROGRAM):
            try:
                result = self._rpc("getTokenAccountsByOwner", [
                    owner, {"programId": program},
                    {"encoding": "jsonParsed", "commitment": "confirmed"},
                ])
            except SolanaError as e:
                errors.append(str(e))
                continue
            for h in parse_token_accounts(result):
                if h["amount"] <= 0:
                    continue
                if h["mint"] in merged:
                    merged[h["mint"]]["amount"] += h["amount"]
                else:
                    merged[h["mint"]] = dict(h)
        if not merged and len(errors) == 2:
            raise SolanaError("; ".join(errors))
        return sorted(merged.values(), key=lambda h: h["amount"], reverse=True)

    def get_mint_info(self, mint: str) -> dict | None:
        """Mint/freeze authority for a mint, or None if account not found."""
        result = self._rpc("getAccountInfo", [
            mint, {"encoding": "base64", "commitment": "confirmed"}])
        value = (result or {}).get("value")
        if not value:
            return None
        data = base64.b64decode(value["data"][0])
        info = parse_mint_account(data)
        info["owner_program"] = value.get("owner")
        info["mint"] = mint
        return info

    def get_sol_balance(self, owner: str) -> float:
        result = self._rpc("getBalance", [owner, {"commitment": "confirmed"}])
        return (result or {}).get("value", 0) / 1e9
