# OpenCreator KlipperScreen Remote Viewer

<img src="https://repository-images.githubusercontent.com/1497267562/739158c2-50c6-4903-8d2a-0a89af7e30a7" alt="KlipperScreen in the browser" width="700">

Tunneled only: runs on the SBC next to KlipperScreen and shows its display on a web page, **port 8085**:

`http://<SBC IP>:8085/`

> **Disclaimer**
>
> This plugin is provided "as is", without warranty of any kind, express or implied. Whoever installs or uses it does so entirely at
> their own risk and under their own full responsibility. To the maximum extent permitted by law, the author accepts no
> liability of any kind for any damage, loss or injury, direct or indirect, to the printer, to prints, to property, to data or
> to people, arising from installing it, using it or not being able to use it. By installing it you accept these terms.

The finger follows the pointer: tap, drag, hold (or right click) for a long press. It is **single touch**: no pinch or multi-finger. Up to 4 browsers at once; one of them at a time has the finger.

Only the 64x64 tiles of the screen that changed are sent, compressed, up to 10 times a second and with at most a fifth of one core for each browser. A still screen, or a page nobody looks at, costs nothing.

It also works **as a webcam in Mainsail, touch included** (see below), and with **no physical screen at all**: KlipperScreen runs on a virtual display.

For scripts, as before: `/s.png`, `/tap?x=&y=`, `/swipe?x1=&y1=&x2=&y2=&ms=` (positions from 0 to 1).

## Before you start: KlipperScreen on the SBC

This plugin only shows KlipperScreen, it does not install it. First make it work on the SBC, **with the Wayland backend**.

1. Install KlipperScreen (for example with KIAUH). At `Backend X11 or Wayland (cage)?` answer **`w`**, then choose **Cage**. The default is X11, and with X11 this plugin cannot see the screen.
2. **No physical screen?** Turn on the virtual display. The installer of this plugin asks `Use KlipperScreen without a physical screen? [y/N]`: answer **`y`**. If the question does not appear, do it by hand:

   ```sh
   sudo mkdir -p /etc/systemd/system/KlipperScreen.service.d
   printf '%s\n' '[Service]' 'Environment=WLR_BACKENDS=headless,libinput' 'Environment=WLR_HEADLESS_OUTPUTS=1' 'Environment=WLR_RENDERER=pixman' | sudo tee /etc/systemd/system/KlipperScreen.service.d/headless.conf
   sudo systemctl daemon-reload
   sudo systemctl restart KlipperScreen
   ```

   To go back to a real screen, delete `headless.conf`, then run the last two commands again.

3. Check that it is running: `systemctl is-active KlipperScreen` must say `active`.

It also needs `/dev/uinput` (for the touch) and Python 3.9 or newer. Nothing else: `grim` and `python3-evdev` are not used any more.

## Install

```sh
oc-plugin install https://github.com/pappicio/oc-tunneled-kscreen-view
```

oc-plugin runs it as a startup item. The installer adds your user to the `input` group if needed: in that case **reboot the SBC once**. It also removes the legacy `ks-watch` / `kscreen-view` units that owned port 8085.

## As a webcam in Mainsail

Settings > Webcams > Add webcam:

| | Live, with touch | Picture only |
|---|---|---|
| Service | `HTML Iframe` | `Adaptive MJPEG-Streamer` |
| URL | URL Stream: `http://<SBC IP>:8085/` | URL Snapshot: `http://<SBC IP>:8085/s.png` |

Use the first one: it sends only what changes and you can use the screen from there. The second asks for a whole picture every time, so keep its frame rate low. If the `.local` name does not work on your PC, write the IP of the SBC. Leave rotation and flip off. If there are black bars, set the aspect ratio of your screen, for example `5:3` for 800x480.

If Mainsail is opened over `https`, the browser blocks this `http` page.

## If it does not work

- **Page does not open**: the plugin waits for the Wayland socket. `ls /run/user/$(id -u)/wayland-0` must exist, otherwise KlipperScreen is stopped or runs on X11.
- **Is the screen visible?** From the plugin folder: `XDG_RUNTIME_DIR=/run/user/$(id -u) python3 kscreen_view.py --check` prints its size.
- **Page still does not open, with the socket there**: `test -w /dev/uinput && echo ok` must print `ok`. If not, reboot the SBC after the first install.

## Network access

There is no password: use it only on a trusted network, do not expose the port to the internet. A page of another web site cannot open the live view.

## Where it comes from

`kscreen_view.py` and `page.html` were written from public specifications and contain no code of any VNC program:

- [RFC 6143, The Remote Framebuffer Protocol](https://www.rfc-editor.org/rfc/rfc6143) (T. Richardson, J. Levine, RealVNC Ltd): the protocol of VNC and its ZRLE encoding. The live view is standard VNC over a WebSocket at `/ws`.
- [RFC 6455, The WebSocket Protocol](https://www.rfc-editor.org/rfc/rfc6455)
- [The Wayland protocol](https://wayland.freedesktop.org/docs/html/) and wlr-screencopy-unstable-v1 of [wlr-protocols](https://gitlab.freedesktop.org/wlroots/wlr-protocols)

VNC is a trademark of RealVNC Ltd. This project is not affiliated with it.

## What it installs or checks

The OpenCreator plugins work together, so installing or updating any of them checks that these are present on both
machines, and installs the missing ones:

| Machine | Plugin | What it is for |
|---|---|---|
| Creator 5 (SoC) | [api-server](https://github.com/pappicio/api-server) | dashboard of the Creator, SoC / tunneled switch, sync with the SBC |
| SBC | [oc-plugin manager for SBC](https://github.com/pappicio/oc-plugin-manager-for-SBC-) | `oc-plugin` on the SBC: installs and starts its plugins |
| SBC | [oc-tunneled-mode-monitor](https://github.com/pappicio/oc-tunneled-mode-monitor) | dashboard of the SBC, SoC / tunneled switch, sync with the Creator |

The two machines find each other with OpenCreator's own link ([oc-plugin link](https://opencreatorcfw.github.io/cfw/rpi-klipper/link/)): mDNS is not needed any more. The plugins opencreator-mdns and oc-tunneled-mdns are removed when all the plugins on both machines are up to date.

For itself, this plugin also installs or checks:

- adds your user to the `input` group, removes the old viewer services, and offers the setting for KlipperScreen without a screen

- **At install** it asks the IP address of the Creator (suggested when the two are linked), user `[opencreator]`,
  SSH port `[22]` and password.
- What is already there is updated only when its repository has a newer version; its settings stay. The password goes to `ssh` only and is not stored.
- **An update** asks for the other machine only if something is missing there or too old.
- If the other machine is off or the password is wrong, this plugin is installed all the same.
- During a print nothing of this is installed. To run the check later, from the plugin folder: `sh scripts/oc-peer.sh`
- **Uninstalling** removes only this plugin, never the ones in the table.
