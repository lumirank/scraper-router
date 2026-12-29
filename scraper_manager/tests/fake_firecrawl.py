import json
import threading
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class FakeFirecrawl:
    """Local HTTP server that answers like Firecrawl, with a scripted reply per key."""

    def __init__(self):
        # Reply per key: (status, headers, body), or a function of (method, path)
        # that returns one; "" when no key is sent
        self.replies: dict[str, tuple[int, dict, dict] | Callable] = {}
        # (path, key, body) of each request, in order; body is the parsed JSON or None
        self.requests: list[tuple[str, str, dict | None]] = []
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self.base_url = f"http://127.0.0.1:{self.server.server_port}/v2"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def keys_used(self) -> list[str]:
        return [key for _, key, _ in self.requests]

    def close(self):
        self.server.shutdown()

    def _handler(self):
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                self._answer("POST")

            def do_GET(self):
                self._answer("GET")

            def do_DELETE(self):
                self._answer("DELETE")

            def _answer(self, method):
                auth = self.headers.get("Authorization", "")
                key = auth.removeprefix("Bearer ") or self.headers.get("X-API-Key", "")
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length)) if length else None
                fake.requests.append((self.path, key, body))
                reply = fake.replies[key]
                if callable(reply):
                    reply = reply(method, self.path)
                status, headers, reply = reply
                self.send_response(status)
                for name, value in headers.items():
                    self.send_header(name, value)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps(reply).encode())

            def log_message(self, *args):
                pass

        return Handler


def page_reply(markdown="# Hello", status_code=200, title="Example"):
    metadata = {
        "url": "https://example.com/",
        "title": title,
        "statusCode": status_code,
    }
    return (
        200,
        {},
        {"success": True, "data": {"markdown": markdown, "metadata": metadata}},
    )
