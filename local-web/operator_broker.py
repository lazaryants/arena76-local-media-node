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
import uuid
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, "/usr/local/lib/arena76-destination")
import destination_admin as admin
from audit_events import parse_journal
from destinations import AUDIO_MODES, validate, read_config, public_config

ROOT = Path("/etc/arena76/operator-streams")
ENCODING = Path("/etc/arena76/encoding/bitrates.json")
NAMES = {**{i: f"Volleyball {i}" for i in range(1,7)},
         **{i+6: f"Curling {i}" for i in range(1,3)}}
ROLES = {"volleyball": frozenset(range(1,7)), "curling": frozenset((7,8)), "admin": frozenset(range(1,9)), "viewer": frozenset(range(1,9))}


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
        "Id,ActiveState,SubState,UnitFileState,NRestarts,MainPID,InvocationID,Job,Result",
        *[unit(i) for i in slots])
    result={}
    for block in output.split("\n\n"):
        fields=dict(line.split("=",1) for line in block.splitlines() if "=" in line)
        if fields.get("Id"):
            result[fields["Id"]]=fields
    return result


def atomic_write(path,conf):
    fd,tmp=tempfile.mkstemp(prefix=".new-",dir=ROOT)
    try:
        with os.fdopen(fd,"w") as f:
            json.dump(conf,f,ensure_ascii=True)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def save(slot,conf):
    atomic_write(ROOT/f"{slot}.json",conf)


MAX_PROFILES=16
PROFILE_OPS={"profile_add":{"op","slot","name","url"},
             "profile_edit":{"op","slot","id","name","url"},
             "profile_select":{"op","slot","id"},
             "profile_delete":{"op","slot","id"},
             "profile_read":{"op","slot","id"}}


def profile_path(slot):
    return ROOT/f"profiles-{slot}.json"


def profiles(slot,current):
    path=profile_path(slot)
    items=[]
    if path.exists() or path.is_symlink():
        admin.checked_file(path)
        with path.open("rb") as source:
            raw=source.read(131073)
        if len(raw)>131072:
            raise admin.Rejected("Saved destinations too large")
        data=json.loads(raw)
        if not isinstance(data,list) or len(data)>MAX_PROFILES:
            raise admin.Rejected("Invalid saved destinations")
        for item in data:
            if (not isinstance(item,dict) or set(item) not in ({"id","name","url"},{"id","name","url","audio_mode"})
                    or not isinstance(item["id"],str)
                    or not re.fullmatch(r"[0-9a-f]{32}",item["id"])):
                raise admin.Rejected("Invalid saved destination")
            conf=validate({"camera":slot,"name":item["name"],"url":item["url"],
                           "audio_mode":item.get("audio_mode","source")})
            items.append({"id":item["id"],"name":conf["name"],"url":conf["url"],"audio_mode":conf["audio_mode"]})
        if len({i["id"] for i in items})!=len(items) or len({i["url"] for i in items})!=len(items):
            raise admin.Rejected("Duplicate saved destination")
    selected=None
    if current:
        selected=next((i["id"] for i in items if i["url"]==current["url"]),None)
        if selected is None:
            selected="current"
            items.append({"id":selected,"name":"Сохранённая ссылка","url":current["url"],"audio_mode":current.get("audio_mode","source")})
    if current and selected is not None:
        next(i for i in items if i["id"]==selected)["audio_mode"]=current.get("audio_mode","source")
    return items,selected


def write_profiles(slot,items):
    if len(items)>MAX_PROFILES:
        raise admin.Rejected("Too many saved destinations")
    data=[{**i,"id":uuid.uuid4().hex if i["id"]=="current" else i["id"]} for i in items]
    atomic_write(profile_path(slot),data)


