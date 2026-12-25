#!/bin/sh
set -eu

PLUGIN_DIR="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
export XDG_RUNTIME_DIR="/run/user/$(id -u)"
export WAYLAND_DISPLAY="${WAYLAND_DISPLAY:-wayland-0}"

until [ -S "$XDG_RUNTIME_DIR/$WAYLAND_DISPLAY" ] && [ -c /dev/uinput ]; do
    sleep 2
done

# less memory: one heap for all threads, given back when it is free
export MALLOC_ARENA_MAX=1 MALLOC_TRIM_THRESHOLD_=131072 MALLOC_MMAP_THRESHOLD_=131072

exec /usr/bin/python3 -B "$PLUGIN_DIR/kscreen_view.py"
