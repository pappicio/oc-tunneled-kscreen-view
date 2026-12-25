#!/usr/bin/env python3
"""KlipperScreen Remote Viewer: the KlipperScreen display on a web page, port 8085.

  GET /            web page (page.html)
  GET /ws          VNC (RFB 3.8) over a WebSocket, for the page
  GET /s.png       a picture
  GET /tap?x=&y=                      0 to 1
  GET /swipe?x1=&y1=&x2=&y2=&ms=      0 to 1, and how long it takes

Only Python's own library is used. Written from the public specifications:
  RFC 6143   The Remote Framebuffer Protocol (VNC), Raw and ZRLE encodings
  RFC 6455   The WebSocket Protocol
  https://wayland.freedesktop.org/docs/html/   the Wayland wire protocol, and
             wlr-screencopy-unstable-v1 of wlr-protocols

The browser asks for a picture when it has drawn the one before, the compositor
is asked for the next one that differs, and only the 64x64 tiles that changed are
sent. So a still screen, or a page nobody looks at, costs nothing.
"""
import base64
import fcntl
import hashlib
import mmap
import os
import select
import signal
import socket
import struct
import sys
import threading
import time
import zlib

VERSION = "2.0.0"
PORT = int(os.environ.get("KSCREEN_PORT", "8085"))
UINPUT = os.environ.get("KSCREEN_UINPUT", "/dev/uinput")
PAGE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "page.html")

TILE = 64           # ZRLE's own tile size (RFC 6143, 7.7.6)
FASTEST = 0.1       # seconds from one picture to the next
CPU_SHARE = 0.2     # of one core, for each browser
FINGER_LOST = 4     # seconds: a finger nobody confirms is lifted
PING = 20           # seconds
GONE = 60           # seconds without a word: the browser is gone
MAX_LIVE = 4        # browsers on the live page
MAX_CONNECTIONS = 16
RAW, ZRLE = 0, 16


def log(text):
    print(text, file=sys.stderr, flush=True)


class Gone(Exception):
    """The browser or the compositor went away, or said something it should not."""


# ---------------------------------------------------------------- touch
class Touch:
    """A virtual touchscreen: one finger, which one user at a time has."""
    MAX = 4095
    SYN, KEY, ABS = 0, 1, 3
    BTN_TOUCH = 330
    X, Y, SLOT, MT_X, MT_Y, TRACKING = 0, 1, 47, 53, 54, 57

    def __init__(self):
        self.fd = os.open(UINPUT, os.O_WRONLY | os.O_NONBLOCK)
        self.lock = threading.Lock()
        self.owner = None
        if UINPUT != "/dev/uinput":
            return  # a test
        fcntl.ioctl(self.fd, 0x40045564, self.KEY)              # UI_SET_EVBIT
        fcntl.ioctl(self.fd, 0x40045565, self.BTN_TOUCH)        # UI_SET_KEYBIT
        fcntl.ioctl(self.fd, 0x40045564, self.ABS)
        for axis, top in ((self.X, self.MAX), (self.Y, self.MAX), (self.SLOT, 0), (self.TRACKING, 65535),
                          (self.MT_X, self.MAX), (self.MT_Y, self.MAX)):
            fcntl.ioctl(self.fd, 0x40045567, axis)              # UI_SET_ABSBIT
            fcntl.ioctl(self.fd, 0x401C5504, struct.pack("=HHiiiiii", axis, 0, 0, 0, top, 0, 0, 0))  # UI_ABS_SETUP
        fcntl.ioctl(self.fd, 0x405C5503, struct.pack("=HHHH80sI", 3, 1, 1, 1, b"web-touch", 0))      # UI_DEV_SETUP
        fcntl.ioctl(self.fd, 0x5501)                            # UI_DEV_CREATE

    def _emit(self, *events):
        os.write(self.fd, b"".join(struct.pack("@llHHi", 0, 0, *e) for e in events + ((self.SYN, 0, 0),)))

    def at(self, who, x, y):
        x, y = (int(max(0.0, min(1.0, v)) * self.MAX) for v in (x, y))
        with self.lock:
            if self.owner not in (None, who):
                return False
            down = ()
            if self.owner is None:
                self.owner = who
                down = ((self.ABS, self.SLOT, 0), (self.ABS, self.TRACKING, 1), (self.KEY, self.BTN_TOUCH, 1))
            self._emit(*down, (self.ABS, self.MT_X, x), (self.ABS, self.MT_Y, y), (self.ABS, self.X, x), (self.ABS, self.Y, y))
        return True

    def lift(self, who=None):
        """The finger of who, or whoever has it."""
        with self.lock:
            if self.owner is not None and who in (None, self.owner):
                self.owner = None
                self._emit((self.ABS, self.TRACKING, -1), (self.KEY, self.BTN_TOUCH, 0))


