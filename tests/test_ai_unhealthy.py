import json
import threading
import unittest
from http.server import ThreadingHTTPServer
from urllib import error, request

from scripts.ai.unhealthy import UnhealthyHandler


class UnhealthyImageTests(unittest.TestCase):
    def test_synthetic_bad_release_returns_a_constant_503_to_the_local_probe(self):
        with ThreadingHTTPServer(("127.0.0.1", 0), UnhealthyHandler) as server:
            thread = threading.Thread(target=server.serve_forever)
            thread.start()
            try:
                host, port = server.server_address
                with self.assertRaises(error.HTTPError) as response:
                    request.urlopen(f"http://{host}:{port}/health/ready", timeout=2)
                with response.exception as result:
                    self.assertEqual(result.status, 503)
                    self.assertEqual(
                        json.load(result), {"detail": "simulated staging release failure"}
                    )
            finally:
                server.shutdown()
                thread.join(timeout=2)
