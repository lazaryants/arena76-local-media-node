#!/bin/bash
# Opt-in public portal names on the tested Arena76 node. Router unchanged.
set -Eeuo pipefail
export LC_ALL=C SYSTEMD_PAGER=cat PAGER=cat
umask 077
test "$(id -u)" = 0
SRC=$(cd -- "$(dirname -- "$0")/.." && pwd)
SITE=/etc/nginx/sites-available/arena76-operator
HTTP=/etc/nginx/sites-available/studio.arena76.top
WEB=/usr/local/lib/arena76-operator/operator_web.py
OS=arena76-operator.service
AS=arena76-portal-auth.service
TLS=/etc/letsencrypt/live/arena76-studio
IP=192.168.1.205
BASE=924013aa7bc1c0c0aa783a1ed91ef272881dfac2
test -f "$SITE" && test -f "$HTTP" && test -f "$WEB"
test "$(readlink -f /etc/nginx/sites-enabled/arena76-operator)" = "$SITE"
test "$(readlink -f /etc/nginx/sites-enabled/studio.arena76.top)" = "$HTTP"
test -r "$TLS/fullchain.pem" && test -r "$TLS/privkey.pem"
systemctl is-active --quiet "$OS"
systemctl is-active --quiet "$AS"
nginx -t
# Refuse to overwrite unknown local adjustments. The original template stays
# LAN-only, and later historical upgrade scripts must not overwrite this site.
cmp -s "$SITE" "$SRC/deploy/arena76-portal-443.nginx" || {
    echo "Unexpected HTTPS site configuration; no changes made."; exit 1;
}
cmp -s "$HTTP" "$SRC/deploy/studio-https-redirect.nginx" || {
    echo "Unexpected HTTP site configuration; no changes made."; exit 1;
}
git -C "$SRC/.." show "$BASE:local-web/operator_web.py" |
    cmp -s - "$WEB" || {
    echo "Unexpected installed operator API; no changes made."; exit 1;
}
openssl x509 -in "$TLS/fullchain.pem" -noout -checkend 604800
for host in studio.arena76.top vstudio.arena76.top lstudio.arena76.top; do
    openssl x509 -in "$TLS/fullchain.pem" -noout -checkhost "$host" |
        grep -F 'does match certificate'
done
BACKUP=$(mktemp -d /root/arena76-public-XXXXXXXX)
cp -a "$SITE" "$BACKUP/https"
cp -a "$HTTP" "$BACKUP/http"
cp -a "$WEB" "$BACKUP/operator_web.py"
echo "Backup: $BACKUP"
python3 -B "$SRC/portal_public_config.py" "$SITE" "$HTTP" \
    "$BACKUP/new-https" "$BACKUP/new-http"
rollback() {
    local rc=$? line=$1
    trap - ERR
    set +e
    echo "Failure at line $line (exit $rc); restoring previous configurations."
    cp -a "$BACKUP/https" "$SITE"
    cp -a "$BACKUP/http" "$HTTP"
    cp -a "$BACKUP/operator_web.py" "$WEB"
    systemctl restart "$OS"
    nginx -t && systemctl reload nginx
    exit "$rc"
}
trap 'rollback "$LINENO"' ERR
install -m 0644 "$BACKUP/new-https" "$SITE"
install -m 0644 "$BACKUP/new-http" "$HTTP"
install -m 0644 "$SRC/operator_web.py" "$WEB"
nginx -t
systemctl restart "$OS"
systemctl reload nginx
# Local TLS, role gating and redirect smoke checks; do not start/stop media.
check() {
    local host=$1 path=$2 expected=$3 code=000
    for _ in $(seq 1 8); do
        code=$(curl --noproxy '*' --resolve "$host:443:$IP" -s --max-time 4 \
            -o /dev/null -w '%{http_code}' "https://$host$path") || code=000
        if test "$code" = "$expected"; then break; fi
        sleep 1
    done
    echo "$host$path: HTTP $code (expected $expected)"
    test "$code" = "$expected"
}
for host in studio.arena76.top vstudio.arena76.top lstudio.arena76.top; do
    check "$host" /login 200
    check "$host" /api/session 401
    check "$host" /api/operator 401
    check "$host" /api/status 401
    check "$host" /preview/1.jpg 401
    check "$host" /volleyball1-h264/index.m3u8 401
    result=$(curl --noproxy '*' --resolve "$host:80:$IP" -s --max-time 4 \
        -o /dev/null -w '%{http_code} %{redirect_url}' "http://$host/")
    echo "$host HTTP: $result"
    test "$result" = "302 https://$host/monitoring"
done
test "$(curl --noproxy '*' --cacert /etc/arena76/operator-tls/ca.crt \
    -s --max-time 4 -o /dev/null -w '%{http_code}' "https://$IP/login")" = 200
trap - ERR
echo "Public hostnames configured locally; router and media services unchanged."
echo "Before forwarding ports, verify viewer and operator login in a browser."
echo "To roll back: restore $BACKUP/{https,http,operator_web.py} to their original paths."
