"""Talks to the root helper, and looks around without it when it is missing."""
import importlib.machinery
import importlib.util
import json
import os
import threading
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtNetwork import QLocalSocket

from .agent import SOCKET

HELPER = Path(__file__).resolve().parents[2] / "daemon" / "keyboard-controld"


def _helper_code():
    """The helper's own functions for finding devices; they need no root."""
    path = HELPER if HELPER.exists() else Path("/usr/local/bin/keyboard-controld")
    loader = importlib.machinery.SourceFileLoader("keyboard_controld", str(path))
    module = importlib.util.module_from_spec(
        importlib.util.spec_from_loader("keyboard_controld", loader))
    loader.exec_module(module)
    return module


def local_status():
    """What can be seen without the helper."""
    code = _helper_code()
    keyd, devices = code.Keyd(), code.Devices()
    files = code.Files("/etc/keyd", "/nonexistent")
    return {"version": "", "keyd": {"version": keyd.version(), "active": keyd.active(),
                                    "enabled": keyd.enabled()},
            "files": [{"name": n, "text": t, "held": code.HELD in t,
                       "match": code.match_kind(t) if n.endswith(".conf") else ""}
                      for n, t in files.current().items()],
            "devices": devices.nodes(), "leds": devices.leds(), "mouse_off": False,
            "trial": 0, "backups": []}


class Client(QObject):
    event = Signal(dict)
    link = Signal(bool, str)              # connected, reason when not
    looked = Signal(dict)                 # a status, from the helper or from us

    def __init__(self, path=SOCKET, parent=None):
        super().__init__(parent)
        self.path, self.buffer, self.waiting, self.id = path, b"", {}, 0
        self.reason = "The helper is not running."
        self.looking = False
        self.socket = QLocalSocket(self)
        self.socket.connected.connect(self._connected)
        self.socket.disconnected.connect(lambda: self._lost("The helper stopped."))
        self.socket.readyRead.connect(self._read)
        self.socket.errorOccurred.connect(self._failed)
        self.retry = QTimer(self, interval=1500)
        self.retry.timeout.connect(self.open)
        self.retry.start()

    def open(self):
        if self.socket.state() == QLocalSocket.LocalSocketState.UnconnectedState:
            self.socket.connectToServer(self.path)

    def close(self):
        self.retry.stop()
        self.waiting = {}
        self.socket.blockSignals(True)
        self.socket.abort()

    def is_open(self):
        return self.socket.state() == QLocalSocket.LocalSocketState.ConnectedState

    def ask(self, do, done=None, **args):
        """Send a request; `done` gets the reply, which has ok and maybe error."""
        if not self.is_open():
            if done:
                done({"ok": False, "error": self.reason})
            return
        self.id += 1
        self.waiting[self.id] = done
        self.socket.write(json.dumps({"id": self.id, "do": do, **args}).encode() + b"\n")
        self.socket.flush()

    def look(self):
        """Refresh the status. Without the helper this runs in a thread."""
        if self.is_open():
            self.ask("status", lambda r: r["ok"] and self.looked.emit(r))
        elif not self.looking:
            self.looking = True
            threading.Thread(target=self._look, daemon=True).start()

    def _look(self):
        try:
            self.looked.emit(local_status())
        except (OSError, RuntimeError):   # RuntimeError: the window closed meanwhile
            pass
        self.looking = False

    def _connected(self):
        self.buffer = b""
        self.link.emit(True, "")

    def _lost(self, reason):
        self.reason = reason
        waiting, self.waiting = self.waiting, {}
        for done in waiting.values():
            if done:
                done({"ok": False, "error": reason})
        self.link.emit(False, reason)

    def _failed(self, error):
        if error == QLocalSocket.LocalSocketError.SocketAccessError:
            self._lost("The helper belongs to another user. Run install.sh again as yourself.")
        elif not self.is_open():
            self._lost("The helper is not running." if os.path.exists("/usr/local/bin/keyboard-controld")
                       else "The helper is not installed. Run install.sh first.")

    def _read(self):
        self.buffer += bytes(self.socket.readAll())
        *lines, self.buffer = self.buffer.split(b"\n")
        for line in lines:
            message = json.loads(line)
            if "event" in message:
                self.event.emit(message)
            else:
                done = self.waiting.pop(message.get("id"), None)
                if done:
                    done(message)
