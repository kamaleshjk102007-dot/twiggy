"""One-request loopback server for the PowerShell MCP HTTP smoke test."""
from __future__ import annotations

import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path


class Handler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        self.rfile.read(int(self.headers.get("Content-Length", "0")))
        self.send_response(401)
        self.send_header(
            "WWW-Authenticate",
            'Bearer resource_metadata="https://twiggy-backend-n1g5.onrender.com/.well-known/oauth-protected-resource/mcp"',
        )
        self.send_header("Content-Length", "0")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True

    def log_message(self, format: str, *args: object) -> None:
        return


with HTTPServer(("127.0.0.1", 0), Handler) as server:
    Path(sys.argv[1]).write_text(str(server.server_port), encoding="ascii")
    server.handle_request()
