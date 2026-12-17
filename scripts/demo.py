"""Prove a controlled AI rollback with observations from the local staging dashboard."""

import argparse
import json
import os
from pathlib import Path
import subprocess
from time import monotonic, sleep

ROOT = Path(__file__).resolve().parents[1]
PROBE = ROOT / "scripts/payment/wallet_probe.py"


def validate_observations(baseline, degraded, recovered):
    for name in ("payment", "ai"):
        if not baseline[name]["sequence"] < degraded[name]["sequence"] < recovered[name]["sequence"]:
            raise ValueError(f"{name}: fresh samples required in all three phases")
    pay = [phase["payment"] for phase in (baseline, degraded, recovered)]
    if not all(sample["ready"] for sample in pay) or not (
        pay[0]["failures"] == pay[1]["failures"] == pay[2]["failures"]
    ):
        raise ValueError("Payment had a failed readiness probe during the drill")
    if (
        baseline["ai"]["ready"] is not True
        or degraded["ai"]["ready"] is not False
        or recovered["ai"]["ready"] is not True
        or baseline["ai"]["failures"] >= degraded["ai"]["failures"]
    ):
        raise ValueError("AI degradation and successful rollback were not both observed")


def compose(mode, *args, data=None, timeout=150):
    return subprocess.check_output(
        ["bash", "scripts/platform.sh", mode, *args], cwd=ROOT, input=data, timeout=timeout
    )


def identify(service):
    return compose("baseline", "ps", "-q", service).decode().strip()


def snapshot(*, timeout=150):
    return json.loads(
        compose(
            "baseline", "exec", "-T", "dashboard", "python", "-c",
            "import sys,urllib.request; sys.stdout.buffer.write(urllib.request.urlopen("
            "'http://127.0.0.1:8080/snapshot.json', timeout=2).read())",
            timeout=timeout,
        ),
    )


def observation_matches(sample, ready, after, minimum, expected_status=None):
    return (
        sample["sequence"] >= after + minimum
        and sample["ready"] is ready
        and (expected_status is None or sample["last_status"] == expected_status)
    )


def wait_for(ready, after=0, minimum=2, timeout=90, expected_status=None):
    deadline = monotonic() + timeout
    while (remaining := deadline - monotonic()) > 0:
        try:
            data = snapshot(timeout=remaining)
        except subprocess.TimeoutExpired:
            break
        ai = data["ai"]
        if monotonic() <= deadline and observation_matches(ai, ready, after, minimum, expected_status):
            return data
        sleep(max(0.0, min(0.7, deadline - monotonic())))
    raise RuntimeError(f"No fresh AI readiness={ready} within the local deadline")


def wallet_check(fixture):
    subprocess.run(
        ["bash", "scripts/platform.sh", "baseline", "exec", "-T", "payment-api", "python",
         "-c", PROBE.read_text(), "verify"],
        cwd=ROOT, input=fixture, check=True, timeout=30,
    )


def image(container):
    return subprocess.check_output(
        ["bash", "scripts/platform.sh", "image-id", container],
        cwd=ROOT, timeout=30, text=True,
    ).strip()


def run(fixture):
    payment = identify("payment-api")
    ai = identify("ai-api")
    if not payment or not ai:
        raise RuntimeError("Start both staging services before running the drill")
    baseline_image = image(ai)
    wallet_check(fixture)
    baseline = wait_for(True)
    begin = monotonic()
    try:
        compose("unhealthy", "up", "-d", "--no-deps", "--force-recreate", "ai-api")
        failing_ai = identify("ai-api")
        if not failing_ai or failing_ai == ai or image(failing_ai) == baseline_image:
            raise RuntimeError("The controlled AI release did not replace the baseline")
        degraded = wait_for(False, baseline["ai"]["sequence"], expected_status=503)
        if degraded["ai"]["last_status"] != 503:
            raise RuntimeError("The replacement did not emit the deliberate HTTP 503")
        wallet_check(fixture)
    finally:
        rollback = monotonic()
        compose("baseline", "up", "-d", "--no-deps", "--force-recreate", "ai-api")
    recovered = wait_for(True, degraded["ai"]["sequence"])
    readiness_time = monotonic()
    restored_ai = identify("ai-api")
    if identify("payment-api") != payment:
        raise RuntimeError("Payment container was unexpectedly replaced")
    if not restored_ai or restored_ai == failing_ai or image(restored_ai) != baseline_image:
        raise RuntimeError("Rollback did not restore the baseline AI release")
    wallet_check(fixture)
    validate_observations(baseline, degraded, recovered)
    verified_time = monotonic()
    return {
        "result": "PASS",
        "sources": json.loads((ROOT / "sources.lock.json").read_text()),
        "scope": "local synthetic staging; not an SLO measurement",
        "payment_container_unchanged": True,
        "payment_wallet_read_before_during_and_after": True,
        "release_roundtrip_seconds": round(verified_time - begin, 2),
        "rollback_to_fresh_readiness_seconds": round(readiness_time - rollback, 2),
        "rollback_verification_seconds": round(verified_time - rollback, 2),
        "observations": {"baseline": baseline, "degraded": degraded, "recovered": recovered},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wallet-fixture", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists() or not args.output.parent.is_dir():
        parser.error("Choose a fresh output in an existing local directory")
    result = run(args.wallet_fixture.read_bytes())
    with open(args.output, "x", encoding="utf-8",
              opener=lambda path, flags: os.open(path, flags, 0o600)) as output:
        json.dump(result, output, indent=2)
        output.write("\n")
    print("PASS: verified rollback and unchanged Payment; evidence exported.")


if __name__ == "__main__":
    main()
