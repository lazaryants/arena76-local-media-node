#!/usr/bin/python3 -I
"""Root broker: bounded JSON on stdin; only numbered destination files and units."""
import fcntl
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

# Isolated Python ignores PYTHONPATH and user site packages.
if __name__ == "__main__":
    sys.path.insert(0, "/usr/local/lib/arena76-destination")
from destinations import MAX_SLOTS, read_config, validate, public_config

ROOT = Path("/etc/arena76/destinations")
SYSTEMCTL = "/usr/bin/systemctl"
ACTIONS = ("start", "stop", "enable", "disable")


class Rejected(Exception):
    pass


def unit(slot):
    if type(slot) is not int or not 1 <= slot <= MAX_SLOTS:
        raise Rejected("Invalid slot")
    return f"arena-destination@{slot}.service"


def run(*args):
    result = subprocess.run([SYSTEMCTL, *args], capture_output=True, text=True,
                            timeout=6, check=False)
    if result.returncode != 0:
        raise Rejected("Systemd command not confirmed; check state")
    return result.stdout


def states(slots):
    if not slots:
        return {}
    output = run("--no-pager", "show",
                 "-p", "Id,ActiveState,SubState,UnitFileState,NRestarts,MainPID,InvocationID,Job",
                 *[unit(i) for i in slots])
    result = {}
    for block in output.split("\n\n"):
        fields = dict(line.split("=",1) for line in block.splitlines() if "=" in line)
        if "Id" in fields:
            result[fields["Id"]] = fields
    return result


def checked_file(path):
    s = path.lstat()
    if not stat.S_ISREG(s.st_mode) or s.st_uid != 0 or stat.S_IMODE(s.st_mode) != 0o600:
        raise Rejected("Unsafe configuration file")


def configs():
    result = {}
    for i in range(1, MAX_SLOTS+1):
        path = ROOT / f"{i}.json"
        if path.exists() or path.is_symlink():
            checked_file(path)
            result[i] = read_config(path)
    return result


def save(slot, config):
    fd, name = tempfile.mkstemp(prefix=".new-", dir=ROOT)
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(config, f, ensure_ascii=True)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(name, ROOT / f"{slot}.json")
    finally:
        if os.path.exists(name):
            os.unlink(name)


def quiet(info):
    return (info.get("ActiveState") in ("inactive","failed")
            and info.get("MainPID") == "0"
            and info.get("Job","") in ("","0"))


def rates():
    # Only exact worker-generated counter messages; never return journal text.
    try:
        r = subprocess.run(["/usr/bin/journalctl","--no-pager","-b","-u",
            "arena-destination@*.service","--since","-35 seconds","-n","256","-o","json"],
            capture_output=True,text=True,timeout=3,check=False)
        if r.returncode:
            return {}
        samples = {}
        for line in r.stdout.splitlines():
            row = json.loads(line)
            msg = row.get("MESSAGE","")
            m = re.fullmatch(r"Slot ([0-9]+): RTMP out bytes=([0-9]+)", msg) if isinstance(msg,str) else None
            if not m or row.get("_SYSTEMD_UNIT") != unit(int(m[1])):
                continue
            invocation = row.get("_SYSTEMD_INVOCATION_ID")
            if not isinstance(invocation,str):
                continue
            t = int(row["__MONOTONIC_TIMESTAMP"])/1e6
            samples.setdefault((int(m[1]),invocation),[]).append((t,int(m[2])))
        result = {}
        for key, values in samples.items():
            values.sort()
            if len(values)>=2:
                (t1,b1),(t2,b2)=values[-2:]
                if t2>t1 and b2>=b1 and 0<=time.monotonic()-t2<25:
                    result[key]=round((b2-b1)*8/(t2-t1)/1e6,3)
        return result
    except (OSError, ValueError, KeyError, Rejected, subprocess.SubprocessError):
        return {}


def dispatch(request):
    if not isinstance(request,dict) or not isinstance(request.get("op"),str):
        raise Rejected("Invalid request")
    op = request["op"]
    expected = {"list":{"op"}, "create":{"op","config"},
                "edit":{"op","slot","config"}, "delete":{"op","slot"},
                "action":{"op","slot","action"}}
    if op not in expected or set(request)!=expected[op]:
        raise Rejected("Invalid request fields")
    current = configs()
    if op == "list":
        status = states(current)
        traffic = rates() if current else {}
        rows = []
        for slot, config in current.items():
            info = status.get(unit(slot),{})
            rows.append({**public_config(config),"slot":slot,
                "state":info.get("ActiveState","unknown"),
                "substate":info.get("SubState","unknown"),
                "enabled":info.get("UnitFileState","unknown"),
                "restarts":int(info["NRestarts"]) if info.get("NRestarts","").isdigit() else None,
                "editable":quiet(info),
                "bitrate":traffic.get((slot,info.get("InvocationID"))) if info.get("ActiveState")=="active" else None})
        return {"ok":True,"items":rows}
    if op == "create":
        config = validate(request["config"])
        free = [i for i in range(1,MAX_SLOTS+1) if i not in current]
        status = states(free)
        slot = next((i for i in free if quiet(status.get(unit(i),{}))
                     and status[unit(i)].get("UnitFileState")=="disabled"),None)
        if slot is None:
            raise Rejected("No unused disabled slot")
        save(slot,config)
        return {"ok":True,"slot":slot}
    slot=request["slot"]
    name=unit(slot)
    if slot not in current:
        raise Rejected("Destination does not exist")
    if op == "action":
        action=request["action"]
        if not isinstance(action,str) or action not in ACTIONS:
            raise Rejected("Invalid action")
        options=["--no-block"] if action in ("start","stop") else []
        run(*options,action,name)
    else:
        info=states([slot]).get(name,{})
        if not quiet(info):
            raise Rejected("Stop the destination first")
        if op=="delete":
            if info.get("UnitFileState")!="disabled":
                raise Rejected("Disable autostart first")
            (ROOT/f"{slot}.json").unlink()
        else:
            config=request["config"]
            if not isinstance(config,dict) or set(config)!={"name","camera","url"}:
                raise Rejected("Invalid configuration")
            if config["url"]=="":
                config={**config,"url":current[slot]["url"]}
            save(slot,validate(config))
    return {"ok":True,"slot":slot}


def main():
    try:
        if len(sys.argv)!=1 or os.geteuid()!=0:
            raise Rejected("Invalid invocation")
        raw=sys.stdin.buffer.read(8193)
        if len(raw)>8192:
            raise Rejected("Request too large")
        request=json.loads(raw)
        s=ROOT.lstat()
        if not stat.S_ISDIR(s.st_mode) or s.st_uid!=0 or stat.S_IMODE(s.st_mode)!=0o700:
            raise Rejected("Unsafe configuration directory")
        fd=os.open(ROOT/".lock",os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,"r+") as lock:
            try:
                fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:
                raise Rejected("Busy; try again") from None
            result=dispatch(request)
        if request["op"]!="list":
            print("Destination operation: "+request["op"],file=sys.stderr)
    except Rejected as exc:
        result={"ok":False,"error":str(exc)}
    except (ValueError,TypeError,KeyError,RecursionError):
        result={"ok":False,"error":"Invalid destination configuration"}
    except (OSError,subprocess.SubprocessError):
        result={"ok":False,"error":"Destination operation not confirmed"}
    print(json.dumps(result,ensure_ascii=True))


if __name__=="__main__":
    main()
