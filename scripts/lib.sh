# Shared helpers, sourced by every script of the plugin. Tunneled mode only: everything here runs on the SBC.
# Paths come from the owner's $HOME; nothing is hard-coded to /home/pi.
# Test/override env: OC_OWNER, OC_HOME, OC_SYSTEMD_DIR, OC_NO_RESTART=1.
OC_ID="${OC_ID:-plugin}"

if [ "$(id -u)" -eq 0 ]; then
    OWNER="${OC_OWNER:-${SUDO_USER:-}}"
    if [ -z "$OWNER" ] || [ "$OWNER" = root ]; then
        echo "ERROR: cannot tell which user owns Klipper (run it from your user, or set OC_OWNER)." >&2
        exit 1
    fi
    SUDO=""
else
    OWNER="$(id -un)"
    SUDO="sudo"
fi
OWNER_HOME="${OC_HOME:-$(getent passwd "$OWNER" | cut -d: -f6)}"
[ -n "$OWNER_HOME" ] && [ -d "$OWNER_HOME" ] || { echo "ERROR: home directory of $OWNER not found." >&2; exit 1; }

LIB_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PLUGIN_DIR="$(dirname "$LIB_DIR")"
CONFIG_DIR="$OWNER_HOME/printer_data/config"
KLIPPER_DIR="$OWNER_HOME/klipper"
MOONRAKER_DIR="$OWNER_HOME/moonraker"
SYSTEMD_DIR="${OC_SYSTEMD_DIR:-/etc/systemd/system}"

sudo_write() { $SUDO tee "$1" >/dev/null; }

run_as_owner() {
    if [ "$(id -u)" -eq 0 ]; then runuser -u "$OWNER" -- "$@"; else "$@"; fi
}
