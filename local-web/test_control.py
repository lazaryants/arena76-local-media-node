import http.client
import json
import threading
import unittest
from unittest.mock import patch

import control
import server


class ControlTests(unittest.TestCase):
    def test_exact_command_allowlist(self):
        for target, units in control.TARGETS.items():
            for i in range(1, 9):
                for action in ("start", "stop", "enable", "disable"):
                    options = ["--no-block"] if action in ("start", "stop") else []
                    self.assertEqual(control.command_for({"destination":"arena76-remote","target":target,"camera":i,"action":action}),
                                     ["/usr/bin/sudo","-n","/usr/bin/systemctl",*options,action,units[i]])

    def test_group_commands(self):
        for target, units in control.TARGETS.items():
            for action in ("start","stop"):
                self.assertEqual(control.command_for({"destination":"arena76-remote","target":target,"camera":"all","action":action}),
                                 ["/usr/bin/sudo","-n","/usr/bin/systemctl","--no-block",action,*[units[i] for i in range(1,9)]])

    def test_invalid_actions_never_reach_systemctl(self):
        good = {"destination":"arena76-remote","target":"relay","camera":1,"action":"start"}
        for changes in ({"camera":True},{"camera":"1"},{"camera":0},{"camera":9},
                        {"action":"restart"},{"action":"mask"},{"action":[]},
                        {"target":"encoder"},{"target":[]},{"destination":"other"},
                        {"unit":"mediamtx.service"},{"camera":"all","action":"disable"},
                        {"camera":"all","action":"enable"}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                control.command_for({**good, **changes})

    def test_sudoers_matches_command_allowlist(self):
        from pathlib import Path
        lines = (Path(__file__).parent / "deploy/arena-restream-control.sudoers").read_text().splitlines()
        actual = {line for line in lines if line and not line.startswith("#")}
        expected = {"arena-restream ALL=(root) NOPASSWD: " + " ".join(control.command_for(
            {"destination":"arena76-remote","target":target,"camera":i,"action":action})[2:])
            for target in ("relay","jpeg") for i in range(1,9) for action in ("start","stop","enable","disable")}
        expected.update("arena-restream ALL=(root) NOPASSWD: " + " ".join(control.command_for(
            {"destination":"arena76-remote","target":target,"camera":"all","action":action})[2:])
            for target in ("relay","jpeg") for action in ("start","stop"))
        self.assertEqual(len(actual), 68)
        self.assertEqual(actual, expected)

    def test_http_authorization_and_input_validation(self):
        with server.ThreadingHTTPServer(("127.0.0.1", 0), control.ControlHandler) as httpd:
            httpd.control_token = b"x"*43
            thread = threading.Thread(target=httpd.serve_forever, daemon=True)
            thread.start()
            host = control.HOST
            payload = {"destination":"arena76-remote","target":"relay","camera":1,"action":"stop"}
            headers = {"Host":host,"Origin":control.ORIGIN,"Content-Type":"application/json",
                       "Authorization":"Bearer " + "x"*43}
            def post(overrides=None, data=None, path="/api/relay/action"):
                conn = http.client.HTTPConnection("127.0.0.1", httpd.server_port, timeout=3)
                try:
                    conn.request("POST", path, json.dumps(payload if data is None else data),
                                 {**headers, **(overrides or {})})
                    response = conn.getresponse()
                    response.read()
                    return response.status
                finally:
                    conn.close()
            try:
                with patch.object(control, "submit_action", return_value=True) as submit:
                    self.assertEqual(post({"Host":"studio.arena76.top"}),403)
                    self.assertEqual(post({"Origin":"http://evil.invalid"}),403)
                    self.assertEqual(post({"Authorization":"Bearer wrong"}),401)
                    self.assertEqual(post({"Content-Type":"text/plain"}),415)
                    self.assertEqual(post(data={**payload,"camera":9}),400)
                    self.assertEqual(post(path="/api/status"),404)
                    self.assertEqual(post({"Authorization":"Bearer wrong"},data={},path="/api/control/unlock"),401)
                    self.assertEqual(post(data={},path="/api/control/unlock"),200)
                    submit.assert_not_called()
                    self.assertEqual(post(),202)
                    submit.assert_called_once_with(payload)
            finally:
                httpd.shutdown()
                thread.join(timeout=3)

    def test_destination_endpoint_authorization(self):
        with server.ThreadingHTTPServer(("127.0.0.1", 0), control.ControlHandler) as httpd:
            httpd.control_token = b"x"*43
            thread = threading.Thread(target=httpd.serve_forever, daemon=True)
            thread.start()
            def request(method, token, data=None, origin=control.ORIGIN):
                conn = http.client.HTTPConnection("127.0.0.1",httpd.server_port,timeout=3)
                try:
                    headers={"Host":control.HOST,"Origin":origin,"Authorization":"Bearer "+token,
                             "Content-Type":"application/json"}
                    conn.request(method,"/api/destinations",
                                 None if data is None else json.dumps(data),headers)
                    r=conn.getresponse()
                    return r.status,json.loads(r.read())
                finally:
                    conn.close()
            payload={"op":"create","config":{"name":"Test","camera":1,"url":"rtmp://example.org/live/key"}}
            try:
                with patch.object(control,"destination_request",return_value={"ok":True,"items":[]}) as broker:
                    self.assertEqual(request("GET","wrong")[0],401)
                    self.assertEqual(request("POST","wrong",payload)[0],401)
                    self.assertEqual(request("POST","x"*43,payload,"http://evil.invalid")[0],403)
                    self.assertEqual(request("POST","x"*43,{"op":"shell"})[0],400)
                    broker.assert_not_called()
                    self.assertEqual(request("GET","x"*43)[0],200)
                    broker.assert_called_with({"op":"list"})
                    self.assertEqual(request("POST","x"*43,payload)[0],200)
                    broker.assert_called_with(payload)
            finally:
                httpd.shutdown()
                thread.join(timeout=3)

    def test_monitor_has_no_post_control(self):
        with server.ThreadingHTTPServer(("127.0.0.1",0), server.Handler) as httpd:
            thread = threading.Thread(target=httpd.serve_forever,daemon=True)
            thread.start()
            try:
                conn = http.client.HTTPConnection("127.0.0.1",httpd.server_port,timeout=3)
                conn.request("POST","/api/relay/action","{}")
                r = conn.getresponse()
                self.assertEqual(r.status,501)
                r.read()
                conn.close()
            finally:
                httpd.shutdown()
                thread.join(timeout=3)

    def test_restream_status_no_secrets(self):
        with patch.object(server,"service_states",return_value={"arena-curling-vps@1.service":{"state":"active","enabled":"enabled"}}), patch.object(server,"source_states",return_value={"curling1-h264":{"ready":True,"source":"secret-value"}}):
            result = server.restream_snapshot()
        self.assertFalse(result["control"])
        camera = result["destinations"][0]["cameras"][6]
        self.assertTrue(camera["local_ready"])
        self.assertEqual(camera["relay"]["state"],"active")
        self.assertNotIn("secret-value",json.dumps(result))


if __name__ == "__main__":
    unittest.main()
