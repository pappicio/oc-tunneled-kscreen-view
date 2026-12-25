# OpenCreator KlipperScreen Remote Viewer

Tunneled only: runs on the SBC next to KlipperScreen and shows its display on a web page, **port 8085**:

`http://opencreatorsbc.local:8085/`

The finger follows the pointer: tap, drag, hold (or right click) for a long press. It is **single touch**: no pinch or multi-finger. Up to 4 browsers at once; one of them at a time has the finger.

Only the 64x64 tiles of the screen that changed are sent, compressed, up to 10 times a second and with at most a fifth of one core for each browser. A still screen, or a page nobody looks at, costs nothing.

For scripts, as before: `/s.png`, `/tap?x=&y=`, `/swipe?x1=&y1=&x2=&y2=&ms=` (positions from 0 to 1).

## Needs

KlipperScreen on Wayland (cage, or another wlroots compositor, at `wayland-0`), `/dev/uinput`, Python 3.9 or newer. Nothing else: `grim` and `python3-evdev` are not used any more.

`XDG_RUNTIME_DIR=/run/user/$(id -u) python3 kscreen_view.py --check` shows whether it can see the screen.

## Install

```sh
oc-plugin install https://github.com/pappicio/oc-tunneled-kscreen-view
```

oc-plugin runs it as a startup item. The installer removes the legacy `ks-watch` / `kscreen-view` units that owned port 8085 and, only if you answer yes (or set `OC_KSCREEN_HEADLESS=y`), adds the headless drop-in for KlipperScreen without a physical screen.

## Network access

There is no password: use it only on a trusted network, do not expose the port to the internet. A page of another web site cannot open the live view.

## Where it comes from

`kscreen_view.py` and `page.html` were written from public specifications and contain no code of any VNC program:

- [RFC 6143, The Remote Framebuffer Protocol](https://www.rfc-editor.org/rfc/rfc6143) (T. Richardson, J. Levine, RealVNC Ltd): the protocol of VNC and its ZRLE encoding. The live view is standard VNC over a WebSocket at `/ws`.
- [RFC 6455, The WebSocket Protocol](https://www.rfc-editor.org/rfc/rfc6455)
- [The Wayland protocol](https://wayland.freedesktop.org/docs/html/) and wlr-screencopy-unstable-v1 of [wlr-protocols](https://gitlab.freedesktop.org/wlroots/wlr-protocols)

VNC is a trademark of RealVNC Ltd. This project is not affiliated with it.
