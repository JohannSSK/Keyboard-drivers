"""The pages of the window."""
import difflib
import re
import subprocess
from functools import partial

from PySide6.QtCore import QSignalBlocker, Qt, QTimer
from PySide6.QtGui import QFontDatabase, QGuiApplication
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QFormLayout,
                               QHeaderView, QInputDialog, QLineEdit, QListWidget, QMessageBox,
                               QPlainTextEdit, QTableWidget, QTableWidgetItem, QVBoxLayout,
                               QWidget)

from . import agent, config, keys
from .ui import button, card, label, row
from .widgets import BoardView, KeyChoice, MappingDialog, RecordButton, number

PANIC = "If the keyboard stops working, hold Backspace + Escape + Enter together. That ends " \
        "keyd at once and the keyboard is plain again."
KINDS = {"keyboard": "Main keys", "extra": "Extra keys", "mouse": "Built-in mouse",
         "hidraw": "Raw data"}


def confirm(parent, title, text, yes):
    box = QMessageBox(QMessageBox.Icon.Question, title, text, parent=parent)
    accept = box.addButton(yes, QMessageBox.ButtonRole.AcceptRole)
    box.addButton(QMessageBox.StandardButton.Cancel)
    box.exec()
    return box.clickedButton() is accept


def ask_text(parent, title, text, value=""):
    answer, ok = QInputDialog.getText(parent, title, text, QLineEdit.EchoMode.Normal, value)
    return answer.strip() if ok else ""


def table(*headers):
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.verticalHeader().hide()
    t.setShowGrid(False)
    t.setAlternatingRowColors(True)
    t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    t.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    t.horizontalHeader().setHighlightSections(False)
    t.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft)
    t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    t.setMinimumHeight(150)
    return t


def fill(t, rows):
    """rows: [(data, text, text, ...)]. Keeps the selection."""
    chosen = selected(t)
    t.setRowCount(len(rows))
    for r, (data, *texts) in enumerate(rows):
        for c, text in enumerate(texts):
            item = QTableWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, data)
            item.setToolTip(text)
            t.setItem(r, c, item)
        if data == chosen:
            t.selectRow(r)


def selected(t):
    items = t.selectedItems()
    return items[0].data(Qt.ItemDataRole.UserRole) if items else None


def mono(text=""):
    w = QPlainTextEdit(text)
    w.setReadOnly(True)
    w.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
    w.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
    return w


class Page(QWidget):
    def __init__(self, core):
        super().__init__()
        self.core = core
        self.outer = QVBoxLayout(self)
        self.outer.setContentsMargins(20, 18, 20, 18)
        self.outer.setSpacing(12)

    def card(self, title, stretch=0):
        frame, layout = card(title)
        self.outer.addWidget(frame, stretch)
        return layout


