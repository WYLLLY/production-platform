"""Synthetic release fixture: show unavailability without using downstream state."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class UnhealthyHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        payload = b'{"detail":"simulated staging release failure"}\n'
        self.send_response(503)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, _format: str, *args: object) -> None:
        # Keep the rehearsal fixture from logging request fields.
        return


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8000), UnhealthyHandler).serve_forever()
