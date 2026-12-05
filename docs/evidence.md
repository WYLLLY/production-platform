# Verified local release exercise

First clean staged deployment, 5 December 2026 on Linux ARM64 via a dedicated
Colima profile. The two exact source revisions are recorded in
[`sources.lock.json`](../sources.lock.json). The reviewer checked the source
pins, network isolation, credential boundaries and evidence before hosted CI.
No live providers, accounts, or external test targets were used.

| Acceptance check | Observed result |
| --- | --- |
| Local component suite | 24 tests passed |
| Baseline and controlled AI release | AI readiness returned HTTP 200, then deliberate HTTP 503, then HTTP 200 |
| Independent Payment service | 15 new successful readiness samples across the exercise, zero new failed probes, same container ID |
| Payment business read | The same fictional wallet was readable before, during and after the AI incident |
| Rollback | Original AI image ID restored; 13.72 s from issuing rollback to fresh readiness; entire incident exercise 16.61 s |
| Logical backup and restore | Restored into a fresh PostgreSQL container with no network; matched owner, currency and both wallet balances |
| Restore timings | Logical backup 0.101 s; `pg_restore` 0.085 s; provisioning through verification 0.956 s |

The backup was temporary, and the fixture credentials and raw reports were not
committed. The restoration checked one synthetic zero-balance wallet, not all
rows, grants, or a full application recovery. The readiness probe observations
are finite and are not an application latency benchmark, availability SLA or RTO.

## Review and fixes

Two contributors built the separate service adapters and another implemented
the restore drill. An independent reviewer identified missing source
reverification and overly narrow topology checks. The final acceptance wrapper
checks clean pinned source trees again before building; the topology gate
checks every service. The Linux prerequisite was tightened to the verified
hosted workflow path. Three red dashboard tests and two red rollback-invariant
tests preceded their implementations and subsequently passed.

The first hosted run observed the brief socket gap during AI container
replacement before the intended HTTP 503. The drill now waits for a fresh
**503 response**, rather than acting on the first failure of any kind.
A regression test rejects a connection gap as evidence of the planned fault.
The no-new-failed-Payment-probes requirement remains unchanged.