# -- status ------------------------------------------------------------------
class StatusPage(Page):
    def __init__(self, core, go):
        super().__init__(core)
        layout = self.card("")
        self.headline = label(name="title", wrap=True)
        self.advice = label(name="muted", wrap=True)
        layout.addWidget(self.headline)
        layout.addWidget(self.advice)
        self.start = button("Start keyd", partial(core.do, "keyd", action="start"))
        layout.addLayout(row(button("Change my keys", partial(go, "Keys")),
                             button("See keys live", partial(go, "Live view")), self.start))

        layout = self.card("Details")
        form = QFormLayout()
        form.setVerticalSpacing(8)
        self.values = {}
        for name in ("Keyboard", "keyd", "Profile in use", "Files in /etc/keyd", "Helper",
                     "Lock lights"):
            self.values[name] = label("…", wrap=True)
            form.addRow(name, self.values[name])
        layout.addLayout(form)
        self.lights = {}
        for name, text in (("numlock", "Num"), ("capslock", "Caps"), ("scrolllock", "Scroll")):
            check = QCheckBox(f"{text} light")
            check.toggled.connect(partial(self.set_light, name))
            self.lights[name] = check
        layout.addLayout(row(*self.lights.values()))
        layout.addWidget(label("These switch only the light, not the lock. The next press of the "
                               "lock key sets the light right again.", "muted", wrap=True))
        self.outer.addStretch()
        core.status_changed.connect(self.show_status)
        core.profile_changed.connect(self.show_status)
        self.show_status()

    def set_light(self, name, on):
        self.core.do("led", name=name, on=on)

    def show_status(self):
        core, status = self.core, self.core.status
        keyd, devices = status["keyd"], status["devices"]
        name, stale = core.installed()
        if not core.known:
            head, advice = "Looking…", ""
        elif not devices:
            head, advice = "Keyboard not found", "Plug in the keyboard (USB 258a:002a)."
        elif not keyd["version"]:
            head, advice = "keyd is not installed", "Install it with: sudo pacman -S keyd"
        elif not core.helper():
            head, advice = "Look only", core.client.reason
        elif not keyd["active"]:
            head = "keyd is stopped"
            advice = "The keyboard types normally, without any of your changes."
        elif not name:
            head = "Ready"
            advice = "Your keyboard works as it did before. Nothing in /etc/keyd was changed."
        elif stale:
            head = f"Using “{name}”"
            advice = "Your own keyd file has changed since. Apply the profile again to pick it up."
        else:
            head, advice = f"Using “{name}”", "Your keys are active."
        self.headline.setText(head)
        self.advice.setText(advice)
        self.start.setVisible(core.helper() and bool(keyd["version"]) and not keyd["active"])

        lines = [f"{KINDS[d['kind']]}: {d['node']}  “{d['name']}”" + (" (switched off)"
                 if d["off"] else "") for d in devices]
        self.values["Keyboard"].setText("Connected\n" + "\n".join(lines) if lines
                                        else "Not connected")
        self.values["keyd"].setText(
            f"{keyd['version'] or 'not found'}, {'running' if keyd['active'] else 'stopped'}, "
            f"{'starts' if keyd['enabled'] else 'does not start'} with the computer")
        self.values["Profile in use"].setText(name or "none")
        use = {"explicit": "names this keyboard", "wildcard": "applies to all keyboards", "": ""}
        self.values["Files in /etc/keyd"].setText("\n".join(
            f"{f['name']}  {use[f['match']]}".strip() for f in status["files"]) or "none readable")
        self.values["Helper"].setText("Running" if core.helper() else core.client.reason)
        leds = status["leds"]
        self.values["Lock lights"].setText(", ".join(
            f"{n.removesuffix('lock').capitalize()} {'on' if on else 'off'}"
            for n, on in leds.items()) or "unknown")
        for light, check in self.lights.items():
            with QSignalBlocker(check):
                check.setChecked(bool(leds.get(light)))
            check.setEnabled(core.helper() and light in leds)


# -- live view -----------------------------------------------------------------
class LivePage(Page):
    def __init__(self, core, map_key):
        super().__init__(core)
        self.map_key = map_key
        layout = self.card("What the keyboard sends")
        self.note = label("", "muted", wrap=True)
        layout.addWidget(self.note)
        self.board = BoardView()
        layout.addWidget(self.board)
        self.raw = label("", "muted")
        self.raw.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.raw.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.raw)

        layout = self.card("Extra and media keys", 1)
        layout.addWidget(label("Press the extra keys now. Each one is listed here with its code. "
                               "A key that never appears, not even as raw data above, is handled "
                               "inside the keyboard and cannot be remapped here.", "muted", wrap=True))
        self.extra = table("Key", "Code", "keyd name", "From", "In this profile")
        self.found = {}
        layout.addWidget(self.extra, 1)
        self.change = button("Change this key…", self.remap)
        self.mouse = QCheckBox("Switch off the keyboard's built-in mouse")
        self.mouse.toggled.connect(lambda on: core.do("mouse", off=on))
        layout.addLayout(row(self.change, self.mouse))
        self.extra.itemSelectionChanged.connect(self.show_choice)
        core.keys.connect(self.show_keys)
        core.status_changed.connect(self.show_status)
        core.profile_changed.connect(self.show_table)
        self.show_choice()
        self.show_status()

    def showEvent(self, event):
        self.core.watch(self, True)
        super().showEvent(event)

    def hideEvent(self, event):
        self.core.watch(self, False)
        self.board.set_down(())
        super().hideEvent(event)

    def show_status(self):
        core = self.core
        if core.can_watch():
            text = "Shows the real keys, before keyd changes them. Nothing is stored, and " \
                   "watching stops when you leave this page."
        elif not core.helper():
            text = "The live view needs the helper. " + core.client.reason
        else:
            text = "The keyboard is not connected."
        self.note.setText(text)
        with QSignalBlocker(self.mouse):
            self.mouse.setChecked(core.status["mouse_off"])
        self.mouse.setEnabled(core.helper())

    def show_keys(self, down, raw):
        if not self.isVisible():
            return
        self.board.set_down(down)
        for node, data in raw[-1:]:
            self.raw.setText(f"{node}: {data}")
        new = [c for c in down if c not in keys.BOARD and c not in self.found]
        for code in new:
            self.found[code] = self.core.nodes.get(code, "")
        if new:
            self.show_table()
            self.extra.selectRow(list(self.found).index(new[-1]))

    def show_table(self):
        main = self.core.profile["layers"]["main"]
        by_code = {keys.NAME_TO_CODE[k]: a for k, a in main.items() if "+" not in k}
        rows = []
        for code, node in self.found.items():
            name = keys.from_evdev(code)
            does = config.describe(by_code[code]) if code in by_code else "unchanged"
            rows.append((code, keys.label(name) if name else "Unknown", str(code),
                         name or "none: keyd cannot remap it", node, does))
        fill(self.extra, rows)

    def show_choice(self):
        code = selected(self.extra)
        self.change.setEnabled(code is not None and bool(keys.from_evdev(code)))

    def remap(self):
        self.map_key(keys.from_evdev(selected(self.extra)))


