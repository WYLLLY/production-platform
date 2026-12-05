# Payment logical restore drill

Run this only against an isolated Production Platform staging run containing
synthetic data. Seed one Payment wallet through the application adapter. Keep
the seed file private: it contains disposable credentials. Only the wallet UUID
is passed to the drill.

From the repository root, use the same project and ordered Compose files as the
staging start command. For example, depending on the launch profile:

```sh
python3 scripts/recovery/drill.py \
  --context colima-production-platform \
  --project will-production-platform \
  --env-file .local/platform.env \
  --compose-file compose.yaml \
  --compose-file compose.payment.yaml \
  --compose-file compose.ai.yaml \
  --wallet-id "$WALLET_ID" \
  --output .local/recovery-receipt.json
```

The output path must be a new file in an existing directory. The script:

1. Verifies that its source container has the expected Compose project and
   Payment database service labels.
2. Captures the selected wallet ID, owner ID, currency and available/reserved
   balances, streams a bounded custom-format archive into a private temporary
   directory, and checks that the same state is still recorded after the dump.
3. Starts a new resource-limited PostgreSQL container directly from the source
   container's exact local image ID. The destination has no network beyond
   its own loopback, uses no published ports, and keeps its data in tmpfs.
4. Restores the archive in one transaction without source owners or grants,
   compares the restored data with the captured fixture, and removes only
   its own fresh container. It does not write to the source database.

The receipt records the archive's size and SHA-256, the exact checked synthetic
values, and backup, restore-only and provision-to-verified durations. The
temporary archive is not retained. If the process is killed before cleanup,
inspect only containers with label `com.will-production-platform.recovery`;
never prune a shared engine to remove these resources.

This proves selected logical recovery in a different local PostgreSQL
container. It does not prove a production failover, backup retention,
encryption, all-row validation, restored ACLs, RPO or RTO.
