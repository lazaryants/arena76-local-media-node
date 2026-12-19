import unittest
from unittest.mock import patch
import operator_broker as ob
import operator_web as ow


class OperatorTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        from pathlib import Path
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patcher=patch.object(ob,"ROOT",Path(self.tmp.name))
        patcher.start()
        self.addCleanup(patcher.stop)
        checker=patch.object(ob.admin,"checked_file")
        checker.start()
        self.addCleanup(checker.stop)
        self.config={"name":"Volleyball 1","camera":1,"url":"rtmp://example.org/live/secret"}
        self.quiet={"ActiveState":"inactive","MainPID":"0","UnitFileState":"static","Job":"0"}

    def test_save_fixed_camera_and_no_autostart(self):
        with patch.object(ob,"states",return_value={ob.unit(1):self.quiet}),patch.object(ob,"save") as save:
            ob.dispatch({"role":"volleyball","op":"save","slot":1,"url":self.config["url"]})
            save.assert_called_once_with(1,self.config)
            for req in ({"op":"save","slot":9,"url":self.config["url"]},
                        {"op":"save","slot":True,"url":self.config["url"]},
                        {"op":"save","slot":1,"url":"file:///etc/passwd"},
                        {"op":"save","slot":1,"url":""}):
                with self.assertRaises(ob.admin.Rejected):
                    ob.dispatch({**req,"role":"volleyball"})

    def test_edit_running_refused(self):
        with patch.object(ob,"states",return_value={ob.unit(1):{**self.quiet,"ActiveState":"active"}}),patch.object(ob,"save") as save:
            with self.assertRaises(ob.admin.Rejected):
                ob.dispatch({"role":"volleyball","op":"save","slot":1,"url":self.config["url"]})
            save.assert_not_called()

    def test_actions_strict_and_configured(self):
        with patch.object(ob,"configs",return_value={1:self.config}),patch.object(ob.admin,"run") as run:
            ob.dispatch({"role":"volleyball","op":"start","slots":[1]})
            run.assert_called_once_with("--no-block","start","arena-operator-stream@1.service")
            run.reset_mock()
            for req in ({"op":"start","slots":[1,2]},{"op":"enable","slots":[1]},
                        {"op":"start","slots":[True]},{"op":"start","slots":[1,1]},
                        {"op":"start","slots":["1"]},{"op":"start","slots":[1],"unit":"mediamtx"},
                        {"op":"stop","slots":[9]}):
                with self.assertRaises(ob.admin.Rejected):
                    ob.dispatch({**req,"role":"volleyball"})
            run.assert_not_called()
            ob.dispatch({"role":"volleyball","op":"stop","slots":[1,2]})
            run.assert_called_once_with("--no-block","stop","arena-operator-stream@1.service","arena-operator-stream@2.service")

    def test_list_role_no_secret(self):
        with patch.object(ob,"configs",return_value={1:self.config}),patch.object(ob,"states",return_value={ob.unit(1):self.quiet}),patch.object(ob,"rates",return_value={}):
            d=ob.dispatch({"role":"volleyball","op":"list"})
            self.assertEqual([i["camera"] for i in d["items"]],list(range(1,7)))
            self.assertTrue(d["items"][0]["configured"])
            self.assertFalse(d["items"][1]["configured"])
            curling=ob.dispatch({"role":"curling","op":"list"})
            self.assertEqual([i["camera"] for i in curling["items"]],[7,8])
            for response in (d,curling):
                self.assertNotIn(self.config["url"],str(response))
                for item in response["items"]:
                    self.assertNotIn("url",item)
                    self.assertNotIn("key",item)

    def test_api_broker_no_arguments(self):
        with patch.object(ow.subprocess,"run") as run:
            run.return_value.returncode=0
            run.return_value.stdout='{"ok":true}'
            self.assertTrue(ow.broker({"op":"list"})["ok"])
            self.assertEqual(run.call_args.args[0],["/usr/bin/sudo","-n",ow.BROKER])


    def test_cross_role_broker_requests_refused(self):
        with patch.object(ob,"states") as states, patch.object(ob,"save") as save, patch.object(ob.admin,"run") as run:
            for role,slot in (("volleyball",7),("curling",1)):
                for req in ({"op":"save","slot":slot,"url":self.config["url"]},
                            {"op":"start","slots":[slot]},
                            {"op":"stop","slots":[slot]}):
                    with self.assertRaises(ob.admin.Rejected):
                        ob.dispatch({**req,"role":role})
            for role in ("operator","unknown",None,[]):
                with self.assertRaises(ob.admin.Rejected):
                    ob.dispatch({"op":"list","role":role})
            states.assert_not_called()
            save.assert_not_called()
            run.assert_not_called()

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
            headers={"X-Arena-Operator":"volleyball","Origin":"https://192.168.1.205:8443","X-Arena-Action":"1","Content-Type":"application/json"}
            payload={"op":"save","slot":1,"url":self.config["url"]}
            try:
                with patch.object(ow,"broker",return_value={"ok":True}) as broker:
                    self.assertEqual(post({**headers,"X-Arena-Operator":""},payload),403)
                    self.assertEqual(post({**headers,"Origin":"https://evil.invalid"},payload),403)
                    self.assertEqual(post({**headers,"X-Arena-Action":""},payload),403)
                    self.assertEqual(post(headers,{"op":"enable","slots":[1]}),400)
                    self.assertEqual(post(headers,{**payload,"slot":9}),400)
                    self.assertEqual(post(headers,{**payload,"slot":7}),403)
                    self.assertEqual(post(headers,{"op":"stop","slots":[1,7]}),403)
                    self.assertEqual(post({**headers,"X-Arena-Operator":"curling"},payload),403)
                    self.assertEqual(post(headers,{**payload,"role":"curling"}),400)
                    self.assertEqual(post({**headers,"X-Arena-Operator":"operator"},payload),403)
                    broker.assert_not_called()
                    self.assertEqual(post(headers,payload),202)
                    broker.assert_called_once_with({**payload,"role":"volleyball"})
                    self.assertEqual(post({**headers,"X-Arena-Operator":"curling"},{**payload,"slot":7}),202)
                    broker.assert_called_with({**payload,"slot":7,"role":"curling"})
                    saved={"op":"profile_add","slot":1,"name":"VK","url":self.config["url"]}
                    self.assertEqual(post(headers,{**saved,"slot":7}),403)
                    self.assertEqual(post(headers,saved),202)
                    broker.assert_called_with({**saved,"role":"volleyball"})
                    self.assertEqual(post(headers,{**saved,"audio_mode":"auto"}),202)
                    broker.assert_called_with({**saved,"audio_mode":"auto","role":"volleyball"})
                    self.assertEqual(post(headers,{**saved,"audio_mode":"invalid"}),400)
                    self.assertEqual(post(headers,{**saved,"audio_mode":"auto","slot":7}),403)
                    read={"op":"profile_read","slot":1,"id":"current"}
                    self.assertEqual(post(headers,{**read,"slot":7}),403)
                    self.assertEqual(post({**headers,"Origin":"https://studio.arena76.top"},read),202)
                    broker.assert_called_with({**read,"role":"volleyball"})
                    for origin in ("https://lstudio.arena76.top","https://vstudio.arena76.top"):
                        self.assertEqual(post({**headers,"Origin":origin},read),202)
                        broker.assert_called_with({**read,"role":"volleyball"})
                        self.assertEqual(post({**headers,"Origin":origin,"X-Arena-Operator":"viewer"},read),403)
                        self.assertEqual(post({**headers,"Origin":origin,"Sec-Fetch-Site":"cross-site"},read),403)
                    for origin in ("http://lstudio.arena76.top","https://lstudio.arena76.top.evil.invalid",
                                   "https://vstudio.arena76.top:8443"):
                        self.assertEqual(post({**headers,"Origin":origin},read),403)
            finally:
                httpd.shutdown()
                thread.join(timeout=3)

    def test_admin_remote_permissions(self):
        request={"op":"remote_action","target":"relay","action":"stop","slots":[1,8]}
        with patch.object(ob.admin,"run") as run:
            for role in ("volleyball","curling"):
                with self.assertRaises(ob.admin.Rejected):
                    ob.dispatch({**request,"role":role})
            run.assert_not_called()
            ob.dispatch({**request,"role":"admin"})
            run.assert_called_once_with("--no-block","stop","arena-volleyball-vps@1.service","arena-curling-vps@2.service")
            run.reset_mock()
            with self.assertRaises(ob.admin.Rejected):
                ob.dispatch({**request,"role":"admin","target":"encoder"})
            with self.assertRaises(ob.admin.Rejected):
                ob.dispatch({**request,"role":"admin","action":"disable"})
            run.assert_not_called()

    def test_admin_lists_all(self):
        with patch.object(ob,"configs",return_value={}),patch.object(ob,"states",return_value={}),patch.object(ob,"rates",return_value={}):
            result=ob.dispatch({"op":"list","role":"admin"})
            self.assertEqual([i["camera"] for i in result["items"]],list(range(1,9)))

    def test_http_remote_permissions(self):
        import http.client
        import json
        import threading
        from http.server import ThreadingHTTPServer
        with ThreadingHTTPServer(("127.0.0.1",0),ow.Handler) as httpd:
            thread=threading.Thread(target=httpd.serve_forever,daemon=True)
            thread.start()
            def request(role,method,payload=None):
                conn=http.client.HTTPConnection("127.0.0.1",httpd.server_port,timeout=3)
                try:
                    headers={"X-Arena-Operator":role,"Origin":"https://192.168.1.205:8443",
                             "X-Arena-Action":"1","Content-Type":"application/json"}
                    conn.request(method,"/api/remote",None if payload is None else json.dumps(payload),headers)
                    r=conn.getresponse()
                    r.read()
                    return r.status
                finally:
                    conn.close()
            p={"op":"remote_action","target":"relay","action":"stop","slots":[8]}
            try:
                with patch.object(ow,"broker",return_value={"ok":True}) as broker:
                    for role in ("volleyball","curling"):
                        self.assertEqual(request(role,"GET"),403)
                        self.assertEqual(request(role,"POST",p),403)
                    self.assertEqual(request("admin","POST",{**p,"target":"encoder"}),400)
                    broker.assert_not_called()
                    self.assertEqual(request("admin","GET"),200)
                    broker.assert_called_once_with({"op":"remote_list","role":"admin"})
                    broker.reset_mock()
                    self.assertEqual(request("admin","POST",p),202)
                    broker.assert_called_once_with({**p,"role":"admin"})
            finally:
                httpd.shutdown()
                thread.join(timeout=3)

    def test_local_readiness_is_filtered(self):
        import json
        from unittest.mock import MagicMock
        response=MagicMock()
        response.__enter__.return_value.read.return_value=json.dumps({"items":[
            {"name":"volleyball1-h264","ready":True,"source":"secret"},
            {"name":"curling1-h264","ready":False,"source":"secret"}]}).encode()
        with patch.object(ow,"build_opener") as opener:
            opener.return_value.open.return_value=response
            result=ow.add_local_readiness({"ok":True,"items":[{"camera":1},{"camera":7}]})
        self.assertEqual(result["items"],[{"camera":1,"local_ready":True},{"camera":7,"local_ready":False}])

    def test_saved_profiles_select_edit_delete_without_extra_units(self):
        def call(op,**kw):
            return ob.dispatch({"op":op,"role":"volleyball",**kw})
        with patch.object(ob,"states",return_value={ob.unit(1):self.quiet}),patch.object(ob,"rates",return_value={}),patch.object(ob.admin,"run") as run:
            ob.save(1,self.config)
            old=self.config["url"]
            new="rtmps://second.example/live/new-secret"
            call("profile_add",slot=1,name="YouTube",url=new)
            self.assertEqual(ob.configs()[1]["url"],old)
            row=call("list")["items"][0]
            self.assertEqual(len(row["profiles"]),2)
            self.assertNotIn(old,str(row))
            self.assertNotIn(new,str(row))
            target=next(p["id"] for p in row["profiles"] if p["name"]=="YouTube")
            call("profile_select",slot=1,id=target)
            self.assertEqual(ob.configs()[1]["url"],new)
            call("profile_edit",slot=1,id=target,name="YouTube second",url="")
            self.assertEqual(ob.configs()[1]["url"],new)
            call("start",slots=[1])
            run.assert_called_once_with("--no-block","start","arena-operator-stream@1.service")
            call("profile_delete",slot=1,id=target)
            self.assertNotIn(1,ob.configs())
            row=call("list")["items"][0]
            self.assertEqual(len(row["profiles"]),1)
            self.assertIsNone(row["selected_profile"])
            call("profile_select",slot=1,id=row["profiles"][0]["id"])
            self.assertEqual(ob.configs()[1]["url"],old)

    def test_profile_permissions_and_running_lock(self):
        req={"op":"profile_add","role":"volleyball","slot":7,"name":"VK","url":self.config["url"]}
        with patch.object(ob,"states") as states:
            with self.assertRaises(ob.admin.Rejected):
                ob.dispatch(req)
            states.assert_not_called()
        req["slot"]=1
        with patch.object(ob,"states",return_value={ob.unit(1):{**self.quiet,"ActiveState":"active"}}):
            with self.assertRaises(ob.admin.Rejected):
                ob.dispatch(req)
        with patch.object(ob,"states",return_value={ob.unit(1):self.quiet}):
            ob.dispatch(req)
            with self.assertRaises(ob.admin.Rejected):
                ob.dispatch(req)
            self.assertEqual(len(ob.profiles(1,ob.configs()[1])[0]),1)

    def test_profile_read_is_scoped_and_never_starts_stream(self):
        ob.save(1,self.config)
        req={"op":"profile_read","slot":1,"id":"current"}
        with patch.object(ob,"states") as states,patch.object(ob.admin,"run") as run:
            self.assertEqual(ob.dispatch({**req,"role":"volleyball"})["profile"]["url"],self.config["url"])
            self.assertEqual(ob.dispatch({**req,"role":"admin"})["profile"]["url"],self.config["url"])
            with self.assertRaises(ob.admin.Rejected):
                ob.dispatch({**req,"role":"curling"})
            with self.assertRaises(ob.admin.Rejected):
                ob.dispatch({**req,"role":"volleyball","id":"missing"})
            states.assert_not_called()
            run.assert_not_called()

    def test_status_locks_share_but_mutations_exclude(self):
        import fcntl
        path=ob.ROOT/".lock-test"
        with path.open("w+") as first, path.open("r+") as second:
            ob.acquire_request_lock(first,{"op":"list"},timeout=0)
            ob.acquire_request_lock(second,{"op":"profile_read"},timeout=0)
            fcntl.flock(second,fcntl.LOCK_UN)
            with self.assertRaisesRegex(ob.admin.Rejected,"Control busy"):
                ob.acquire_request_lock(second,{"op":"profile_select"},timeout=0)
            fcntl.flock(first,fcntl.LOCK_UN)
            ob.acquire_request_lock(second,{"op":"start"},timeout=0)
            with self.assertRaisesRegex(ob.admin.Rejected,"Control busy"):
                ob.acquire_request_lock(first,{"op":"remote_list"},timeout=0)
            fcntl.flock(second,fcntl.LOCK_UN)
            ob.acquire_request_lock(first,{"op":"stop"},timeout=0)

    def test_viewer_only_reads_redacted_service_states(self):
        output="Id=arena-operator-stream@1.service\nActiveState=active\nSubState=running\nInvocationID=abc\n\nId=arena-volleyball-vps@1.service\nActiveState=active\nSubState=running\n"
        with patch.object(ob,"configs") as configs,patch.object(ob,"profiles") as profiles,patch.object(ob.admin,"run",return_value=output) as run,patch.object(ob,"rates",return_value={(1,"abc"):4.5}):
            result=ob.dispatch({"role":"viewer","op":"list"})
            self.assertEqual([i["camera"] for i in result["items"]],list(range(1,9)))
            self.assertEqual(result["items"][0]["bitrate"],4.5)
            self.assertEqual(result["items"][0]["remote_state"],"active")
            for row in result["items"]:
                self.assertEqual(set(row),{"slot","camera","name","state","substate","bitrate","remote_state","remote_substate"})
            configs.assert_not_called()
            profiles.assert_not_called()
            run.reset_mock()
            for req in ({"op":"profile_read","slot":1,"id":"current"},{"op":"start","slots":[1]},
                        {"op":"stop","slots":[1]},{"op":"save","slot":1,"url":self.config["url"]},
                        {"op":"remote_list"},{"op":"remote_action","target":"relay","slots":[1],"action":"stop"}):
                with self.assertRaises(ob.admin.Rejected):
                    ob.dispatch({**req,"role":"viewer"})
            run.assert_not_called()

    def test_viewer_http_rejects_every_post(self):
        import http.client
        import json
        import threading
        from http.server import ThreadingHTTPServer
        with ThreadingHTTPServer(("127.0.0.1",0),ow.Handler) as httpd:
            thread=threading.Thread(target=httpd.serve_forever,daemon=True)
            thread.start()
            def call(method,path,payload=None):
                conn=http.client.HTTPConnection("127.0.0.1",httpd.server_port,timeout=3)
                try:
                    conn.request(method,path,None if payload is None else json.dumps(payload),
                        {"X-Arena-Operator":"viewer","Origin":"https://studio.arena76.top","X-Arena-Action":"1","Content-Type":"application/json"})
                    response=conn.getresponse()
                    response.read()
                    return response.status
                finally:
                    conn.close()
            try:
                with patch.object(ow,"broker",return_value={"ok":True,"role":"viewer","items":[]}) as broker,patch.object(ow,"add_local_readiness",side_effect=lambda d:d):
                    self.assertEqual(call("GET","/api/remote"),403)
                    self.assertEqual(call("POST","/api/operator",{"op":"profile_read","slot":1,"id":"current"}),403)
                    self.assertEqual(call("POST","/api/operator",{"op":"start","slots":[1]}),403)
                    self.assertEqual(call("POST","/api/remote",{"op":"remote_action","target":"relay","action":"stop","slots":[1]}),403)
                    broker.assert_not_called()
                    self.assertEqual(call("GET","/api/operator"),200)
                    broker.assert_called_once_with({"op":"list","role":"viewer"})
            finally:
                httpd.shutdown()
                thread.join(timeout=3)

    def test_diagnostics_filters_secrets_and_scope(self):
        import json
        def entry(slot,message):
            return json.dumps({"_SYSTEMD_UNIT":ob.unit(slot),"MESSAGE":message,"__REALTIME_TIMESTAMP":"1797566400000000"})
        raw="\n".join([entry(1,"RTMP send-progress timeout"),entry(1,"error rtmp://example.org/live/secret"),
                       entry(7,"Unexpected EOS"),entry(1,"Slot 1: RTMP out bytes=1234"),
                       entry(1,"GStreamer pipeline error: output"),entry(1,"GStreamer pipeline error: rtmp://secret")])
        req={"op":"diagnostics","slot":1}
        with patch.object(ob,"states",return_value={ob.unit(1):self.quiet}),patch.object(ob.subprocess,"run") as run:
            run.return_value.returncode=0
            run.return_value.stdout=raw
            for role in ("viewer","curling"):
                with self.assertRaises(ob.admin.Rejected):
                    ob.dispatch({**req,"role":role})
            run.assert_not_called()
            for role in ("volleyball","admin"):
                d=ob.dispatch({**req,"role":role})
                self.assertEqual([e["code"] for e in d["events"]],["send_timeout","bytes_sent","output_error"])
                self.assertEqual(d["events"][1]["bytes"],1234)
                self.assertNotIn("secret",str(d))

    def test_encoding_save_is_admin_only_and_does_not_restart(self):
        path=ob.ROOT/"bitrates.json"
        initial={str(i):4500 for i in range(1,9)}
        path.write_text(__import__("json").dumps(initial))
        req={"op":"encoding_save","slots":[1,2,3,4,5,6],"bitrate":3500}
        with patch.object(ob,"ENCODING",path),patch.object(ob.admin,"run") as run:
            for role in ("volleyball","curling","viewer"):
                with self.assertRaises(ob.admin.Rejected):
                    ob.dispatch({**req,"role":role})
            for bad in (True,0,3499,8500,"4500"):
                with self.assertRaises(ob.admin.Rejected):
                    ob.dispatch({**req,"role":"admin","bitrate":bad})
            self.assertEqual(ob.read_bitrates(),initial)
            self.assertTrue(ob.dispatch({**req,"role":"admin"})["ok"])
            self.assertEqual(ob.read_bitrates(),{str(i):3500 if i<=6 else 4500 for i in range(1,9)})
            run.assert_not_called()

    def test_encoding_apply_exactly_one_running_unit(self):
        path=ob.ROOT/"bitrates.json"
        path.write_text(__import__("json").dumps({str(i):4500 for i in range(1,9)}))
        name="arena-curling@1.service"
        info={name:{"ActiveState":"active","SubState":"running","Job":"0"}}
        req={"op":"encoding_apply","slot":7,"confirm":True,"role":"admin"}
        with patch.object(ob,"ENCODING",path),patch.object(ob,"encoder_states",return_value=info),patch.object(ob.admin,"run") as run:
            for bad in ({**req,"role":"viewer"},{**req,"role":"curling"},{**req,"slot":9},{**req,"confirm":False},{**req,"slot":True},{**req,"unit":"other.service"},{**req,"slot":1}):
                with self.assertRaises(ob.admin.Rejected):
                    ob.dispatch(bad)
            run.assert_not_called()
            ob.dispatch(req)
            run.assert_called_once_with("--no-block","--job-mode=fail","try-restart",name)

    def test_encoding_applied_marker_matches_running_invocation(self):
        import json
        name=ob.encoder_unit(1)
        info={name:{"ActiveState":"active","InvocationID":"abc"}}
        def row(message,invocation,service=name):
            return json.dumps({"MESSAGE":message,"_SYSTEMD_UNIT":service,"_SYSTEMD_INVOCATION_ID":invocation})
        raw="\n".join([row("Arena76 encoder camera=1 bitrate=3500 kbps","old"),
                       row("Arena76 encoder camera=1 bitrate=6000 kbps","abc",ob.encoder_unit(2)),
                       row("Arena76 encoder camera=1 bitrate=4500 kbps","abc")])
        with patch.object(ob.subprocess,"run") as run:
            run.return_value.returncode=0
            run.return_value.stdout=raw
            self.assertEqual(ob.applied_bitrates(info),{1:4500})

    def test_encoding_accepts_missing_or_empty_job_but_rejects_pending(self):
        path=ob.ROOT/"bitrates.json"
        path.write_text(__import__("json").dumps({str(i):4500 for i in range(1,9)}))
        name=ob.encoder_unit(7)
        req={"op":"encoding_apply","slot":7,"confirm":True,"role":"admin"}
        idle={"ActiveState":"active","SubState":"running"}
        with patch.object(ob,"ENCODING",path),patch.object(ob,"encoder_states") as states,patch.object(ob.admin,"run") as run,patch.object(ob,"applied_bitrates",return_value={}):
            for state in (idle,{**idle,"Job":""},{**idle,"Job":"0"}):
                states.return_value={name:state}
                self.assertTrue(ob.dispatch({"op":"encoding_list","role":"admin"})["items"][6]["can_apply"])
                ob.dispatch(req)
                run.assert_called_once_with("--no-block","--job-mode=fail","try-restart",name)
                run.reset_mock()
            for state in ({**idle,"Job":"42"},{**idle,"ActiveState":"activating"},{**idle,"SubState":"dead"},{}):
                states.return_value={name:state}
                self.assertFalse(ob.dispatch({"op":"encoding_list","role":"admin"})["items"][6]["can_apply"])
                with self.assertRaises(ob.admin.Rejected):
                    ob.dispatch(req)
                run.assert_not_called()

    def test_audio_modes_preserved_per_profile_and_runtime(self):
        def call(op,**kw):
            return ob.dispatch({"op":op,"role":"volleyball",**kw})
        with patch.object(ob,"states",return_value={ob.unit(1):self.quiet}),patch.object(ob,"rates",return_value={}),patch.object(ob.admin,"run") as run:
            ob.save(1,self.config)
            row=call("list")["items"][0]
            self.assertEqual(row["profiles"][0]["audio_mode"],"source")
            call("profile_add",slot=1,name="YouTube",url="rtmp://example.org/live/second",audio_mode="auto")
            row=call("list")["items"][0]
            target=next(p["id"] for p in row["profiles"] if p["name"]=="YouTube")
            self.assertEqual(next(p["audio_mode"] for p in row["profiles"] if p["id"]==target),"auto")
            self.assertNotIn("audio_mode",ob.configs()[1])
            call("profile_select",slot=1,id=target)
            self.assertEqual(ob.configs()[1]["audio_mode"],"auto")
            call("profile_edit",slot=1,id=target,name="YouTube",url="",audio_mode="silent")
            self.assertEqual(ob.configs()[1]["audio_mode"],"silent")
            self.assertEqual(call("profile_read",slot=1,id=target)["profile"]["audio_mode"],"silent")
            for role,slot in (("viewer",1),("curling",1),("volleyball",7)):
                with self.assertRaises(ob.admin.Rejected):
                    ob.dispatch({"role":role,"op":"profile_edit","slot":slot,"id":target,"name":"YouTube","url":"","audio_mode":"none"})
            with self.assertRaises(ob.admin.Rejected):
                call("profile_edit",slot=1,id=target,name="YouTube",url="",audio_mode="bad")
            self.assertEqual(ob.configs()[1]["audio_mode"],"silent")
            run.assert_not_called()

    def test_audit_is_admin_only(self):
        with patch.object(ob,"audit_list",return_value={"ok":True,"events":[]}) as read:
            for role in ("viewer","volleyball","curling"):
                with self.assertRaises(ob.admin.Rejected):
                    ob.dispatch({"op":"audit_list","role":role})
            read.assert_not_called()
            self.assertEqual(ob.dispatch({"op":"audit_list","role":"admin"})["events"],[])
            read.assert_called_once_with()

