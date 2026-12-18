#!/bin/bash
# Upgrade installed standard HTTPS portal. No media unit changes.
set -Eeuo pipefail
export SYSTEMD_PAGER=cat PAGER=cat
test "$(id -u)" = 0
SRC=$(cd -- "$(dirname -- "$0")/.." && pwd)
AUTH=/usr/local/lib/arena76-portal-auth
WEB=/usr/local/lib/arena76-operator/operator_web.py
BROKER=/usr/local/lib/arena76-destination/operator_broker.py
STATIC=/usr/local/share/arena76-operator
UNIT=/etc/systemd/system/arena76-portal-auth.service
SITE=/etc/nginx/sites-available/arena76-operator
CONFIG=/etc/arena76/portal-auth
STATE=/var/lib/arena76-portal-auth
AS=arena76-portal-auth.service
OS=arena76-operator.service
grep -q 'listen 192.168.1.205:443 ssl;' "$SITE"
grep -q 'LoadCredential=users.json:' "$UNIT"
test "$(stat -c '%u:%a' "$CONFIG/users.json")" = 0:600
systemctl is-active --quiet "$AS"
systemctl is-active --quiet "$OS"
nginx -t
if test -e "$STATE" || test -L "$STATE"; then
    test ! -L "$STATE"
    test -d "$STATE"
    test ! -L "$STATE/users.json"
    test -f "$STATE/users.json"
    if ! cmp -s "$CONFIG/users.json" "$STATE/users.json"; then
        echo "Existing writable account database differs from the original. Review before retry; no changes made."
        exit 1
    fi
fi
BACKUP=$(mktemp -d /root/arena76-users-XXXXXXXX)
cp -a "$AUTH" "$BACKUP/auth"
cp -a "$WEB" "$BROKER" "$UNIT" "$BACKUP/"
cp -a "$SITE" "$BACKUP/site"
cp -a "$STATIC" "$BACKUP/static"
cp -a "$CONFIG/users.json" "$BACKUP/users.json"
echo "Backup: $BACKUP"
rollback(){
    local rc=$? line=$1
    trap - ERR
    set +e
    echo "Failed at line $line (exit $rc). Restoring previous portal."
    systemctl stop "$AS"
    cp -a "$BACKUP/auth/." "$AUTH/"
    rm -f "$AUTH/templates/users.html"
    cp -a "$BACKUP/operator_web.py" "$WEB"
    cp -a "$BACKUP/operator_broker.py" "$BROKER"
    cp -a "$BACKUP/arena76-portal-auth.service" "$UNIT"
    cp -a "$BACKUP/site" "$SITE"
    cp -a "$BACKUP/static/." "$STATIC/"
    rm -f "$STATIC/portal-users.css"
    systemctl daemon-reload
    systemctl restart "$AS" "$OS"
    nginx -t && systemctl reload nginx
    echo "Writable account database retained for diagnosis."
    exit "$rc"
}
trap 'rollback "$LINENO"' ERR
install -d -o arena-portal-auth -g www-data -m 0700 "$STATE"
install -o arena-portal-auth -g www-data -m 0600 "$CONFIG/users.json" "$STATE/users.json"
install -o root -g root -m 0644 "$SRC/portal_auth.py" "$AUTH/portal_auth.py"
for p in login.html users.html; do
    install -o root -g root -m 0644 "$SRC/templates/$p" "$AUTH/templates/$p"
done
install -o root -g root -m 0644 "$SRC/operator_web.py" "$WEB"
install -o root -g root -m 0755 "$SRC/operator_broker.py" "$BROKER"
for p in operator.html operator.js operator.css portal-login.css portal-users.css portal-session.js; do
    install -o root -g root -m 0644 "$SRC/static/$p" "$STATIC/$p"
done
install -o root -g root -m 0644 "$SRC/deploy/arena76-portal-auth.service" "$UNIT"
install -o root -g root -m 0644 "$SRC/deploy/arena76-portal-443.nginx" "$SITE"
nginx -t
systemctl daemon-reload
systemctl restart "$AS" "$OS"
# Test effective write access without changing any user or password.
runuser -u arena-portal-auth -- test -w "$STATE"
runuser -u arena-portal-auth -- test -w "$STATE/users.json"
for i in $(seq 1 15); do
    if test -S /run/arena76-portal-auth/auth.sock && test -S /run/arena76-operator/api.sock; then break; fi
    sleep 1
