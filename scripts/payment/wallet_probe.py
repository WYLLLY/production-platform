"""Seed or verify a disposable zero-balance EUR wallet through the real local API.

Run inside the payment-api container. Seed emits a private synthetic fixture
marker; verify consumes that marker and emits only the durable invariants.
"""

import argparse
import json
import secrets
import sys
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener
from uuid import UUID, uuid4

BASE_URL = "http://127.0.0.1:8000"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def request(method, path, body=None, *, token=None, expected=200):
    req = Request(
        BASE_URL + path,
        data=json.dumps(body).encode() if body is not None else None,
        method=method,
        headers={
            **({"Content-Type": "application/json"} if body is not None else {}),
            **({"Authorization": f"Bearer {token}"} if token is not None else {}),
        },
    )
    try:
        # Never route a fixture password or session through a proxy or redirect.
        with build_opener(ProxyHandler({}), NoRedirect()).open(req, timeout=10) as res:
            if res.status != expected:
                raise RuntimeError(f"{method} returned HTTP {res.status}, expected {expected}")
            return json.loads(res.read()) if expected != 204 else {}
    except HTTPError as exc:
        exc.close()
        raise RuntimeError(f"{method} returned HTTP {exc.code}, expected {expected}") from None
    except URLError:
        raise RuntimeError(f"{method} failed to reach the isolated Payment API") from None


def wallet_snapshot(owner_id, wallet):
    accounts = wallet["accounts"]
    balances = {account["account_kind"]: account["balance_minor"] for account in accounts}
    if len(accounts) != 2 or set(balances) != {"available", "reserved"}:
        raise ValueError("wallet must have exactly one available and one reserved account")
    if any(type(amount) is not int or amount < 0 for amount in balances.values()):
        raise ValueError("wallet balances must be nonnegative integers")
    return {
        "wallet_id": str(UUID(wallet["id"])),
        "owner_id": str(UUID(owner_id)),
        "currency": wallet["currency"],
        "available_minor": balances["available"],
        "reserved_minor": balances["reserved"],
    }


def seed_wallet(call, credentials):
    user = call("POST", "/auth/register", credentials, expected=201)
    token = call("POST", "/auth/login", credentials)["access_token"]
    try:
        wallet = call("POST", "/wallets", {"currency": "EUR"}, token=token, expected=201)
        marker = wallet_snapshot(user["id"], wallet)
        if marker["currency"] != "EUR" or marker["available_minor"] or marker["reserved_minor"]:
            raise ValueError("new synthetic wallet did not have the expected zero EUR balance")
        return {**credentials, **marker}
    finally:
        call("POST", "/auth/logout", token=token, expected=204)


def verify_wallet(call, marker):
    credentials = {k: marker[k] for k in ("email", "password")}
    wallet_id = str(UUID(marker["wallet_id"]))
    token = call("POST", "/auth/login", credentials)["access_token"]
    try:
        user = call("GET", "/users/me", token=token)
        wallet = call("GET", f"/wallets/{wallet_id}", token=token)
        result = wallet_snapshot(user["id"], wallet)
        expected = {key: marker[key] for key in result}
        if result != expected:
            raise ValueError("wallet marker mismatch after recovery")
        return result
    finally:
        call("POST", "/auth/logout", token=token, expected=204)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("seed", "verify"))
    args = parser.parse_args()
    try:
        if args.mode == "seed":
            credentials = {
                "email": f"platform-{uuid4().hex}@example.com",
                "password": secrets.token_urlsafe(24),
            }
            result = seed_wallet(request, credentials)
        else:
            result = verify_wallet(request, json.load(sys.stdin))
    except (KeyError, TypeError, ValueError, RuntimeError) as exc:
        # Invalid input could contain credentials; only echo our constant diagnostic.
        if isinstance(exc, RuntimeError):
            print(str(exc), file=sys.stderr)
        else:
            print("Payment fixture or restored wallet did not satisfy the contract", file=sys.stderr)
        return 2
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
