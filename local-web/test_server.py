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

    def test_path_metrics(self):
        data = server.path_metrics({"tracks": ["H265", "MPEG-4 Audio"],
                                    "tracks2": [{"codecProps": {"width": 1920, "height": 1080}}],
                                    "inboundBytes": 1234, "bytesReceived": 12, "bytesSent": 456})
        self.assertEqual(data["resolution"], [1920, 1080])
        self.assertEqual(data["inbound_bytes"], 1234)
        self.assertEqual(data["outbound_bytes"], 456)
        self.assertIsNone(server.path_metrics({})["inbound_bytes"])
        self.assertIsNone(server.path_metrics({})["resolution"])

    def test_encoder_session_parser(self):
        raw = """# GPU Session Process Codec H V Average Average
0 3 3325 H.264 1920 1080 29 5412
0 5 3378 H.264 1920 1080 30 4174
0 3 3325 H.264 1920 1080 30 4306
0 7 9999 H.264 1920 1080 0 0
broken line"""
        rows = server.parse_encoder_sessions(raw)
        self.assertEqual(rows[3325]["fps"], 30)
        self.assertEqual(rows[3325]["latency_ms"], 4.306)
        self.assertEqual(rows[3378]["resolution"], [1920, 1080])
        self.assertEqual(rows[9999]["fps"], 0)
        self.assertNotIn(3325, server.parse_encoder_sessions(raw + "\n0 8 3325 H.264 1920 1080 30 4000"))

    def test_encoder_session_timeout_returns_partial_output(self):
        import subprocess
        with patch.object(server.subprocess, "run", side_effect=subprocess.TimeoutExpired(
                ["nvidia-smi"], 2.5, output=b"0 3 3325 H.264 1920 1080 29 5412\n0 5 33")):
            self.assertEqual(server.encoder_sessions()[3325]["fps"], 29)

    def test_v04_independent_services_and_pid_mapping(self):
        paths = {"curling1": {"ready": True, "tracks": ["H265"]},
                 "curling1-h264": {"ready": True, "tracks": ["H264"], "inboundBytes": 456}}
        states = {"arena-curling@1.service": {"state": "active", "pid": 123, "restarts": 0},
                  "arena-curling-vps@1.service": {"state": "activating", "restarts": 9},
                  "arena-preview-vps@7.service": {"state": "inactive"}}
        with tempfile.TemporaryDirectory() as d:
            with patch.object(server, "source_states", return_value=paths), patch.object(server, "service_states", return_value=states), patch.object(server, "host_metrics", return_value={}), patch.object(server, "encoder_sessions", return_value={123: {"fps": 30}}):
                data = server.snapshot(Path(d))
        c = data["cameras"][6]
        self.assertEqual(data["version"], "0.5.0")
        self.assertTrue(c["source_ready"])
        self.assertTrue(c["h264"]["ready"])
        self.assertEqual(c["h264"]["inbound_bytes"], 456)
        self.assertEqual(c["nvenc"]["fps"], 30)
        self.assertEqual(c["relay"]["state"], "activating")
        self.assertEqual(c["uploader"]["state"], "inactive")
        self.assertIsNone(data["cameras"][0]["nvenc"])

    def test_service_uptime(self):
        info = server.service_info({"test": {"state": "active", "active_since": 10000000, "pid": 42}}, "test", 25)
        self.assertEqual(info["uptime"], 15)
        self.assertEqual(info["pid"], 42)
        self.assertIsNone(server.service_info({}, "missing", 25)["uptime"])

    def test_source_independent_from_worker(self):
        with tempfile.TemporaryDirectory() as d:
            with patch.object(server, "source_states", return_value={"volleyball1": {"ready": True}}), patch.object(server, "service_states", return_value={"arena-volleyball@1.service": {"state": "activating", "restarts": 7}}), patch.object(server, "host_metrics", return_value={}), patch.object(server, "encoder_sessions", return_value={}):
                data = server.snapshot(Path(d))
            camera = data["cameras"][0]
            self.assertTrue(camera["source_ready"])
            self.assertEqual(camera["worker"], "activating")
            self.assertEqual(camera["restarts"], 7)
            self.assertIsNone(camera["preview_age"])

    def test_api_unavailable_is_unknown(self):
        with tempfile.TemporaryDirectory() as d:
            with patch.object(server, "source_states", return_value=None), patch.object(server, "service_states", return_value={}), patch.object(server, "host_metrics", return_value={}), patch.object(server, "encoder_sessions", return_value={}):
                data = server.snapshot(Path(d))
            self.assertEqual(len(data["cameras"]), 8)
            self.assertFalse(data["api_available"])
            self.assertIsNone(data["cameras"][0]["source_ready"])
            self.assertEqual(data["cameras"][-1]["path"], "curling2")

if __name__ == "__main__":
    unittest.main()
