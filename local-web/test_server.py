import tempfile
import unittest
import os
from pathlib import Path
from unittest.mock import patch
import server
import threading
import http.client

class MonitorTests(unittest.TestCase):
    def test_head_matches_get_without_body(self):
        with server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler) as httpd:
            thread = threading.Thread(target=httpd.serve_forever, daemon=True)
            thread.start()
            try:
                conn = http.client.HTTPConnection("127.0.0.1", httpd.server_port, timeout=3)
                conn.request("GET", "/")
                response = conn.getresponse()
                self.assertEqual(response.status, 200)
                length = len(response.read())
                conn.request("HEAD", "/")
                response = conn.getresponse()
                self.assertEqual(response.status, 200)
                self.assertEqual(int(response.getheader("Content-Length")), length)
                self.assertEqual(response.read(), b"")
                conn.close()
            finally:
                httpd.shutdown()
                thread.join(timeout=3)

    def test_preview_age(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            self.assertIsNone(server.preview_age(root, 1, 100))
            p = root / "place1.jpg"
            p.write_bytes(b"\xff\xd8")
            os.utime(p, (90, 90))
            self.assertEqual(server.preview_age(root, 1, 100), 10)

    def test_api_unavailable_is_unknown(self):
        with tempfile.TemporaryDirectory() as d:
            with patch.object(server, "source_states", return_value=None), patch.object(server, "service_states", return_value={}):
                data = server.snapshot(Path(d))
            self.assertEqual(len(data["cameras"]), 8)
            self.assertFalse(data["api_available"])
            self.assertIsNone(data["cameras"][0]["source_ready"])
            self.assertEqual(data["cameras"][-1]["path"], "curling2")

if __name__ == "__main__":
    unittest.main()
