#!/usr/bin/env python3
"""Cloud Run 対応・ローカル起動可能な軽量Webサーバー（Python標準ライブラリのみ）."""
from __future__ import annotations

import json
import mimetypes
import os
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

import engine

STATIC_DIR = Path(__file__).resolve().parent / "static"


class AppHandler(BaseHTTPRequestHandler):
    server_version = "JPArbitrageWeb/1.0"

    def log_message(self, fmt: str, *args) -> None:
        # 簡潔なアクセスログ
        print(f"[web] {self.address_string()} - {fmt % args}", flush=True)

    def _send_json(self, obj: dict, status: int = HTTPStatus.OK) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path: Path) -> None:
        if not path.is_file():
            self.send_error(HTTPStatus.NOT_FOUND, "Not Found")
            return
        ctype, _ = mimetypes.guess_type(str(path))
        if path.suffix == ".html":
            ctype = "text/html; charset=utf-8"
        elif path.suffix == ".css":
            ctype = "text/css; charset=utf-8"
        elif path.suffix == ".js":
            ctype = "application/javascript; charset=utf-8"
        data = path.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", ctype or "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        p = parsed.path
        if p == "/healthz":
            self._send_json({"status": "ok", "cities": len(engine.CITIES)})
            return
        if p == "/api/meta":
            self._send_json(engine.get_meta())
            return
        if p == "/" or p == "/index.html":
            self._send_file(STATIC_DIR / "index.html")
            return
        # 静的ファイル配信（ディレクトリトラバーサル防止）
        rel = p.lstrip("/")
        target = (STATIC_DIR / rel).resolve()
        if str(target).startswith(str(STATIC_DIR.resolve())) and target.is_file():
            self._send_file(target)
            return
        self.send_error(HTTPStatus.NOT_FOUND, "Not Found")

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        try:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b"{}"
            payload = json.loads(raw.decode("utf-8"))
        except Exception as exc:
            self._send_json({"error": f"Invalid JSON: {exc}"}, HTTPStatus.BAD_REQUEST)
            return

        try:
            if parsed.path == "/api/address":
                self._send_json(engine.analyze_address(payload))
            elif parsed.path == "/api/rank":
                self._send_json(engine.rank_cities(payload))
            elif parsed.path == "/api/tree":
                self._send_json(engine.simulate_life_tree(payload))
            else:
                self._send_json({"error": "Unknown API endpoint"}, HTTPStatus.NOT_FOUND)
        except Exception as exc:
            self._send_json({"error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)


def main() -> None:
    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "8080"))
    srv = ThreadingHTTPServer((host, port), AppHandler)
    print(f"JP Arbitrage & Well-Being Simulator listening on http://{host}:{port} ({len(engine.CITIES)} cities)", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