# ---------------------------------------------------------------- screen
class Screen:
    """Pictures of the screen from the Wayland compositor (cage)."""
    # our objects; the compositor wants the numbers in order
    DISPLAY, REGISTRY, SYNC, SHM, OUTPUT, MANAGER, FIRST, POOL, BUFFER, MORE = range(1, 11)
    # where red, green and blue are in a pixel
    FORMATS = {0: (2, 1, 0), 1: (2, 1, 0), 0x34324241: (0, 1, 2), 0x34324258: (0, 1, 2)}

    def __init__(self):
        path = os.path.join(os.environ.get("XDG_RUNTIME_DIR") or "/run/user/%d" % os.getuid(),
                            os.environ.get("WAYLAND_DISPLAY") or "wayland-0")
        self.pixels = None
        self.names = {}
        self.synced = self.fresh = self.flipped = False
        self.pending = False        # a picture was asked for
        self.changed = False        # and it has to differ
        self.frame = None           # its number
        self.numbers = [self.FIRST] # that can be used for the next ones
        self.unused = self.MORE     # the first number that never was
        self.failed = 0
        self.offer = None
        self.data = b""
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            self.sock.connect(path)
            self._request(self.DISPLAY, 1, self.REGISTRY)
            self._request(self.DISPLAY, 0, self.SYNC)
            self._until(lambda: self.synced)
            for wanted in ("wl_shm", "wl_output", "zwlr_screencopy_manager_v1"):
                if wanted not in self.names:
                    raise Gone("the compositor has no " + wanted)
            self.version = min(3, self.names["zwlr_screencopy_manager_v1"][1])
            for interface, version, number in (("wl_shm", 1, self.SHM), ("wl_output", 1, self.OUTPUT),
                                               ("zwlr_screencopy_manager_v1", self.version, self.MANAGER)):
                text = interface.encode() + b"\0"
                body = struct.pack("=II", self.names[interface][0], len(text)) + text + b"\0" * (-len(text) % 4)
                self._send(self.REGISTRY, 0, body + struct.pack("=II", version, number))
            self.ask(False)
            self._until(lambda: self.fresh)
        except (OSError, Gone):
            self.close()
            raise

    def close(self):
        self.sock.close()
        if self.pixels is not None:
            self.pixels.close()
            self.pixels = None

    def _send(self, number, op, body=b"", fds=()):
        message = struct.pack("=II", number, (len(body) + 8) << 16 | op) + body
        if fds:
            socket.send_fds(self.sock, [message], fds)
        else:
            self.sock.sendall(message)

    def _request(self, number, op, *args):
        self._send(number, op, struct.pack("=%dI" % len(args), *args))

    def _until(self, done):
        end = time.monotonic() + 5
        while not done():
            left = end - time.monotonic()
            if left <= 0:
                raise Gone("the compositor does not answer")
            if select.select([self.sock], [], [], left)[0]:
                self.read()
            if self.failed and not self.pending:
                self.ask(False)

    def ask(self, changed):
        """For a picture: the next one that differs when changed is set."""
        if self.pending:
            return
        # the compositor sends that a number is free again only along with the next
        # thing it has to say: so there are two or three, used in turn
        if self.numbers:
            self.frame = self.numbers.pop()
        else:
            self.frame, self.unused = self.unused, self.unused + 1
        self.pending, self.offer = True, None
        self.changed = changed and self.version >= 2
        self._request(self.MANAGER, 0, self.frame, 0, self.OUTPUT)  # without the cursor

    def read(self):
        """Takes what the compositor says, when there is something."""
        more = self.sock.recv(8192)
        if not more:
            raise Gone("the compositor went away")
        self.data += more
        while len(self.data) >= 8:
            number, word = struct.unpack_from("=II", self.data)
            size = word >> 16
            if size < 8:
                raise Gone("not a compositor")
            if len(self.data) < size:
                break
            body, self.data = self.data[8:size], self.data[size:]
            self._event(number, word & 0xFFFF, body)

    def _event(self, number, op, body):
        if number == self.DISPLAY and op == 0:
            raise Gone("the compositor says: " + body[12:].rstrip(b"\0").decode("utf-8", "replace"))
        if number == self.DISPLAY and op == 1:
            number = struct.unpack("=I", body)[0]
            if number == self.FIRST or number >= self.MORE:
                self.numbers.append(number)
        elif number == self.SYNC:
            self.synced = True
        elif number == self.REGISTRY and op == 0:
            name, size = struct.unpack_from("=II", body)
            self.names.setdefault(body[8:7 + size].decode(), (name, struct.unpack("=I", body[-4:])[0]))
        elif number == self.frame:
            if op == 0:                                         # buffer
                self.offer = self.offer or struct.unpack("=4I", body)
            if op == 6 or op == 0 and self.version < 3:         # buffer_done
                self._copy()
            elif op == 1:                                       # flags
                self.flipped = bool(struct.unpack("=I", body)[0] & 1)
            elif op in (2, 3):                                  # ready, failed
                self.pending = False
                self.fresh = self.fresh or op == 2
                self.failed = 0 if op == 2 else self.failed + 1
                self._request(self.frame, 1)
                if self.failed > 20:
                    raise Gone("the compositor gives no pictures")

    def _copy(self):
        """The compositor said what it wants to write into: let it."""
        if self.pixels is None:
            self.shape = self.offer
            form, self.width, self.height, self.stride = self.offer
            if form not in self.FORMATS:
                raise Gone("the compositor's pixel format %#x is not known here" % form)
            self.order = self.FORMATS[form]
            size = self.stride * self.height
            fd = os.memfd_create("kscreen-view", os.MFD_CLOEXEC)
            try:
                os.ftruncate(fd, size)
                self.pixels = mmap.mmap(fd, size, mmap.MAP_SHARED, mmap.PROT_READ)
                self._send(self.SHM, 0, struct.pack("=II", self.POOL, size), [fd])
            finally:
                os.close(fd)
            self._request(self.POOL, 0, self.BUFFER, 0, self.width, self.height, self.stride, form)
        elif self.offer != self.shape:
            raise Gone("the screen has another size now")
        self._request(self.frame, 2 if self.changed else 0, self.BUFFER)

    def picture(self):
        """What is on the screen, line after line without a gap."""
        line = self.width * 4
        if self.stride == line and not self.flipped:
            return self.pixels[:]
        lines = range(self.height)
        return b"".join(self.pixels[y * self.stride:y * self.stride + line] for y in (reversed(lines) if self.flipped else lines))

    def png(self):
        """A PNG file (https://www.w3.org/TR/png/)."""
        def chunk(kind, data):
            return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        image, line = colours(self.picture(), self.order, (0, 1, 2), 3), self.width * 3
        rows = b"".join(b"\0" + image[at:at + line] for at in range(0, len(image), line))
        return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", self.width, self.height, 8, 2, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(rows, 1)) + chunk(b"IEND", b""))


