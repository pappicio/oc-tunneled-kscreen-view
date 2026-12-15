#!/bin/sh
set -eu

PLUGIN_DIR="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
export XDG_RUNTIME_DIR="/run/user/$(id -u)"
export WAYLAND_DISPLAY="${WAYLAND_DISPLAY:-wayland-0}"

until [ -S "$XDG_RUNTIME_DIR/$WAYLAND_DISPLAY" ] && [ -c /dev/uinput ]; do
    sleep 2
done

exec /usr/bin/python3 "$PLUGIN_DIR/kscreen_view.py"
