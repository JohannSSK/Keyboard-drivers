"""Painted keyboard, key capture, and the dialog that maps one key."""
import time

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFontMetricsF, QPainter, QPen
from PySide6.QtWidgets import (QCheckBox, QComboBox, QCompleter, QDialog, QDialogButtonBox,
                               QFormLayout, QHBoxLayout, QLineEdit, QPushButton, QSizePolicy,
                               QSpinBox, QStackedWidget, QVBoxLayout, QWidget)

from . import config, keys, theme
from .ui import label, row


def color(name):
    return QColor(theme.colors[name])


class BoardView(QWidget):
    """A full-size keyboard. Held keys light up; keys used before stay marked."""

    def __init__(self):
        super().__init__()
        self.down, self.seen = set(), set()
        self.setMinimumSize(560, 170)
        policy = QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)
        self.setAccessibleName("Keyboard")

    def heightForWidth(self, width):
        return int(width * 6.4 / 22.6)

    def set_down(self, codes):
        self.down = set(codes)
        self.seen |= self.down
        self.setAccessibleDescription("Held: " + (", ".join(
            keys.label(keys.CODE_TO_KEYD.get(c, str(c))) for c in sorted(self.down)) or "none"))
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        unit = min(self.width() / 22.6, self.height() / 6.4)
        p.translate((self.width() - unit * 22.5) / 2, 0)
        font = p.font()
        for code, x, y, w, h in keys.LAYOUT:
            on, seen = code in self.down, code in self.seen
            rect = QRectF(x * unit + 1.5, y * unit + 1.5, w * unit - 3, h * unit - 3)
            p.setPen(QPen(color("accent" if on or seen else "border"), 1.5))
            p.setBrush(color("accent" if on else "button"))
            p.drawRoundedRect(rect, 4, 4)
            text = keys.short(code)
            size = unit * (.36 if len(text) == 1 else .28)
            font.setPixelSize(max(int(size), 6))
            while QFontMetricsF(font).horizontalAdvance(text) > rect.width() - 2 and \
                    font.pixelSize() > 6:
                font.setPixelSize(font.pixelSize() - 1)
            p.setFont(font)
            p.setPen(QColor("white") if on else color("text"))
            p.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)


class KeyCapture(QPushButton):
    """Press it, then press a key. Listens to the keyboard itself through the
    helper, so a key that keyd changes is still recognised as the real one."""
    picked = Signal(str)

    def __init__(self, core, text="Press a key…"):
        super().__init__(text)
        self.core, self.idle = core, text
        self.listening = self.eat = False
        self.clicked.connect(self.toggle)
        core.keys.connect(self.raw)

    def toggle(self):
        self.finish() if self.listening else self.begin()

    def begin(self):
        self.listening, self.was = True, set(self.core.down)
        self.setText("Press the key now")
        self.setFocus()
        self.core.watch(self, True)

    def finish(self, name=None):
        if self.listening:
            self.listening = False
            self.eat = name is not None   # the same press may still arrive from Qt
            self.setText(self.idle)
            self.core.watch(self, False)
            if name:
                self.picked.emit(name)

    def raw(self, down, _reports):
        if not self.listening:
            return
        for code in sorted(set(down) - self.was):
            name = keys.from_evdev(code)
            if name:
                return self.finish(name)
            self.setText(f"keyd cannot remap key {code}")
        self.was = set(down)

    def event(self, event):
        kind = event.type()
        if kind in (event.Type.KeyPress, event.Type.KeyRelease, event.Type.ShortcutOverride) and \
                (self.listening or self.eat):
            event.accept()
            if kind == event.Type.KeyPress and self.listening and not self.core.can_watch():
                name = keys.from_evdev(event.nativeScanCode() - 8)
                if name and not event.isAutoRepeat():
                    self.finish(name)
            elif kind == event.Type.KeyRelease and not event.isAutoRepeat():
                self.eat = False
            return True
        if kind == event.Type.FocusOut:
            self.eat = False
            self.finish()
        return super().event(event)

    def hideEvent(self, event):
        self.finish()
        super().hideEvent(event)


def key_list():
    """A searchable list of every key keyd can press."""
    box = QComboBox()
    items = sorted({n: keys.label(n) for c, n in keys.SAFE.items() if keys.from_evdev(c) or
                    n in ("leftmouse", "rightmouse", "middlemouse", "noop")}.items(),
                   key=lambda i: (len(i[1]) > 1, i[1].lower()))
    for name, text in items:
        box.addItem(text if text.lower() == name else f"{text}  ({name})", name)
    box.setEditable(True)
    box.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
    box.completer().setFilterMode(Qt.MatchFlag.MatchContains)
    box.completer().setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
    box.setAccessibleName("Key")
    return box


