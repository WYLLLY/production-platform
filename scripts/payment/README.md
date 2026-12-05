# Payment staging adapter

The platform builds the pinned Payment & Ledger Dockerfile. PostgreSQL 17 uses
the upstream initializer for its restricted migration role. The API and worker
use separate runtime logins; only the one-shot migrator receives both runtime
passwords. The worker calls the fictional provider on the private data bridge.
No service exposes a host port. Only the API joins `payment_monitor` so the
platform can probe `http://payment-api:8000/health/ready`.

The recovery fixture is an ordinary EUR wallet created through the real HTTP API:
register a fresh synthetic identity, log in, create the wallet and log out. Its
two accounts start at zero. Do not enable the development funding fixture in
staging. A zero balance is expected; this is a durability drill, not a financial
transaction demonstration.

After building and starting staging, execute these from the repository root
using the platform Compose command and the same project/engine:

```sh
umask 077
# Sender reads the Python program on stdin; the ignored marker includes a
# disposable password and must never be shown in CI logs or public evidence.
docker compose ... exec -T payment-api python - seed \
  < scripts/payment/wallet_probe.py > .local/payment-wallet.json

# Verifier reads the marker on stdin and prints only wallet identity/currency/
# balance invariants. It logs in again instead of relying on an old session.
docker compose ... exec -T payment-api \
  python -c "$(cat scripts/payment/wallet_probe.py)" verify \
  < .local/payment-wallet.json
```

This marked wallet proves a particular record existed before backup and is
readable after recovery. It does not imply up-to-the-second recovery, restore
of an external provider, or recovery of real money. The restore job records the
actual data selected for comparison and its measured elapsed time.
