"""What the pages share: the helper, the current profile, and applying it."""
import copy

from PySide6.QtCore import QObject, QTimer, Signal

from . import config
from .client import Client

NONE = {"version": "", "keyd": {"version": "", "active": False, "enabled": False}, "files": [],
        "devices": [], "leds": {}, "mouse_off": False, "trial": 0, "backups": []}


class Core(QObject):
    status_changed = Signal()
    profile_changed = Signal()            # another profile, or an edit
    keys = Signal(list, list)             # held codes, [[node, hex]]
    trial = Signal(int, str)              # seconds left, or 0 and how it ended
    message = Signal(str)                 # shown at the bottom of the window

    def __init__(self, path=None, parent=None):
        super().__init__(parent)
        self.client = Client(path, self) if path else Client(parent=self)
        self.status, self.down, self.nodes = NONE, set(), {}
        self.known = False                # have we looked at least once?
        self.watchers = set()
        self.client.event.connect(self._event)
        self.client.link.connect(self._link)
        self.client.looked.connect(self._looked)
        self.timer = QTimer(self, interval=4000)
        self.timer.timeout.connect(self.client.look)
        self.timer.start()
        names = config.names()
        self.name = "Default" if "Default" in names or not names else names[0]
        self.profile = config.empty()
        if names:
            self.open(self.name)
        self.settled = False              # opened the installed profile yet?
        self.client.open()
        self.client.look()

    def close(self):
        """Stop listening, so that no late answer reaches a closed window."""
        self.timer.stop()
        self.client.close()

    # -- status --------------------------------------------------------------
    def _link(self, up, _reason):
        self.down = set()
        self.keys.emit([], [])
        if up and self.watchers:
            self.client.ask("watch", on=True)
        self.client.look()

    def _looked(self, status):
        self.status, self.known = status, True
        if not self.settled:
            self.settled = True
            name, _stale = self.installed()
            if name in config.names() and name != self.name:
                self.open(name)
        self.status_changed.emit()

    def _event(self, message):
        kind = message["event"]
        if kind == "keys":
            self.nodes.update(message["down"])
            self.down = {code for code, _node in message["down"]}
            self.keys.emit(sorted(self.down), message["raw"])
        elif kind == "trial":
            self.trial.emit(message["left"], message.get("result", ""))
        elif kind == "changed":
            self.client.look()

    def helper(self):
        return self.client.is_open()

    def can_watch(self):
        return self.helper() and bool(self.status["devices"])

    def watch(self, who, on):
        """Key presses are only sent while something on screen needs them."""
        before = bool(self.watchers)
        (self.watchers.add if on else self.watchers.discard)(who)
        if bool(self.watchers) != before:
            self.down = set()
            self.client.ask("watch", on=bool(self.watchers))

    def installed(self):
        return config.installed_info(self.status["files"])

    # -- the profile ---------------------------------------------------------
    def open(self, name):
        try:
            self.profile = config.load(name)
        except (OSError, ValueError) as error:
            self.message.emit(f"{name}: {error}")
            return False
        self.name = name
        self.profile_changed.emit()
        return True

    def edit(self, change):
        """Apply change(profile) and save it. Nothing reaches the keyboard yet."""
        profile = copy.deepcopy(self.profile)
        try:
            change(profile)
            if self.known and self.sound(self.profile):
                # an edit must not break it, but one that is broken can be mended step by step
                config.validate(profile, config.carried_layers(profile, self.status["files"]))
            config.save(self.name, profile)
        except (OSError, ValueError) as error:
            self.message.emit(str(error))
            return False
        self.profile = profile
        self.profile_changed.emit()
        return True

    def sound(self, profile):
        try:
            config.validate(profile, config.carried_layers(profile, self.status["files"]))
        except ValueError:
            return False
        return True

    def text(self):
        """The keyd file for this profile. Raises ValueError with a reason."""
        linked = []
        for rule in config.load_apps()["rules"]:
            try:
                linked.append(config.load(rule["profile"]))
            except (OSError, ValueError):
                continue                  # the page with the rules says so
        return config.generate(self.name, self.profile, self.status["files"], linked)

    def pending(self):
        """Is the profile different from what keyd uses now?"""
        try:
            text = self.text()
        except ValueError:
            return True
        return text != next((f["text"] for f in self.status["files"]
                             if f["name"] == "keyboard-control.conf"), None)

    def apply(self, seconds, done=None):
        try:
            text = self.text()
        except ValueError as error:
            return self.message.emit(str(error))

        def answer(reply):
            if not reply["ok"]:
                self.message.emit(reply["error"])
            elif not reply["trial"]:
                self.message.emit("In use now.")
            if done:
                done(reply)
        self.client.ask("apply", answer, text=text, trial=seconds)

    def do(self, request, success="", **args):
        """A request whose failure should be shown."""
        self.client.ask(request, lambda r: (
            self.message.emit(success if r["ok"] else r["error"]), self.client.look()), **args)
