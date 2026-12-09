#!/bin/sh
set -eu

# Storage lives in the add-on's persistent /data volume.
export OTR_STORAGEDIR=/data/store
mkdir -p "$OTR_STORAGEDIR"

# Safe on every start: creates LMDB databases if missing, never wipes data.
ot-recorder --initialize

# HTTP ingest + read API (--port 0 disables MQTT). Bound to 0.0.0.0:8083 inside
# the container without publishing 8083 in ports:, so HA Core can query it on
# Supervisor's private network while LAN/Cloudflared only see the auth bridge.
ot-recorder --port 0 --http-host 0.0.0.0 --http-port 8083 &

exec python3 -u /usr/local/bin/bridge.py
