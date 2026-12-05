"""A read-only local dashboard backed by bounded, independent HTTP probes."""

from collections import deque
from concurrent.futures import ThreadPoolExecutor
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from math import ceil
from threading import Lock, Thread
from time import monotonic, sleep
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, build_opener

TARGETS = {
    "payment": "http://payment-api:8000/health/ready",
    "ai": "http://ai-api:8000/health/ready",
}
DISPLAY = {"payment": "Payment & Ledger", "ai": "AI Task Execution"}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


DEFAULT_OPEN = build_opener(ProxyHandler({}), NoRedirect()).open


class Window:
    def __init__(self, limit=120):
        if limit < 1:
            raise ValueError("the sample window must be positive")
        self.records = {name: deque(maxlen=limit) for name in TARGETS}
        self.sequence = dict.fromkeys(TARGETS, 0)
        self.failures = dict.fromkeys(TARGETS, 0)
        self.lock = Lock()

    def add(self, name, status, duration_ms):
        with self.lock:
            self.records[name].append((status, duration_ms))
            self.sequence[name] += 1
            self.failures[name] += not 200 <= status < 300

    def snapshot(self):
        with self.lock:
            return {
                name: self._summarize(tuple(records), self.sequence[name], self.failures[name])
                for name, records in self.records.items()
            }

    @staticmethod
    def _summarize(records, sequence, failures):
        count = len(records)
        elapsed = sorted(ms for _, ms in records)
        return {
            "samples": count,
            "sequence": sequence,
            "failures": failures,
            "last_status": records[-1][0] if count else None,
            "ready": 200 <= records[-1][0] < 300 if count else None,
            "errors": sum(not 200 <= status < 300 for status, _ in records),
            "p95_ms": elapsed[ceil(count * 0.95) - 1] if count else None,
        }


def probe(url, open_url=DEFAULT_OPEN):
    start = monotonic()
    try:
        with open_url(url, timeout=1.5) as response:
            status = response.status
    except HTTPError as error:
        status = error.code
        error.close()
    except (OSError, URLError):
        status = 0
    return status, round((monotonic() - start) * 1000, 2)


def observe(window):
    def check(name):
        window.add(name, *probe(TARGETS[name]))

    with ThreadPoolExecutor(max_workers=2) as pool:
        while True:
            start = monotonic()
            list(pool.map(check, TARGETS))
            sleep(max(0.0, 1.0 - (monotonic() - start)))


def page(snapshot):
    rows = []
    for name, item in snapshot.items():
        state = "Waiting" if item["ready"] is None else "Ready" if item["ready"] else "Not ready"
        latency = f'{item["p95_ms"]} ms' if item["p95_ms"] is not None else "—"
        availability = (f'{100 * (1 - item["errors"] / item["samples"]):.1f}%'
                        if item["samples"] else "—")
        rows.append(
            f'<tr><th scope="row">{escape(DISPLAY[name])}</th><td>{state}</td>'
            f'<td>{availability}</td><td>{item["errors"]}/{item["samples"]}</td><td>{latency}</td></tr>'
        )
    return """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><meta http-equiv="refresh" content="3">
<title>Production Platform · Local staging</title>
<style>body{margin:clamp(20px,7vw,80px) auto;width:min(90%,880px);background:#101615;color:#e9f1ea;font:16px/1.5 system-ui}h1{font:clamp(33px,6vw,65px)/1 Georgia,serif;margin:20px 0}.eyebrow{font:12px monospace;letter-spacing:.11em;color:#aed0b7}table{width:100%;border-collapse:collapse;font-size:clamp(12px,2.4vw,16px)}td,th{padding:10px 5px;text-align:left;border-bottom:1px solid #43584e}small,p{color:#b4c6ba}</style>
<p class="eyebrow">LOCAL STAGING / READINESS</p><h1>Production Platform</h1>
<table><thead><tr><th>Service</th><th>Status</th><th>Available</th><th>Probe errors</th><th>Probe p95</th></tr></thead><tbody>""" + "".join(rows) + """</tbody></table>
<p>Up to 120 recent readiness probes per service. Latency is round-trip probe time, not application latency or an SLO measurement.</p>
<small>Updates every three seconds. No credentials or application data are displayed.</small></html>"""


def serve():
    window = Window()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/health":
                status, content, payload = 200, "text/plain", "ok"
            elif self.path == "/snapshot.json":
                status, content, payload = 200, "application/json", json.dumps(window.snapshot())
            elif self.path == "/":
                status, content, payload = 200, "text/html", page(window.snapshot())
            else:
                status, content, payload = 404, "text/plain", "Not found"
            data = payload.encode()
            self.send_response(status)
            self.send_header("Content-Type", content + "; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

    with ThreadingHTTPServer(("0.0.0.0", 8080), Handler) as server:
        Thread(target=observe, args=(window,), daemon=True).start()
        server.serve_forever()


if __name__ == "__main__":
    serve()
