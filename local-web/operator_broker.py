#!/usr/bin/python3 -I
"""Restricted root broker for the operator portal. No arbitrary destinations."""
import fcntl
import hashlib
import hmac
import json
import os
import stat
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, "/usr/local/lib/arena76-destination")
import destination_admin as admin

POLICY = Path("/etc/arena76/operator-destinations.json")


def fingerprint(config):
    return hashlib.sha256(json.dumps(config, sort_keys=True, ensure_ascii=True,
                                     separators=(",", ":")).encode()).hexdigest()


def selected_slots(value):
    if (not isinstance(value, list) or not 1 <= len(value) <= 16
            or any(type(i) is not int or not 1 <= i <= 16 for i in value)
            or len(set(value)) != len(value)):
        raise admin.Rejected("Invalid selection")
    return sorted(value)


def read_policy():
    if not POLICY.exists():
        return {}
    admin.checked_file(POLICY)
    data = json.loads(POLICY.read_text())
    if not isinstance(data, dict):
        raise admin.Rejected("Invalid policy")
    return data


def approved(current, policy):
    return {slot: config for slot, config in current.items()
            if isinstance(policy.get(str(slot)), str)
            and hmac.compare_digest(policy[str(slot)], fingerprint(config))}


def dispatch(req):
    if not isinstance(req, dict):
        raise admin.Rejected("Invalid request")
    op = req.get("op")
    if op == "list" and set(req) == {"op"}:
        current = approved(admin.configs(), read_policy())
        states = admin.states(current)
        rates = admin.rates() if current else {}
        rows = []
        for slot, conf in current.items():
            info = states.get(admin.unit(slot), {})
            rows.append({"slot": slot, "name": conf["name"], "camera": conf["camera"],
                         "state": info.get("ActiveState", "unknown"),
                         "substate": info.get("SubState", "unknown"),
                         "bitrate": rates.get((slot, info.get("InvocationID")))
                             if info.get("ActiveState") == "active" else None,
                         "restarts": int(info["NRestarts"]) if info.get("NRestarts", "").isdigit() else None})
        return {"ok": True, "items": rows}
    if set(req) != {"op", "slots"} or op not in ("start", "stop"):
        raise admin.Rejected("Invalid operation")
    slots = selected_slots(req["slots"])
    current = approved(admin.configs(), read_policy())
    if any(slot not in current for slot in slots):
        raise admin.Rejected("Selection is not assigned or its configuration changed")
    # A single systemd request, with no --now/enable or other unit names.
    admin.run("--no-block", op, *[admin.unit(i) for i in slots])
    return {"ok": True}


def assign(slots):
    current = admin.configs()
    if any(i not in current for i in slots):
        raise admin.Rejected("A selected destination does not exist")
    data = {str(i): fingerprint(current[i]) for i in slots}
    fd, tmp = tempfile.mkstemp(prefix=".operator-", dir=POLICY.parent)
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, POLICY)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    print("Assigned slots:", " ".join(map(str, slots)))


def main():
    # sudoers authorizes this executable with NO arguments only.
    # --assign is reserved for a real root invocation by an administrator.
    try:
        if os.geteuid() != 0:
            raise admin.Rejected("Root required")
        s = admin.ROOT.lstat()
        if not stat.S_ISDIR(s.st_mode) or s.st_uid != 0 or stat.S_IMODE(s.st_mode) != 0o700:
            raise admin.Rejected("Unsafe configuration directory")
        fd = os.open(admin.ROOT / ".lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "r+") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if len(sys.argv) > 1:
                if sys.argv[1] != "--assign" or os.environ.get("SUDO_USER") == "arena-operator":
                    raise admin.Rejected("Invalid invocation")
                slots = selected_slots([int(i) for i in sys.argv[2:]]) if len(sys.argv) > 2 else []
                assign(slots)
                return
            raw = sys.stdin.buffer.read(4097)
            if len(raw) > 4096:
                raise admin.Rejected("Request too large")
            result = dispatch(json.loads(raw))
    except admin.Rejected as exc:
        result = {"ok": False, "error": str(exc)}
    except Exception:
        result = {"ok": False, "error": "Operation not confirmed; check state"}
    print(json.dumps(result, ensure_ascii=True))
    if len(sys.argv) > 1:
        sys.exit(1)


if __name__ == "__main__":
    main()