class KeyChoice(QWidget):
    """The key list, a capture button, and optionally Ctrl/Shift/Alt/Super."""
    changed = Signal()

    def __init__(self, core, mods=False, optional=False):
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.box = key_list()
        if optional:
            self.box.insertItem(0, "(none)", "")
        self.box.setCurrentIndex(0)
        self.capture = KeyCapture(core)
        self.capture.picked.connect(self.set)
        self.box.currentIndexChanged.connect(lambda _i: self.changed.emit())
        layout.addLayout(row(self.box, self.capture))
        self.mods = {}
        if mods:
            line = QHBoxLayout()
            for m in "CSAM":
                self.mods[m] = QCheckBox(keys.MOD_WORDS[m])
                line.addWidget(self.mods[m])
            line.addStretch()
            layout.addLayout(line)

    def set(self, combo):
        mods, name = keys.split_combo(combo) if combo else ("", "")
        self.box.setCurrentIndex(max(self.box.findData(
            keys.SAFE[keys.NAME_TO_CODE[name]] if name else ""), 0))
        if self.mods and mods:
            for m, check in self.mods.items():
                check.setChecked(m in mods)

    def key(self):
        """The chosen key. Half-typed text is an error rather than a guess."""
        index = self.box.findText(self.box.currentText(), Qt.MatchFlag.MatchFixedString)
        if index < 0:
            raise ValueError(f"{self.box.currentText()!r} is not in the list of keys.")
        return self.box.itemData(index)

    def held(self):
        return [m for m, check in self.mods.items() if check.isChecked()]

    def combo(self):
        return "".join(m + "-" for m in self.held()) + self.key()


class MappingDialog(QDialog):
    """What should this key do?"""
    KINDS = ("Press another key or shortcut", "Media key, or nothing", "Run a macro",
             "Open a program", "Switch to a layer", "keyd expression (advanced)")
    LAYER_WAYS = (("While the key is held", "layer({})"), ("Only for the next key", "oneshot({})"),
                  ("On and off", "toggle({})"), ("Held: layer. Tapped: a key", None))

    def __init__(self, core, layer="main", key="", action="", parent=None):
        super().__init__(parent)
        self.core, self.layer = core, layer
        profile = core.profile
        self.setWindowTitle("What should this key do?")
        self.setMinimumWidth(520)
        outer = QVBoxLayout(self)
        form = QFormLayout()
        self.source = KeyChoice(core, mods=layer == "main" or self.only_mods(layer))
        self.second = KeyChoice(core, optional=True)
        parts = key.split("+") if key else [""]
        if parts[0]:
            self.source.set(parts[0])
        self.second.set(parts[1] if len(parts) > 1 else "")
        self.more = parts[2:]             # rare: three keys or more are kept as they are
        if self.only_mods(layer):
            for part in layer.split("+"):
                for m, name in keys.MOD_LAYERS.items():
                    if name == part and m in self.source.mods:
                        self.source.mods[m].setChecked(True)
        form.addRow("Key", self.source)
        form.addRow("Pressed together with", self.second)
        self.kind = QComboBox()
        self.kind.addItems(self.KINDS)
        form.addRow("Does this", self.kind)
        outer.addLayout(form)

        self.stack = QStackedWidget()
        self.target = KeyChoice(core, mods=True)
        self.media = QComboBox()
        for text, name in config.MEDIA:
            self.media.addItem(text, name)
        self.macro = QComboBox()
        self.macro.addItems(sorted(profile["macros"]))
        self.program = QComboBox()
        self.program.addItems(sorted(config.load_apps()["programs"]))
        layers = QWidget()
        lay = QFormLayout(layers)
        self.way = QComboBox()
        self.way.addItems([text for text, _ in self.LAYER_WAYS])
        self.to = QComboBox()
        mine = [config.split_layer(h) for h in profile["layers"] if h != "main" and "+" not in h]
        carried = config.carried_layers(profile, core.status["files"])
        self.to.addItems(mine + sorted(n for n in carried - set(mine) - set(config.BUILTIN)
                                       if "+" not in n) + list(config.BUILTIN))
        self.tap = KeyChoice(core)
        lay.addRow("How", self.way)
        lay.addRow("Layer", self.to)
        lay.addRow("Tapped alone", self.tap)
        self.way.currentIndexChanged.connect(lambda i: lay.setRowVisible(self.tap, i == 3))
        lay.setRowVisible(self.tap, False)
        self.raw = QLineEdit(placeholderText="for example: overload(nav, esc)")
        for w, hint in ((self.target, ""), (self.media, ""),
                        (self.macro, "" if profile["macros"] else "Make one on the Macros page first."),
                        (self.program, "" if self.program.count() else
                         "Add one on the Programs and windows page first."),
                        (layers, ""), (self.raw, "See 'man keyd'. command() is not allowed.")):
            page = QWidget()
            box = QVBoxLayout(page)
            box.setContentsMargins(0, 0, 0, 0)
            box.addWidget(w)
            if hint:
                box.addWidget(label(hint, "muted", wrap=True))
            box.addStretch()
            self.stack.addWidget(page)
        self.kind.currentIndexChanged.connect(self.stack.setCurrentIndex)
        outer.addWidget(self.stack)
        self.problem = label("", "warning", wrap=True)
        outer.addWidget(self.problem)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save |
                                   QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        outer.addWidget(buttons)
        if action:
            self.show_action(action)

    @staticmethod
    def only_mods(layer):
        return all(part in config.BUILTIN for part in layer.split("+"))

    def show_action(self, action):
        if action.startswith("@macro "):
            self.kind.setCurrentIndex(2)
            return self.macro.setCurrentText(action[7:])
        if action.startswith("@program "):
            self.kind.setCurrentIndex(3)
            return self.program.setCurrentText(action[9:])
        if self.media.findData(action) >= 0:
            self.kind.setCurrentIndex(1)
            return self.media.setCurrentIndex(self.media.findData(action))
        try:
            mods, name = keys.split_combo(action)
            if "G" not in mods:               # AltGr has no checkbox here
                self.target.set(action)
                return self.kind.setCurrentIndex(0)
        except ValueError:
            pass
        inside = action[action.find("(") + 1:-1]
        for index, (_text, pattern) in enumerate(self.LAYER_WAYS):
            if pattern and action == pattern.format(inside) and self.to.findText(inside) >= 0:
                self.kind.setCurrentIndex(4)
                self.way.setCurrentIndex(index)
                return self.to.setCurrentText(inside)
        layer, _, tap = inside.partition(", ")
        if action == f"overload({layer}, {tap})" and tap in keys.NAME_TO_CODE and \
                self.to.findText(layer) >= 0:
            self.kind.setCurrentIndex(4)
            self.way.setCurrentIndex(3)
            self.to.setCurrentText(layer)
            return self.tap.set(tap)
        self.kind.setCurrentIndex(5)
        self.raw.setText(action)

    def action(self):
        kind = self.kind.currentIndex()
        if kind == 0:
            combo = self.target.combo()
            if combo in keys.MODIFIERS:       # keyd wants a layer for a bare modifier
                return f"layer({keys.MOD_LAYERS[keys.MODIFIERS[combo]]})"
            return combo
        if kind == 1:
            return self.media.currentData()
        if kind in (2, 3):
            box = (self.macro, self.program)[kind - 2]
            if not box.currentText():
                raise ValueError("There is nothing to choose yet.")
            return ("@macro ", "@program ")[kind - 2] + box.currentText()
        if kind == 4:
            pattern = self.LAYER_WAYS[self.way.currentIndex()][1]
            layer = self.to.currentText()
            return pattern.format(layer) if pattern else f"overload({layer}, {self.tap.key()})"
        return self.raw.text().strip()

    def result_mapping(self):
        """(layer, key, action)"""
        key = "+".join([p for p in (self.source.key(), self.second.key()) if p] + self.more)
        layer = self.layer
        if self.source.mods:
            layer = "+".join(keys.MOD_LAYERS[m] for m in self.source.held()) or "main"
        return layer, key, self.action()

    def accept(self):
        try:
            layer, key, action = self.result_mapping()
            trial = {**self.core.profile, "layers": {
                **self.core.profile["layers"],
                layer: {**self.core.profile["layers"].get(layer, {}), key: action}}}
            config.validate(trial, config.carried_layers(trial, self.core.status["files"])
                            if self.core.known else None)
        except ValueError as error:
            return self.problem.setText(str(error))
        self.mapping = (layer, key, action)
        super().accept()


