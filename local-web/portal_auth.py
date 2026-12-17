"""Flask authorization adapted from Arena RTMP Node (see PORTAL_AUTH.md)."""
import json
import os
import re
import secrets
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import build_opener, ProxyHandler
from flask import Flask, jsonify, redirect, render_template, request, session
from portal_access_control import UserStore, UserStoreError

SCOPES = {"admin": set(range(1,9)), "volleyball": set(range(1,7)), "curling": {7,8}}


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

    # Original site's session revalidation and CSRF pattern.
    def current_web_user():
        username=session.get("username")
        try:
            account=store.current_account(username) if username in SCOPES else None
        except UserStoreError:
            account=None
        if not account or account["role"]!=("admin" if username=="admin" else "manager"):
            session.clear()
            return None
        return account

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
            username=request.form.get("username","").strip()
            password=request.form.get("password","")
            try:
                account=store.authenticate(username,password) if username in SCOPES and len(password)<=256 else None
            except UserStoreError:
                account=None
            if account and account["role"]==("admin" if username=="admin" else "manager"):
                session.clear()
                session["username"]=username
                session.permanent=True
                csrf_token()
                app.logger.info("session.login user=%s success",username)
                return redirect("/monitoring")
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
        app.logger.info("session.logout user=%s",account["username"])
        session.clear()
        return redirect("/login")

    @app.get("/api/session")
    def api_session():
        account=current_web_user()
        if not account:
            return jsonify(authenticated=False),401
        return jsonify(authenticated=True,username=account["username"],role=account["role"],
                       csrf_token=csrf_token(),cameras=sorted(SCOPES[account["username"]]))

    @app.get("/api/status")
    def monitoring_status():
        account=current_web_user()
        if not account:
            return jsonify(ok=False),401
        try:
            return jsonify(scoped_monitoring(read_monitoring(),account["username"]))
        except (OSError,ValueError,KeyError,TypeError,AttributeError):
            return jsonify(ok=False,error="Monitoring unavailable"),503

    @app.get("/_authorize")
    def authorize():
        account=current_web_user()
        if not account:
            return "",401
        username=account["username"]
        path=urlsplit(request.headers.get("X-Original-URI","")).path
        method=request.headers.get("X-Original-Method","")
        if method not in ("GET","HEAD","POST"):
            return "",403
        # Deny by default, including direct access to other sports' media.
        if path in ("/","/api/operator","/monitoring","/api/status"):
            pass
        elif path=="/api/remote":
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
            if path not in ("/api/operator","/api/remote") or not csrf_valid(request.headers.get("X-CSRF-Token","")):
                return "",403
        return "",204,{"X-Arena-Operator":username}

    return app


def production_app():
    directory=Path(os.environ["CREDENTIALS_DIRECTORY"])
    return create_app(directory/"users.json",(directory/"session-secret").read_text().strip())
