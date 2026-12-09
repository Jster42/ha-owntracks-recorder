# OwnTracks Recorder

Authenticated OwnTracks HTTP `/pub` bridge forwarding to a loopback-only OwnTracks Recorder (`127.0.0.1:8083`) and publishing to Mosquitto on `owntracks/<user>/<device>`.

## Configuration

- `mqtt_host`: Mosquitto hostname (default `core-mosquitto`)
- `mqtt_port`: Mosquitto port (default `1883`)
- `mqtt_user`: Mosquitto username (default `owntracks_bridge`)
- `mqtt_password`: Mosquitto password
- `users`: List of `{ username, password }` entries for HTTP Basic auth. The authenticated username is pinned as `X-Limit-U` and the MQTT topic user.

## Port

- `8084/tcp`: Authenticated OwnTracks HTTP `/pub` endpoint.
