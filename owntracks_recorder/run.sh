#!/bin/sh
set -eu

# Storage lives in the add-on's persistent /data volume.
export OTR_STORAGEDIR=/data/store
mkdir -p "$OTR_STORAGEDIR"

# Safe on every start: creates LMDB databases if missing, never wipes data.
ot-recorder --initialize

# HTTP ingest only (--port 0 disables MQTT). Bound to loopback inside the
# container: only the auth bridge talks to it. Not published to the LAN.
ot-recorder --port 0 --http-host 127.0.0.1 --http-port 8083 &

exec python3 -u /usr/local/bin/bridge.py
