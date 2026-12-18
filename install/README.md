# Fresh installation — preparation (not a production installer yet)

Do not run the historical migration scripts on a fresh host or rerun the
sequence of production updates as an installer. They expect existing
services and exact previous versions. The current production branch has
fixed eight-camera mapping, sports scopes, interface, nginx LAN address,
CSRF origins and legacy remote relay targets.

## Site profile and read-only preflight

Use Python 3. The examples use reserved documentation IP addresses and no
credentials. On a future new machine, copy the example to a local file,
set the actual DNS name, LAN IP/CIDR, interface, camera names, group and
bitrate. Never put camera URLs, stream keys or passwords in this profile.

    python3 install/preflight.py install/site-profile.example.json
    python3 install/preflight.py install/site-profile.padel.example.json
    python3 install/preflight.py /path/to/site-profile.json --check-host
    python3 -B -m unittest discover -s install -p 'test_*.py' -v

The optional check inspects the OS, required binaries, Python modules,
NVIDIA driver, GStreamer plugins, LAN interface, occupied ports and
existing install paths. It neither installs nor starts services. It will
intentionally report conflicts on the running production node. A passing
check does not validate camera availability, NVIDIA session capacity or
end-to-end video. Padel profile validation is possible, but the current
runtime cannot deploy that topology. No claim of a working fresh installer.

## Target installation contract

1. Install Ubuntu/Kubuntu 26.04, NVIDIA driver and GStreamer/Python/nginx
   dependencies; verify matching MediaMTX release and binary checksum.
2. Accept the site profile plus a separately stored root-only camera URL
   map. Generate site configuration and the camera/scopes registry used
   by monitoring, auth, worker units, preview mapping and destination
   broker. Replace hard-coded nginx bind address, host/CIDR and allowed
   POST origins, interface, names, counts, IDs and remote endpoint mappings.
3. Stage root-owned code and service units; prepare service users and
   protected configuration paths. Generate independent session secret,
   passwords (interactive or protected input) and site TLS certificate.
   Keep CA private key protected. Distribute only the public CA certificate.
4. Generate a MediaMTX config with RTSP input and H.264 publish paths,
   loopback-only API, metrics, publish/read endpoints where applicable;
   prevent unauthenticated LAN access to internal media/control endpoints.
   Validate MediaMTX and GStreamer configurations before enabling units.
5. Start MediaMTX, verify source paths, start one encoder, verify H.264,
   audio and JPEG, then enable the remaining configured encoders and
   monitor/auth/operator web services. Test HTTPS and all permitted scopes.
6. Install outbound relay units, but do not enable or start external
   delivery without explicit configuration and confirmation. Legacy
   Arena76 Remote must be optional rather than a required dependency.
7. Record installed version, configuration schema, exact generated files and
   systemd state. Supply rollback/uninstall and root-only backup/restore.
   Test the installer on a fresh VM (web/config) and a separate GPU host
   (NVENC, RTSP, HLS, RTMP, audio, reboot). Only then tag a stable release.

## Backup scope for the existing installation

Back up private MediaMTX configuration, /etc/arena76 (camera/relay keys,
session secret, TLS private keys, destinations, encoding settings),
/var/lib/arena76-portal-auth/users.json, the nginx and systemd unit/drop-ins,
and the running Git commit. Audit history currently lives in journald and
is subject to its retention settings. Preserve ownership and modes,
encrypt backup archives, do not commit them to Git. Restore and test on a
separate host before replacing production.

No fresh installation, migration or destructive operation is implemented
in preflight.py. The release installer is blocked on site-independent
runtime configuration and clean-host tests.
