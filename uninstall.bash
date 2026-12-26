#!/bin/bash
set -euo pipefail

OC_ID="oc-kscreen-view"
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "$SCRIPT_DIR/scripts/lib.sh"

# Remove units left by previous standalone installers. The manager stops its startup item itself.
for u in ks-watch.service kscreen-view.service oc-ks-watch.service oc-kscreen-view.service; do
    $SUDO systemctl disable --now "$u" 2>/dev/null || true
    $SUDO rm -f "$SYSTEMD_DIR/$u" "$SYSTEMD_DIR/$u".before-oc-kscreen-view-*
    $SUDO systemctl reset-failed "$u" 2>/dev/null || true
done
$SUDO systemctl daemon-reload
echo "oc-kscreen-view removed. KlipperScreen.conf and the headless drop-in (if any) were left untouched."
