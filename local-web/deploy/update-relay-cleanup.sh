#!/bin/bash
# Install only the shared relay worker; running processes remain untouched.
set -Eeuo pipefail
export SYSTEMD_PAGER=cat PAGER=cat
test "$(id -u)" = 0
SRC=$(cd -- "$(dirname -- "$0")/.." && pwd)
REPO=$(cd "$SRC/.." && pwd)
LIB=/usr/local/lib/arena76-destination
DEST="$LIB/destination_worker.py"
BASE=66cd57f25c310278486c763725672065ba9f10bb
test -f "$DEST" && test ! -L "$DEST"
if ! cmp -s "$SRC/destination_worker.py" "$DEST"; then
    if ! git -C "$REPO" show "$BASE:local-web/destination_worker.py" | cmp -s - "$DEST"; then
        echo "Unexpected installed version: $DEST. No changes made."
        exit 1
    fi
fi
echo "===== Lifecycle tests ====="
(cd "$SRC" && python3 -B -m unittest -v test_relay_lifecycle test_audio)
echo "===== GStreamer preflight (no network) ====="
timeout 20s python3 -B - "$SRC" <<'PY'
import sys
sys.path.insert(0,sys.argv[1])
import gi
gi.require_version("Gst","1.0")
from gi.repository import Gst,Gio
from destination_worker import run_pipeline,pipeline_description
Gst.init(None)
Gst.debug_set_active(False)
for mode in ("source","silent","none"):
    pipeline=Gst.parse_launch(pipeline_description(mode))
    run_pipeline(Gst,Gio,pipeline,6,"volleyball6-h264",
                 "rtmp://127.0.0.1:1935/check/not-used",mode,True)
    _,state,_=pipeline.get_state(0)
    assert state==Gst.State.NULL
    print(mode,"NULL verified")
PY
if cmp -s "$SRC/destination_worker.py" "$DEST"; then
    echo "Worker already installed. No services restarted."
    exit 0
fi
BACKUP=$(mktemp -d /root/arena76-relay-cleanup-XXXXXXXX)
cp -a "$DEST" "$BACKUP/"
echo "Backup: $BACKUP"
replace(){
    local src=$1 tmp
    tmp=$(mktemp "$LIB/.arena-relay-XXXXXXXX")
    install -o root -g root -m 0644 "$src" "$tmp"
    mv -fT "$tmp" "$DEST"
}
rollback(){
    local rc=$?
    trap - ERR
    set +e
    echo "Update failed; restoring previous worker."
    replace "$BACKUP/destination_worker.py"
    exit "$rc"
}
trap rollback ERR
replace "$SRC/destination_worker.py"
cmp "$SRC/destination_worker.py" "$DEST"
trap - ERR
echo "Relay lifecycle fix installed; takes effect on next relay start."
echo "No services restarted; stream settings unchanged."