done
systemctl reload nginx
python3 - "$SRC" <<'PY'
import json,secrets,ssl,sys,time
from pathlib import Path
from urllib.request import build_opener,ProxyHandler,HTTPSHandler,HTTPCookieProcessor,Request
from urllib.error import HTTPError
from urllib.parse import urlencode
from http.cookiejar import CookieJar
from html.parser import HTMLParser
sys.path.insert(0,sys.argv[1])
from portal_auth import create_app, account_revision
cfg=Path("/etc/arena76/portal-auth")
db=Path("/var/lib/arena76-portal-auth/users.json")
secret=(cfg/"session-secret").read_text().strip()
app=create_app(db,secret)
signer=app.session_interface.get_signing_serializer(app)
users=json.loads(db.read_text())["users"]
ctx=ssl.create_default_context(cafile="/etc/arena76/operator-tls/ca.crt")
opener=build_opener(ProxyHandler({}),HTTPSHandler(context=ctx))
base="https://192.168.1.205"
def call(path,cookie=None,token=None,payload=None):
    headers={}
    if cookie: headers["Cookie"]="arena76_session="+cookie
    if payload is not None:
        headers.update({"Origin":base,"Content-Type":"application/json","X-Arena-Action":"1"})
        if token: headers["X-CSRF-Token"]=token
    req=Request(base+path,headers=headers,data=None if payload is None else json.dumps(payload).encode())
    for attempt in range(5 if payload is None else 1):
        try:
            with opener.open(req,timeout=15) as r:
                return r.status,r.read(1024*1024)
        except HTTPError as e:
            code=e.code
            e.close()
            if payload is None and code in (429,502,503,504) and attempt<4:
                time.sleep(1)
                continue
            return code,b""
for _ in range(12):
    code,body=call("/login")
    if code==200 and b'name="mode"' in body: break
    time.sleep(1)
assert code==200 and b'name="mode"' in body
# Login template may already be new while old nginx workers still serve
# the old URL map. Wait explicitly for the new Users route.
token=secrets.token_urlsafe(32)
probe=signer.dumps({"username":"admin","revision":account_revision(secret,"admin",users["admin"]),"csrf_token":token,"_permanent":True})
for _ in range(12):
    code,_=call("/users",probe)
    if code==200: break
    time.sleep(1)
assert code==200,("Users route",code)
assert call("/api/operator")[0]==401
for scope,ids in (("admin",list(range(1,9))),("volleyball",list(range(1,7))),("curling",[7,8])):
    token=secrets.token_urlsafe(32)
    cookie=signer.dumps({"username":scope,"revision":account_revision(secret,scope,users[scope]),"csrf_token":token,"_permanent":True})
    code,body=call("/api/operator",cookie)
    assert code==200,(scope,code)
    assert [i["camera"] for i in json.loads(body)["items"]]==ids
    code,body=call("/users",cookie)
    assert code==(200 if scope=="admin" else 403),(scope,"users",code)
    if scope=="admin":
        assert b'name="repeat_password"' in body
        for a in users.values(): assert a["password_hash"].encode() not in body
    print(scope,"HTTPS and Users permissions OK",flush=True)
# Use the actual passwordless form and browser-style cookie jar.
guest=build_opener(ProxyHandler({}),HTTPSHandler(context=ctx),HTTPCookieProcessor(CookieJar()))
class Token(HTMLParser):
    value=None
    def handle_starttag(self,tag,attrs):
        d=dict(attrs)
        if tag=="input" and d.get("name")=="csrf_token": self.value=d.get("value")
with guest.open(base+"/login",timeout=15) as r:
    parser=Token();parser.feed(r.read().decode())
assert parser.value
with guest.open(Request(base+"/login",data=urlencode({"mode":"viewer","csrf_token":parser.value}).encode()),timeout=15) as r:
    assert r.status==200 and r.url.endswith("/monitoring")
with guest.open(base+"/api/session",timeout=15) as r:
    data=json.load(r)
assert data["scope"]=="viewer" and data["cameras"]==list(range(1,9))
token=data["csrf_token"]
with guest.open(base+"/api/operator",timeout=15) as r:
    data=json.load(r)
assert [i["camera"] for i in data["items"]]==list(range(1,9))
assert all(set(i)=={"slot","camera","name","state","substate","bitrate","remote_state","remote_substate","local_ready"} for i in data["items"])
for path in ("/api/remote","/users"):
    try:
        guest.open(base+path,timeout=15).close()
        raise AssertionError(path)
    except HTTPError as e:
        assert e.code==403,(path,e.code)
req=Request(base+"/api/operator",data=b'{"op":"profile_read","slot":1,"id":"current"}',headers={"Origin":base,"Content-Type":"application/json","X-Arena-Action":"1","X-CSRF-Token":token})
try:
    guest.open(req,timeout=15).close()
    raise AssertionError("viewer POST")
except HTTPError as e:
    assert e.code==403
print("Observer login, redacted status and write denial OK",flush=True)
PY
trap - ERR
echo "Users and observer installed. Sign in again. Media services unchanged."