def colours(pixels, order, to, size):
    """Pixels of 4 bytes as pixels of size bytes, red, green and blue moved from order to to."""
    out = bytearray(len(pixels) // 4 * size)
    for source, target in zip(order, to):
        out[target::size] = pixels[source::4]
    return out


# ---------------------------------------------------------------- one browser
def same_origin(headers):
    """The request comes from a page of this same server, or from no page."""
    origin = headers.get("origin")
    return origin is None or origin.partition("://")[2].lower() == headers.get("host", "").lower()


class Viewer:
    """A small VNC server for one browser, spoken over a WebSocket."""

    def __init__(self, sock, touch, screen):
        self.sock, self.touch, self.screen = sock, touch, screen
        self.frames = b""           # what came, still in WebSocket frames
        self.said = b""             # the RFB bytes taken out of them
        self.skip = 0               # bytes of clipboard text to ignore
        self.talk = self.version
        self.wants = self.zrle = self.down = False
        self.order = (2, 1, 0)      # as server_init says, until the viewer asks for another
        self.last = None            # the picture as the viewer has it
        self.packer = zlib.compressobj(1)  # one stream for the whole connection
        self.heard = self.touched = time.monotonic()

    # ---- WebSocket (RFC 6455)
    def send(self, data, op=2):
        size = len(data)
        head = (struct.pack(">BB", 0x80 | op, size) if size < 126 else
                struct.pack(">BBH", 0x80 | op, 126, size) if size < 65536 else struct.pack(">BBQ", 0x80 | op, 127, size))
        self.sock.settimeout(30)
        self.sock.sendall(head + data)

    def hear(self, seconds):
        """Waits for the browser or the compositor, and does what they say."""
        ready = select.select([self.sock, self.screen.sock], [], [], max(0, seconds))[0]
        if self.screen.sock in ready:
            self.screen.read()
        if self.sock not in ready:
            return
        data = self.sock.recv(4096)
        if not data:
            raise Gone
        self.heard = time.monotonic()
        self.frames += data
        while len(self.frames) >= 2:
            first, size = self.frames[0], self.frames[1]
            if not size & 0x80 or size == 0xFF:
                raise Gone  # not masked, or far too long
            size, at = size & 0x7F, 2
            if size == 126:
                if len(self.frames) < 4:
                    return
                size, at = struct.unpack_from(">H", self.frames, 2)[0], 4
            if size > 4096:
                raise Gone
            end = at + 4 + size
            if len(self.frames) < end:
                return
            mask, data = self.frames[at:at + 4], self.frames[at + 4:end]
            self.frames = self.frames[end:]
            data = bytes(b ^ mask[i & 3] for i, b in enumerate(data))
            op = first & 15
            if op == 8:
                self.send(data[:2], 8)
                raise Gone
            if op == 9:
                self.send(data[:125], 10)
            elif op in (0, 2):
                self.said += data
                self.messages()

    # ---- what the browser says (RFC 6143, 7.1 to 7.5)
    def messages(self):
        while True:
            drop = min(self.skip, len(self.said))
            self.skip -= drop
            self.said = self.said[drop:]
            used = self.talk(self.said) if self.said else 0
            if not used:
                break
            self.said = self.said[used:]
        if len(self.said) > 8192:
            raise Gone

    def version(self, m):
        if len(m) < 12:
            return 0
        if m[:12] != b"RFB 003.008\n":
            raise Gone
        self.send(b"\1\1")          # one kind of security: none
        self.talk = self.security
        return 12

    def security(self, m):
        if m[0] != 1:
            raise Gone
        self.send(b"\0\0\0\0")
        self.talk = self.init
        return 1

    def init(self, m):
        name = b"KlipperScreen"
        self.send(struct.pack(">HHBBBBHHHBBB3xI", self.screen.width, self.screen.height, 32, 24, 0, 1, 255, 255, 255, 16, 8, 0, len(name)) + name)
        self.talk = self.message
        return 1

    def message(self, m):
        """Handles the first message: how long it was, 0 when more has to come."""
        kind = m[0]
        if kind == 2 and len(m) >= 4:               # SetEncodings
            size = 4 + 4 * struct.unpack_from(">H", m, 2)[0]
        else:
            size = {0: 20, 2: 4, 3: 10, 4: 8, 5: 6, 6: 8}.get(kind)
        if size is None or size > 4100:
            raise Gone
        if len(m) < size or kind == 2 and len(m) < 4:
            return 0
        if kind == 0:                               # SetPixelFormat
            bits, depth, big, true, *top = struct.unpack_from(">BBBBHHHBBB", m, 4)
            if (bits, depth, big, top[:3]) != (32, 24, 0, [255] * 3) or not true or sorted(top[3:]) != [0, 8, 16]:
                raise Gone("the viewer wants a pixel format other than 24 bit colour")
            self.order = tuple(shift // 8 for shift in top[3:])
            self.last, self.screen.fresh = None, True
        elif kind == 2:
            self.zrle = ZRLE in struct.unpack_from(">%di" % (size // 4 - 1), m, 4)
        elif kind == 3:                             # FramebufferUpdateRequest
            if not m[1]:                            # not incremental: it has nothing
                self.last, self.screen.fresh = None, True
            self.wants = True
        elif kind == 5:                             # PointerEvent: left or right button is the finger
            buttons, x, y = struct.unpack_from(">BHH", m, 1)
            if buttons & 5:
                self.down, self.touched = True, time.monotonic()
                self.touch.at(self, (x + 0.5) / self.screen.width, (y + 0.5) / self.screen.height)
            else:
                self.lift()
        elif kind == 6:                             # ClientCutText
            self.skip = struct.unpack_from(">I", m, 4)[0]
            if self.skip > 1 << 20:
                raise Gone
        return size

    def lift(self):
        if self.down:
            self.down = False
            self.touch.lift(self)

    # ---- the picture (RFC 6143, 7.6.1 and 7.7)
    def update(self):
        """A FramebufferUpdate with what changed, or None."""
        now, before, self.last = self.screen.picture(), self.last, None
        width, height, line, rects = self.screen.width, self.screen.height, self.screen.width * 4, []
        for y in range(0, height, TILE):
            h = min(TILE, height - y)
            top, end = y * line, (y + h) * line
            if before is not None and now[top:end] == before[top:end]:
                continue
            run = []
            for x in range(0, width + TILE, TILE):
                tile = None
                if x < width:
                    size = min(TILE, width - x) * 4
                    starts = range(top + x * 4, end, line)
                    tile = b"".join([now[at:at + size] for at in starts])
                    if before is not None and tile == b"".join([before[at:at + size] for at in starts]):
                        tile = None
                if tile is not None:
                    run.append(tile)
                elif run:
                    first = x - TILE * len(run)
                    rects.append(self.rectangle(first, y, min(x, width) - first, h, run))
                    run = []
        self.last = now
        return struct.pack(">BxH", 0, len(rects)) + b"".join(rects) if rects else None

    def rectangle(self, x, y, w, h, tiles):
        head = struct.pack(">HHHHi", x, y, w, h, ZRLE if self.zrle else RAW)
        if not self.zrle:
            tiles = [(bytes(colours(t, self.screen.order, self.order, 4)), len(t) // h) for t in tiles]
            return head + b"".join([t[row * size:(row + 1) * size] for row in range(h) for t, size in tiles])
        data = []
        for tile in tiles:
            pixel = tile[:4]
            if tile == pixel * (len(tile) // 4):    # one colour
                data += b"\1", colours(pixel, self.screen.order, self.order, 3)
            else:                                   # as it is: zlib packs it well enough
                data += b"\0", colours(tile, self.screen.order, self.order, 3)
        packed = self.packer.compress(b"".join(data)) + self.packer.flush(zlib.Z_SYNC_FLUSH)
        return head + struct.pack(">I", len(packed)) + packed

    def serve(self):
        try:
            os.setpriority(os.PRIO_PROCESS, threading.get_native_id(), 19)  # of this thread
        except OSError:
            pass
        self.send(b"RFB 003.008\n")
        pinged = following = time.monotonic()
        while True:
            now = time.monotonic()
            wait = 1
            if self.wants:
                if now < following:
                    wait = following - now
                elif self.screen.fresh:
                    wait = 0
                elif not self.screen.pending:
                    self.screen.ask(True)
            self.hear(wait)
            now = time.monotonic()
            if now - self.heard > GONE:
                raise Gone
            if self.down and now - self.touched > FINGER_LOST:
                self.lift()
            if now - pinged > PING:
                pinged = now
                self.send(b"", 9)
            if not self.wants or not self.screen.fresh or now < following:
                continue
            self.screen.fresh = False
            work = time.thread_time()
            update = self.update()
            if update:
                self.wants = False
                self.send(update)
            work = time.thread_time() - work
            following = time.monotonic() + max(FASTEST, work * (1 / CPU_SHARE - 1))


# ---------------------------------------------------------------- HTTP
class Server:
    def __init__(self):
        self.listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.listener.bind(("0.0.0.0", PORT))
        self.listener.listen(16)
        self.touch = Touch()
        with open(PAGE, "rb") as f:
            self.page = f.read()
        self.places = threading.BoundedSemaphore(MAX_CONNECTIONS)
        self.live = threading.BoundedSemaphore(MAX_LIVE)

    def run(self):
        while True:
            sock = self.listener.accept()[0]
            if not self.places.acquire(blocking=False):
                sock.close()
                continue
            threading.Thread(target=self.connection, args=(sock,), daemon=True).start()

    def connection(self, sock):
        try:
            with sock:
                self.request(sock)
        except Gone as e:
            if str(e):
                log(e)
        except (OSError, ValueError, struct.error):
            pass  # the browser went away
        finally:
            self.places.release()

    @staticmethod
    def answer(sock, status, body, kind="text/plain"):
        body = body.encode() if isinstance(body, str) else body
        sock.sendall(("HTTP/1.0 %s\r\nContent-Type: %s\r\nContent-Length: %d\r\nCache-Control: no-store\r\n"
                      "Connection: close\r\n\r\n" % (status, kind, len(body))).encode() + body)

    def request(self, sock):
        sock.settimeout(5)
        data = b""
        while b"\r\n\r\n" not in data:
            more = sock.recv(4096)
            if not more or len(data) > 8192:
                return
            data += more
        first, *lines = data.split(b"\r\n\r\n")[0].decode("latin-1").split("\r\n")
        method, _, rest = first.partition(" ")
        path, _, query = rest.partition(" ")[0].partition("?")
        headers = {k.strip().lower(): v.strip() for k, _, v in (line.partition(":") for line in lines)}
        if method != "GET":
            self.answer(sock, "501 Not Implemented", "unsupported")
        elif path == "/ws":
            self.websocket(sock, headers)
        elif path == "/s.png":
            try:
                screen = Screen()
            except (OSError, Gone) as e:
                self.answer(sock, "503 Unavailable", str(e))
                return
            try:
                self.answer(sock, "200 OK", screen.png(), "image/png")
            finally:
                screen.close()
        elif path in ("/tap", "/swipe"):
            names = ("x", "y") if path == "/tap" else ("x1", "y1", "x2", "y2", "ms")
            values = dict(part.partition("=")[::2] for part in query.split("&"))
            try:
                numbers = [float(values[name]) for name in names]
                if not all(-1e6 < n < 1e6 for n in numbers):
                    raise ValueError
            except (KeyError, ValueError):
                self.answer(sock, "400 Bad Request", "bad")
                return
            done = self.stroke(*numbers) if path == "/swipe" else self.stroke(*numbers, *numbers, 80)
            self.answer(sock, "200 OK" if done else "503 Busy", "ok" if done else "busy")
        else:
            self.answer(sock, "200 OK", self.page, "text/html; charset=utf-8")

    def stroke(self, x1, y1, x2, y2, ms):
        me, end = object(), time.monotonic() + 4
        while not self.touch.at(me, x1, y1):    # one finger at a time
            if time.monotonic() > end:
                return False
            time.sleep(0.02)
        try:
            steps = 1 if (x1, y1) == (x2, y2) else 12
            for i in range(1, steps + 1):
                time.sleep(max(0, min(5000, ms)) / 1000 / steps)
                if steps > 1:
                    self.touch.at(me, x1 + (x2 - x1) * i / steps, y1 + (y2 - y1) * i / steps)
        finally:
            self.touch.lift(me)
        return True

    def websocket(self, sock, headers):
        if not same_origin(headers):
            self.answer(sock, "403 Forbidden", "origin")
            return
        if "sec-websocket-key" not in headers:
            self.answer(sock, "400 Bad Request", "a websocket")
            return
        if not self.live.acquire(blocking=False):
            self.answer(sock, "503 Busy", "too many")
            return
        viewer = screen = None
        try:
            try:
                screen = Screen()
            except (OSError, Gone) as e:
                self.answer(sock, "503 Unavailable", str(e))
                return
            key = headers["sec-websocket-key"] + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
            binary = "Sec-WebSocket-Protocol: binary\r\n" if "binary" in headers.get("sec-websocket-protocol", "") else ""
            sock.sendall(("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                          "Sec-WebSocket-Accept: %s\r\n%s\r\n"
                          % (base64.b64encode(hashlib.sha1(key.encode()).digest()).decode(), binary)).encode())
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            viewer = Viewer(sock, self.touch, screen)
            viewer.serve()
        finally:
            if viewer:
                viewer.lift()
            if screen:
                screen.close()
            self.live.release()


def main():
    if sys.argv[1:] == ["--check"]:     # only the screen
        screen = Screen()
        print("screen %dx%d, format %#x, screencopy version %d" % (screen.width, screen.height, screen.shape[0], screen.version))
        return
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    server = Server()
    log("kscreen-view %s on port %d" % (VERSION, PORT))
    try:
        server.run()
    except KeyboardInterrupt:
        pass
    finally:
        server.touch.lift()
        sys.stderr.flush()
        os._exit(0)


if __name__ == "__main__":
    main()
