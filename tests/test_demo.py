import subprocess
import unittest
from unittest.mock import patch

from scripts import demo
from scripts.demo import observation_matches, validate_observations


def sample(payment_state, ai_state, sequence, payment_failures=0, ai_failures=0):
    return {
        "payment": {"ready": payment_state, "sequence": sequence, "failures": payment_failures},
        "ai": {"ready": ai_state, "sequence": sequence, "failures": ai_failures},
    }


class AcceptanceTests(unittest.TestCase):
    def test_isolated_degradation(self):
        validate_observations(sample(True, True, 10), sample(True, False, 13, 0, 3),
                              sample(True, True, 16, 0, 4))

    def test_hidden_payment_failure_is_not_green(self):
        with self.assertRaisesRegex(ValueError, "Payment"):
            validate_observations(sample(True, True, 10), sample(True, False, 13, 1, 3),
                                  sample(True, True, 16, 1, 4))

    def test_a_reused_snapshot_cannot_establish_recovery(self):
        with self.assertRaisesRegex(ValueError, "fresh"):
            validate_observations(sample(True, True, 10), sample(True, False, 13, 0, 3),
                                  sample(True, True, 13, 0, 3))

    def test_rollout_socket_gap_is_not_the_intended_http_failure(self):
        gap = {"ready": False, "last_status": 0, "sequence": 12}
        response = {"ready": False, "last_status": 503, "sequence": 13}
        self.assertFalse(observation_matches(gap, False, 10, 2, 503))
        self.assertTrue(observation_matches(response, False, 10, 2, 503))


    def test_wait_passes_remaining_budget_to_dashboard_read(self):
        def slow_snapshot(*, timeout=150):
            self.assertLessEqual(timeout, 2)
            raise subprocess.TimeoutExpired("synthetic dashboard", timeout)
        with patch.object(demo, "snapshot", slow_snapshot):
            with self.assertRaisesRegex(RuntimeError, "within the local deadline"):
                demo.wait_for(True, timeout=2)

    def test_readiness_duration_excludes_followup_wallet_check(self):
        now = [0.0]
        def wallet(_fixture):
            now[0] += 5.0
        def wait(ready, *_args, **_kwargs):
            now[0] += 2.0
            return (
                sample(True, ready, round(now[0]), 0, int(not ready))
                | {"ai": {"ready": ready, "sequence": round(now[0]), "failures": int(now[0] > 7),
                          "last_status": 200 if ready else 503}}
            )
        with (
            patch.object(demo, "monotonic", lambda: now[0]),
            patch.object(demo, "identify", side_effect=["payment", "baseline", "failing", "restored", "payment"]),
            patch.object(demo, "image", side_effect=["healthy-image", "unhealthy-image", "healthy-image"]),
            patch.object(demo, "wallet_check", wallet),
            patch.object(demo, "wait_for", wait),
            patch.object(demo, "compose"),
        ):
            report = demo.run(b"synthetic fixture")
        self.assertEqual(report["rollback_to_fresh_readiness_seconds"], 2.0)
        self.assertEqual(report["rollback_verification_seconds"], 7.0)
