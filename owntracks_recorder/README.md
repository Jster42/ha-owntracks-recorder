# OwnTracks Recorder

Authenticated OwnTracks HTTP `/pub` bridge forwarding to OwnTracks Recorder (`0.0.0.0:8083` inside the container, unpublished on LAN so HA Core can query it on Supervisor's private network) and publishing to Mosquitto on `owntracks/<user>/<device>`.

## Configuration

- `mqtt_host`: Mosquitto hostname (default `core-mosquitto`)
- `mqtt_port`: Mosquitto port (default `1883`)
- `mqtt_user`: Mosquitto username (default `owntracks_bridge`)
- `mqtt_password`: Mosquitto password
- `users`: List of `{ username, password }` entries for HTTP Basic auth. The authenticated username is pinned as `X-Limit-U` and the MQTT topic user.

## Port

- `8084/tcp`: Authenticated OwnTracks HTTP `/pub` endpoint.
