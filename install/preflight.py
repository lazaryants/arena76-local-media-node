#!/usr/bin/env python3
"""Read-only deployment planning. Never writes system configuration or starts services."""
import argparse
import importlib.util
import ipaddress
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

EXPECTED = {**{i:("volleyball",f"volleyball{i}") for i in range(1,7)},
            **{i+6:("curling",f"curling{i}") for i in range(1,3)}}
PROFILE_KEYS={"schema_version","site_name","hostname","lan_ip","lan_cidr","network_interface","cameras"}
CAMERA_KEYS={"id","name","group","path","bitrate_kbps"}

def validate_profile(data):
    if not isinstance(data,dict) or set(data)!=PROFILE_KEYS or type(data["schema_version"]) is not int or data["schema_version"]!=1:
        raise ValueError("Invalid profile schema")
    for key in ("site_name","hostname","lan_ip","lan_cidr","network_interface"):
        if not isinstance(data[key],str) or not data[key] or len(data[key])>253 or any(ord(c)<32 for c in data[key]):
            raise ValueError("Invalid site field: "+key)
    host=data["hostname"]
    if len(host)>253 or not all(re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?",p) for p in host.split(".")):
        raise ValueError("Invalid DNS hostname")
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,15}",data["network_interface"]):
        raise ValueError("Invalid network interface")
    ip=ipaddress.IPv4Address(data["lan_ip"])
    lan=ipaddress.IPv4Network(data["lan_cidr"],strict=True)
    if (ip not in lan or ip in (lan.network_address,lan.broadcast_address)
            or lan.prefixlen<16 or ip.is_loopback or ip.is_multicast or ip.is_unspecified):
        raise ValueError("Invalid LAN IP or subnet")
    cameras=data["cameras"]
    if not isinstance(cameras,list) or not 1<=len(cameras)<=16:
        raise ValueError("Use 1–16 cameras in the site profile")
    ids=set();paths=set()
    for camera in cameras:
        if not isinstance(camera,dict) or set(camera)!=CAMERA_KEYS:
            raise ValueError("Invalid camera schema")
        ident=camera["id"];name=camera["name"];group=camera["group"];path=camera["path"];rate=camera["bitrate_kbps"]
        if type(ident) is not int or not 1<=ident<=16 or ident in ids:
            raise ValueError("Invalid or duplicate camera ID")
        if not isinstance(name,str) or not 1<=len(name)<=64 or any(ord(c)<32 for c in name):
            raise ValueError("Invalid camera name")
        if not isinstance(group,str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,31}",group):
            raise ValueError("Invalid camera group")
        if not isinstance(path,str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,31}",path) or path.endswith("-h264") or path in paths:
            raise ValueError("Invalid or duplicate MediaMTX path")
        if type(rate) is not int or not 2500<=rate<=8000 or rate%500:
            raise ValueError("Invalid bitrate")
        ids.add(ident);paths.add(path)
    return data

def load_profile(path):
    with Path(path).open("rb") as f:
        raw=f.read(65537)
    if len(raw)>65536:
        raise ValueError("Profile too large")
    return validate_profile(json.loads(raw))

def topology_supported(profile):
    return {c["id"]:(c["group"],c["path"]) for c in profile["cameras"]}==EXPECTED

def deployment_plan(profile):
    return {
        "site":profile["site_name"],
        "https":"https://"+profile["hostname"],
        "lan_ip":profile["lan_ip"],
        "lan_cidr":profile["lan_cidr"],
        "interface":profile["network_interface"],
        "cameras":len(profile["cameras"]),
        "paths":[p for c in profile["cameras"] for p in (c["path"],c["path"]+"-h264")],
        "video_mbps_one_destination":sum(c["bitrate_kbps"] for c in profile["cameras"])/1000,
        "current_topology_compatible":topology_supported(profile),
        "installer_ready":False,
        "notes":["Profile is a design/preflight input only. Current runtime still contains fixed topology and site addresses.",
                 "Camera URLs, stream keys, passwords and TLS private keys belong in separate protected configuration.",
                 "No media or network changes are made."]
    }

def command(args):
    try:
        return subprocess.run(args,capture_output=True,text=True,timeout=8,check=False)
    except (OSError,subprocess.SubprocessError):
        return None

def check_host(profile):
    checks=[]
    def add(name,ok):
        checks.append({"check":name,"ok":bool(ok)})
    try:
        os_release=dict(line.split("=",1) for line in Path("/etc/os-release").read_text().splitlines() if "=" in line)
        add("Ubuntu/Kubuntu 26.04",os_release.get("ID","").strip('"')=="ubuntu" and os_release.get("VERSION_ID","").strip('"')=="26.04")
    except OSError:
        add("Ubuntu/Kubuntu 26.04",False)
    for name in ("nginx","openssl","sudo","gunicorn","gst-inspect-1.0","gst-launch-1.0","nvidia-smi","ip","ss","systemctl"):
        add(name+" installed",shutil.which(name))
    add("MediaMTX binary",Path("/usr/local/bin/mediamtx").is_file())
    for module in ("flask","werkzeug","gi"):
        add("Python "+module,importlib.util.find_spec(module) is not None)
    result=command(["nvidia-smi","-L"])
    add("NVIDIA driver responds",result is not None and result.returncode==0)
    for plugin in ("nvh265dec","nvh264enc","rtspclientsink","rtspsrc","rtpmp4gdepay","aacparse","avenc_aac","flvmux","rtmp2sink","jpegenc","h264parse"):
        result=command(["gst-inspect-1.0",plugin])
        add("GStreamer "+plugin,result is not None and result.returncode==0)
    result=command(["ip","-j","addr","show","dev",profile["network_interface"]])
    try:
        found=any(a.get("local")==profile["lan_ip"] and a.get("prefixlen")==ipaddress.IPv4Network(profile["lan_cidr"]).prefixlen
                  for iface in json.loads(result.stdout) for a in iface.get("addr_info",[]))
    except (AttributeError,TypeError,ValueError):
        found=False
    add("Configured LAN interface and IP",found)
    result=command(["ss","-H","-ltn"])
    occupied=set()
    if result is not None and result.returncode==0:
        for line in result.stdout.splitlines():
            cols=line.split()
            if len(cols)>3:
                port=cols[3].rsplit(":",1)[-1]
                if port.isdecimal():
                    occupied.add(int(port))
        for port in (80,443,8443,1935,8554,8888,8088,8089,9997,9998):
            add(f"Fresh-host TCP port {port} free",port not in occupied)
    else:
        add("TCP listeners readable",False)
    for path in ("/etc/arena76","/usr/local/lib/arena76-destination","/usr/local/lib/arena76-portal-auth",
                 "/var/lib/arena76-portal-auth","/etc/nginx/sites-enabled/arena76-operator"):
        p=Path(path)
        add("No existing installation: "+path,not p.exists() and not p.is_symlink())
    add("Current runtime topology compatible",topology_supported(profile))
    return checks

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile",type=Path)
    parser.add_argument("--check-host",action="store_true",help="Inspect intended fresh host; do not install packages or services")
    args=parser.parse_args()
    try:
        profile=load_profile(args.profile)
    except (OSError,ValueError,TypeError) as exc:
        # Do not print contents of potentially malformed private files.
        print("Invalid or unreadable site profile",file=sys.stderr)
        return 2
    result=deployment_plan(profile)
    if args.check_host:
        result["checks"]=check_host(profile)
    print(json.dumps(result,ensure_ascii=False,indent=2))
    return 1 if args.check_host and not all(c["ok"] for c in result["checks"]) else 0

if __name__=="__main__":
    sys.exit(main())