# -- keys --------------------------------------------------------------------
class ReviewDialog(QDialog):
    """Shows exactly what will be written before anything is."""

    def __init__(self, core, parent=None):
        super().__init__(parent)
        self.core = core
        self.setWindowTitle("Review and try")
        self.resize(720, 560)
        layout = QVBoxLayout(self)
        layout.addWidget(label("Try these keys?", "title"))
        old = next((f["text"] for f in core.status["files"]
                    if f["name"] == "keyboard-control.conf"), "")
        new = core.text()
        notes = [PANIC, "If you do not press Keep, everything goes back by itself, even if this "
                 "window is gone."]
        claimed = [f["name"] for f in core.status["files"] if f["match"] == "explicit"
                   and f["name"] != "keyboard-control.conf"]
        if claimed:
            notes.append(f"{', '.join(claimed)} also names this keyboard, and keyd uses only one "
                         "file per keyboard. That one id line will be commented out; Reset puts "
                         "it back.")
        replaced = config.replaced(core.profile, core.status["files"])
        if replaced:
            notes.append("Your own mapping of these keys is replaced while this profile is in use: "
                         + ", ".join(replaced) + ".")
        if not core.status["keyd"]["active"]:
            notes.append("keyd is stopped and will be started. It then takes over the keyboard.")
        for note in notes:
            layout.addWidget(label(note, wrap=True))
        layout.addWidget(label("What changes in /etc/keyd/keyboard-control.conf (a backup of the "
                               "folder is made first):", "muted", wrap=True))
        diff = list(difflib.unified_diff(old.splitlines(), new.splitlines(), lineterm="", n=3))
        self.view = mono("\n".join(diff[2:]) if old else new)
        layout.addWidget(self.view, 1)
        self.verdict = label("Checking with keyd…" if core.helper() else core.client.reason,
                             "muted", wrap=True)
        layout.addWidget(self.verdict)
        self.seconds = 0
        self.tries = [button(f"Try for {n} seconds", partial(self.choose, n)) for n in (20, 60)]
        for b in self.tries:
            b.setEnabled(False)
        layout.addLayout(row(*self.tries, button("Cancel", self.reject)))
        core.client.ask("check", self.checked, text=new)

    def checked(self, reply):
        if not reply["ok"]:
            return self.verdict.setText(reply["error"])
        valid = reply["valid"]
        self.verdict.setText("keyd accepts this configuration." if valid else
                             reply["output"] if valid is None else
                             "keyd does not accept this:\n" + reply["output"])
        for b in self.tries:
            b.setEnabled(valid is not False)

    def choose(self, seconds):
        self.seconds = seconds
        self.accept()