def profile_action(req,allowed):
    op=req["op"]
    fields=PROFILE_OPS[op]
    if set(req)!=fields and not (op in ("profile_add","profile_edit") and set(req)==fields|{"audio_mode"}):
        raise admin.Rejected("Invalid destination operation")
    slot=req["slot"]
    service=unit(slot)
    if slot not in allowed:
        raise admin.Rejected("Camera not permitted")
    if op=="profile_read":
        items,_=profiles(slot,configs().get(slot))
        item=next((i for i in items if i["id"]==req["id"]),None)
        if item is None:
            raise admin.Rejected("Saved destination no longer exists")
        return {"ok":True,"profile":item}
    info=states([slot]).get(service,{})
    if not admin.quiet(info) or info.get("UnitFileState") not in ("disabled","static"):
        raise admin.Rejected("Stop the camera stream before changing destinations")
    current=configs().get(slot)
    items,selected=profiles(slot,current)
    ident=req.get("id")
    item=next((i for i in items if i["id"]==ident),None)
    if op!="profile_add" and item is None:
        raise admin.Rejected("Saved destination no longer exists")
    if op in ("profile_add","profile_edit"):
        value=req["url"]
        if op=="profile_edit" and value=="":
            value=item["url"]
        try:
            conf=validate({"camera":slot,"name":req["name"],"url":value,
                           "audio_mode":req.get("audio_mode",item.get("audio_mode","source") if item else "source")})
        except ValueError:
            raise admin.Rejected("Invalid destination name or RTMP/RTMPS URL") from None
        if any(i is not item and i["url"]==conf["url"] for i in items):
            raise admin.Rejected("This URL is already saved")
        if op=="profile_add":
            if len(items)>=MAX_PROFILES:
                raise admin.Rejected("Too many saved destinations")
            items.append({"id":uuid.uuid4().hex,"name":conf["name"],"url":conf["url"],"audio_mode":conf["audio_mode"]})
            write_profiles(slot,items)
            if current is None:
                save(slot,{"camera":slot,"name":NAMES[slot],"url":conf["url"],"audio_mode":conf["audio_mode"]})
        else:
            item.update(name=conf["name"],url=conf["url"],audio_mode=conf["audio_mode"])
            write_profiles(slot,items)
            if ident==selected:
                save(slot,{"camera":slot,"name":NAMES[slot],"url":conf["url"],"audio_mode":conf["audio_mode"]})
    elif op=="profile_select":
        write_profiles(slot,items)
        save(slot,{"camera":slot,"name":NAMES[slot],"url":item["url"],"audio_mode":item["audio_mode"]})
    else:
        write_profiles(slot,[i for i in items if i is not item])
        if ident==selected:
            (ROOT/f"{slot}.json").unlink()
    return {"ok":True}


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


def remote_unit(target, slot):
    unit(slot)
    if target == "jpeg":
        return f"arena-preview-vps@{slot}.service"
    if target == "relay":
        return f"arena-volleyball-vps@{slot}.service" if slot <= 6 else f"arena-curling-vps@{slot-6}.service"
    raise admin.Rejected("Invalid remote target")


def remote_list():
    units = [remote_unit(target,i) for i in NAMES for target in ("relay","jpeg")]
    output = admin.run("--no-pager","show","-p","Id,ActiveState,SubState,UnitFileState,NRestarts",*units)
    info = {}
    for block in output.split("\n\n"):
        fields = dict(line.split("=",1) for line in block.splitlines() if "=" in line)
        if fields.get("Id"):
            info[fields["Id"]] = fields
    def status(target,i):
        row=info.get(remote_unit(target,i),{})
        return {"state":row.get("ActiveState","unknown"),"substate":row.get("SubState","unknown"),
                "enabled":row.get("UnitFileState","unknown"),
                "restarts":int(row["NRestarts"]) if row.get("NRestarts","").isdigit() else None}
    return {"ok":True,"items":[{"camera":i,"name":NAMES[i],"relay":status("relay",i),
                                "jpeg":status("jpeg",i)} for i in NAMES]}


def remote_action(req):
    if set(req)!={"op","target","slots","action"}:
        raise admin.Rejected("Invalid remote request")
    slots=selected_slots(req["slots"])
    target,action=req["target"],req["action"]
    if target not in ("relay","jpeg") or action not in ("start","stop","enable","disable"):
        raise admin.Rejected("Invalid remote operation")
    if action in ("enable","disable") and len(slots)!=1:
        raise admin.Rejected("Autostart is individual")
    opts=["--no-block"] if action in ("start","stop") else []
    admin.run(*opts,action,*[remote_unit(target,i) for i in slots])
    return {"ok":True}


