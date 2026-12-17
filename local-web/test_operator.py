import unittest
from unittest.mock import patch
import operator_broker as ob
import operator_web as ow


class OperatorTests(unittest.TestCase):
    def setUp(self):
        self.config={"name":"Volleyball 1","camera":1,"url":"rtmp://example.org/live/secret"}
        self.quiet={"ActiveState":"inactive","MainPID":"0","UnitFileState":"static","Job":"0"}

    def test_save_fixed_camera_and_no_autostart(self):
        with patch.object(ob,"states",return_value={ob.unit(1):self.quiet}),patch.object(ob,"save") as save:
            ob.dispatch({"op":"save","slot":1,"url":self.config["url"]})
            save.assert_called_once_with(1,self.config)
            for req in ({"op":"save","slot":9,"url":self.config["url"]},
                        {"op":"save","slot":True,"url":self.config["url"]},
                        {"op":"save","slot":1,"url":"file:///etc/passwd"},
                        {"op":"save","slot":1,"url":""}):
                with self.assertRaises(ob.admin.Rejected):
                    ob.dispatch(req)

    def test_edit_running_refused(self):
        with patch.object(ob,"states",return_value={ob.unit(1):{**self.quiet,"ActiveState":"active"}}),patch.object(ob,"save") as save:
            with self.assertRaises(ob.admin.Rejected):
                ob.dispatch({"op":"save","slot":1,"url":self.config["url"]})
            save.assert_not_called()

    def test_actions_strict_and_configured(self):
        with patch.object(ob,"configs",return_value={1:self.config}),patch.object(ob.admin,"run") as run:
            ob.dispatch({"op":"start","slots":[1]})
            run.assert_called_once_with("--no-block","start","arena-operator-stream@1.service")
            run.reset_mock()
            for req in ({"op":"start","slots":[1,2]},{"op":"enable","slots":[1]},
                        {"op":"start","slots":[True]},{"op":"start","slots":[1,1]},
                        {"op":"start","slots":["1"]},{"op":"start","slots":[1],"unit":"mediamtx"},
                        {"op":"stop","slots":[9]}):
                with self.assertRaises(ob.admin.Rejected):
                    ob.dispatch(req)
            run.assert_not_called()
            ob.dispatch({"op":"stop","slots":[1,2]})
            run.assert_called_once_with("--no-block","stop","arena-operator-stream@1.service","arena-operator-stream@2.service")

    def test_list_all_eight_no_secret(self):
        with patch.object(ob,"configs",return_value={1:self.config}),patch.object(ob,"states",return_value={ob.unit(1):self.quiet}),patch.object(ob,"rates",return_value={}):
            d=ob.dispatch({"op":"list"})
            self.assertEqual(len(d["items"]),8)
            self.assertTrue(d["items"][0]["configured"])
            self.assertFalse(d["items"][1]["configured"])
            self.assertNotIn("secret",str(d))
            self.assertNotIn("url",str(d))

    def test_api_broker_no_arguments(self):
        with patch.object(ow.subprocess,"run") as run:
            run.return_value.returncode=0
            run.return_value.stdout='{"ok":true}'
            self.assertTrue(ow.broker({"op":"list"})["ok"])
            self.assertEqual(run.call_args.args[0],["/usr/bin/sudo","-n",ow.BROKER])

    def test_http_origin_identity_and_save(self):
        import http.client
        import json
        import threading
        from http.server import ThreadingHTTPServer
        with ThreadingHTTPServer(("127.0.0.1",0),ow.Handler) as httpd:
            thread=threading.Thread(target=httpd.serve_forever,daemon=True)
            thread.start()
            def post(headers,payload):
                conn=http.client.HTTPConnection("127.0.0.1",httpd.server_port,timeout=3)
                try:
                    conn.request("POST","/api/operator",json.dumps(payload),headers)
                    r=conn.getresponse()
                    r.read()
                    return r.status
                finally:
                    conn.close()
            headers={"X-Arena-Operator":"operator","Origin":"https://192.168.1.205:8443","X-Arena-Action":"1","Content-Type":"application/json"}
            payload={"op":"save","slot":1,"url":self.config["url"]}
            try:
                with patch.object(ow,"broker",return_value={"ok":True}) as broker:
                    self.assertEqual(post({**headers,"X-Arena-Operator":""},payload),403)
                    self.assertEqual(post({**headers,"Origin":"https://evil.invalid"},payload),403)
                    self.assertEqual(post({**headers,"X-Arena-Action":""},payload),403)
                    self.assertEqual(post(headers,{"op":"enable","slots":[1]}),400)
                    self.assertEqual(post(headers,{**payload,"slot":9}),400)
                    broker.assert_not_called()
                    self.assertEqual(post(headers,payload),202)
                    broker.assert_called_once_with(payload)
            finally:
                httpd.shutdown()
                thread.join(timeout=3)
