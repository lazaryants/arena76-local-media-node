import unittest
from unittest.mock import patch
import operator_broker as ob
import operator_web as ow


class OperatorTests(unittest.TestCase):
    def setUp(self):
        self.config={"name":"VK test","camera":1,"url":"rtmp://example.org/live/secret"}
        self.current={1:self.config,2:{**self.config,"camera":2}}
        self.policy={"1":ob.fingerprint(self.config)}

    def test_approved_config_pinned(self):
        self.assertEqual(ob.approved(self.current,self.policy),{1:self.config})
        changed={1:{**self.config,"url":"rtmp://other.org/live/key"}}
        self.assertEqual(ob.approved(changed,self.policy),{})

    def test_actions_strict_and_assigned(self):
        with patch.object(ob.admin,"configs",return_value=self.current),patch.object(ob,"read_policy",return_value=self.policy),patch.object(ob.admin,"run") as run:
            ob.dispatch({"op":"start","slots":[1]})
            run.assert_called_once_with("--no-block","start","arena-destination@1.service")
            run.reset_mock()
            for request in ({"op":"stop","slots":[1,2]},{"op":"enable","slots":[1]},
                            {"op":"start","slots":[True]},{"op":"start","slots":[1,1]},
                            {"op":"start","slots":["1"]},{"op":"start","slots":[1],"unit":"mediamtx"},
                            {"op":"create","config":self.config}):
                with self.assertRaises(ob.admin.Rejected):
                    ob.dispatch(request)
            run.assert_not_called()

    def test_list_no_key_and_unassigned(self):
        with patch.object(ob.admin,"configs",return_value=self.current),patch.object(ob,"read_policy",return_value=self.policy),patch.object(ob.admin,"states",return_value={}),patch.object(ob.admin,"rates",return_value={}):
            d=ob.dispatch({"op":"list"})
            self.assertEqual(len(d["items"]),1)
            self.assertNotIn("secret",str(d))
            self.assertNotIn("url",str(d))

    def test_api_broker_no_arguments(self):
        with patch.object(ow.subprocess,"run") as run:
            run.return_value.returncode=0
            run.return_value.stdout='{"ok":true}'
            self.assertTrue(ow.broker({"op":"list"})["ok"])
            self.assertEqual(run.call_args.args[0],["/usr/bin/sudo","-n",ow.BROKER])

    def test_http_origin_and_identity(self):
        import http.client
        import json
        import threading
        from http.server import ThreadingHTTPServer
        with ThreadingHTTPServer(("127.0.0.1",0),ow.Handler) as httpd:
            thread=threading.Thread(target=httpd.serve_forever,daemon=True)
            thread.start()
            def post(headers,payload=None):
                conn=http.client.HTTPConnection("127.0.0.1",httpd.server_port,timeout=3)
                try:
                    conn.request("POST","/api/operator",json.dumps(payload or {"op":"start","slots":[1]}),headers)
                    r=conn.getresponse()
                    r.read()
                    return r.status
                finally:
                    conn.close()
            headers={"X-Arena-Operator":"operator","Origin":"https://192.168.1.205:8443","X-Arena-Action":"1","Content-Type":"application/json"}
            try:
                with patch.object(ow,"broker",return_value={"ok":True}) as broker:
                    self.assertEqual(post({**headers,"X-Arena-Operator":""}),403)
                    self.assertEqual(post({**headers,"Origin":"https://evil.invalid"}),403)
                    self.assertEqual(post({**headers,"X-Arena-Action":""}),403)
                    self.assertEqual(post(headers,{"op":"enable","slots":[1]}),400)
                    broker.assert_not_called()
                    self.assertEqual(post(headers),202)
                    broker.assert_called_once_with({"op":"start","slots":[1]})
            finally:
                httpd.shutdown()
                thread.join(timeout=3)