def viewer_list():
    # No destination config files are read for the observer.
    units=[u for i in NAMES for u in (unit(i),remote_unit("relay",i))]
    output=admin.run("--no-pager","show","-p","Id,ActiveState,SubState,InvocationID",*units)
    info={}
    for block in output.split("\n\n"):
        fields=dict(line.split("=",1) for line in block.splitlines() if "=" in line)
        if fields.get("Id"):
            info[fields["Id"]]=fields
    traffic=rates()
    rows=[]
    for i,name in NAMES.items():
        direct=info.get(unit(i),{})
        remote=info.get(remote_unit("relay",i),{})
        rows.append({"slot":i,"camera":i,"name":name,
                     "state":direct.get("ActiveState","unknown"),"substate":direct.get("SubState","unknown"),
                     "bitrate":traffic.get((i,direct.get("InvocationID"))) if direct.get("ActiveState")=="active" else None,
                     "remote_state":remote.get("ActiveState","unknown"),"remote_substate":remote.get("SubState","unknown")})
    return {"ok":True,"role":"viewer","items":rows}


# Only fixed diagnostic codes and numeric counters are returned. Never raw logs.
DIAGNOSTIC_MESSAGES={
    "Pipeline startup failed":"startup_failed",
    "GStreamer pipeline error (details withheld)":"pipeline_error",
    "GStreamer pipeline error: source":"source_error",
    "GStreamer pipeline error: output":"output_error",
    "GStreamer pipeline error: mux":"mux_error",
    "GStreamer pipeline error: pipeline":"pipeline_error",
    "Unexpected EOS":"unexpected_eos",
    "RTMP send-progress timeout":"send_timeout",
    "Local source unavailable":"audio_source_unavailable",
    "Local track metadata unavailable":"audio_metadata_unavailable",
    "Local video unavailable":"audio_source_unavailable",
    "Source AAC unavailable":"audio_missing",
}

def diagnostic_events(raw,slot):
    events=[]
    for line in raw.splitlines():
        try:
            row=json.loads(line)
            if row.get("_SYSTEMD_UNIT")!=unit(slot):
                continue
            message=row.get("MESSAGE")
            if not isinstance(message,str):
                continue
            code=DIAGNOSTIC_MESSAGES.get(message)
            if not code and message==f"Slot {slot}: starting relay from "+(
                f"volleyball{slot}" if slot<=6 else f"curling{slot-6}")+"-h264":
                code="starting"
            audio=re.fullmatch(r"Slot ([1-8]): audio mode=(source|silent|none)",message)
            if audio and int(audio[1])==slot:
                code="audio_"+audio[2]
            m=re.fullmatch(r"Slot ([1-8]): RTMP out bytes=([0-9]{1,20})",message)
            if m and int(m[1])==slot:
                code="bytes_sent"
            if re.fullmatch(r"Relay failure: [A-Za-z_][A-Za-z0-9_]{0,80}",message):
                code="worker_failure"
            if not code:
                continue
            timestamp=int(row["__REALTIME_TIMESTAMP"])//1000000
            if not 0<timestamp<4102444800:
                continue
            event={"time":timestamp,"code":code}
            if code=="bytes_sent":
                event["bytes"]=int(m[2])
            events.append(event)
        except (ValueError,KeyError,TypeError,AttributeError):
            continue
    return events[-20:]


def diagnostics(slot,allowed):
    service=unit(slot)
    if slot not in allowed:
        raise admin.Rejected("Camera not permitted")
    info=states([slot]).get(service,{})
    journal_available=False
    events=[]
    try:
        result=subprocess.run(["/usr/bin/journalctl","--no-pager","-b","-u",service,
            "--since","-30 minutes","-n","250","-o","json"],capture_output=True,text=True,timeout=3,check=False)
        if result.returncode==0:
            journal_available=True
            events=diagnostic_events(result.stdout,slot)
    except (OSError,ValueError,subprocess.SubprocessError):
        pass
    return {"ok":True,"state":info.get("ActiveState","unknown"),
            "substate":info.get("SubState","unknown"),
            "result":info.get("Result","unknown"),
            "restarts":int(info["NRestarts"]) if info.get("NRestarts","").isdigit() else None,
            "journal_available":journal_available,"events":events}


def encoder_unit(slot):
    unit(slot)
    return f"arena-volleyball@{slot}.service" if slot<=6 else f"arena-curling@{slot-6}.service"


def valid_bitrate(value):
    return type(value) is int and 2500<=value<=8000 and value%500==0


def read_bitrates():
    try:
        data=json.loads(ENCODING.read_text(encoding="utf-8"))
        if set(data)!=set(map(str,NAMES)) or not all(valid_bitrate(v) for v in data.values()):
            raise ValueError
        return data
    except (OSError,ValueError,TypeError):
        raise admin.Rejected("Invalid encoder configuration") from None


