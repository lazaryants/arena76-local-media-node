"""Flask authorization adapted from Arena RTMP Node (see PORTAL_AUTH.md)."""
import json
import hashlib
import hmac
import threading
import os
import re
import secrets
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import build_opener, ProxyHandler
from flask import Flask, jsonify, redirect, render_template, request, session
from portal_access_control import UserStore, UserStoreError
from audit_events import AUTH_UNIT, emit
from werkzeug.security import check_password_hash, generate_password_hash

SCOPES = {"admin": set(range(1,9)), "volleyball": set(range(1,7)), "curling": {7,8}, "viewer": set(range(1,9))}


def read_monitoring():
    opener=build_opener(ProxyHandler({}))
    with opener.open("http://127.0.0.1:8088/api/status",timeout=8) as response:
        data=json.loads(response.read(1024*1024))
    if not isinstance(data,dict) or not isinstance(data.get("cameras"),list):
        raise ValueError("Invalid monitoring snapshot")
    return data


def scoped_monitoring(data, username):
    if username=="admin":
        return data
    # Return only the local camera metrics needed by Monitoring.
    fields=("id","name","path","source_ready","worker","worker_substate",
            "restarts","ready_time","inbound_bytes","tracks","resolution",
            "encoder","h264","nvenc","preview_age")
    cameras=[]
    for item in data["cameras"]:
        if type(item.get("id")) is int and item["id"] in SCOPES[username]:
            cameras.append({key:item[key] for key in fields if key in item})
    return {**{key:data.get(key) for key in ("version","mediamtx","sample_time","api_available")},
            "cameras":cameras}


def account_revision(secret,scope,account):
    # Opaque signature; never put password hashes in session or API.
    data=json.dumps([scope,account.get("login",scope),account["password_hash"],
                     account.get("enabled",True),account["role"]],ensure_ascii=True)
    return hmac.new(secret.encode(),data.encode(),hashlib.sha256).hexdigest()


