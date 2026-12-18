#!/usr/bin/env python3
"""Independent RTMP/RTMPS relay. No transcoding and no URL in argv or logs."""
import os
import socket
import sys
import time
from pathlib import Path

from destinations import CAMERAS, MAX_SLOTS, read_config

PIPELINE = """
    rtspsrc name=src protocols=tcp latency=500 tcp-timeout=10000000
    flvmux name=mux streamable=true ! rtmp2sink name=output timeout=10
    src. ! application/x-rtp,media=video,encoding-name=H264
        ! queue ! rtph264depay ! h264parse config-interval=-1 ! queue ! mux.
    src. ! application/x-rtp,media=audio,encoding-name=MPEG4-GENERIC
        ! queue ! rtpmp4gdepay ! aacparse ! queue ! mux.
"""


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
    pipeline = Gst.parse_launch(PIPELINE)
    source = CAMERAS[config["camera"]] + "-h264"
    pipeline.get_by_name("src").set_property("location", "rtsp://127.0.0.1:8554/" + source)
    output = pipeline.get_by_name("output")
    # Explicit validation, never disable certificate checks for RTMPS.
    output.set_property("tls-validation-flags", Gio.TlsCertificateFlags.VALIDATE_ALL)
    output.set_property("location", config["url"])
    if "--check" in sys.argv:
        print(f"Slot {slot}: pipeline validated ({source})", flush=True)
        return
    print(f"Slot {slot}: starting relay from {source}", flush=True)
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
