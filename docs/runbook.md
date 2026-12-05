# Local incident and recovery runbook

## AI release returns 503

1. Locate the AI failure in the dashboard. Confirm Payment remains ready.
2. Do not restart the whole stack. Run:
   `bash scripts/platform.sh baseline up -d --no-deps --force-recreate ai-api`.
3. Require a fresh AI readiness probe, the original baseline image ID, and
   the same Payment container. Read the fictional wallet after recovery.
4. Record the observed failure/recovery times. If deployment or validation
   fails, keep the evidence and mark the drill failed.

The automated acceptance command replaces AI with a disposable fixture image.
Its wrapper attempts to restore the baseline even when a check fails. The
readiness sample count is finite: the exercise does not prove that no
application request could fail in any real deployment.

## Payment database recovery

Restore only into a fresh isolated database container, never over the source.
Compare the selected fictional wallet to its pre-dump values. Retain the report,
not the raw database dump. This verifies logical restoration of a small local
dataset, not a host-loss SLA, secure off-site backup, or cloud disaster recovery.
