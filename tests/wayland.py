"""Private, single-window Wayland test display for GTK's Cairo renderer.

Only the viewer connects, over an inherited socket pair. The server supplies
a screen and input seat and reads the actual shared-memory frames. Opcode
numbers follow wayland.xml and stable/xdg-shell/xdg-shell.xml.
"""

import os
import select
import socket
import struct
import subprocess
import tempfile
import time
from contextlib import ExitStack

from PIL import Image


GLOBALS = {
    "wl_compositor": 4,
    "wl_shm": 1,
    "wl_output": 3,
    "wl_seat": 5,
    "wl_data_device_manager": 3,
    "xdg_wm_base": 1,
    "wl_subcompositor": 1,
}
KEYMAP = b"""xkb_keymap {
    xkb_keycodes { include "evdev+aliases(qwerty)" };
    xkb_types { include "complete" };
    xkb_compatibility { include "complete" };
    xkb_symbols { include "pc+us" };
};\0"""


def word(n):
    return struct.pack("=I", n & 0xFFFFFFFF)


def string(text):
    data = text.encode() + b"\0"
    return word(len(data)) + data + bytes(-len(data) % 4)


def now():
    return int(time.monotonic() * 1000)


class Display(ExitStack):
    def __init__(self, binary, pdf):
        super().__init__()
        server, client = socket.socketpair()
        self.sock = self.enter_context(server)
        with client:
            env = dict(
                os.environ,
                GDK_BACKEND="wayland",
                WAYLAND_SOCKET=str(client.fileno()),
                GSK_RENDERER="cairo",
                GSETTINGS_BACKEND="memory",
                GTK_A11Y="none",
                GDK_SCALE="1",
            )
            self.app = self.enter_context(
                subprocess.Popen([binary, pdf], env=env, pass_fds=[client.fileno()])
            )
            self.callback(self.app.kill)

        self.objects = {1: "wl_display"}
        self.fds = []
        self.pools = {}
        self.buffers = {}
        self.attached = self.frame = self.image = None
        self.serial = self.surface = 0
        self.configured = False
        self.pending = b""

    def seq(self):
        self.serial += 1
        return self.serial

    def send(self, obj, opcode, *values, fd=None):
        data = b"".join(v if isinstance(v, bytes) else word(v) for v in values)
        ancillary = (
            [] if fd is None else [(socket.SOL_SOCKET, socket.SCM_RIGHTS, word(fd))]
        )
        header = word(obj) + word((len(data) + 8) << 16 | opcode)
        self.sock.sendmsg([header + data], ancillary)

    def pump(self, seconds):
        deadline = time.monotonic() + seconds
        while select.select([self.sock], [], [], max(0, deadline - time.monotonic()))[
            0
        ]:
            data, fds, _, _ = socket.recv_fds(self.sock, 65536, 32)
            assert data, "Viewer disconnected"
            for fd in fds:
                self.callback(os.close, fd)
            self.fds.extend(fds)
            self.pending += data
            while len(self.pending) >= 8:
                obj, header = struct.unpack_from("=II", self.pending)
                size = header >> 16
                if len(self.pending) < size:
                    break
                args = struct.unpack_from(f"={size // 4 - 2}I", self.pending, 8)
                self.pending = self.pending[size:]
                self.request(obj, header & 0xFFFF, args)

    def request(self, obj, opcode, args):
        # Ignore requests unrelated to the test, such as cursor updates.
        match self.objects.get(obj), opcode:
            case "wl_display", 0:  # sync
                self.done(args[0], self.seq())
            case "wl_display", 1:  # get_registry
                self.objects[args[0]] = "wl_registry"
                for i, (name, version) in enumerate(GLOBALS.items(), 1):
                    self.send(args[0], 0, i, string(name), version)
            case "wl_registry", 0:
                self.bind(list(GLOBALS)[args[0] - 1], args[-1])
            case "wl_seat", 0:
                self.pointer = args[0]
            case "wl_seat", 1:
                self.keyboard = args[0]
                with tempfile.TemporaryFile() as f:
                    f.write(KEYMAP)
                    f.flush()
                    self.send(self.keyboard, 0, 1, len(KEYMAP), fd=f.fileno())
                self.send(self.keyboard, 5, 25, 400)
            case "xdg_wm_base", 2:  # get_xdg_surface
                self.xsurface, self.surface = args
                self.objects[self.xsurface] = "xdg_surface"
                self.objects[self.surface] = "wl_surface"
            case "xdg_surface", 1:
                self.toplevel = args[0]
            case "wl_shm", 0:  # create_pool
                self.objects[args[0]] = "wl_shm_pool"
                self.pools[args[0]] = self.fds.pop(0)
            case "wl_shm_pool", 0:  # create_buffer
                self.buffers[args[0]] = self.pools[obj], *args[1:]
            case "wl_surface", 1:
                self.attached = args[0]
            case "wl_surface", 3:
                self.frame = args[0]
            case "wl_surface", 6:
                self.commit()

    def bind(self, name, obj):
        self.objects[obj] = name
        if name == "wl_output":
            self.output = obj
            self.send(obj, 0, 0, 0, 320, 220, 0, string("test"), string("screen"), 0)
            self.send(obj, 1, 3, 1280, 900, 60000)
            self.send(obj, 3, 1)
            self.send(obj, 2)
        elif name == "wl_seat":
            self.send(obj, 1, string("test"))
            self.send(obj, 0, 3)  # pointer and keyboard
        elif name == "wl_shm":
            self.send(obj, 0, 0)  # ARGB8888
            self.send(obj, 0, 1)  # XRGB8888

    def done(self, callback, value):
        self.send(callback, 0, value)
        self.send(1, 1, callback)  # delete_id

    def commit(self):
        if not self.configured:
            self.resize(0, 0)  # let the viewer choose the initial dimensions
        if self.attached:
            if self.image is None:
                self.send(self.surface, 0, self.output)
                self.send(self.keyboard, 1, self.seq(), self.surface, 0)
                self.send(self.keyboard, 4, self.seq(), 0, 0, 0, 0)
                self.send(
                    self.pointer, 0, self.seq(), self.surface, 240 * 256, 180 * 256
                )
                self.send(self.pointer, 5)
            fd, offset, w, h, stride, fmt = self.buffers[self.attached]
            assert fmt in (0, 1)
            data = os.pread(fd, stride * h, offset)
            self.image = Image.frombytes("RGB", (w, h), data, "raw", "BGRX", stride)
            self.send(self.attached, 0)  # release buffer
            self.attached = None
        if self.frame:
            self.done(self.frame, now())
            self.frame = None

    def resize(self, width, height):
        self.send(self.toplevel, 0, width, height, 4, 4)  # activated
        self.send(self.xsurface, 0, self.seq())
        self.configured = True

    def key(self, code):
        for state in (1, 0):
            self.send(self.keyboard, 3, self.seq(), now(), code, state)

    def click(self, button):
        for state in (1, 0):
            self.send(self.pointer, 3, self.seq(), now(), button, state)
            self.send(self.pointer, 5)

    def scroll(self, delta):
        self.send(self.pointer, 4, now(), 0, delta * 256)
        self.send(self.pointer, 5)
