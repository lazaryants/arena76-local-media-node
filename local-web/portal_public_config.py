"""Render public Arena76 hostnames from the reviewed LAN portal template.

The LAN name and direct IP retain the LAN ACL. Separate TLS virtual hosts
preserve the existing private CA for direct-IP access. Public names share
exactly the existing authorization locations and rate limits.
"""
import re
from pathlib import Path

LAN = "studio.arena76.top"
IP = "192.168.1.205"
PUBLIC = ("lstudio.arena76.top", "vstudio.arena76.top")
CERT = "/etc/letsencrypt/live/arena76-studio/fullchain.pem"
KEY = "/etc/letsencrypt/live/arena76-studio/privkey.pem"
PRIVATE_CERT = "/etc/arena76/operator-tls/server.crt"
PRIVATE_KEY = "/etc/arena76/operator-tls/server.key"

def replace_once(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f"Unexpected portal template: {old}")
    return text.replace(old, new, 1)

def host_guard(names):
    pattern = "|".join(re.escape(name) for name in names)
    return f'    if ($host !~ "^({pattern})$") {{ return 444; }}'

def vhost(body, names, public_cert=False, public_access=False):
    old = f"    server_name {LAN} {IP};"
    new = f"    server_name {' '.join(names)};\n{host_guard(names)}"
    body = replace_once(body, old, new)
    if public_cert:
        body = replace_once(body, PRIVATE_CERT, CERT)
        body = replace_once(body, PRIVATE_KEY, KEY)
    if public_access:
        body = replace_once(body, "    allow 192.168.1.0/24;\n    deny all;\n", "")
    return body

def render(https, http):
    """Return separate generated HTTPS and HTTP site configurations."""
    sections = https.split("\nserver {", 2)
    if len(sections) != 3:
        raise ValueError("Unexpected portal server layout")
    prefix, portal, legacy = sections
    portal, comment = portal.rsplit("\n# Preserve bookmarks", 1)
    if not portal.rstrip().endswith("}") or not legacy.rstrip().endswith("}"):
        raise ValueError("Unexpected portal server boundaries")
    portal = "server {" + portal.rstrip()
    legacy = "server {" + legacy.rstrip()
    # Host guards in legacy listener are already fixed to the old names.
    # Preserve the old redirect for direct-IP and existing bookmarks.
    result = prefix.replace("# Separate LAN-only TLS listener; no public port forward.",
                           "# Explicit public portal names; LAN name and IP remain restricted.")
    result += "\n" + vhost(portal, (IP,)) + "\n\n"
    result += vhost(portal, (LAN,), public_cert=True) + "\n\n"
    result += vhost(portal, PUBLIC, public_cert=True, public_access=True) + "\n\n"
    result += "# Preserve bookmarks" + comment + "\n" + legacy + "\n"
    names = (LAN, IP, *PUBLIC)
    http = replace_once(http, f"    server_name {LAN} {IP};",
                        f"    server_name {' '.join(names)};")
    http = replace_once(http, host_guard((LAN, IP)), host_guard(names))
    return result, http

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("https", type=Path)
    parser.add_argument("http", type=Path)
    parser.add_argument("output_https", type=Path)
    parser.add_argument("output_http", type=Path)
    args = parser.parse_args()
    https, http = render(args.https.read_text(), args.http.read_text())
    args.output_https.write_text(https)
    args.output_http.write_text(http)
