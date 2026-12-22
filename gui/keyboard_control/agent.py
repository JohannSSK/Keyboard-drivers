"""keyboard-agent: the part that runs as you, in the background.

It opens programs when a key asks for one (keyd itself would run them as root),
and changes the keys to match the window you are in. Needs no Qt.
"""
import fcntl
import json
import os
import select
import signal
import socket
import subprocess
import sys
import time

from . import config

SOCKET = os.environ.get("KEYBOARD_CONTROL_SOCKET", "/run/keyboard-control/control.sock")
OWN_WINDOW = "keyboard-control"


def lock_path():
    return os.path.join(os.environ.get("XDG_RUNTIME_DIR") or "/tmp",
                        f"keyboard-agent-{os.getuid()}.lock")


def running():
    try:
        with open(lock_path(), "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return True
    return False


def active_window():
    """The class of the focused window ('' for the empty desktop), or None."""
    try:
        done = subprocess.run(["hyprctl", "activewindow", "-j"], capture_output=True,
                              timeout=2, stdin=subprocess.DEVNULL)
        data = json.loads(done.stdout)
        return str(data.get("class", "")) if isinstance(data, dict) else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def rule_for(rules, window):
    return next((r["profile"] for r in rules if r["window"].lower() in window.lower()), None)


def start(command):
    return subprocess.Popen(command, shell=True, start_new_session=True,
                            cwd=os.path.expanduser("~"), stdin=subprocess.DEVNULL)


class Agent:
    def __init__(self, path=SOCKET, window=active_window):
        self.path, self.window = path, window
        self.sock, self.buffer = None, b""
        self.children = []
        self.applied = None               # expressions now in force; None = unknown
        self.failed = None                # what was refused, so we complain once
        self.poll_at = 0

    def log(self, text):
        print(text, file=sys.stderr, flush=True)

    def connect(self):
        try:
            sock = socket.socket(socket.AF_UNIX)
            sock.connect(self.path)
            self.sock, self.buffer, self.applied = sock, b"", None
            self.log("connected")
        except OSError:
            sock.close()

    def drop(self):
        if self.sock:
            self.sock.close()
            self.log("disconnected")
        self.sock, self.buffer, self.applied = None, b"", None

    def send(self, **message):
        try:
            self.sock.sendall(json.dumps(message).encode() + b"\n")
        except OSError:
            self.drop()

    def follow_window(self):
        apps = config.load_apps()
        if not apps["rules"] and not self.applied:
            return
        window = self.window()
        # editing must not make the keys jump back under your hands
        if window is None or window == OWN_WINDOW:
            return
        name = rule_for(apps["rules"], window)
        wanted = []
        if name:
            try:
                wanted = config.overlay(config.load(name))
            except (OSError, ValueError) as error:
                if self.failed != str(error):
                    self.failed = str(error)
                    self.log(f"profile {name!r}: {error}")
        if wanted != (self.applied or []) and wanted != self.failed:
            self.log(f"{window or 'desktop'}: {name or 'normal keys'}")
            self.applied, self.failed = wanted, None
            self.send(id=1, do="bind", set=wanted or ["reset"])

    def handle(self, message):
        if message.get("event") == "launch":
            command = config.load_apps()["programs"].get(message.get("name"))
            if command:
                self.log(f"opening {message['name']}")
                self.children.append(start(command))
            else:
                self.log(f"no program named {message.get('name')!r}")
        elif message.get("event") == "changed":
            self.applied, self.failed = None, None       # a reload clears window keys
            self.poll_at = 0
        elif message.get("id") == 1 and not message.get("ok"):
            self.log(f"keys refused: {message.get('error')}")
            self.failed, self.applied = self.applied, []

    def tick(self, timeout=0.3):
        now = time.monotonic()
        if now >= self.poll_at:
            self.poll_at = now + 0.3
            if not self.sock:
                self.connect()
            if self.sock:
                self.follow_window()
            self.children = [c for c in self.children if c.poll() is None]
        if not self.sock:
            return time.sleep(timeout)
        if select.select([self.sock], [], [], timeout)[0]:
            try:
                data = self.sock.recv(65536)
            except OSError:
                data = b""
            if not data:
                return self.drop()
            *lines, self.buffer = (self.buffer + data).split(b"\n")
            for line in lines:
                self.handle(json.loads(line))


def main():
    lock = open(lock_path(), "a")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return 0                          # already running
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    agent = Agent()
    try:
        while True:
            agent.tick()
    except KeyboardInterrupt:
        pass
    return 0
