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
        self.store=UserStore(path)
        store=self.store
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

    def test_observer_has_no_privileged_access(self):
        self.client.get("/login")
        with self.client.session_transaction() as sess:
            csrf=sess["csrf_token"]
        self.assertEqual(self.client.post("/login",data={"mode":"viewer"}).status_code,403)
        self.assertEqual(self.client.post("/login",data={"mode":"viewer","csrf_token":csrf}).status_code,302)
        data=self.client.get("/api/session").json
        self.assertEqual(data["scope"],"viewer")
        self.assertEqual(data["cameras"],list(range(1,9)))
        for path in ("/monitoring","/api/status","/api/operator","/preview/7.jpg","/volleyball1-h264/index.m3u8"):
            self.assertEqual(self.auth(path).status_code,204)
        for path in ("/api/operator","/api/remote","/users"):
            self.assertEqual(self.auth(path,"POST",data["csrf_token"]).status_code,403)
        self.assertEqual(self.auth("/users").status_code,403)
        self.assertEqual(self.auth("/api/remote").status_code,403)
        self.assertEqual(self.client.get("/users").status_code,403)
        self.assertEqual(self.client.post("/users",data={"csrf_token":data["csrf_token"]}).status_code,403)
        self.client.post("/logout",data={"csrf_token":data["csrf_token"]})
        self.assertEqual(self.auth("/").status_code,401)

    def test_admin_renames_and_resets_without_changing_scope(self):
        old_client=self.app.test_client()
        old_client.get("/login")
        with old_client.session_transaction() as sess:
            old_csrf=sess["csrf_token"]
        old_client.post("/login",data={"username":"volleyball","password":"test-pass","csrf_token":old_csrf})
        csrf=self.sign_in("admin")
        self.assertEqual(self.client.get("/users").status_code,200)
        req={"scope":"volleyball","username":"sport_manager","password":"new-pass","repeat_password":"new-pass"}
        self.assertEqual(self.client.post("/users",data=req).status_code,403)
        self.assertEqual(self.client.post("/users",data={**req,"username":"curling","csrf_token":csrf}).status_code,400)
        self.assertEqual(self.client.post("/users",data={**req,"repeat_password":"bad","csrf_token":csrf}).status_code,400)
        self.assertEqual(self.client.post("/users",data={**req,"csrf_token":csrf}).status_code,302)
        self.assertEqual(old_client.get("/api/session").status_code,401)
        old_client.get("/login")
        with old_client.session_transaction() as sess:
            old_csrf=sess["csrf_token"]
        old_client.post("/login",data={"username":"volleyball","password":"test-pass","csrf_token":old_csrf})
        self.assertEqual(old_client.get("/api/session").status_code,401)
        with old_client.session_transaction() as sess:
            old_csrf=sess["csrf_token"]
        old_client.post("/login",data={"username":"sport_manager","password":"new-pass","csrf_token":old_csrf})
        data=old_client.get("/api/session").json
        self.assertEqual(data["username"],"sport_manager")
        self.assertEqual(data["scope"],"volleyball")
        self.assertEqual(data["cameras"],list(range(1,7)))
        self.assertEqual(old_client.get("/users").status_code,403)
        response=old_client.get("/_authorize",headers={"X-Original-URI":"/api/operator","X-Original-Method":"GET"})
        self.assertEqual(response.headers["X-Arena-Operator"],"volleyball")
        self.assertNotIn(self.store.load()["users"]["volleyball"]["password_hash"],self.client.get("/users").get_data(as_text=True))

    def test_own_admin_password_change_requires_new_login(self):
        csrf=self.sign_in("admin")
        response=self.client.post("/users",data={"scope":"admin","username":"chief",
            "password":"new-admin","repeat_password":"new-admin","csrf_token":csrf})
        self.assertEqual(response.headers["Location"],"/login")
        self.assertEqual(self.client.get("/api/session").status_code,401)
        self.client.get("/login")
        with self.client.session_transaction() as sess:
            csrf=sess["csrf_token"]
        self.client.post("/login",data={"username":"chief","password":"new-admin","csrf_token":csrf})
        self.assertEqual(self.client.get("/api/session").json["scope"],"admin")

    def test_rename_only_and_password_only(self):
        csrf=self.sign_in("admin")
        old=self.store.load()["users"]["curling"]["password_hash"]
        request={"scope":"curling","username":"ice_manager","password":"","repeat_password":"","csrf_token":csrf}
        self.assertEqual(self.client.post("/users",data=request).status_code,302)
        self.assertEqual(self.store.load()["users"]["curling"]["password_hash"],old)
        self.assertEqual(self.client.post("/users",data={**request,"password":"ice-pass","repeat_password":"ice-pass"}).status_code,302)
        account=self.store.load()["users"]["curling"]
        self.assertNotEqual(account["password_hash"],old)
        self.assertEqual(account["login"],"ice_manager")
        self.assertEqual(account["role"],"manager")

    def test_anonymous_session_check_preserves_login_csrf(self):
        self.client.get("/login")
        with self.client.session_transaction() as sess:
            token=sess["csrf_token"]
        self.assertEqual(self.client.get("/api/session").status_code,401)
        with self.client.session_transaction() as sess:
            self.assertEqual(sess["csrf_token"],token)
        self.assertEqual(self.client.post("/login",data={"username":"admin","password":"wrong","csrf_token":token}).status_code,200)
        self.assertEqual(self.client.get("/api/session").status_code,401)
        self.assertEqual(self.client.post("/login",data={"username":"admin","password":"test-pass","csrf_token":token}).status_code,302)

    def test_configuration_admin_only_and_csrf(self):
        for role in ("volleyball","curling","admin"):
            csrf=self.sign_in(role)
            expected=204 if role=="admin" else 403
            self.assertEqual(self.auth("/configuration").status_code,expected)
            self.assertEqual(self.auth("/api/encoding").status_code,expected)
            self.assertEqual(self.auth("/api/encoding","POST",csrf).status_code,expected)
            self.assertEqual(self.auth("/api/encoding","POST").status_code,403)
            self.client.post("/logout",data={"csrf_token":csrf})
        self.client.get("/login")
        with self.client.session_transaction() as sess:
            csrf=sess["csrf_token"]
        self.client.post("/login",data={"mode":"viewer","csrf_token":csrf})
        self.assertEqual(self.auth("/configuration").status_code,403)
        self.assertEqual(self.auth("/api/encoding").status_code,403)

    def test_audit_admin_only_and_verified_actor_header(self):
        for role in ("volleyball","curling","admin"):
            self.sign_in(role)
            for path in ("/audit","/api/audit"):
                self.assertEqual(self.auth(path).status_code,204 if role=="admin" else 403)
            r=self.client.get("/_authorize",headers={"X-Original-URI":"/api/operator","X-Original-Method":"GET","X-Arena-Actor":"forged"})
            self.assertEqual(r.headers["X-Arena-Actor"],role)
            with self.client.session_transaction() as sess:
                csrf=sess["csrf_token"]
            self.client.post("/logout",data={"csrf_token":csrf})
        self.client.get("/login")
        with self.client.session_transaction() as sess:
            csrf=sess["csrf_token"]
        self.client.post("/login",data={"mode":"viewer","csrf_token":csrf})
        self.assertEqual(self.auth("/api/audit").status_code,403)
