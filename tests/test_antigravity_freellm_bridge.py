import http.client
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from scripts.antigravity_freellm_bridge import BridgeServer
import scripts.antigravity_freellm_bridge as bridge_module


class FakeUpstreamHandler(BaseHTTPRequestHandler):
    received = None

    def do_POST(self):
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length)
        type(self).received = (
            self.path,
            self.headers.get("Authorization"),
            self.headers.get("X-API-Key"),
            body,
        )
        response_body = b'{"ok":true}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(response_body)))
        self.end_headers()
        self.wfile.write(response_body)

    def log_message(self, format_string, *args):
        return


class BridgeForwardingTests(unittest.TestCase):
    def setUp(self):
        self.upstream = ThreadingHTTPServer(
            ("127.0.0.1", 0), FakeUpstreamHandler
        )
        self.upstream_thread = threading.Thread(
            target=self.upstream.serve_forever, daemon=True
        )
        self.upstream_thread.start()

        self.original_upstream_url = bridge_module.UPSTREAM_BASE_URL
        bridge_module.UPSTREAM_BASE_URL = "http://127.0.0.1:{}/v1".format(
            self.upstream.server_port
        )
        self.bridge = BridgeServer(("127.0.0.1", 0), "test-secret")
        self.bridge_thread = threading.Thread(
            target=self.bridge.serve_forever, daemon=True
        )
        self.bridge_thread.start()

    def tearDown(self):
        self.bridge.shutdown()
        self.bridge.server_close()
        self.upstream.shutdown()
        self.upstream.server_close()
        bridge_module.UPSTREAM_BASE_URL = self.original_upstream_url

    def test_forwards_request_and_replaces_client_credentials(self):
        body = b'{"model":"auto"}'
        connection = http.client.HTTPConnection(
            "127.0.0.1", self.bridge.server_port, timeout=3
        )
        connection.request(
            "POST",
            "/v1/chat/completions?stream=true",
            body=body,
            headers={
                "Authorization": "Bearer client-placeholder",
                "X-API-Key": "client-placeholder",
                "Content-Type": "application/json",
            },
        )
        response = connection.getresponse()

        self.assertEqual(response.status, 200)
        self.assertEqual(response.read(), b'{"ok":true}')
        self.assertEqual(
            FakeUpstreamHandler.received,
            (
                "/v1/chat/completions?stream=true",
                "Bearer test-secret",
                "test-secret",
                body,
            ),
        )
        connection.close()


if __name__ == "__main__":
    unittest.main()
