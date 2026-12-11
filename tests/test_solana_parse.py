import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.solana import (b58decode, b58encode, is_valid_address,
                        parse_mint_account, parse_token_accounts)

USDC = "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
WSOL = "So11111111111111111111111111111111111111112"


def build_mint(mint_auth: bytes | None, freeze_auth: bytes | None,
               supply: int = 1_000_000_000, decimals: int = 6) -> bytes:
    data = bytearray(82)
    if mint_auth:
        data[0:4] = (1).to_bytes(4, "little")
        data[4:36] = mint_auth
    data[36:44] = supply.to_bytes(8, "little")
    data[44] = decimals
    data[45] = 1
    if freeze_auth:
        data[46:50] = (1).to_bytes(4, "little")
        data[50:82] = freeze_auth
    return bytes(data)


class TestBase58(unittest.TestCase):
    def test_zero_pubkey(self):
        self.assertEqual(b58encode(bytes(32)), "1" * 32)
        self.assertEqual(b58decode("1" * 32), bytes(32))

    def test_known_mints_roundtrip_32_bytes(self):
        for mint in (USDC, WSOL):
            raw = b58decode(mint)
            self.assertEqual(len(raw), 32)
            self.assertEqual(b58encode(raw), mint)

    def test_address_validation(self):
        self.assertTrue(is_valid_address(USDC))
        self.assertFalse(is_valid_address("not an address!"))
        self.assertFalse(is_valid_address("abc"))  # valid b58, wrong length
        self.assertFalse(is_valid_address(""))


class TestMintParse(unittest.TestCase):
    def test_both_authorities_revoked(self):
        info = parse_mint_account(build_mint(None, None))
        self.assertIsNone(info["mint_authority"])
        self.assertIsNone(info["freeze_authority"])
        self.assertEqual(info["decimals"], 6)
        self.assertEqual(info["supply_raw"], 1_000_000_000)
        self.assertTrue(info["is_initialized"])

    def test_live_authorities_decoded(self):
        mint_auth, freeze_auth = b58decode(USDC), b58decode(WSOL)
        info = parse_mint_account(build_mint(mint_auth, freeze_auth, decimals=9))
        self.assertEqual(info["mint_authority"], USDC)
        self.assertEqual(info["freeze_authority"], WSOL)
        self.assertEqual(info["decimals"], 9)

    def test_token2022_longer_account_still_parses(self):
        info = parse_mint_account(build_mint(None, None) + b"\x00" * 100)
        self.assertIsNone(info["mint_authority"])

    def test_short_account_rejected(self):
        with self.assertRaises(ValueError):
            parse_mint_account(b"\x00" * 40)

    def test_bad_option_tag_rejected(self):
        data = bytearray(build_mint(None, None))
        data[0:4] = (7).to_bytes(4, "little")
        with self.assertRaises(ValueError):
            parse_mint_account(bytes(data))


class TestTokenAccountsParse(unittest.TestCase):
    FIXTURE = {"value": [
        {"pubkey": "Acct1", "account": {"data": {"parsed": {"info": {
            "mint": USDC, "owner": "Wallet1", "state": "initialized",
            "tokenAmount": {"amount": "1500000", "decimals": 6,
                            "uiAmount": 1.5}}}}}},
        {"pubkey": "Acct2", "account": {"data": {"parsed": {"info": {
            "mint": WSOL, "owner": "Wallet1", "state": "initialized",
            "tokenAmount": {"amount": "2000000000", "decimals": 9,
                            "uiAmount": None}}}}}},
    ]}

    def test_parse_holdings(self):
        holdings = parse_token_accounts(self.FIXTURE)
        self.assertEqual(len(holdings), 2)
        self.assertEqual(holdings[0]["mint"], USDC)
        self.assertEqual(holdings[0]["amount"], 1.5)
        # uiAmount null -> derived from raw amount + decimals
        self.assertEqual(holdings[1]["amount"], 2.0)

    def test_empty_result(self):
        self.assertEqual(parse_token_accounts({"value": []}), [])
        self.assertEqual(parse_token_accounts({}), [])


if __name__ == "__main__":
    unittest.main()
