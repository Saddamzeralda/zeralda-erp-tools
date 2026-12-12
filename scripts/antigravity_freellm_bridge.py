"""Loopback OpenAI-compatible bridge for Antigravity and the local FreeLLM API."""

import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


UPSTREAM_BASE_URL = "http://127.0.0.1:31415/v1"
BRIDGE_HOST = "127.0.0.1"
BRIDGE_PORT = 31416
REQUEST_TIMEOUT_SECONDS = 600
MAX_REQUEST_BYTES = 32 * 1024 * 1024
HOP_BY_HOP_HEADERS = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailer",
    "transfer-encoding",
    "upgrade",
}


class BridgeServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, server_address, api_key):
        self.api_key = api_key
        super().__init__(server_address, BridgeHandler)


class BridgeHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self):
        self._proxy()

    def do_HEAD(self):
        self._proxy()

    def do_POST(self):
        self._proxy()

    def do_PUT(self):
        self._proxy()

    def do_DELETE(self):
        self._proxy()

    def do_OPTIONS(self):
        self._proxy()

    def _send_json_error(self, status, message):
        body = json.dumps({"error": message}).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)
        self.close_connection = True

    def _proxy(self):
        if self.path != "/v1" and not self.path.startswith("/v1/"):
            self._send_json_error(404, "Only /v1 API paths are forwarded.")
            return

        if self.headers.get("Transfer-Encoding"):
            self._send_json_error(501, "Chunked request bodies are not supported.")
            return

        try:
            content_length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._send_json_error(400, "Invalid Content-Length.")
            return

        if content_length < 0:
            self._send_json_error(400, "Invalid Content-Length.")
            return
        if content_length > MAX_REQUEST_BYTES:
            self._send_json_error(413, "Request body is too large.")
            return

        body = self.rfile.read(content_length) if content_length else None
        if body is not None and len(body) != content_length:
            self._send_json_error(400, "Incomplete request body.")
            return

        excluded_headers = HOP_BY_HOP_HEADERS | {
            "host",
            "content-length",
            "authorization",
            "x-api-key",
        }
        connection_headers = {
            name.strip().lower()
            for name in self.headers.get("Connection", "").split(",")
            if name.strip()
        }
        excluded_headers.update(connection_headers)
        headers = {
            name: value
            for name, value in self.headers.items()
            if name.lower() not in excluded_headers
        }
        headers["Accept-Encoding"] = "identity"
        headers["Authorization"] = "Bearer " + self.server.api_key
        headers["X-API-Key"] = self.server.api_key

        request = Request(
            UPSTREAM_BASE_URL.rstrip("/") + self.path[3:],
            data=body,
            headers=headers,
            method=self.command,
        )

        try:
            upstream_response = urlopen(
                request, timeout=REQUEST_TIMEOUT_SECONDS
            )
        except HTTPError as error_response:
            upstream_response = error_response
        except (URLError, OSError, TimeoutError):
            self._send_json_error(502, "Could not connect to the local FreeLLM API.")
            return

        try:
            self.send_response(upstream_response.status)
            response_connection_headers = {
                name.strip().lower()
                for name in upstream_response.headers.get("Connection", "").split(",")
                if name.strip()
            }
            excluded_response_headers = (
                HOP_BY_HOP_HEADERS | response_connection_headers | {"server", "date"}
            )
            for name, value in upstream_response.headers.items():
                if name.lower() not in excluded_response_headers:
                    self.send_header(name, value)
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection = True

            if self.command != "HEAD":
                read_chunk = getattr(upstream_response, "read1", upstream_response.read)
                while True:
                    chunk = read_chunk(64 * 1024)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            upstream_response.close()

    def log_message(self, format_string, *args):
        return


def main():
    api_key = os.environ.get("FREELLM_API_KEY", "").strip()
    if not api_key:
        raise SystemExit(
            "Set FREELLM_API_KEY to your FreeLLM API key before starting the bridge."
        )

    server = BridgeServer((BRIDGE_HOST, BRIDGE_PORT), api_key)
    print(
        "Antigravity bridge listening at "
        "http://127.0.0.1:{}/v1 -> {}".format(BRIDGE_PORT, UPSTREAM_BASE_URL)
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping bridge.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