def save_bitrates(data):
    fd,tmp=tempfile.mkstemp(prefix=".bitrates-",dir=ENCODING.parent)
    try:
        with os.fdopen(fd,"w") as out:
            json.dump(data,out)
            out.write("\n")
            out.flush()
            os.fsync(out.fileno())
            os.fchmod(out.fileno(),0o644)
        os.replace(tmp,ENCODING)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def encoder_states():
    units=[encoder_unit(i) for i in NAMES]
    output=admin.run("--no-pager","show","-p","Id,ActiveState,SubState,InvocationID,Job",*units)
    result={}
    for block in output.split("\n\n"):
        fields=dict(line.split("=",1) for line in block.splitlines() if "=" in line)
        if fields.get("Id") in units:
            result[fields["Id"]]=fields
    return result


def applied_bitrates(info):
    # Match only startup markers from the currently running invocation.
    result={}
    try:
        r=subprocess.run(["/usr/bin/journalctl","--no-pager","-b","-u","arena-volleyball@*.service",
                          "-u","arena-curling@*.service","--grep","^Arena76 encoder camera=","-n","100","-o","json"],
                         capture_output=True,text=True,timeout=3,check=False)
        if r.returncode:
            return result
        for line in r.stdout.splitlines():
            row=json.loads(line)
            msg=row.get("MESSAGE")
            m=re.fullmatch(r"Arena76 encoder camera=([1-8]) bitrate=([0-9]{4}) kbps",msg) if isinstance(msg,str) else None
            if not m:
                continue
            i,value=int(m[1]),int(m[2])
            name=encoder_unit(i)
            state=info.get(name,{})
            invocation=state.get("InvocationID")
            if (state.get("ActiveState")=="active" and invocation and invocation.strip("0")
                    and row.get("_SYSTEMD_UNIT")==name and row.get("_SYSTEMD_INVOCATION_ID")==invocation
                    and valid_bitrate(value)):
                result[i]=value
    except (OSError,ValueError,TypeError,subprocess.SubprocessError):
        pass
    return result


def encoder_can_apply(info):
    # systemctl show suppresses empty properties unless --all is used.
    # A unit with no job may therefore have no Job key, an empty one, or 0.
    return (info.get("ActiveState")=="active"
            and info.get("SubState")=="running"
            and info.get("Job","") in ("","0"))


def encoding_action(req,role):
    if role!="admin":
        raise admin.Rejected("Administrator required")
    op=req["op"]
    if op=="encoding_list" and set(req)=={"op"}:
        configured=read_bitrates()
        info=encoder_states()
        applied=applied_bitrates(info)
        return {"ok":True,"items":[{"camera":i,"name":name,"bitrate":configured[str(i)],
                "applied":applied.get(i),"state":info.get(encoder_unit(i),{}).get("ActiveState","unknown"),
                "substate":info.get(encoder_unit(i),{}).get("SubState","unknown"),
                "can_apply":encoder_can_apply(info.get(encoder_unit(i),{}))}
                for i,name in NAMES.items()]}
    if op=="encoding_save" and set(req)=={"op","slots","bitrate"}:
        slots=selected_slots(req["slots"])
        if not valid_bitrate(req["bitrate"]):
            raise admin.Rejected("Bitrate must be 2500–8000 kbps in steps of 500")
        data=read_bitrates()
        for i in slots:
            data[str(i)]=req["bitrate"]
        save_bitrates(data)
        return {"ok":True}
    if op=="encoding_apply" and set(req)=={"op","slot","confirm"} and req["confirm"] is True:
        name=encoder_unit(req["slot"])
        read_bitrates()
        info=encoder_states().get(name,{})
        if not encoder_can_apply(info):
            if info.get("ActiveState")!="active" or info.get("SubState")!="running":
                raise admin.Rejected("Encoder is not running")
            raise admin.Rejected("Encoder has a pending systemd job")
        # Never replace a conflicting job queued between the check and request.
        # Only one fixed unit per explicit confirmation; never start a stopped encoder.
        admin.run("--no-block","--job-mode=fail","try-restart",name)
        return {"ok":True}
    raise admin.Rejected("Invalid encoding operation")


