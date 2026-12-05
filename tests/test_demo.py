import unittest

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
