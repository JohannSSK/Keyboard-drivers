"""A pretend /etc/keyd, /sys and systemd, so the real helper runs without root."""
import importlib.machinery
import importlib.util
import json
import os
import shutil
import socket
import stat
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "gui"))

loader = importlib.machinery.SourceFileLoader("controld", str(ROOT / "daemon/keyboard-controld"))
spec = importlib.util.spec_from_loader("controld", loader)
controld = importlib.util.module_from_spec(spec)
sys.modules["controld"] = controld
loader.exec_module(controld)

REAL_KEYD = os.environ.get("KEYD") or shutil.which("keyd")
DEFAULT = "# mine\n[ids]\n\n*\n\n[main]\n\ncapslock = overload(control, esc)\nf1 = command(echo hi)\n"

KEYD = """#!/bin/sh
echo "$@" >> {dir}/calls
case "$1" in
--version) echo "keyd v2.6.0 (test)";;
--help) echo "    check [<config file>...]";;
check) if [ -n "{real}" ]; then exec "{real}" "$@"; fi
       if grep -q "BROKEN" "$2"; then echo "bad line"; exit 1; fi;;
reload) [ ! -e {dir}/reload-fails ];;
esac
"""
SYSTEMCTL = """#!/bin/sh
echo "systemctl $@" >> {dir}/calls
case "$1" in
is-active) [ -e {dir}/active ] && echo active || echo inactive;;
is-enabled) echo enabled;;
start|enable|restart) touch {dir}/active;;
stop|disable) rm -f {dir}/active;;
esac
"""


class World:
    def __init__(self, folder, default=DEFAULT):
        self.dir = Path(folder)
        self.etc, self.state = self.dir / "etc", self.dir / "state"
        self.etc.mkdir()
        if default is not None:
            (self.etc / "default.conf").write_text(default)
        for name, text in (("keyd", KEYD), ("systemctl", SYSTEMCTL)):
            path = self.dir / name
            path.write_text(text.format(dir=self.dir, real=REAL_KEYD or ""))
            path.chmod(path.stat().st_mode | stat.S_IXUSR)
        (self.dir / "active").touch()
        self.make_sys()
        self.socket = str(self.dir / "control.sock")
        self.logged = []

    def make_sys(self):
        """The nodes the user's keyboard has, with the same names."""
        cls = self.dir / "sys/class"
        kinds = [(7, "SINO WEALTH Gaming KB ", "0", "7"),
                 (8, "SINO WEALTH Gaming KB  System Control", "0", "0"),
                 (9, "SINO WEALTH Gaming KB  Consumer Control", "0", "0"),
                 (10, "SINO WEALTH Gaming KB  Keyboard", "0", "0"),
                 (11, "SINO WEALTH Gaming KB  Mouse", "1943", "0")]
        for n, name, rel, led in kinds:
            d = cls / f"input/input{n + 20}"
            (d / "id").mkdir(parents=True)
            (d / "capabilities").mkdir()
            (d / "id/vendor").write_text("258a\n")
            (d / "id/product").write_text("002a\n")
            (d / "name").write_text(name + "\n")
            (d / "capabilities/rel").write_text(rel + "\n")
            (d / "capabilities/led").write_text(led + "\n")
            (d / "inhibited").write_text("0\n")
            (cls / f"input/event{n}").mkdir()
            (cls / f"input/event{n}/device").symlink_to(d)
            if led == "7":
                for light, value in (("numlock", 1), ("capslock", 0), ("scrolllock", 0)):
                    (d / f"input{n + 20}::{light}").mkdir()
                    (d / f"input{n + 20}::{light}/brightness").write_text(f"{value}\n")
        for n in (2, 3):
            iface = self.dir / f"sys/usb/if{n - 2}"
            (iface / "hid").mkdir(parents=True)
            (iface / "bInterfaceNumber").write_text(f"0{n - 2}\n")
            (iface / "hid/uevent").write_text("HID_ID=0003:0000258A:0000002A\n")
            (cls / f"hidraw/hidraw{n}").mkdir(parents=True)
            (cls / f"hidraw/hidraw{n}/device").symlink_to(iface / "hid")

    def helper(self):
        return controld.Helper(
            controld.Files(str(self.etc), str(self.state)),
            controld.Keyd(str(self.dir / "keyd"), str(self.dir / "systemctl")),
            controld.Devices(str(self.dir / "sys"), str(self.dir / "dev")),
            os.getuid(), self.logged.append)

    def calls(self):
        path = self.dir / "calls"
        return path.read_text().splitlines() if path.exists() else []


class Running:
    """The helper serving its socket from a thread."""

    def __init__(self, world):
        self.world, self.helper = world, world.helper()
        self.server = controld.listen(world.socket, os.getuid())
        self.stop = False
        self.thread = threading.Thread(target=self.loop, daemon=True)
        self.thread.start()

    def loop(self):
        while not self.stop:
            self.helper.next_scan = min(self.helper.next_scan, time.monotonic() + .05)
            self.helper.tick(self.server)
        self.helper.close()

    def close(self):
        if self.stop:
            return
        self.stop = True
        self.thread.join(5)
        self.server.close()


class Client:
    def __init__(self, path):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(10)
        self.sock.connect(path)
        self.file = self.sock.makefile("r")
        self.events, self.id = [], 0

    def ask(self, do, **args):
        self.id += 1
        self.sock.sendall(json.dumps({"id": self.id, "do": do, **args}).encode() + b"\n")
        while True:
            message = json.loads(self.file.readline())
            if message.get("id") == self.id:
                return message
            self.events.append(message)

    def event(self, kind, timeout=10):
        """The next event of this kind."""
        end = time.time() + timeout
        while time.time() < end:
            for i, message in enumerate(self.events):
                if message["event"] == kind:
                    return self.events.pop(i)
            self.events.append(json.loads(self.file.readline()))
        raise TimeoutError(kind)

    def close(self):
        self.file.close()
        self.sock.close()
