# OpenCreator KlipperScreen Remote Viewer

Tunneled only (`"tunneled": true`, `"soc": false`): runs on the SBC next to KlipperScreen.

`kscreen_view.py` takes screenshots of the KlipperScreen Wayland display with `grim`, serves them as a web page on **port 8085**, and turns clicks on that page into touches through a virtual uinput device (`web-touch`). It is **single touch**: taps and swipes, no pinch or multi-finger.

## Needs
`grim`, `python3-evdev`, KlipperScreen on Wayland (`wayland-0`), `/dev/uinput`.

## Install
Creates `oc-kscreen-view.service` (user = installing user, paths from `$HOME`), disables the legacy `ks-watch` / `kscreen-view` units that owned port 8085, and, only if you answer yes (or set `OC_KSCREEN_HEADLESS=y`), adds the headless drop-in for KlipperScreen without a physical screen.

Uninstall removes the service only.