class KeysPage(Page):
    def __init__(self, core):
        super().__init__(core)
        layout = self.card("Profile")
        self.profiles = QComboBox()
        self.profiles.setMinimumWidth(200)
        self.profiles.activated.connect(lambda _i: core.open(self.profiles.currentText()))
        layout.addLayout(row(self.profiles, button("New…", self.new), button("Copy…", self.copy),
                             button("Delete", self.remove)))
        self.carry = QCheckBox()
        self.carry.toggled.connect(self.set_carry)
        layout.addWidget(self.carry)

        layout = self.card("Keys", 1)
        self.layer = QComboBox()
        self.layer.setMinimumWidth(160)
        self.layer.currentIndexChanged.connect(lambda _i: self.show_rows())
        layout.addLayout(row(label("Layer"), self.layer, button("Add layer…", self.add_layer),
                             button("Remove layer", self.remove_layer)))
        self.hint = label("", "muted", wrap=True)
        layout.addWidget(self.hint)
        self.table = table("Key", "Does")
        self.table.doubleClicked.connect(lambda _i: self.change())
        layout.addWidget(self.table, 1)
        self.edit = button("Change…", self.change)
        self.drop = button("Remove", self.remove_key)
        self.table.itemSelectionChanged.connect(self.show_choice)
        layout.addLayout(row(button("Add a key…", self.add), self.edit, self.drop))

        layout = self.card("")
        self.state = label("", wrap=True)
        layout.addWidget(self.state)
        self.try_it = button("Review and try…", self.review)
        layout.addLayout(row(self.try_it, button("Timing…", self.timing)))
        core.profile_changed.connect(self.show_profile)
        core.status_changed.connect(self.show_hint)
        core.status_changed.connect(self.show_state)
        self.show_profile()

    def show_profile(self):
        core = self.core
        with QSignalBlocker(self.profiles):
            self.profiles.clear()
            self.profiles.addItems(sorted({*config.names(), core.name}))
            self.profiles.setCurrentText(core.name)
        with QSignalBlocker(self.layer):
            before = self.layer.currentData()
            self.layer.clear()
            for header in core.profile["layers"]:
                if header == "main" or not MappingDialog.only_mods(config.split_layer(header)):
                    self.layer.addItem("Normal keys" if header == "main" else header, header)
            self.layer.setCurrentIndex(max(self.layer.findData(before), 0))
        self.show_rows()
        self.show_state()

    def show_state(self):
        core = self.core
        source = config.governing(core.status["files"])
        self.carry.setText("Keep the mappings from my own " +
                           (source["name"] if source else "keyd file (none found)"))
        with QSignalBlocker(self.carry):
            self.carry.setChecked(core.profile["carry_over"])
        installed, stale = core.installed()
        if not core.helper():
            text = core.client.reason + " You can edit and save, but not use the result yet."
        elif core.status["trial"]:
            text = "A configuration is on trial."
        elif installed == core.name and not core.pending():
            text = "The keyboard uses this profile."
        elif installed == core.name:
            text = "Your own keyd file changed. Apply again to pick that up." if stale else \
                "Saved, but the keyboard still uses the version from before your changes."
        else:
            text = "Saved. The keyboard does not use this profile yet."
        self.state.setText(text)

    def rows(self):
        layers = self.core.profile["layers"]
        here = self.layer.currentData() or "main"
        shown = [h for h in layers if h != "main" and
                 MappingDialog.only_mods(config.split_layer(h))] if here == "main" else []
        return [((header, key), config.describe_key(config.split_layer(header), key),
                 config.describe(action))
                for header in [here, *shown] for key, action in layers[header].items()]

    def show_rows(self):
        fill(self.table, self.rows())
        self.show_hint()
        self.show_choice()

    def show_hint(self):
        here = self.layer.currentData()
        if here is None:
            return
        self.hint.setText(
            ("Keys not listed here work as usual." if self.table.rowCount() else
             "No changes yet. Add a key to begin.") if here == "main" else
            "Added to the layer of the same name in your own keyd file." if config.split_layer(here)
            in config.carried_layers(self.core.profile, self.core.status["files"]) else
            "These apply while the layer is on. Give a key on another layer the action "
            "“Switch to a layer” to reach it.")

    def show_choice(self):
        some = selected(self.table) is not None
        self.edit.setEnabled(some)
        self.drop.setEnabled(some)

    # -- editing
    def set_carry(self, on):
        if not self.core.edit(lambda p: p.update(carry_over=on)):
            self.show_profile()               # refused: show what is still true

    def store(self, layer, key, action, instead_of=None):
        def change(profile):
            layers = profile["layers"]
            if instead_of:
                self.take(layers, *instead_of)
            header = next((h for h in layers if config.split_layer(h) == layer), layer)
            layers.setdefault(header, {})[key] = action
        return self.core.edit(change)

    @staticmethod
    def take(layers, header, key):
        layers[header].pop(key, None)
        if not layers[header] and header != "main" and \
                MappingDialog.only_mods(config.split_layer(header)):
            del layers[header]            # Ctrl+Alt layers exist only for their keys

    def add(self, key="", action="", layer=None):
        layer = layer or config.split_layer(self.layer.currentData())
        old = self.core.profile["layers"].get(layer, {}).get(key, "")
        dialog = MappingDialog(self.core, layer, key, action or old, self)
        if dialog.exec():
            self.store(*dialog.mapping)

    def change(self):
        chosen = selected(self.table)
        if chosen:
            header, key = chosen
            dialog = MappingDialog(self.core, config.split_layer(header), key,
                                   self.core.profile["layers"][header][key], self)
            if dialog.exec():
                self.store(*dialog.mapping, instead_of=(header, key))

    def remove_key(self):
        chosen = selected(self.table)
        if chosen:
            self.core.edit(lambda p: self.take(p["layers"], *chosen))

    def add_layer(self):
        name = ask_text(self, "Add a layer", "Name, in small letters. Two existing layers joined "
                        "with + (nav+shift) make a layer for when both are on.").lower()
        if name and self.core.edit(lambda p: p["layers"].setdefault(name, {})):
            self.layer.setCurrentIndex(self.layer.findData(name))

    def remove_layer(self):
        header = self.layer.currentData()
        if header == "main":
            return self.core.message.emit("The normal keys cannot be removed.")
        if confirm(self, "Remove layer", f"Remove the layer “{header}” and its keys?", "Remove"):
            self.core.edit(lambda p: p["layers"].pop(header))

    # -- profiles
    def create(self, title, profile):
        name = ask_text(self, title, "Name of the profile")
        if not name:
            return
        if name in config.names() or name == self.core.name:
            return self.core.message.emit("There is already a profile with that name.")
        try:
            config.save(name, profile)
        except (OSError, ValueError) as error:
            return self.core.message.emit(str(error))
        self.core.open(name)

    def new(self):
        self.create("New profile", config.empty())

    def copy(self):
        self.create("Copy profile", self.core.profile)

    def remove(self):
        name = self.core.name
        if confirm(self, "Delete profile", f"Delete “{name}”? If the keyboard is using it, it goes "
                   "on until you apply another one or reset.", "Delete"):
            config.delete(name)
            left = config.names()
            if left:
                self.core.open(left[0])
            else:
                self.core.name, self.core.profile = "Default", config.empty()
                self.core.profile_changed.emit()

    def timing(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Timing")
        layout = QVBoxLayout(dialog)
        form = QFormLayout()
        boxes = {}
        for name, (default, text) in config.SETTINGS.items():
            boxes[name] = number(0, 5000, self.core.profile["settings"].get(name, default))
            form.addRow(text, boxes[name])
        layout.addLayout(form)
        layout.addLayout(row(button("Save", dialog.accept), button("Cancel", dialog.reject)))
        if dialog.exec():
            values = {n: b.value() for n, b in boxes.items()
                      if b.value() != config.SETTINGS[n][0]}
            self.core.edit(lambda p: p.update(settings=values))

    def review(self):
        try:
            dialog = ReviewDialog(self.core, self)
        except ValueError as error:
            return self.core.message.emit(str(error))
        if dialog.exec():
            self.core.apply(dialog.seconds)


# -- macros --------------------------------------------------------------------
class MacrosPage(Page):
    def __init__(self, core, assign):
        super().__init__(core)
        self.assign = assign
        layout = self.card("Macros")
        self.names = QComboBox()
        self.names.setMinimumWidth(200)
        self.names.currentIndexChanged.connect(lambda _i: self.show_steps())
        self.preset = QComboBox()
        self.preset.addItems(["Start from an example…", *config.MACRO_PRESETS])
        self.preset.activated.connect(self.use_preset)
        layout.addLayout(row(self.names, button("New…", self.new), button("Delete", self.remove),
                             self.preset))

        self.body, layout = card("Steps")
        self.outer.addWidget(self.body, 1)
        self.steps = QListWidget()
        self.steps.setMinimumHeight(140)
        layout.addWidget(self.steps, 1)
        self.delays = QCheckBox("with pauses")
        self.delays.setChecked(True)
        self.record = RecordButton(core, self.delays.isChecked)
        self.record.recorded.connect(self.add_steps)
        layout.addLayout(row(self.record, self.delays, button("Add key…", self.add_key),
                             button("Add text…", self.add_text),
                             button("Add pause…", self.add_wait)))
        layout.addLayout(row(button("Up", partial(self.move, -1)), button("Down", partial(self.move, 1)),
                             button("Remove step", self.remove_step), button("Clear", self.clear)))
        layout.addWidget(label("Shortcuts that Hyprland catches are recorded only while the helper "
                               "runs, and they still do their usual thing. Text is typed for a US "
                               "keyboard layout.", "muted", wrap=True))
        self.repeat = QCheckBox("Repeat while the key is held, every")
        self.every = number(10, 5000, 50)
        self.repeat.toggled.connect(self.set_repeat)
        self.every.editingFinished.connect(self.set_repeat)
        layout.addLayout(row(self.repeat, self.every))
        layout.addLayout(row(button("Give it a key…", self.give)))
        core.profile_changed.connect(self.show_macros)
        self.show_macros()

    def macro(self):
        return self.core.profile["macros"].get(self.names.currentText())

    def show_macros(self):
        with QSignalBlocker(self.names):
            before = self.names.currentText()
            self.names.clear()
            self.names.addItems(sorted(self.core.profile["macros"]))
            self.names.setCurrentIndex(max(self.names.findText(before), 0))
        self.show_steps()

    @staticmethod
    def words(step):
        if "key" in step:
            return "Press " + " and ".join(keys.combo_label(k) for k in step["key"].split("+"))
        return f"Wait {step['wait']} ms" if "wait" in step else f"Type “{step['text']}”"

    def show_steps(self):
        macro = self.macro()
        self.body.setEnabled(macro is not None)
        at = self.steps.currentRow()
        self.steps.clear()
        if macro:
            self.steps.addItems([self.words(s) for s in macro["steps"]])
            self.steps.setCurrentRow(min(max(at, 0), self.steps.count() - 1))
            with QSignalBlocker(self.repeat), QSignalBlocker(self.every):
                self.repeat.setChecked(bool(macro.get("repeat")))
                if macro.get("repeat"):
                    self.every.setValue(macro["repeat"])

    def create(self, name, steps):
        if not config.WORD.fullmatch(name):
            return self.core.message.emit("Use letters, digits, - and _ for the name.")
        if name in self.core.profile["macros"]:
            return self.core.message.emit("There is already a macro with that name.")
        if self.core.edit(lambda p: p["macros"].update({name: {"steps": steps}})):
            self.names.setCurrentText(name)

    def new(self):
        name = ask_text(self, "New macro", "Name (letters, digits, - and _)")
        if name:                          # a macro is never empty, so begin with something
            self.create(name, [{"text": "hello"}])

    def use_preset(self, index):
        self.preset.setCurrentIndex(0)
        if index:
            title = list(config.MACRO_PRESETS)[index - 1]
            self.create(re.sub(r"\W+", "-", title.lower()), list(config.MACRO_PRESETS[title]))

    def remove(self):
        name = self.names.currentText()
        if name and confirm(self, "Delete macro", f"Delete the macro “{name}”?", "Delete"):
            self.core.edit(lambda p: p["macros"].pop(name))    # refused while a key uses it

    def change(self, edit):
        name = self.names.currentText()
        if name:
            self.core.edit(lambda p: edit(p["macros"][name]))

    def add_steps(self, steps):
        if steps:
            self.change(lambda m: m["steps"].extend(steps))
            self.steps.setCurrentRow(self.steps.count() - 1)

    def add_key(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Add key")
        layout = QVBoxLayout(dialog)
        choice = KeyChoice(self.core, mods=True)
        problem = label("", "warning", wrap=True)

        def accept():
            try:
                dialog.combo = choice.combo()
                dialog.accept()
            except ValueError as error:
                problem.setText(str(error))
        for w in (choice, problem):
            layout.addWidget(w)
        layout.addLayout(row(button("Add", accept), button("Cancel", dialog.reject)))
        if dialog.exec():
            self.add_steps([{"key": dialog.combo}])

    def add_text(self):
        text = ask_text(self, "Add text", "Text to type")
        if text:
            self.add_steps([{"text": text}])

    def add_wait(self):
        ms, ok = QInputDialog.getInt(self, "Add pause", "Milliseconds", 200, 10, 60000, 50)
        if ok:
            self.add_steps([{"wait": ms}])

    def move(self, by):
        at = self.steps.currentRow()
        to = at + by
        if 0 <= at and 0 <= to < self.steps.count():
            self.change(lambda m: m["steps"].insert(to, m["steps"].pop(at)))
            self.steps.setCurrentRow(to)

    def remove_step(self):
        at = self.steps.currentRow()
        if at >= 0:
            self.change(lambda m: m["steps"].pop(at))

    def clear(self):
        if self.macro():
            self.change(lambda m: m.update(steps=m["steps"][:1]))

    def set_repeat(self):
        macro = self.macro()
        value = self.every.value() if self.repeat.isChecked() else 0
        if macro and (macro.get("repeat") or 0) != value:
            self.change(lambda m: m.update(repeat=value))

    def give(self):
        self.assign(action="@macro " + self.names.currentText())


# -- programs and windows --------------------------------------------------------
class AppsPage(Page):
    def __init__(self, core):
        super().__init__(core)
        self.state = label("", "warning", wrap=True)
        self.start = button("Start it now", self.start_agent)
        self.outer.addWidget(self.state)
        self.outer.addLayout(row(self.start))
        layout = self.card("Programs", 1)
        layout.addWidget(label("Programs a key can open. They run as you, not as root. After "
                               "adding one, give it a key on the Keys page.", "muted", wrap=True))
        self.programs = table("Name", "Command")
        layout.addWidget(self.programs, 1)
        layout.addLayout(row(button("Add…", self.add_program), button("Test", self.test_program),
                             button("Remove", self.remove_program)))
        layout = self.card("Keys for one window", 1)
        layout.addWidget(label("While a window is in front, the keys of another profile are added on "
                               "top of the one in use. The first match counts.", "muted", wrap=True))
        self.rules = table("Window", "Profile")
        layout.addWidget(self.rules, 1)
        layout.addLayout(row(button("Add…", self.add_rule), button("Remove", self.remove_rule)))
        self.timer = QTimer(self, interval=3000)
        self.timer.timeout.connect(self.show_agent)
        self.show_apps()

    def showEvent(self, event):
        self.show_agent()
        self.timer.start()
        super().showEvent(event)

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    def show_agent(self):
        up = agent.running()
        self.state.setVisible(not up)
        self.start.setVisible(not up)
        self.state.setText("The background agent is not running, so nothing on this page works yet. "
                           "'sh install.sh --hyprland' starts it with every login.")

    def start_agent(self):
        path = config.Path(__file__).resolve().parents[1] / "keyboard-agent"
        subprocess.Popen([str(path)], start_new_session=True, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        QTimer.singleShot(700, self.show_agent)

    def show_apps(self):
        apps = config.load_apps()
        fill(self.programs, [(n, n, c) for n, c in sorted(apps["programs"].items())])
        fill(self.rules, [(i, r["window"], r["profile"] if r["profile"] in config.names() else
                           f"{r['profile']} (missing)") for i, r in enumerate(apps["rules"])])

    def save(self, change):
        apps = config.load_apps()
        change(apps)
        config.save_apps(apps)
        self.show_apps()
        self.core.profile_changed.emit()  # rules can add layers to the file

    def add_program(self):
        name = ask_text(self, "Add a program", "Short name (letters, digits, - and _)")
        if not name:
            return
        if not config.WORD.fullmatch(name):
            return self.core.message.emit("Use letters, digits, - and _ for the name.")
        command = ask_text(self, "Add a program", "Command, as you would type it in a terminal",
                           config.load_apps()["programs"].get(name, ""))
        if command:
            self.save(lambda a: a["programs"].update({name: command}))

    def test_program(self):
        name = selected(self.programs)
        if name:
            agent.start(config.load_apps()["programs"][name])

    def remove_program(self):
        name = selected(self.programs)
        if name:
            self.save(lambda a: a["programs"].pop(name))

    def add_rule(self):
        others = [n for n in config.names() if n != self.core.name]
        if not others:
            return self.core.message.emit("Make a second profile first, with the keys for that window.")
        dialog = QDialog(self)
        dialog.setWindowTitle("Keys for one window")
        layout = QVBoxLayout(dialog)
        window, profile = QLineEdit(placeholderText="part of its class, e.g. firefox"), QComboBox()
        profile.addItems(others)
        pick = button("Pick: click here, then switch to the window", lambda: (
            pick.setText("Switch to the window now…"),
            QTimer.singleShot(3000, lambda: (window.setText(agent.active_window() or ""),
                                             pick.setText("Pick again")))))
        form = QFormLayout()
        form.addRow("Window", window)
        form.addRow("", pick)
        form.addRow("Profile", profile)
        layout.addLayout(form)
        layout.addLayout(row(button("Add", dialog.accept), button("Cancel", dialog.reject)))
        if dialog.exec() and window.text().strip():
            self.save(lambda a: a["rules"].append({"window": window.text().strip(),
                                                   "profile": profile.currentText()}))

    def remove_rule(self):
        index = selected(self.rules)
        if index is not None:
            self.save(lambda a: a["rules"].pop(index))


# -- lighting --------------------------------------------------------------------
class LightingPage(Page):
    def __init__(self, core):
        super().__init__(core)
        root = config.Path(__file__).resolve().parents[2]
        layout = self.card("Lighting (experimental, reading only)")
        layout.addWidget(label(
            "Your keyboard answers the same small lighting report as other keyboards with this USB "
            "id. This shows what it says. It is read only when you press the button, and this app "
            "cannot change the lighting: use the keyboard's own Fn keys for that.", wrap=True))
        self.values = {}
        form = QFormLayout()
        for name in ("Effect number", "Key map or constant", "Speed", "Brightness", "Raw"):
            self.values[name] = label("not read yet", wrap=True)
            form.addRow(name, self.values[name])
        layout.addLayout(form)
        self.read = button("Read now", lambda: core.client.ask("lighting", self.show_report))
        layout.addLayout(row(self.read))
        layout.addWidget(label(
            "The names are how known boards use these bytes; they are not confirmed for yours.",
            "muted", wrap=True))

        layout = self.card("Changing it")
        layout.addWidget(label(
            "A separate command-line tool can put back a lighting state that your keyboard was in "
            "before. It is experimental, and its first real write is still a risk: wrong reports "
            "have permanently broken other keyboards with this chip. Read this first:",
            "warning", wrap=True))
        self.command = QLineEdit(f"python3 {root}/tools/set_lighting.py --help")
        self.command.setReadOnly(True)
        layout.addWidget(self.command)
        layout.addLayout(row(button("Copy", lambda: QGuiApplication.clipboard().setText(
            self.command.text()))))
        layout.addWidget(label("Do not use OpenRGB or tools made for other keyboards on this one.",
                               "warning", wrap=True))
        layout = self.card("Macros and profiles inside the keyboard")
        layout.addWidget(label("Not supported: no safe way to store them is known for this keyboard. "
                               "Everything on the other pages is done by the computer.", wrap=True))
        self.outer.addStretch()
        core.status_changed.connect(lambda: self.read.setEnabled(core.can_watch()))
        self.read.setEnabled(False)

    def show_report(self, reply):
        if not reply["ok"]:
            return self.core.message.emit(reply["error"])
        data = bytes.fromhex(reply["report"])
        for name, value in zip(self.values, (*data[1:4], f"{data[4]} of 5" if data[4] <= 5 else
                                             f"{data[4]} (unexpected)", data.hex(" "))):
            self.values[name].setText(str(value))


# -- recovery ----------------------------------------------------------------------
class RecoveryPage(Page):
    def __init__(self, core):
        super().__init__(core)
        layout = self.card("When something is wrong")
        layout.addWidget(label(PANIC, wrap=True))
        self.stop = button("Turn keyd off", partial(core.do, "keyd", "keyd is off, also after a "
                                                    "restart.", action="disable"))
        layout.addLayout(row(
            button("Reset my keys", partial(core.do, "reset", "Your own keyd files are back.")),
            self.stop,
            button("Turn keyd on", partial(core.do, "keyd", "keyd is on.", action="enable")),
            button("Restart keyd", partial(core.do, "keyd", "keyd restarted.", action="restart"))))
        layout.addWidget(label("Reset removes only the file this app wrote. Your own files and your "
                               "saved profiles stay.", "muted", wrap=True))
        self.backups = QComboBox()
        self.backups.setMinimumWidth(260)
        layout.addLayout(row(label("Backups of /etc/keyd"), self.backups,
                             button("Look", self.look), button("Restore…", self.restore)))

        layout = self.card("Look inside", 1)
        self.what = QComboBox()
        self.what.addItem("Log", None)
        self.what.activated.connect(lambda _i: self.show_what())
        layout.addLayout(row(self.what, button("Refresh", self.show_what)))
        self.view = mono()
        layout.addWidget(self.view, 1)
        core.status_changed.connect(self.show_status)

    def showEvent(self, event):
        self.show_status()
        self.show_what()
        super().showEvent(event)

    @staticmethod
    def readable(name):
        d, t, _ms, why = name.split("-")
        words = {"original": "the original", "apply": "before applying", "reset": "before a reset",
                 "restore": "before a restore"}
        return f"{d[:4]}-{d[4:6]}-{d[6:]} {t[:2]}:{t[2:4]}:{t[4:]}, {words.get(why, why)}"

    def show_status(self):
        status = self.core.status
        names = [self.backups.itemData(i) for i in range(self.backups.count())]
        if names != status["backups"]:
            self.backups.clear()
            for name in status["backups"]:
                self.backups.addItem(self.readable(name), name)
        files = ["", *(f["name"] for f in status["files"])]
        if [self.what.itemData(i) or "" for i in range(self.what.count())] != files:
            before = self.what.currentData()
            while self.what.count() > 1:
                self.what.removeItem(1)
            for name in files[1:]:
                self.what.addItem(f"/etc/keyd/{name}", name)
            self.what.setCurrentIndex(max(self.what.findData(before), 0))

    def show_text(self, text):
        self.view.setPlainText(text)
        bar = self.view.verticalScrollBar()
        bar.setValue(bar.maximum() if self.what.currentData() is None else 0)

    def show_what(self):
        name = self.what.currentData()
        if name:
            return self.show_text(next((f["text"] for f in self.core.status["files"]
                                        if f["name"] == name), "The file is gone."))
        self.core.client.ask("journal", lambda r: self.show_text(
            r["text"] if r["ok"] else r["error"]), lines=300)

    def look(self):
        name = self.backups.currentData()
        if name:
            self.core.client.ask("backup_text", lambda r: self.view.setPlainText("\n".join(
                f"======== {n}\n{t}" for n, t in r["files"].items()) if r["ok"] else r["error"]),
                name=name)

    def restore(self):
        name = self.backups.currentData()
        if name and confirm(self, "Restore", f"Put /etc/keyd back as it was at "
                            f"{self.readable(name)}?\n\nThe present files are backed up first.",
                            "Restore"):
            self.core.do("restore", "Restored.", name=name)
