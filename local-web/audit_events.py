"""Bounded, structured audit records. No raw requests, URLs, passwords or errors."""
import json
import re

PREFIX = "ARENA76_AUDIT "
SCOPES = ("admin","volleyball","curling","viewer","anonymous")
AUTH_ACTIONS = ("login","logout","users_update")
CONTROL_ACTIONS = ("save","profile_add","profile_edit","profile_select","profile_delete",
                   "start","stop","remote_action","encoding_save","encoding_apply")
AUTH_UNIT = "arena76-portal-auth.service"
CONTROL_UNIT = "arena76-operator.service"


def validate_event(event, unit):
    if not isinstance(event,dict):
        return None
    action,scope,actor,status=(event.get(k) for k in ("action","scope","actor","status"))
    if scope not in SCOPES or not isinstance(actor,str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}",actor):
        return None
    if status not in ("accepted","rejected","unknown"):
        return None
    if unit==AUTH_UNIT and action in AUTH_ACTIONS:
        if action=="login" and scope=="anonymous":
            if actor!="anonymous" or status!="rejected":
                return None
        elif scope=="anonymous":
            return None
    elif unit==CONTROL_UNIT and action in CONTROL_ACTIONS and scope in ("admin","volleyball","curling"):
        pass
    else:
        return None
    result={"action":action,"scope":scope,"actor":actor,"status":status}
    if action in CONTROL_ACTIONS:
        slots=event.get("slots")
        if (not isinstance(slots,list) or not 1<=len(slots)<=8
                or any(type(i) is not int or not 1<=i<=8 for i in slots)
                or len(set(slots))!=len(slots)):
            return None
        result["slots"]=sorted(slots)
    if action=="remote_action":
        if event.get("target") not in ("relay","jpeg") or event.get("command") not in ("start","stop","enable","disable"):
            return None
        result.update(target=event["target"],command=event["command"])
    if action=="encoding_save":
        value=event.get("bitrate")
        if type(value) is not int or not 2500<=value<=8000 or value%500:
            return None
        result["bitrate"]=value
    if action in ("profile_add","profile_edit") and event.get("audio_mode") in ("auto","source","silent","none"):
        result["audio_mode"]=event["audio_mode"]
    if action=="users_update":
        target=event.get("target_scope")
        if target not in ("admin","volleyball","curling"):
            return None
        if type(event.get("login_changed")) is not bool or type(event.get("password_changed")) is not bool:
            return None
        result.update(target_scope=target,login_changed=event["login_changed"],password_changed=event["password_changed"])
    return result


def emit(unit,action,scope,actor,status,**fields):
    # Logging failure must not turn a completed control operation into a retry.
    try:
        event=validate_event({"action":action,"scope":scope,"actor":actor,"status":status,**fields},unit)
        if event is not None:
            print(PREFIX+json.dumps(event,ensure_ascii=True,separators=(",",":")),flush=True)
    except (OSError,ValueError,TypeError):
        pass


def control_event(req,scope,actor,result):
    op=req.get("op")
    if op not in CONTROL_ACTIONS:
        return
    status="accepted" if result.get("ok") is True else "unknown" if result.get("error") in (
        "Control unavailable; check status before retrying","Operation not confirmed; check state",
        "Systemd command not confirmed; check state") else "rejected"
    fields={"slots":[req["slot"]] if "slot" in req else req["slots"]}
    if op=="remote_action":
        fields.update(target=req["target"],command=req["action"])
    if op=="encoding_save":
        fields["bitrate"]=req["bitrate"]
    if "audio_mode" in req:
        fields["audio_mode"]=req["audio_mode"]
    emit(CONTROL_UNIT,op,scope,actor,status,**fields)


def parse_journal(raw):
    result=[]
    for line in raw.splitlines():
        try:
            entry=json.loads(line)
            message=entry.get("MESSAGE")
            if not isinstance(message,str) or not message.startswith(PREFIX) or len(message)>2048:
                continue
            event=validate_event(json.loads(message[len(PREFIX):]),entry.get("_SYSTEMD_UNIT"))
            timestamp=int(entry["__REALTIME_TIMESTAMP"])//1000000
            if event is not None and 0<timestamp<4102444800:
                result.append({"time":timestamp,**event})
        except (ValueError,TypeError,KeyError,AttributeError,RecursionError):
            continue
    return result[-500:][::-1]
