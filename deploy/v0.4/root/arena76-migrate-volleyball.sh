#!/bin/bash
set -euo pipefail

export SYSTEMD_PAGER=cat
export SYSTEMD_COLORS=0

exec 9>/run/arena76-migration.lock
flock -n 9 || {
    echo "Migration already running"
    exit 1
}

path_ready() {
    curl --noproxy '*' -fsS --max-time 3 \
        'http://127.0.0.1:9997/v3/paths/list?itemsPerPage=100' |
    python3 -c '
import json, sys
name, codec = sys.argv[1:]
for p in json.load(sys.stdin)["items"]:
    if p["name"] == name:
        tracks = p.get("tracks") or []
        sys.exit(0 if p.get("ready")
                 and codec in tracks
                 and "MPEG-4 Audio" in tracks else 1)
sys.exit(1)
' "$1" "$2"
}

for i in 3 4 5 6; do

    echo
    echo "===== VOLLEYBALL $i ====="

    UNIT="arena-volleyball@$i.service"
    RELAY="arena-volleyball-vps@$i.service"
    UPLOAD="arena-preview-vps@$i.service"

    DIR="/etc/systemd/system/$UNIT.d"
    CONF="$DIR/90-local-publish.conf"

    EXPECTED='[Service]
ExecStart=
ExecStart=/usr/local/sbin/arena-volleyball-local-worker %i'

    CREATED=0

    if [ -e "$CONF" ]; then
        if [ "$(cat "$CONF")" != "$EXPECTED" ]; then
            echo "Unexpected override: $CONF"
            exit 1
        fi

        echo "Local override already exists"

    else
        if ! path_ready "volleyball$i" H265; then
            echo "Source unavailable; migration stopped"
            exit 1
        fi

        if path_ready "volleyball$i-h264" H264; then
            echo "Unexpected existing H264 publisher"
            exit 1
        fi

        for u in "$RELAY" "$UPLOAD"; do
            if systemctl is-active --quiet "$u" ||
               systemctl is-enabled --quiet "$u"; then
                echo "Unexpected external service: $u"
                exit 1
            fi
        done

        timeout 15s runuser -u arena-stream -- env \
            HOME=/var/lib/arena-stream \
            XDG_CACHE_HOME=/var/cache/arena-stream \
            XDG_CONFIG_HOME=/var/lib/arena-stream/config \
            /usr/local/sbin/arena-volleyball-local-worker \
            "$i" --check

        mkdir -p "$DIR"
        printf '%s\n' "$EXPECTED" > "$CONF"

        CREATED=1
    fi

    rollback() {
        if [ "$CREATED" -eq 1 ]; then
            echo "Rolling back camera $i"
            rm -f "$CONF"
            systemctl daemon-reload
            timeout 30s systemctl restart "$UNIT"
        fi
    }

    if [ "$CREATED" -eq 1 ] ||
       ! path_ready "volleyball$i-h264" H264 ||
       ! systemctl is-active --quiet "$UNIT"; then

        if ! path_ready "volleyball$i" H265; then
            rollback
            exit 1
        fi

        if ! systemctl daemon-reload ||
           ! timeout 30s systemctl restart "$UNIT"; then
            rollback
            exit 1
        fi
    else
        echo "Local H264 already running"
    fi

    READY=0

    for attempt in $(seq 1 30); do
        if path_ready "volleyball$i-h264" H264 &&
           systemctl is-active --quiet "$UNIT"; then
            READY=1
            break
        fi
        echo "Waiting for H264: $attempt/30"
        sleep 1
    done

    if [ "$READY" -ne 1 ]; then
        echo "Local H264 failed"
        rollback
        exit 1
    fi

    echo "Local H264 READY"

    for u in "$RELAY" "$UPLOAD"; do
        if ! timeout 30s systemctl enable --now "$u"; then
            echo "WARNING: external service failed: $u"
        fi
    done

    sleep 3

    for u in "$UNIT" "$RELAY" "$UPLOAD"; do
        echo "--- $u ---"
        systemctl --no-pager show "$u" \
            -p MainPID -p ActiveState \
            -p UnitFileState -p NRestarts
    done

    echo "Volleyball $i: local migration completed"

done

echo
echo "===== ALL VOLLEYBALL CAMERAS PROCESSED ====="
