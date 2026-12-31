"""Serves the stand-in for Claude over HTTP, so that the image of the agent service can talk to it."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx2
from claude_double import APPROVE, FakeClaude, cited


def scripted(**route: object) -> FakeClaude:
    orders = {"topic": "orders", "searches": [], "orders": []}
    judges = {f"judge-{name}": [APPROVE] for name in ("faithful", "useful", "safe")}
    return FakeClaude({"router": [orders | route], "writer": [cited("This is your order.")], **judges})


USUAL = scripted()
CANCEL = scripted(orders=["O1"], request="cancel_order")


class Handler(BaseHTTPRequestHandler):
    def _answer(self, body: bytes = b"") -> None:
        claude = CANCEL if b"Cancel O1" in body else USUAL
        url = f"http://claude{self.path.partition('?')[0]}"
        reply = claude._handle(httpx2.Request(self.command, url, content=body))
        self.send_response(reply.status_code)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(reply.content)))
        self.end_headers()
        self.wfile.write(reply.content)

    def do_GET(self) -> None:
        self._answer()

    def do_POST(self) -> None:
        self._answer(self.rfile.read(int(self.headers["content-length"])))


if __name__ == "__main__":
    ThreadingHTTPServer(("", 8080), Handler).serve_forever()
