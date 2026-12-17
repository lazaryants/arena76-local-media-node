#!/bin/bash
set -euo pipefail
export SYSTEMD_PAGER=cat PAGER=cat
test "$(id -u)" = 0
SRC=$(cd -- "$(dirname -- "$0")/.." && pwd)
TLS=/etc/arena76/operator-tls
PASS=/etc/nginx/arena76-operator.htpasswd
ADMIN=/etc/nginx/arena76-admin.htpasswd
UNIT=/etc/systemd/system/arena76-operator.service
RULE=/etc/sudoers.d/arena-operator
SITE=/etc/nginx/sites-available/arena76-operator
LINK=/etc/nginx/sites-enabled/arena76-operator
BROKER=/usr/local/lib/arena76-destination/operator_broker.py
test -f /usr/local/lib/arena76-destination/destination_admin.py
test "$(stat -c '%u:%a' /etc/arena76/destinations)" = 0:700
STREAM_UNIT=/etc/systemd/system/arena-operator-stream@.service
STREAM_DIR=/etc/arena76/operator-streams
for p in "$UNIT" "$RULE" "$SITE" "$LINK" "$BROKER" "$TLS" "$PASS" "$ADMIN" "$STREAM_UNIT" "$STREAM_DIR"; do
    if [ -e "$p" ] || [ -L "$p" ]; then echo "Existing path: $p; stop"; exit 1; fi
done
if id arena-operator >/dev/null 2>&1; then echo "Existing operator system account"; exit 1; fi
if ss -H -lnt | awk '{print $4}' | grep -Eq ':8443$'; then echo "8443 busy"; exit 1; fi
visudo -cf "$SRC/deploy/arena-operator.sudoers"
nginx -t
# Prompt before touching the persistent installation.
PASS_TMP=$(mktemp /run/arena76-operator-password-XXXXXXXX)
trap 'rm -f "$PASS_TMP"' EXIT
echo "Create separate passwords for volleyball, curling and admin (minimum 6 characters)."
# Read from terminal, not shell argv, and hash with SHA-512 crypt.
python3 - "$PASS_TMP" <<'PY'
import getpass, subprocess, sys
from pathlib import Path
used = set()
lines = []
for username in ("volleyball", "curling", "admin"):
    while True:
        p = getpass.getpass(f"{username} password: ")
        q = getpass.getpass(f"{username} repeat password: ")
        if p != q:
            print("Passwords differ; try again.", file=sys.stderr)
        elif len(p) < 6 or any(c in p for c in "\n\r\0"):
            print("Use at least 6 characters; try again.", file=sys.stderr)
        elif p in used:
            print("Choose a different password for each account.", file=sys.stderr)
        else:
            break
    h = subprocess.run(["/usr/bin/openssl","passwd","-6","-stdin"],input=p+"\n",text=True,capture_output=True,check=True).stdout.strip()
    lines.append(username+":"+h)
    used.add(p)
Path(sys.argv[1]).write_text("\n".join(lines)+"\n")

PY

# Local CA: only the public CA certificate is distributed. Do not distribute keys.
umask 077
install -d -m 0700 "$TLS"
openssl req -x509 -newkey rsa:3072 -nodes -days 1825 -sha256 \
    -subj "/CN=Arena76 Local Operator CA" \
    -addext "basicConstraints=critical,CA:TRUE,pathlen:0" \
    -addext "keyUsage=critical,keyCertSign,cRLSign" \
    -keyout "$TLS/ca.key" -out "$TLS/ca.crt"
openssl req -new -newkey rsa:2048 -nodes -subj "/CN=studio.arena76.top" \
    -keyout "$TLS/server.key" -out "$TLS/server.csr"
cat > "$TLS/server.ext" <<'EXT'
basicConstraints=critical,CA:FALSE
keyUsage=critical,digitalSignature,keyEncipherment
extendedKeyUsage=serverAuth
subjectAltName=DNS:studio.arena76.top,IP:192.168.1.205
EXT
openssl x509 -req -in "$TLS/server.csr" -CA "$TLS/ca.crt" -CAkey "$TLS/ca.key" \
    -CAcreateserial -days 365 -sha256 -extfile "$TLS/server.ext" -out "$TLS/server.crt"
openssl verify -CAfile "$TLS/ca.crt" "$TLS/server.crt"
install -o root -g www-data -m 0640 "$PASS_TMP" "$PASS"
chown root:www-data "$PASS"
chmod 0640 "$PASS"
grep '^admin:' "$PASS" > "$ADMIN"
chown root:www-data "$ADMIN"
chmod 0640 "$ADMIN"
runuser -u www-data -- test -r "$PASS"
runuser -u www-data -- test -r "$ADMIN"
useradd --system --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin --gid www-data arena-operator
install -d -o root -g root -m 0755 /usr/local/lib/arena76-operator /usr/local/share/arena76-operator
install -o root -g root -m 0644 "$SRC/operator_web.py" /usr/local/lib/arena76-operator/
install -o root -g root -m 0755 "$SRC/operator_broker.py" "$BROKER"
for f in operator.html operator.css operator.js operator-monitoring.html; do
    install -o root -g root -m 0644 "$SRC/static/$f" /usr/local/share/arena76-operator/
done
install -o root -g root -m 0440 "$SRC/deploy/arena-operator.sudoers" "$RULE"
visudo -c
install -d -o root -g root -m 0700 "$STREAM_DIR"
install -o root -g root -m 0644 "$SRC/deploy/arena-operator-stream@.service" "$STREAM_UNIT"
install -o root -g root -m 0644 "$SRC/deploy/arena76-operator.service" "$UNIT"
systemctl daemon-reload
systemctl enable --now arena76-operator.service
sleep 1
test -S /run/arena76-operator/api.sock
for role in volleyball curling admin; do
    printf '{"op":"list","role":"%s"}' "$role" | runuser -u arena-operator -- sudo -n "$BROKER" |
    python3 -c 'import json,sys; role=sys.argv[1]; d=json.load(sys.stdin); assert d["ok"] and d["role"]==role; assert [i["camera"] for i in d["items"]]=={"volleyball":list(range(1,7)),"curling":[7,8],"admin":list(range(1,9))}[role]; print(role, "OK")' "$role"
done
install -o root -g root -m 0644 "$SRC/deploy/arena76-operator.nginx" "$SITE"
ln -s "$SITE" "$LINK"
if ! nginx -t; then rm -f "$LINK"; exit 1; fi
systemctl reload nginx
echo "Operator site: https://192.168.1.205:8443/"
echo "Public CA certificate SHA256 fingerprint:"
openssl x509 -in "$TLS/ca.crt" -noout -fingerprint -sha256
install -o root -g root -m 0644 "$TLS/ca.crt" /home/lazaryants/arena76-operator-ca.crt
echo "Public CA certificate: /home/lazaryants/arena76-operator-ca.crt"
echo "Server certificate SHA256 fingerprint (for browser exception):"
openssl x509 -in "$TLS/server.crt" -noout -fingerprint -sha256
echo "Eight operator camera slots ready; existing media services unchanged."
