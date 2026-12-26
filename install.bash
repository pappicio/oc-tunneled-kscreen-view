#!/bin/bash
set -euo pipefail

OC_ID="oc-kscreen-view"
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "$SCRIPT_DIR/scripts/lib.sh"

[ -f "$PLUGIN_DIR/kscreen_view.py" ] || { echo "ERROR: missing $PLUGIN_DIR/kscreen_view.py" >&2; exit 1; }
[ -f "$SCRIPT_DIR/bin/kscreen-view-start.sh" ] || { echo "ERROR: missing startup wrapper" >&2; exit 1; }
[ -f "$PLUGIN_DIR/page.html" ] || { echo "ERROR: missing $PLUGIN_DIR/page.html" >&2; exit 1; }
/usr/bin/python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))' || { echo "ERROR: Python 3.9 or newer is needed" >&2; exit 1; }

chmod 755 "$PLUGIN_DIR/kscreen_view.py" "$SCRIPT_DIR/bin/kscreen-view-start.sh"

# The old unit used SupplementaryGroups=input. Preserve that access for the manager-launched process.
if ! id -nG "$OWNER" | tr ' ' '\n' | grep -qx input; then
    $SUDO usermod -aG input "$OWNER"
    echo "Added $OWNER to input group; the new group membership takes effect after the next login/reboot."
fi

# Optional virtual display, for KlipperScreen without a physical screen.
HEADLESS="$SYSTEMD_DIR/KlipperScreen.service.d/headless.conf"
HEADLESS_ADDED=0
if systemctl cat KlipperScreen.service >/dev/null 2>&1 && [ ! -f "$HEADLESS" ]; then
    ANSWER="${OC_KSCREEN_HEADLESS:-}"
    if [ -z "$ANSWER" ] && ( : < /dev/tty > /dev/tty ) 2>/dev/null; then
        read -rp "Use KlipperScreen without a physical screen? [y/N]: " ANSWER < /dev/tty 2> /dev/tty || ANSWER=""
    fi
    if [[ "$ANSWER" =~ ^[YySs]$ ]]; then
        $SUDO mkdir -p "$(dirname "$HEADLESS")"
        printf '%s\n' "[Service]" "Environment=WLR_BACKENDS=headless,libinput" "Environment=WLR_HEADLESS_OUTPUTS=1" "Environment=WLR_RENDERER=pixman" | sudo_write "$HEADLESS"
        HEADLESS_ADDED=1
    fi
fi

# Remove old standalone viewer units; oc-plugin-manager now owns the startup process.
for u in ks-watch.service kscreen-view.service oc-ks-watch.service oc-kscreen-view.service; do
    $SUDO systemctl disable --now "$u" 2>/dev/null || true
    $SUDO rm -f "$SYSTEMD_DIR/$u" "$SYSTEMD_DIR/$u".before-oc-kscreen-view-*
    $SUDO systemctl reset-failed "$u" 2>/dev/null || true
done
$SUDO systemctl daemon-reload
[ "$HEADLESS_ADDED" -eq 0 ] || $SUDO systemctl try-restart KlipperScreen.service
echo "OK: legacy viewer units removed; oc-plugin-manager will run kscreen-view on port 8085."
