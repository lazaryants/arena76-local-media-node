import unittest
from pathlib import Path
from portal_public_config import render, CERT, KEY, PRIVATE_CERT, PRIVATE_KEY

class PublicConfigTests(unittest.TestCase):
    def setUp(self):
        deploy = Path(__file__).parent / "deploy"
        self.original = (deploy / "arena76-portal-443.nginx").read_text()
        self.redirect = (deploy / "studio-https-redirect.nginx").read_text()

    def test_explicit_hosts_and_access(self):
        https, http = render(self.original, self.redirect)
        ip, lan, public, legacy = https.split("\nserver {")[1:]
        for block in (ip, lan, public):
            self.assertIn("auth_request /_arena_auth;", block)
            self.assertIn("proxy_set_header X-CSRF-Token $http_x_csrf_token;", block)
            self.assertIn("limit_req zone=arena_portal_login", block)
            self.assertIn("return 444;", block)
            self.assertIn("location / { return 404; }", block)
        self.assertIn("server_name 192.168.1.205;", ip)
        self.assertIn(PRIVATE_CERT, ip)
        self.assertIn(PRIVATE_KEY, ip)
        self.assertIn("server_name studio.arena76.top;", lan)
        for block in (ip, lan):
            self.assertIn("allow 192.168.1.0/24;\n    deny all;", block)
        for block in (lan, public):
            self.assertIn(CERT, block)
            self.assertIn(KEY, block)
        self.assertIn("server_name lstudio.arena76.top vstudio.arena76.top;", public)
        self.assertNotIn("allow 192.168.1.0/24;", public)
        self.assertIn("limit_except GET { deny all; }", public)
        self.assertIn("zone=arena_operator_media", public)
        self.assertIn("listen 192.168.1.205:8443 ssl;", legacy)
        self.assertEqual(https.count("limit_req_zone "), 3)
        self.assertIn("server_name studio.arena76.top 192.168.1.205 lstudio.arena76.top vstudio.arena76.top;", http)
        self.assertIn("https://$host$request_uri", http)

    def test_refuses_unexpected_template(self):
        with self.assertRaises(ValueError):
            render(self.original.replace("    deny all;\n", "", 1), self.redirect)
