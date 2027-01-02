"""Prints every message that it gets, so that a test can read what somebody would have received."""

from http.server import BaseHTTPRequestHandler, HTTPServer


class Handler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        print(self.rfile.read(int(self.headers["content-length"])).decode())
        self.send_response(200)
        self.end_headers()


HTTPServer(("", 8080), Handler).serve_forever()
