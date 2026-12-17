# Operator portal 0.6 (LAN)

Install only after the 0.5.2 destination broker and worker are installed:
sudo bash deploy/install-operator.sh

A separate nginx TLS listener at https://192.168.1.205:8443/ (or
https://studio.arena76.top:8443/) uses HTTP Basic authentication and a
password hash; the existing HTTP monitor and SSH-only administration
are unchanged. Use a private browser window; close all private windows
to clear the browser's Basic-auth cache. Not a public internet portal.
Do not forward 8443 on the router. Install ONLY the public local CA
certificate from /home/lazaryants/arena76-operator-ca.crt on authorized
workstations after comparing its fingerprint. Never distribute ca.key
or server.key. The CA certificate is valid five years and server
certificate one year; renewal and password management are manual.
This installer is for initial installation only, not idempotent.
If a step fails, inspect the exact output; do not delete existing
certificates, passwords or permissions blindly.

An administrator creates destinations with distinct VK publish URLs
through the existing SSH Restreams interface. List slot numbers without
printing keys:
printf '{"op":"list"}' | sudo /usr/local/lib/arena76-destination/destination_admin.py
Assign only prepared destinations (example slots 1,2,3,4):
sudo /usr/local/lib/arena76-destination/operator_broker.py --assign 1 2 3 4
--assign with no slot arguments clears all assignments. Assignment pins
the complete configuration fingerprint; after editing a destination,
reassign it deliberately. Operators cannot change keys, configuration,
autostart, old VPS relays, MediaMTX or encoders. Their group action uses
the same destination lock as the administrator. It is not transactional;
check actual state. Removing an assignment does not stop a running relay.

The browser can select any assigned cameras and request start/stop.
RTMP bytes sent are not proof of public VK playback. Creating events and
obtaining their URLs on VK still requires the VK account and is outside
this version. The portal does not start a public event on VK's behalf
other than sending the prepared RTMP stream. No third-party APIs used.

The API is on a Unix socket accessible to nginx's www-data group, not a
TCP port. nginx authenticates and overwrites the operator identity header,
does not forward Authorization to the API, and the API checks origin
and action header for POST. Root broker sudo rule takes no arguments and
accepts only list/start/stop on assigned slots. All users in the password
file share the same assignments; per-user roles and session login/logout
are deferred. Audit of operator requests: journalctl -u arena76-operator.
