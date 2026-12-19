# Universal destination worker — 0.5.2 foundation

A separate relay reads one of the eight existing local H.264 + AAC streams
and sends it to an RTMP/RTMPS publish URL without encoding. It uses rtmp2sink
and validates TLS certificates. Each of 16 numbered service instances is
independent. Existing Arena76 Remote relays and JPEG uploaders remain unchanged.

Install with sudo bash deploy/install-destination-worker.sh after running
python3 -B -m unittest -v. This does not enable or start any services.
Configuration is root-owned /etc/arena76/destinations/N.json (0600, directory
0700). Schema: {"name":"Test","camera":1,"url":"rtmp://127.0.0.1:19351/live/test"}.
The example is a disposable local receiver, not a real service or key.
For an existing config use the full publish URL (including stream key).
Do not put credentials in arguments, shell history, Git or logs. Systemd
LoadCredential supplies the file to the isolated DynamicUser. No sudo grant
is required for the worker. Do not use a slot that already contains a config.

The worker reports RTMP bytes sent according to rtmp2sink, not receiver
playback. A 30-second progress watchdog and systemd 60-second watchdog
recover a stalled worker. Actual RTMP, RTMPS and platform compatibility
must be tested on the host. No remote endpoint is contacted by the unit tests.
The web CRUD UI and its restricted authorization are not included in this
foundation commit. Existing Monitoring/Restreams remains at 0.5.1.


## 0.5.2 web management

The SSH control page exposes additional destinations after unlocking. The LAN
page still displays only Arena76 Remote. Existing 68 sudo rules are unchanged.
A separate exact no-argument sudo rule invokes destination_admin.py, with JSON
over stdin, fixed slots, fixed commands and root-only config. The control unit
has a writable mount for the root-owned 0700 destination directory; its
unprivileged user cannot access that directory directly. New destinations are
created stopped and disabled. Stop before edit; stop and disable before delete.
Leave URL blank on edit to retain existing credentials. Full URLs never return
through the API. List output only includes redacted host metadata and observed
systemd status. Rates use two recent counter messages from the same systemd
invocation; unavailable until sufficient data. This is outgoing RTMP traffic,
not receiver playback. No additional encoders.

Run all tests, then sudo bash deploy/update-destinations-web.sh on an installed
0.5.1 plus destination-worker foundation. This is a one-time update; backups
and rollback cover control code, new broker rule and drop-in. Token unchanged.
The initial installer for 0.5.0/0.5.1 is not the upgrade path. Do not expose
control via nginx or externally. RTMPS and production platform tests remain.
