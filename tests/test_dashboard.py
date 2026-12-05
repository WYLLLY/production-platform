import unittest

from scripts.dashboard import Window, probe


class WindowTests(unittest.TestCase):
    def test_isolation_and_latency(self):
        window = Window()
        window.add("payment", 200, 8)
        window.add("ai", 200, 17)
        window.add("ai", 503, 28)
        snapshot = window.snapshot()
        self.assertEqual(snapshot["payment"]["errors"], 0)
        self.assertTrue(snapshot["payment"]["ready"])
        self.assertEqual(snapshot["ai"]["errors"], 1)
        self.assertFalse(snapshot["ai"]["ready"])
        self.assertEqual(snapshot["ai"]["p95_ms"], 28)
        self.assertEqual(snapshot["ai"]["sequence"], 2)

    def test_newest_samples_only_and_no_readiness_before_first_probe(self):
        window = Window(limit=2)
        self.assertIsNone(window.snapshot()["payment"]["ready"])
        for value in (200, 503, 200):
            window.add("payment", value, 5)
        entry = window.snapshot()["payment"]
        self.assertEqual(entry["samples"], 2)
        self.assertEqual(entry["errors"], 1)
        self.assertEqual(entry["sequence"], 3)

    def test_probe_classifies_network_error_without_leaking_details(self):
        def unreachable(*args, **kwargs):
            raise OSError("private diagnostic")

        self.assertEqual(probe("http://ai-api:8000/health/ready", unreachable)[0], 0)
