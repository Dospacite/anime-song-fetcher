import gzip
from http.server import BaseHTTPRequestHandler, HTTPServer
import threading
import unittest
from unittest import mock

from anime_song_fetcher.http_client import MAX_DELAY, HttpClient, RequestError


class HttpClientTest(unittest.TestCase):
    """Runs against a real local server, so dropped connections are real too."""

    def setUp(self) -> None:
        self.answers: list = []
        self.requests = 0
        test = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                test.requests += 1
                status, headers, body = test.answers.pop(0)
                self.send_response(status)
                for name, value in headers.items():
                    self.send_header(name, value)
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_: object) -> None:
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.url = f"http://127.0.0.1:{self.server.server_port}/"
        sleep = mock.patch("anime_song_fetcher.http_client.time.sleep")
        self.sleep = sleep.start()
        self.addCleanup(sleep.stop)

    def test_retries_until_the_response_is_usable(self) -> None:
        self.answers = [
            (503, {}, b""),
            # An error page that claims to be a success.
            (200, {}, b"<html>Just a moment...</html>"),
            # A connection that drops halfway.
            (200, {"Content-Length": "100"}, b'{"ok":'),
            (200, {"Content-Encoding": "gzip"}, b"broken"),
            (200, {"Content-Encoding": "gzip"}, gzip.compress(b'{"ok": true}')),
        ]
        self.assertEqual(HttpClient().get(self.url), {"ok": True})
        self.assertEqual(self.requests, 5)

    def test_gives_up_after_the_last_attempt(self) -> None:
        self.answers = [(200, {}, b"nonsense")] * 2
        with self.assertRaisesRegex(RequestError, "failed 2 times"):
            HttpClient(attempts=2).get(self.url)

    def test_does_not_retry_a_refusal(self) -> None:
        self.answers = [(403, {}, b"blocked")]
        with self.assertRaisesRegex(RequestError, "HTTP 403: blocked"):
            HttpClient().get(self.url)
        self.assertEqual(self.requests, 1)

    def test_limits_how_long_a_server_can_make_it_wait(self) -> None:
        self.answers = [(429, {"Retry-After": "86400"}, b""), (200, {}, b"1")]
        self.assertEqual(HttpClient().get(self.url), 1)
        self.assertLessEqual(self.sleep.call_args.args[0], MAX_DELAY + 1)


if __name__ == "__main__":
    unittest.main()
