#!/usr/bin/python3 -I
"""Root broker for eight fixed operator cameras, independent of admin destinations."""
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

sys.path.insert(0, "/usr/local/lib/arena76-destination")
import destination_admin as admin
from destinations import validate, read_config

ROOT = Path("/etc/arena76/operator-streams")
NAMES = {**{i: f"Volleyball {i}" for i in range(1,7)},
         **{i+6: f"Curling {i}" for i in range(1,3)}}
ROLES = {"volleyball": frozenset(range(1,7)), "curling": frozenset((7,8))}


def unit(slot):
    if type(slot) is not int or slot not in NAMES:
        raise admin.Rejected("Invalid camera")
    return f"arena-operator-stream@{slot}.service"


def selected_slots(value):
    if (not isinstance(value,list) or not 1<=len(value)<=8
            or any(type(i) is not int or i not in NAMES for i in value)
            or len(set(value))!=len(value)):
        raise admin.Rejected("Invalid camera selection")
    return sorted(value)


def configs():
    result={}
    for i in NAMES:
        path=ROOT/f"{i}.json"
        if path.exists() or path.is_symlink():
            admin.checked_file(path)
            conf=read_config(path)
            if conf["camera"]!=i or conf["name"]!=NAMES[i]:
                raise admin.Rejected("Invalid fixed camera configuration")
            result[i]=conf
    return result


def states(slots):
    if not slots:
        return {}
    output=admin.run("--no-pager","show","-p",
        "Id,ActiveState,SubState,UnitFileState,NRestarts,MainPID,InvocationID,Job",
        *[unit(i) for i in slots])
    result={}
    for block in output.split("\n\n"):
        fields=dict(line.split("=",1) for line in block.splitlines() if "=" in line)
        if fields.get("Id"):
            result[fields["Id"]]=fields
    return result


def save(slot,conf):
    fd,tmp=tempfile.mkstemp(prefix=".new-",dir=ROOT)
    try:
        with os.fdopen(fd,"w") as f:
            json.dump(conf,f,ensure_ascii=True)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp,ROOT/f"{slot}.json")
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def rates():
    try:
        r=subprocess.run(["/usr/bin/journalctl","--no-pager","-b","-u",
            "arena-operator-stream@*.service","--since","-35 seconds","-n","160","-o","json"],
            capture_output=True,text=True,timeout=3,check=False)
        if r.returncode:
            return {}
        samples={}
        for line in r.stdout.splitlines():
            row=json.loads(line)
            msg=row.get("MESSAGE","")
            m=re.fullmatch(r"Slot ([1-8]): RTMP out bytes=([0-9]+)",msg) if isinstance(msg,str) else None
            if not m or row.get("_SYSTEMD_UNIT")!=unit(int(m[1])):
                continue
            invocation=row.get("_SYSTEMD_INVOCATION_ID")
            if not isinstance(invocation,str):
                continue
            t=int(row["__MONOTONIC_TIMESTAMP"])/1e6
            samples.setdefault((int(m[1]),invocation),[]).append((t,int(m[2])))
        result={}
        for key,values in samples.items():
            values.sort()
            if len(values)>=2:
                (t1,b1),(t2,b2)=values[-2:]
                if t2>t1 and b2>=b1 and 0<=time.monotonic()-t2<25:
                    result[key]=round((b2-b1)*8/(t2-t1)/1e6,3)
        return result
    except (OSError,ValueError,KeyError,subprocess.SubprocessError):
        return {}


def dispatch(req):
    if not isinstance(req,dict):
        raise admin.Rejected("Invalid request")
    role=req.get("role")
    if not isinstance(role,str) or role not in ROLES:
        raise admin.Rejected("Unknown operator")
    allowed=ROLES[role]
    req={k:v for k,v in req.items() if k!="role"}
    op=req.get("op")
    if op=="list" and set(req)=={"op"}:
        current=configs()
        status=states(sorted(allowed))
        traffic=rates() if current else {}
        rows=[]
        for i in sorted(allowed):
            name=NAMES[i]
            info=status.get(unit(i),{})
            rows.append({"slot":i,"camera":i,"name":name,"configured":i in current,
                "editable":admin.quiet(info) and info.get("UnitFileState") in ("disabled","static"),
                "state":info.get("ActiveState","unknown"),
                "substate":info.get("SubState","unknown"),
                "bitrate":traffic.get((i,info.get("InvocationID"))) if info.get("ActiveState")=="active" else None,
                "restarts":int(info["NRestarts"]) if info.get("NRestarts","").isdigit() else None})
        return {"ok":True,"role":role,"items":rows}
    if op=="save" and set(req)=={"op","slot","url"}:
        i=req["slot"]
        name=unit(i)
        if i not in allowed:
            raise admin.Rejected("Camera not permitted")
        # Refuse changes while active, starting, stopping, or externally enabled.
        info=states([i]).get(name,{})
        if not admin.quiet(info) or info.get("UnitFileState") not in ("disabled","static"):
            raise admin.Rejected("Stop the camera stream before changing the URL")
        try:
            conf=validate({"name":NAMES[i],"camera":i,"url":req["url"]})
        except ValueError:
            raise admin.Rejected("Invalid RTMP/RTMPS publish URL") from None
        save(i,conf)
        return {"ok":True}
    if set(req)!={"op","slots"} or op not in ("start","stop"):
        raise admin.Rejected("Invalid operation")
    slots=selected_slots(req["slots"])
    if not set(slots).issubset(allowed):
        raise admin.Rejected("Camera not permitted")
    if op=="start":
        current=configs()
        if any(i not in current for i in slots):
            raise admin.Rejected("Save a publish URL for every selected camera first")
    admin.run("--no-block",op,*[unit(i) for i in slots])
    return {"ok":True}


def main():
    try:
        if os.geteuid()!=0 or len(sys.argv)!=1:
            raise admin.Rejected("Invalid invocation")
        s=ROOT.lstat()
        if not stat.S_ISDIR(s.st_mode) or s.st_uid!=0 or stat.S_IMODE(s.st_mode)!=0o700:
            raise admin.Rejected("Unsafe configuration directory")
        raw=sys.stdin.buffer.read(8193)
        if len(raw)>8192:
            raise admin.Rejected("Request too large")
        fd=os.open(ROOT/".lock",os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,"r+") as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            result=dispatch(json.loads(raw))
    except admin.Rejected as exc:
        result={"ok":False,"error":str(exc)}
    except Exception:
        result={"ok":False,"error":"Operation not confirmed; check state"}
    print(json.dumps(result,ensure_ascii=True))


if __name__=="__main__":
    main()
