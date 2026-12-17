import tempfile
import unittest
from pathlib import Path
try:
    from portal_auth import create_app
    from portal_access_control import UserStore
except ModuleNotFoundError as e:
    if e.name not in ("flask","werkzeug"):
        raise
    create_app=None


@unittest.skipIf(create_app is None,"Install python3-flask to run portal tests")
class PortalTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        path=Path(self.tmp.name)/"users.json"
        store=UserStore(path)
        for user,role in (("volleyball","manager"),("curling","manager"),("admin","admin")):
            store.set_user(user,"test-pass",role)
        self.app=create_app(path,"x"*64)
        self.client=self.app.test_client()

    def sign_in(self,user):
        self.client.get("/login")
        with self.client.session_transaction() as sess:
            csrf=sess["csrf_token"]
        r=self.client.post("/login",data={"username":user,"password":"test-pass","csrf_token":csrf})
        self.assertEqual(r.status_code,302)
        self.assertEqual(r.headers["Location"],"/monitoring")
        return self.client.get("/api/session").json["csrf_token"]

    def auth(self,path,method="GET",csrf=""):
        return self.client.get("/_authorize",headers={"X-Original-URI":path,"X-Original-Method":method,"X-CSRF-Token":csrf})

    def test_login_logout_and_csrf(self):
        self.assertEqual(self.auth("/").status_code,401)
        self.assertEqual(self.client.post("/login",data={"username":"admin","password":"test-pass"}).status_code,403)
        csrf=self.sign_in("admin")
        self.assertEqual(self.auth("/api/remote","POST").status_code,403)
        self.assertEqual(self.auth("/api/remote","POST",csrf).status_code,204)
        self.assertEqual(self.client.post("/logout",data={"csrf_token":"bad"}).status_code,403)
        self.assertEqual(self.client.post("/logout",data={"csrf_token":csrf}).status_code,302)
        self.assertEqual(self.auth("/").status_code,401)

    def test_scope_and_no_forged_identity(self):
        csrf=self.sign_in("volleyball")
        self.assertEqual(self.auth("/preview/1.jpg?t=1").status_code,204)
        self.assertEqual(self.auth("/preview/7.jpg").status_code,403)
        self.assertEqual(self.auth("/monitoring").status_code,204)
        self.assertEqual(self.auth("/api/status").status_code,204)
        self.assertEqual(self.auth("/volleyball1-h264/index.m3u8").status_code,204)
        self.assertEqual(self.auth("/curling1-h264/index.m3u8").status_code,403)
        self.assertEqual(self.auth("/volleyball1/../curling1/index.m3u8").status_code,403)
        self.assertEqual(self.auth("/volleyball1/%2e%2e/curling1/index.m3u8").status_code,403)
        self.assertEqual(self.auth("/api/remote","POST",csrf).status_code,403)
        response=self.auth("/api/operator","POST",csrf)
        self.assertEqual(response.status_code,204)
        self.assertEqual(response.headers["X-Arena-Operator"],"volleyball")
        self.client.post("/logout",data={"csrf_token":csrf})
        self.sign_in("curling")
        self.assertEqual(self.auth("/preview/7.jpg").status_code,204)
        self.assertEqual(self.auth("/preview/1.jpg").status_code,403)

    def test_login_invalid_password(self):
        self.client.get("/login")
        with self.client.session_transaction() as sess:
            csrf=sess["csrf_token"]
        self.client.post("/login",data={"username":"admin","password":"wrong","csrf_token":csrf})
        self.assertEqual(self.client.get("/api/session").status_code,401)

    def test_monitor_status_filtered_on_server(self):
        from unittest.mock import patch
        snapshot={"version":"0.5.2","host":{"private":"host"},"sample_time":1,
                  "mediamtx":"active","api_available":True,
                  "cameras":[{"id":i,"name":str(i),"preview_age":1,
                              "relay":{"state":"active"},"unknown":"private"} for i in range(1,9)]}
        with patch("portal_auth.read_monitoring",return_value=snapshot):
            self.assertEqual(self.client.get("/api/status").status_code,401)
            for user,ids in (("volleyball",list(range(1,7))),("curling",[7,8]),("admin",list(range(1,9)))):
                self.sign_in(user)
                result=self.client.get("/api/status")
                self.assertEqual(result.status_code,200)
                self.assertEqual([i["id"] for i in result.json["cameras"]],ids)
                if user!="admin":
                    self.assertNotIn("host",result.json)
                    self.assertNotIn("relay",result.json["cameras"][0])
                    self.assertNotIn("unknown",result.json["cameras"][0])
                else:
                    self.assertEqual(result.json,snapshot)
                with self.client.session_transaction() as sess:
                    csrf=sess["csrf_token"]
                self.client.post("/logout",data={"csrf_token":csrf})