def audit_list():
    try:
        result=subprocess.run(["/usr/bin/journalctl","--no-pager","-u","arena76-portal-auth.service",
            "-u","arena76-operator.service","--since","-7 days","--grep","^ARENA76_AUDIT ",
            "-n","500","-o","json"],capture_output=True,text=True,timeout=5,check=False)
        if result.returncode==0 or (result.returncode==1 and not result.stdout.strip() and not result.stderr.strip()):
            return {"ok":True,"events":parse_journal(result.stdout),"days":7,"limit":500}
    except (OSError,ValueError,subprocess.SubprocessError):
        pass
    return {"ok":False,"error":"Audit journal unavailable"}


def dispatch(req):
    if not isinstance(req,dict):
        raise admin.Rejected("Invalid request")
    role=req.get("role")
    if not isinstance(role,str) or role not in ROLES:
        raise admin.Rejected("Unknown operator")
    allowed=ROLES[role]
    req={k:v for k,v in req.items() if k!="role"}
    op=req.get("op")
    if op=="audit_list" and set(req)=={"op"}:
        if role!="admin":
            raise admin.Rejected("Administrator required")
        return audit_list()
    if op in ("encoding_list","encoding_save","encoding_apply"):
        return encoding_action(req,role)
    if role=="viewer":
        if req=={"op":"list"}:
            return viewer_list()
        raise admin.Rejected("Read-only observer")
    if op in ("remote_list","remote_action"):
        if role!="admin":
            raise admin.Rejected("Administrator required")
        if op=="remote_list" and set(req)=={"op"}:
            return remote_list()
        if op=="remote_action":
            return remote_action(req)
        raise admin.Rejected("Invalid remote request")
    if op=="list" and set(req)=={"op"}:
        current=configs()
        status=states(sorted(allowed))
        traffic=rates() if current else {}
        rows=[]
        for i in sorted(allowed):
            name=NAMES[i]
            info=status.get(unit(i),{})
            saved,selected=profiles(i,current.get(i))
            rows.append({"slot":i,"camera":i,"name":name,"configured":i in current,
                "profiles":[{"id":p["id"],"name":p["name"],"audio_mode":p["audio_mode"],"host":public_config({"camera":i,"name":p["name"],"url":p["url"]})["host"]} for p in saved],
                "selected_profile":selected,
                "editable":admin.quiet(info) and info.get("UnitFileState") in ("disabled","static"),
                "state":info.get("ActiveState","unknown"),
                "substate":info.get("SubState","unknown"),
                "bitrate":traffic.get((i,info.get("InvocationID"))) if info.get("ActiveState")=="active" else None,
                "restarts":int(info["NRestarts"]) if info.get("NRestarts","").isdigit() else None})
        return {"ok":True,"role":role,"items":rows}
    if op=="diagnostics" and set(req)=={"op","slot"}:
        return diagnostics(req["slot"],allowed)
    if isinstance(op,str) and op in PROFILE_OPS:
        return profile_action(req,allowed)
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
        current=configs().get(i)
        if current and current["url"]!=conf["url"]:
            items,_=profiles(i,current)
            if len(items)>=MAX_PROFILES and not any(p["url"]==conf["url"] for p in items):
                raise admin.Rejected("Too many saved destinations")
            write_profiles(i,items)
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


def acquire_request_lock(lock, req, timeout=1.5):
    # Status and explicit URL reads do not mutate any configuration or unit.
    # They can run concurrently, but must not overlap a configuration change.
    read_only=isinstance(req,dict) and req.get("op") in ("list","remote_list","profile_read","diagnostics","encoding_list","audit_list")
    mode=fcntl.LOCK_SH if read_only else fcntl.LOCK_EX
    deadline=time.monotonic()+timeout
    while True:
        try:
            fcntl.flock(lock,mode|fcntl.LOCK_NB)
            return
        except BlockingIOError:
            remaining=deadline-time.monotonic()
            if remaining<=0:
                raise admin.Rejected("Control busy; retry") from None
            time.sleep(min(0.05,remaining))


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
        req=json.loads(raw)
        fd=os.open(ROOT/".lock",os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,"r+") as lock:
            acquire_request_lock(lock,req)
            result=dispatch(req)
    except admin.Rejected as exc:
        result={"ok":False,"error":str(exc)}
    except Exception:
        result={"ok":False,"error":"Operation not confirmed; check state"}
    print(json.dumps(result,ensure_ascii=True))


if __name__=="__main__":
    main()
