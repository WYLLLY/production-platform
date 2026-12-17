# Production Platform

A local operations lab running two real, separately deployable backend APIs:
[Payment & Ledger](https://github.com/WYLLLY/payment-ledger-system) and
[AI Task Execution](https://github.com/WYLLLY/ai-task-execution-platform).
The lab answers a narrow question: can one release fail and be rolled back
without disrupting the other service, and can a known record be restored
into a new PostgreSQL server?

This is a fictional local staging environment. Runtime services do not call
real payment/model providers; the AI worker is deliberately not started.
Nothing is deployed to AWS, a public host, or Kubernetes.

## Architecture

```mermaid
flowchart LR
  Browser["Local browser · 127.0.0.1"] --> Observer["Read-only readiness dashboard"]
  Observer -->|payment_monitor| Payment["Payment API"]
  Observer -->|ai_monitor| AI["AI control-plane API"]
  Payment -->|payment_data| PostgresA[(Payment PostgreSQL)]
  AI -->|ai_data| PostgresB[(AI PostgreSQL and Redis)]
  PostgresA -->|logical dump · temporary file| Restore["One-off PostgreSQL · no network"]
```

The two APIs do not share a Docker network, database, or release operation.
Only the dashboard publishes a random port on loopback. The dashboard tracks
availability, errors and p95 of **readiness probes**. It does not measure
application request latency, production availability or an SLO. AI readiness
reflects its HTTP control plane, not a completed model task.

## Run locally

Requirements: Python 3.11+, Git, Docker with Compose v2, network access to
fetch the pinned public sources and build dependencies. Running the application
itself does not require credentials, paid services or cloud accounts. On
macOS, start a dedicated Colima profile without changing the active context:

```sh
colima start --profile production-platform --cpus 3 --memory 6 --disk 28 --activate=false
```

The other supported end-to-end entry point is the GitHub-hosted Linux workflow.
The wrapper rejects a remote engine or a different Colima profile; the recovery
script accepts the Linux default socket only in the GitHub Actions runner.

```sh
python3 scripts/bootstrap.py
python3 -m unittest discover -s tests
bash scripts/acceptance.sh
bash scripts/platform.sh baseline port dashboard 8080
```

Open the loopback address reported by the last command. The first run may
need several minutes for image downloads. Local credentials and evidence are
stored under the gitignored `.local/` directory. Do not copy its contents
into issues, recordings or Git.

Stop this lab, leaving its data volumes for deliberate reuse:

```sh
bash scripts/platform.sh baseline down
```

## Acceptance gates

1. Validate isolated Compose networks and a loopback-only dashboard.
2. Start both pinned APIs, seed a fictional Payment wallet using its real API,
   and record successful baseline observations.
3. Replace only AI with a controlled release that returns HTTP 503. Check
   that Payment readiness has no failed probes and that the wallet remains
   readable. Roll back to the same AI image ID and require fresh successful
   readiness observations. Confirm the Payment container was not replaced.
4. Create a logical backup of the Payment database and restore it into a new
   network-isolated PostgreSQL instance. Compare the chosen synthetic wallet’s
   owner, currency and balances with the source and record elapsed time.
5. Produce separate rollback and restore receipts. Any missing check fails
   the run; no success is reported from a partial exercise.

[Rollback runbook](docs/runbook.md) · [Payment probe](scripts/payment/README.md)
· [Recovery drill](scripts/recovery/README.md)

See [recorded local acceptance evidence](docs/evidence.md) for results and limits.

To run a separate audit stack, use an empty local Colima profile named
`audit-fix-<id>` with `PLATFORM_DOCKER_CONTEXT=colima-audit-fix-<id>` and
`PLATFORM_PROJECT=will-production-platform-audit`. The scripts validate the
local socket and project before executing the rollback and restore drills.
The rollback report gives elapsed time to observed readiness and a separate
duration through wallet verification.