def create_app(users_file, secret):
    if len(secret)<32:
        raise RuntimeError("Session secret too short")
    app=Flask(__name__,template_folder="templates")
    app.secret_key=secret
    app.config.update(SESSION_COOKIE_NAME="arena76_session", SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SECURE=True, SESSION_COOKIE_SAMESITE="Lax",
        PERMANENT_SESSION_LIFETIME=timedelta(hours=12),
        SESSION_REFRESH_EACH_REQUEST=False, MAX_CONTENT_LENGTH=8192)
    store=UserStore(users_file)
    user_lock=threading.RLock()

    # Preserve the original store's stable account keys for camera permissions.
    # Login aliases may be changed independently of these keys.
    def accounts():
        raw=store.load()["users"]
        expected={"admin":"admin","volleyball":"manager","curling":"manager"}
        if set(raw)!=set(expected):
            raise UserStoreError("Invalid account configuration")
        logins=set()
        for scope,account in raw.items():
            login=account.get("login",scope)
            if (account["role"]!=expected[scope] or not isinstance(login,str)
                    or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}",login)
                    or login.lower()=="viewer" or login.lower() in logins):
                raise UserStoreError("Invalid account configuration")
            logins.add(login.lower())
        return raw

    def revision(scope,account):
        return account_revision(secret,scope,account)

    def current_web_user():
        scope=session.get("username")
        # Keep the pre-login CSRF token during anonymous session checks.
        if scope is None:
            return None
        if scope=="viewer" and session.get("observer") is True:
            return {"username":"viewer","scope":"viewer","role":"viewer"}
        try:
            account=accounts().get(scope) if isinstance(scope,str) else None
        except UserStoreError:
            account=None
        if not account or not account.get("enabled",True) or session.get("revision")!=revision(scope,account):
            session.clear()
            return None
        return {"username":account.get("login",scope),"scope":scope,"role":account["role"]}

    def public_accounts():
        return [{"scope":scope,"username":account.get("login",scope),
                 "role":account["role"],"enabled":account.get("enabled",True)}
                for scope,account in accounts().items()]

    def csrf_token():
        token=session.get("csrf_token")
        if not token:
            token=secrets.token_urlsafe(32)
            session["csrf_token"]=token
        return token

    def csrf_valid(value):
        token=session.get("csrf_token","")
        return isinstance(value,str) and bool(value and token) and secrets.compare_digest(value.encode(),token.encode())

    @app.after_request
    def headers(response):
        response.headers["Cache-Control"]="no-store"
        return response

    @app.route("/login",methods=["GET","POST"])
    def login():
        error=None
        if request.method=="POST":
            if not csrf_valid(request.form.get("csrf_token","")):
                return render_template("login.html",error="Сессия устарела. Откройте страницу заново.",csrf_token=csrf_token()),403
            if request.form.get("mode")=="viewer":
                session.clear()
                session["username"]="viewer"
                session["observer"]=True
                session.permanent=True
                csrf_token()
                emit(AUTH_UNIT,"login","viewer","viewer","accepted")
                app.logger.info("session.login observer")
                return redirect("/monitoring")
            username=request.form.get("username","").strip()
            password=request.form.get("password","")
            match=None
            try:
                for scope,account in accounts().items():
                    if (account.get("login",scope)==username and account.get("enabled",True)
                            and len(password)<=256 and check_password_hash(account["password_hash"],password)):
                        match=(scope,account)
                        break
            except UserStoreError:
                match=None
            if match:
                scope,account=match
                session.clear()
                session["username"]=scope
                session["revision"]=revision(scope,account)
                session.permanent=True
                csrf_token()
                emit(AUTH_UNIT,"login",scope,username,"accepted")
                app.logger.info("session.login user=%s scope=%s success",username,scope)
                return redirect("/monitoring")
            emit(AUTH_UNIT,"login","anonymous","anonymous","rejected")
            app.logger.warning("session.login rejected")
            error="Неверный логин или пароль"
        elif current_web_user():
            return redirect("/monitoring")
        return render_template("login.html",error=error,csrf_token=csrf_token())

    @app.post("/logout")
    def logout():
        account=current_web_user()
        if not account:
            return redirect("/login")
        if not csrf_valid(request.form.get("csrf_token","")):
            return "Invalid CSRF token",403
        emit(AUTH_UNIT,"logout",account["scope"],account["username"],"accepted")
        app.logger.info("session.logout user=%s",account["username"])
        session.clear()
        return redirect("/login")

    @app.get("/api/session")
    def api_session():
        account=current_web_user()
        if not account:
            return jsonify(authenticated=False),401
        return jsonify(authenticated=True,username=account["username"],scope=account["scope"],role=account["role"],
                       csrf_token=csrf_token(),cameras=sorted(SCOPES[account["scope"]]))

    @app.get("/api/status")
    def monitoring_status():
        account=current_web_user()
        if not account:
            return jsonify(ok=False),401
        try:
            return jsonify(scoped_monitoring(read_monitoring(),account["scope"]))
        except (OSError,ValueError,KeyError,TypeError,AttributeError):
            return jsonify(ok=False,error="Monitoring unavailable"),503

    @app.route("/users",methods=["GET","POST"])
    def users():
        account=current_web_user()
        if not account:
            return redirect("/login")
        if account["scope"]!="admin":
            return "Forbidden",403
        error=None
        status=200
        if request.method=="POST":
            if not csrf_valid(request.form.get("csrf_token","")):
                return "Invalid CSRF token",403
            target=request.form.get("scope","")
            login=request.form.get("username","").strip()
            password=request.form.get("password","")
            repeat=request.form.get("repeat_password","")
            try:
                if target not in ("admin","volleyball","curling"):
                    raise UserStoreError("Неизвестная учётная запись")
                if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}",login) or login.lower()=="viewer":
                    raise UserStoreError("Логин: 1–64 латинских букв, цифр, дефисов или подчёркиваний; viewer зарезервирован")
                if password!=repeat:
                    raise UserStoreError("Пароли не совпадают")
                if password and (not 6<=len(password)<=256 or any(c in password for c in "\n\r\0")):
                    raise UserStoreError("Пароль должен содержать 6–256 символов")
                with user_lock:
                    if not current_web_user():
                        return redirect("/login")
                    payload=store.load()
                    raw=accounts()
                    if any(login.lower()==v.get("login",k).lower() for k,v in raw.items() if k!=target):
                        raise UserStoreError("Этот логин уже занят")
                    old=raw[target]
                    changed=login!=old.get("login",target) or bool(password)
                    if changed:
                        entry=payload["users"][target]
                        entry["login"]=login
                        if password:
                            entry["password_hash"]=generate_password_hash(password)
                        store.save(payload)
                        emit(AUTH_UNIT,"users_update","admin",account["username"],"accepted",target_scope=target,
                             login_changed=login!=old.get("login",target),password_changed=bool(password))
                        app.logger.info("users.update actor=%s scope=%s login_changed=%s password_changed=%s",
                                        account["username"],target,login!=old.get("login",target),bool(password))
                if changed and target=="admin":
                    session.clear()
                    return redirect("/login")
                return redirect("/users?saved=1")
            except UserStoreError as exc:
                error=str(exc)
                status=400
            except OSError:
                error="Не удалось сохранить учётную запись"
                status=503
        return render_template("users.html",users=public_accounts(),csrf_token=csrf_token(),
                               error=error,saved=request.args.get("saved")=="1"),status

    @app.get("/_authorize")
    def authorize():
        account=current_web_user()
        if not account:
            return "",401
        username=account["scope"]
        path=urlsplit(request.headers.get("X-Original-URI","")).path
        method=request.headers.get("X-Original-Method","")
        if method not in ("GET","HEAD","POST"):
            return "",403
        # Deny by default, including direct access to other sports' media.
        if path in ("/","/api/operator","/monitoring","/api/status"):
            pass
        elif path in ("/api/remote","/users","/configuration","/api/encoding","/audit","/api/audit"):
            if username!="admin":
                return "",403
        elif (m:=re.fullmatch(r"/preview/([1-8])\.jpg",path)):
            if int(m[1]) not in SCOPES[username]:
                return "",403
        elif (m:=re.fullmatch(r"/(volleyball([1-6])|curling([12]))(?:-h264)?/([A-Za-z0-9_.-]*(?:/[A-Za-z0-9_.-]+)*)",path)):
            camera=int(m[2]) if m[2] else int(m[3])+6
            # Reject ambiguous paths before nginx forwards normalized URIs.
            if camera not in SCOPES[username] or any(part in (".","..") for part in m[4].split("/")):
                return "",403
        else:
            return "",403
        if method=="POST":
            if username=="viewer":
                return "",403
            # The Users HTML form supplies a token in its body, validated in Flask.
            if path!="/users" and (path not in ("/api/operator","/api/remote","/api/encoding") or not csrf_valid(request.headers.get("X-CSRF-Token",""))):
                return "",403
        return "",204,{"X-Arena-Operator":username,"X-Arena-Actor":account["username"]}

    return app


def production_app():
    directory=Path(os.environ["CREDENTIALS_DIRECTORY"])
    return create_app(Path("/var/lib/arena76-portal-auth/users.json"),(directory/"session-secret").read_text().strip())