class RecordButton(QPushButton):
    """Records what you type while it is pressed in. Uses the helper's raw keys
    if it can, otherwise the key events this window gets."""
    recorded = Signal(list)

    def __init__(self, core, delays):
        super().__init__("Record")
        self.core, self.delays = core, delays
        self.recorder = None
        self.setCheckable(True)
        self.toggled.connect(self.switch)
        core.keys.connect(self.raw)

    def switch(self, on):
        if on:
            self.recorder, self.was = config.Recorder(self.delays()), set(self.core.down)
            self.setText("Recording. Click here to stop")
            self.setFocus()
            self.core.watch(self, True)
        elif self.recorder:
            steps, self.recorder = self.recorder.steps, None
            self.setText("Record")
            self.core.watch(self, False)
            self.recorded.emit(steps)

    def feed(self, code, pressed):
        name = keys.from_evdev(code)
        if name:
            self.recorder.feed(name, pressed, time.monotonic())

    def raw(self, down, _reports):
        if self.recorder:
            for code in sorted(self.was - set(down)):
                self.feed(code, False)
            for code in sorted(set(down) - self.was):
                self.feed(code, True)
            self.was = set(down)

    def event(self, event):
        if self.recorder and event.type() in (event.Type.KeyPress, event.Type.KeyRelease,
                                              event.Type.ShortcutOverride):
            event.accept()
            if not self.core.can_watch() and not event.isAutoRepeat() and \
                    event.type() != event.Type.ShortcutOverride:
                self.feed(event.nativeScanCode() - 8, event.type() == event.Type.KeyPress)
            return True
        if event.type() == event.Type.FocusOut and self.isChecked():
            self.setChecked(False)
        return super().event(event)


def number(low, high, value, suffix=" ms"):
    box = QSpinBox()
    box.setRange(low, high)
    box.setValue(value)
    box.setSuffix(suffix)
    return box
