"""Strict destination configuration shared by the relay and future control API."""
import json
import re
from urllib.parse import urlsplit

MAX_SLOTS = 16
AUDIO_MODES = ("auto", "source", "silent", "none")
CAMERAS = {**{i: f"volleyball{i}" for i in range(1,7)},
           **{i+6: f"curling{i}" for i in range(1,3)}}


def validate(data):
    if not isinstance(data, dict) or set(data) not in (
            {"name", "camera", "url"}, {"name", "camera", "url", "audio_mode"}):
        raise ValueError("Invalid destination fields")
    name, camera, url = data["name"], data["camera"], data["url"]
    if (not isinstance(name, str) or not 1 <= len(name.strip()) <= 64
            or not name.isprintable()):
        raise ValueError("Invalid name")
    if type(camera) is not int or camera not in CAMERAS:
        raise ValueError("Invalid camera")
    if (not isinstance(url, str) or not 1 <= len(url) <= 2048
            or not url.isascii() or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in url)
            or "\\" in url or "#" in url):
        raise ValueError("Invalid publish URL")
    try:
        parts = urlsplit(url)
        port = parts.port
        if (parts.scheme not in ("rtmp", "rtmps") or not parts.hostname
                or parts.username is not None or parts.password is not None
                or port == 0 or not re.fullmatch(r"[A-Za-z0-9.:%_-]+", parts.hostname)
                or not re.fullmatch(r"/[^/]+/.+", parts.path)):
            raise ValueError
    except ValueError:
        raise ValueError("Invalid RTMP/RTMPS publish URL") from None
    result = {"name": name.strip(), "camera": camera, "url": url}
    if "audio_mode" in data:
        if not isinstance(data["audio_mode"],str) or data["audio_mode"] not in AUDIO_MODES:
            raise ValueError("Invalid audio mode")
        result["audio_mode"] = data["audio_mode"]
    return result


def read_config(path):
    with path.open("rb") as f:
        raw = f.read(8193)
    if len(raw) > 8192:
        raise ValueError("Configuration too large")
    return validate(json.loads(raw))


def public_config(data):
    """Never expose URL path, query, key or embedded credentials."""
    parts = urlsplit(data["url"])
    return {"name": data["name"], "camera": data["camera"],
            "host": parts.hostname, "port": parts.port, "protocol": parts.scheme.upper()}
