#!/bin/bash
# Repair Apply readiness without restarting any service or changing bitrates.
set -Eeuo pipefail
export SYSTEMD_PAGER=cat PAGER=cat
test "$(id -u)" = 0
SRC=$(cd -- "$(dirname -- "$0")/.." && pwd)
REPO=$(cd "$SRC/.." && pwd)
BROKER=/usr/local/lib/arena76-destination/operator_broker.py
JS=/usr/local/share/arena76-operator/configuration.js
BASE=614dd1478186ace1fcdab2bc353dd333164d00b1
test -f /etc/arena76/encoding/bitrates.json
for pair in "operator_broker.py:$BROKER" "static/configuration.js:$JS"; do
    path=${pair%%:*}
    installed=${pair#*:}
    if ! git -C "$REPO" show "$BASE:local-web/$path" | cmp -s - "$installed"; then
        echo "Unexpected installed version: $installed. No changes made."
        exit 1
    fi
done
BACKUP=$(mktemp -d /root/arena76-encoding-apply-XXXXXXXX)
cp -a "$BROKER" "$JS" "$BACKUP/"
echo "Backup: $BACKUP"
replace(){
    local src=$1 dest=$2 mode=$3 tmp
    tmp=$(mktemp "$(dirname "$dest")/.arena-update-XXXXXXXX")
    install -o root -g root -m "$mode" "$src" "$tmp"
    mv -fT "$tmp" "$dest"
}
rollback(){
    local rc=$? line=$1
    trap - ERR
    set +e
    echo "Failed at line $line (exit $rc). Restoring previous files."
    replace "$BACKUP/operator_broker.py" "$BROKER" 0755
    replace "$BACKUP/configuration.js" "$JS" 0644
    exit "$rc"
}
trap 'rollback "$LINENO"' ERR
replace "$SRC/operator_broker.py" "$BROKER" 0755
replace "$SRC/static/configuration.js" "$JS" 0644
# Exercise only read-only operation through existing privilege boundary.
printf '{"op":"encoding_list","role":"admin"}' |
    runuser -u arena-operator -- sudo -n "$BROKER" |
    python3 -c 'import json,sys; d=json.load(sys.stdin); assert d["ok"] and len(d["items"])==8; assert all(type(i["can_apply"]) is bool for i in d["items"]); [print(i["name"],i["state"],i["substate"],"saved="+str(i["bitrate"]),"can_apply="+str(i["can_apply"])) for i in d["items"]]'
trap - ERR
echo "Apply readiness corrected. No services restarted; saved bitrates unchanged."
