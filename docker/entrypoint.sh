#!/bin/sh
# Starts as root only long enough to make the config folder writable, then runs
# the bridge as PUID:PGID (default 10001:10001). If the container is started
# with `user:` already set, it just runs.
set -e

CONFIG_DIR="$(dirname "${BRIDGE_CONFIG:-/config/config.yaml}")"
PUID="${PUID:-10001}"
PGID="${PGID:-10001}"

if [ "$(id -u)" = "0" ]; then
    mkdir -p "$CONFIG_DIR"
    # Only fix ownership when it's wrong, so large folders aren't walked on every start.
    if [ "$(stat -c %u:%g "$CONFIG_DIR")" != "$PUID:$PGID" ]; then
        echo "entrypoint: setting owner of $CONFIG_DIR to $PUID:$PGID"
        chown -R "$PUID:$PGID" "$CONFIG_DIR"
    fi
    exec setpriv --reuid="$PUID" --regid="$PGID" --clear-groups --inh-caps=-all "$@"
fi

if [ ! -w "$CONFIG_DIR" ]; then
    echo "entrypoint: $CONFIG_DIR is not writable by uid $(id -u); settings can't be saved." >&2
fi
exec "$@"
