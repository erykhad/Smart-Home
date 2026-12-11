#!/usr/bin/env bash
# Uruchamia lokalny broker mosquitto z tymi samymi kontami i ACL co w Dockerze.
# Użycie: scripts/mosquitto_local.sh [port]   (domyślnie 1883)
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PORT="${1:-1883}"
RUN="$ROOT/.run/mosquitto"
mkdir -p "$RUN"
cp "$ROOT/mosquitto/passwd.plain" "$RUN/passwd"
cp "$ROOT/mosquitto/acl" "$RUN/acl"
chmod 600 "$RUN/passwd" "$RUN/acl"
mosquitto_passwd -U "$RUN/passwd"
cat > "$RUN/mosquitto.conf" <<CONF
persistence false
user $(id -un)
listener $PORT 127.0.0.1
allow_anonymous false
password_file $RUN/passwd
acl_file $RUN/acl
max_inflight_messages 0
max_queued_messages 0
set_tcp_nodelay true
CONF
exec mosquitto -c "$RUN/mosquitto.conf"
