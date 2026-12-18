#!/usr/bin/env python3
"""Independent RTMP/RTMPS relay. Copy video; optionally synthesize AAC audio."""
import json
import os
import re
from urllib.request import build_opener, ProxyHandler
import socket
import sys
import time
from pathlib import Path

from destinations import AUDIO_MODES, CAMERAS, MAX_SLOTS, read_config

PIPELINE = """
    rtspsrc name=src protocols=tcp latency=500 tcp-timeout=10000000
    flvmux name=mux streamable=true ! rtmp2sink name=output timeout=10
    src. ! application/x-rtp,media=video,encoding-name=H264
        ! queue ! rtph264depay ! h264parse config-interval=-1 ! queue ! mux.
"""
SOURCE_AUDIO = """
    src. ! application/x-rtp,media=audio,encoding-name=MPEG4-GENERIC
        ! queue ! rtpmp4gdepay ! aacparse ! queue ! mux.
"""
SILENT_AUDIO = """
    audiotestsrc name=silence is-live=true wave=silence
        ! audio/x-raw,rate=48000,channels=2
        ! audioconvert ! audioresample
        ! avenc_aac bitrate=128000 ! aacparse ! queue ! mux.
"""


def pipeline_description(mode):
    if mode=="source":
        return PIPELINE+SOURCE_AUDIO
    if mode=="silent":
        return PIPELINE+SILENT_AUDIO
    if mode=="none":
        return PIPELINE
    raise ValueError("Unresolved audio mode")


def choose_audio_mode(mode, item=None):
    if mode not in AUDIO_MODES:
        raise ValueError("Invalid audio mode")
    if mode in ("silent","none"):
        return mode
    if not isinstance(item,dict) or item.get("ready") is not True:
        raise RuntimeError("Local source unavailable")
    tracks=item.get("tracks")
    if not isinstance(tracks,list) or not tracks or not all(isinstance(t,str) for t in tracks):
        raise RuntimeError("Local track metadata unavailable")
    codecs={re.sub(r"[^a-z0-9]","",t.lower()) for t in tracks}
    if "h264" not in codecs:
        raise RuntimeError("Local video unavailable")
    aac=bool(codecs & {"aac","mpeg4audio","mpeg4audioaac","mpeg4generic"})
    if mode=="source" and not aac:
        raise RuntimeError("Source AAC unavailable")
    return "source" if aac else "silent"


def resolve_audio(mode, source):
    if mode in ("silent","none"):
        return mode
    opener=build_opener(ProxyHandler({}))
    try:
        with opener.open("http://127.0.0.1:9997/v3/paths/list?itemsPerPage=100",timeout=3) as r:
            snapshot=json.loads(r.read(1024*1024))
        item=next((p for p in snapshot["items"] if isinstance(p,dict) and p.get("name")==source),None)
    except (OSError,ValueError,KeyError,TypeError):
        sys.exit("Local track metadata unavailable")
    try:
        return choose_audio_mode(mode,item)
    except RuntimeError as exc:
        # Only fixed locally-generated error messages, never remote data.
        sys.exit(str(exc))


def select_stream(src, number, caps, mode):
    # Do not SETUP unwanted tracks; unlinked RTP pads can abort the pipeline.
    if caps is None or caps.get_size()==0:
        return False
    st=caps.get_structure(0)
    media,encoding=st.get_string("media"),st.get_string("encoding-name")
    return (media=="video" and encoding=="H264") or (
        mode=="source" and media=="audio" and encoding=="MPEG4-GENERIC")


def notify(message):
    address = os.environ.get("NOTIFY_SOCKET")
    if not address:
        return
    if address.startswith("@"):
        address = "\0" + address[1:]
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as s:
        s.connect(address)
        s.sendall(message.encode("ascii"))


def main():
    if (len(sys.argv) not in (2,3) or not sys.argv[1].isascii()
            or not sys.argv[1].isdecimal()
            or not 1 <= int(sys.argv[1]) <= MAX_SLOTS
            or (len(sys.argv) == 3 and sys.argv[2] != "--check")):
        sys.exit("Usage: destination_worker SLOT [--check]")
    slot = int(sys.argv[1])
    config = read_config(Path(os.environ["CREDENTIALS_DIRECTORY"]) / "destination.json")
    import gi
    gi.require_version("Gst", "1.0")
    from gi.repository import Gst, Gio
    Gst.init(None)
    Gst.debug_set_active(False)
    source = CAMERAS[config["camera"]] + "-h264"
    requested = config.get("audio_mode","source")
    check_only = "--check" in sys.argv
    # --check constructs the requested branch without any network connection.
    mode = ("source" if requested=="auto" else requested) if check_only else resolve_audio(requested,source)
    pipeline = Gst.parse_launch(pipeline_description(mode))
    src=pipeline.get_by_name("src")
    src.set_property("location", "rtsp://127.0.0.1:8554/" + source)
    src.connect("select-stream",select_stream,mode)
    output = pipeline.get_by_name("output")
    # Explicit validation, never disable certificate checks for RTMPS.
    output.set_property("tls-validation-flags", Gio.TlsCertificateFlags.VALIDATE_ALL)
    output.set_property("location", config["url"])
    if "--check" in sys.argv:
        print(f"Slot {slot}: pipeline validated ({source})", flush=True)
        return
    print(f"Slot {slot}: starting relay from {source}", flush=True)
    print(f"Slot {slot}: audio mode={mode}",flush=True)
    bus = pipeline.get_bus()
    if pipeline.set_state(Gst.State.PLAYING) == Gst.StateChangeReturn.FAILURE:
        sys.exit("Pipeline startup failed")
    last_bytes = 0
    last_progress = time.monotonic()
    last_report = last_progress
    while True:
        msg = bus.timed_pop_filtered(Gst.SECOND, Gst.MessageType.ERROR | Gst.MessageType.EOS)
        if msg is not None:
            # GStreamer error strings can contain credentials. Do not print them.
            if msg.type == Gst.MessageType.ERROR:
                # Fixed category only: neither message nor debug text is safe.
                # Walk parents so an internal RTSP element is classified as input.
                categories={"src":"source","output":"output","mux":"mux"}
                obj=msg.src
                category="pipeline"
                while obj is not None:
                    label=categories.get(obj.get_name())
                    if label:
                        category=label
                        break
                    obj=obj.get_parent()
                sys.exit("GStreamer pipeline error: "+category)
            sys.exit("Unexpected EOS")
        now = time.monotonic()
        stats = output.get_property("stats")
        value = stats.get_value("out-bytes-total") if stats is not None else None
        sent = int(value or 0)
        if sent > last_bytes:
            last_progress = now
            last_bytes = sent
            notify("WATCHDOG=1")
        if now - last_progress > 30:
            sys.exit("RTMP send-progress timeout")
        if now - last_report >= 10:
            print(f"Slot {slot}: RTMP out bytes={sent}", flush=True)
            last_report = now


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        # Exception text/traceback can contain URL or stream key.
        print("Relay failure: " + type(exc).__name__, file=sys.stderr, flush=True)
        sys.exit(1)
