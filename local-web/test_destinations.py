import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import destinations


class DestinationTests(unittest.TestCase):
    def setUp(self):
        self.good = {"name":"Test", "camera":1, "url":"rtmps://example.org:443/live/key?token=secret"}

    def test_valid_config(self):
        self.assertEqual(destinations.validate(self.good),self.good)
        self.assertEqual(destinations.validate({**self.good,"camera":8})["camera"],8)

    def test_public_config_never_contains_key(self):
        public = destinations.public_config(destinations.validate(self.good))
        self.assertEqual(public,{"name":"Test","camera":1,"host":"example.org","port":443,"protocol":"RTMPS"})
        self.assertNotIn("secret",str(public))

    def test_invalid_camera_and_fields(self):
        for data in ({**self.good,"camera":True},{**self.good,"camera":0},
                     {**self.good,"camera":"1"},{**self.good,"camera":9},
                     {**self.good,"command":"bad"},{**self.good,"name":"\n"}):
            with self.subTest(data=data), self.assertRaises(ValueError):
                destinations.validate(data)

    def test_invalid_urls(self):
        for url in ("file:///etc/passwd","http://example.org/live/key","rtmp://",
                    "rtmp://user:password@example.org/live/key","rtmp://example.org/live",
                    "rtmp://example.org/live/key bad","rtmp://example.org:0/live/key",
                    "rtmp://example.org:99999/live/key","rtmp://example.org/live/key#x",
                    "rtmp://example.org/live/key\n","rtmp://example.org/live/key\\x"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                destinations.validate({**self.good,"url":url})

    def test_local_receiver(self):
        self.assertEqual(destinations.validate({**self.good,"url":"rtmp://127.0.0.1:19351/live/test"})["camera"],1)

    def test_oversize_config(self):
        with TemporaryDirectory() as directory:
            path = Path(directory)/"1.json"
            path.write_bytes(b"x"*8193)
            with self.assertRaises(ValueError):
                destinations.read_config(path)
