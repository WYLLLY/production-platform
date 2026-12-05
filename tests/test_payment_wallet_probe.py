"""Contract checks for the disposable wallet used in the recovery drill."""

import importlib.util
import unittest
from pathlib import Path
from unittest.mock import Mock, call

PROBE = Path(__file__).resolve().parents[1] / "scripts/payment/wallet_probe.py"
SPEC = importlib.util.spec_from_file_location("platform_payment_wallet_probe", PROBE)
assert SPEC is not None and SPEC.loader is not None
probe = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(probe)

USER = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
WALLET = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
TOKEN = "fixture-token"
CREDENTIALS = {"email": "platform-demo@example.com", "password": "unpublished-test-password"}
WALLET_RESPONSE = {
    "id": WALLET,
    "currency": "EUR",
    "accounts": [
        {"account_kind": "reserved", "balance_minor": 0},
        {"account_kind": "available", "balance_minor": 0},
    ],
}
MARKER = {
    **CREDENTIALS, "owner_id": USER, "wallet_id": WALLET,
    "currency": "EUR", "available_minor": 0, "reserved_minor": 0,
}


class PaymentWalletProbeTests(unittest.TestCase):
    def test_seed_uses_normal_auth_and_wallet_api_without_funding(self):
        request = Mock(side_effect=[
            {"id": USER}, {"access_token": TOKEN}, WALLET_RESPONSE, {},
        ])
        self.assertEqual(probe.seed_wallet(request, CREDENTIALS), MARKER)
        self.assertEqual(request.call_args_list, [
            call("POST", "/auth/register", CREDENTIALS, expected=201),
            call("POST", "/auth/login", CREDENTIALS),
            call("POST", "/wallets", {"currency": "EUR"}, token=TOKEN, expected=201),
            call("POST", "/auth/logout", token=TOKEN, expected=204),
        ])

    def test_verify_reauthenticates_and_asserts_durable_original_fixture(self):
        request = Mock(side_effect=[{"access_token": TOKEN}, {"id": USER}, WALLET_RESPONSE, {}])
        self.assertEqual(probe.verify_wallet(request, MARKER), {
            "wallet_id": WALLET, "owner_id": USER, "currency": "EUR",
            "available_minor": 0, "reserved_minor": 0,
        })
        self.assertEqual(request.call_args_list, [
            call("POST", "/auth/login", CREDENTIALS),
            call("GET", "/users/me", token=TOKEN),
            call("GET", f"/wallets/{WALLET}", token=TOKEN),
            call("POST", "/auth/logout", token=TOKEN, expected=204),
        ])

    def test_no_success_when_balance_differs_and_logout_still_runs(self):
        changed = {**WALLET_RESPONSE, "accounts": [
            {"account_kind": "reserved", "balance_minor": 0},
            {"account_kind": "available", "balance_minor": 10},
        ]}
        request = Mock(side_effect=[{"access_token": TOKEN}, {"id": USER}, changed, {}])
        with self.assertRaisesRegex(ValueError, "wallet marker mismatch"):
            probe.verify_wallet(request, MARKER)
        self.assertEqual(request.call_args_list[-1], call("POST", "/auth/logout", token=TOKEN, expected=204))

    def test_fail_closed_on_invalid_or_duplicate_account_rows(self):
        malformed = {**WALLET_RESPONSE, "accounts": [
            {"account_kind": "available", "balance_minor": 0},
            {"account_kind": "available", "balance_minor": 0},
        ]}
        with self.assertRaisesRegex(ValueError, "exactly one"):
            probe.wallet_snapshot(USER, malformed)


if __name__ == "__main__":
    unittest.main()
