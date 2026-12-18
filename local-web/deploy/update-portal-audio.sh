#!/bin/bash
# Install optional audio modes without restarting any media relay or encoder.
set -Eeuo pipefail
export SYSTEMD_PAGER=cat PAGER=cat
test "$(id -u)" = 0
SRC=$(cd -- "$(dirname -- "$0")/.." && pwd)
REPO=$(cd "$SRC/.." && pwd)
LIB=/usr/local/lib/arena76-destination
WEB=/usr/local/lib/arena76-operator/operator_web.py
STATIC=/usr/local/share/arena76-operator
OS=arena76-operator.service
BASE=bb3287b7dea7fd4ffb54556477f0e3ea32844373
systemctl is-active --quiet "$OS"
for pair in "destinations.py:$LIB/destinations.py" "destination_worker.py:$LIB/destination_worker.py" "operator_broker.py:$LIB/operator_broker.py" "operator_web.py:$WEB" "static/operator.js:$STATIC/operator.js" "static/operator.css:$STATIC/operator.css"; do
    path=${pair%%:*}
    installed=${pair#*:}
    if ! git -C "$REPO" show "$BASE:local-web/$path" | cmp -s - "$installed"; then
        echo "Unexpected installed version: $installed. No changes made."
        exit 1
    fi
done
echo "===== GStreamer audio preflight ====="
if ! gst-inspect-1.0 avenc_aac >/dev/null 2>&1; then
    echo "AAC encoder avenc_aac missing (normally gstreamer1.0-libav). No changes made."
    exit 1
fi
# Real synthetic AAC generation to a local fake sink, no media publication.
timeout 20s gst-launch-1.0 -q audiotestsrc num-buffers=20 wave=silence ! \
    audio/x-raw,rate=48000,channels=2 ! audioconvert ! audioresample ! \
    avenc_aac bitrate=128000 ! aacparse ! fakesink
python3 - "$SRC" <<'PY'
import sys
sys.path.insert(0,sys.argv[1])
from destination_worker import pipeline_description,choose_audio_mode
import gi
gi.require_version("Gst","1.0")
from gi.repository import Gst
Gst.init(None)
for mode in ("source","silent","none"):
    p=Gst.parse_launch(pipeline_description(mode))
    assert p.get_by_name("src") and p.get_by_name("output")
    p.set_state(Gst.State.NULL)
    print(mode,"pipeline constructed")
# Check the actual local path metadata without printing addresses or keys.
import json
from urllib.request import build_opener,ProxyHandler
opener=build_opener(ProxyHandler({}))
with opener.open("http://127.0.0.1:9997/v3/paths/list?itemsPerPage=100",timeout=3) as r:
    data=json.load(r)
for name in [f"volleyball{i}-h264" for i in range(1,7)]+[f"curling{i}-h264" for i in range(1,3)]:
    item=next((p for p in data["items"] if p.get("name")==name),None)
    try:
        print(name,"Auto ->",choose_audio_mode("auto",item))
    except RuntimeError as exc:
        print(name,"not ready:",exc)
PY
BACKUP=$(mktemp -d /root/arena76-audio-XXXXXXXX)
cp -a "$LIB/destinations.py" "$LIB/destination_worker.py" "$LIB/operator_broker.py" "$WEB" "$STATIC/operator.js" "$STATIC/operator.css" "$BACKUP/"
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
    replace "$BACKUP/destinations.py" "$LIB/destinations.py" 0644
    replace "$BACKUP/destination_worker.py" "$LIB/destination_worker.py" 0644
    replace "$BACKUP/operator_broker.py" "$LIB/operator_broker.py" 0755
    replace "$BACKUP/operator_web.py" "$WEB" 0644
    replace "$BACKUP/operator.js" "$STATIC/operator.js" 0644
    replace "$BACKUP/operator.css" "$STATIC/operator.css" 0644
    systemctl restart "$OS"
    exit "$rc"
}
trap 'rollback "$LINENO"' ERR
replace "$SRC/destinations.py" "$LIB/destinations.py" 0644
replace "$SRC/destination_worker.py" "$LIB/destination_worker.py" 0644
replace "$SRC/operator_broker.py" "$LIB/operator_broker.py" 0755
replace "$SRC/operator_web.py" "$WEB" 0644
replace "$SRC/static/operator.js" "$STATIC/operator.js" 0644
replace "$SRC/static/operator.css" "$STATIC/operator.css" 0644
systemctl restart "$OS"
# Check the existing catalog without saving any settings or starting streams.
for scope in admin volleyball curling viewer; do
    printf '{"op":"list","role":"%s"}' "$scope" |
        runuser -u arena-operator -- sudo -n "$LIB/operator_broker.py" |
        python3 -c 'import sys,json; d=json.load(sys.stdin); assert d["ok"]; scope=sys.argv[1]; assert len(d["items"])=={"admin":8,"volleyball":6,"curling":2,"viewer":8}[scope]; assert all(("profiles" not in i if scope=="viewer" else all(p["audio_mode"] in ("auto","source","silent","none") for p in i["profiles"])) for i in d["items"]); print(scope,"audio catalog OK")' "$scope"
done
trap - ERR
echo "Audio options installed. Existing profiles retain Source; new forms default to Auto."
echo "No media services restarted. Audio mode takes effect at the next relay start."
