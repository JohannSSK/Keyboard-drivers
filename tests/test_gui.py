import os
import tempfile
import time
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from common import DEFAULT, Running, World                # noqa: E402

try:
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtWidgets import QApplication, QLabel
except ImportError as error:
    raise unittest.SkipTest(f"PySide6 does not load: {error}") from error
from keyboard_control import config, pages                # noqa: E402
from keyboard_control.app import Window                   # noqa: E402
from keyboard_control.widgets import KeyCapture, MappingDialog     # noqa: E402

app = QApplication.instance() or QApplication([])
OWN = "keyboard-control.conf"


class GuiTest(unittest.TestCase):
    with_helper = True

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        os.environ["XDG_CONFIG_HOME"] = folder.name + "/config"
        self.world = World(folder.name)
        if self.with_helper:
            self.running = Running(self.world)
            self.addCleanup(self.running.close)
        self.window = Window(self.world.socket)
        self.addCleanup(self.window.close)
        self.core = self.window.core
        self.said = []
        self.core.message.connect(self.said.append)
        self.window.show()
        self.until(lambda: self.core.known)

    def until(self, test, seconds=5):
        end = time.time() + seconds
        while not test():
            self.assertLess(time.time(), end, self.said)
            app.processEvents()
            time.sleep(.005)

    def press(self, widget, code):
        for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
            app.sendEvent(widget, QKeyEvent(kind, Qt.Key.Key_unknown, Qt.KeyboardModifier.NoModifier,
                                            code + 8, 0, 0))

    def file(self, name):
        path = self.world.etc / name
        return path.read_text() if path.exists() else None

    def own_event(self, down, raw=()):
        self.running.helper.broadcast({"event": "keys", "down": down, "raw": list(raw)})


class WithHelper(GuiTest):
    def test_status(self):
        page = self.window.pages["Status"]
        self.assertEqual(page.headline.text(), "Ready")
        self.assertIn("/dev/input/event11", page.values["Keyboard"].text())
        self.assertIn("Num on", page.values["Lock lights"].text())
        self.assertEqual(os.listdir(self.world.etc), ["default.conf"])     # looking is harmless

    def test_map_review_try_keep_reset(self):
        self.window.keys.store("main", "f13", "C-t")
        review = pages.ReviewDialog(self.core)
        self.assertIn("f13 = C-t", review.view.toPlainText())
        self.assertIn("overload(control, esc)", review.view.toPlainText())
        self.assertFalse(review.tries[0].isEnabled())
        self.until(lambda: review.tries[0].isEnabled())
        self.assertIsNone(self.file(OWN))              # still nothing written
        self.core.apply(20)
        self.until(self.window.banner.isVisible)
        self.assertIn("f13 = C-t", self.file(OWN))
        self.assertEqual(self.window.keep.focusPolicy(), Qt.FocusPolicy.NoFocus)
        self.window.keep.click()
        self.until(lambda: not self.window.banner.isVisible())
        self.until(lambda: "uses this profile" in self.window.keys.state.text())
        self.window.keys.store("main", "f14", "x")
        self.assertIn("before your changes", self.window.keys.state.text())
        self.window.reset.click()
        self.until(lambda: self.file(OWN) is None)
        self.assertEqual(self.file("default.conf"), DEFAULT)

    def test_own_layers_and_replaced_keys(self):
        own = Path(__file__).parent / "data/scrolllock-media.conf"
        (self.world.etc / "default.conf").write_text(own.read_text())
        self.core.client.look()
        self.until(lambda: "media" in config.carried_layers(self.core.profile,
                                                            self.core.status["files"]))
        dialog = MappingDialog(self.core, "main", "f13", "toggle(media)")
        self.assertEqual(dialog.to.currentText(), "media")
        dialog.accept()
        self.window.keys.store(*dialog.mapping)
        texts = lambda: " ".join(w.text() for w in pages.ReviewDialog(  # noqa: E731
            self.core).findChildren(QLabel))
        self.assertNotIn("is replaced", texts())
        self.window.keys.store("main", "scrolllock", "esc")
        self.assertIn("is replaced while this profile is in use: Scroll Lock.", texts())

        page = self.window.keys
        page.carry.click()                # F13 needs the media layer of that file
        self.assertTrue(page.carry.isChecked() and self.core.profile["carry_over"])
        self.core.edit(lambda p: p["layers"].setdefault("nav", {}))
        page.store("main", "f14", "layer(nav)")
        self.assertFalse(self.core.edit(lambda p: p["layers"].pop("nav")))
        page.table.selectRow(0)
        self.core.status_changed.emit()
        self.assertTrue(page.edit.isEnabled())    # the selection survives a status update

        (self.world.etc / "default.conf").write_text("[ids]\n*\n[main]\n")
        self.core.client.look()
        self.until(lambda: not config.carried_layers(self.core.profile, self.core.status["files"]))
        self.assertTrue(self.core.edit(lambda p: p["layers"]["main"].pop("scrolllock")))

    def test_lighting_page(self):
        page = next(w for w in self.window.findChildren(pages.LightingPage))
        page.show_report({"ok": True, "report": "0a 09 07 00 02" + " 00" * 37})
        self.assertEqual([page.values[n].text() for n in list(page.values)[:4]],
                         ["9", "7", "0", "2 of 5"])
        said = []
        self.core.message.connect(said.append)
        self.until(page.read.isEnabled)
        page.read.click()                 # the pretend keyboard has no such reports
        self.until(lambda: any("not asked" in text for text in said))

    def test_trial_runs_out(self):
        self.core.apply(20)
        self.until(self.window.banner.isVisible)
        self.running.helper.deadline = 1
        self.until(lambda: not self.window.banner.isVisible())
        self.assertEqual(self.window.toast.text(), "The previous keys are back.")
        self.assertIsNone(self.file(OWN))

    def test_reopened_window_shows_the_trial(self):
        self.core.apply(60)
        self.until(self.window.banner.isVisible)
        self.window.close()
        again = Window(self.world.socket)
        again.show()
        self.until(again.banner.isVisible)
        again.undo.click()
        self.until(lambda: self.file(OWN) is None)
        again.close()

    def test_live_view(self):
        self.window.go("Live view")
        page = self.window.pages["Live view"]
        self.until(lambda: any(p.watching for p in self.running.helper.peers.values()))
        self.own_event([[30, "/dev/input/event7"], [183, "/dev/input/event10"]],
                       [["/dev/hidraw3", "06 01"]])
        self.until(lambda: page.board.down == {30, 183})
        self.assertEqual(page.extra.rowCount(), 1)
        self.assertEqual(page.extra.item(0, 2).text(), "f13")
        self.assertIn("06 01", page.raw.text())
        self.window.go("Status")
        self.until(lambda: not any(p.watching for p in self.running.helper.peers.values()))

    def test_capture_uses_the_real_key(self):
        got = []
        capture = KeyCapture(self.core)
        capture.picked.connect(got.append)
        capture.show()
        capture.begin()
        self.press(capture, 1)                         # what keyd made of it: ignored
        self.assertEqual(got, [])
        self.own_event([[58, "/dev/input/event7"]])
        self.until(lambda: got == ["capslock"])

    def test_recording(self):
        page = self.window.pages["Macros"]
        page.create("m", [{"text": "x"}])
        page.delays.setChecked(False)
        self.window.go("Macros")
        page.record.setChecked(True)
        for down in ([29], [29, 46], [29], []):
            self.own_event([[c, "/dev/input/event7"] for c in down])
            want = set(down)
            self.until(lambda: self.core.down == want)
        page.record.setChecked(False)
        self.assertEqual(page.macro()["steps"], [{"text": "x"}, {"key": "C-c"}])
        page.move(-1)
        page.repeat.setChecked(True)
        self.assertEqual(page.macro(), {"steps": [{"key": "C-c"}, {"text": "x"}], "repeat": 50})
        self.window.keys.store("main", "f13", "@macro m")
        self.core.edit(lambda p: p["macros"].pop("m"))
        self.assertIn("does not exist", self.said[-1])
        self.assertIn("m", self.core.profile["macros"])

    def test_dialog_round_trip(self):
        self.core.edit(lambda p: (p["layers"].update(nav={}), p["macros"].update(
            m={"steps": [{"text": "x"}]})))
        config.save_apps({"programs": {"term": "foot"}, "rules": []})
        for action in ("C-S-t", "a", "comma", "noop", "volumeup", "@macro m", "@program term",
                       "layer(nav)", "oneshot(shift)", "toggle(nav)", "overload(nav, esc)",
                       "layer(control)", "overloadt(nav, esc, 200)", "G-e"):
            for layer, key in (("main", "f13"), ("control+alt", "m"), ("nav", "j+k"),
                               ("main", "a+b+c")):
                dialog = MappingDialog(self.core, layer, key, action)
                dialog.accept()
                self.assertEqual(getattr(dialog, "mapping", dialog.problem.text()),
                                 (layer, key, action))
        dialog = MappingDialog(self.core, "main", "f13", "a")
        dialog.target.set("rightcontrol")
        self.assertEqual(dialog.action(), "layer(control)")
        dialog.kind.setCurrentIndex(5)
        dialog.raw.setText("command(id)")
        dialog.accept()
        self.assertIn("root", dialog.problem.text())
        dialog.source.box.setEditText("nonsense")
        dialog.accept()
        self.assertIn("not in the list", dialog.problem.text())

    def test_layers_with_modifiers_come_and_go(self):
        page = self.window.keys
        page.store("control+alt", "m", "esc")
        self.assertEqual(page.table.item(0, 0).text(), "Ctrl + Alt + M")
        page.table.selectRow(0)
        page.remove_key()
        self.assertEqual(list(self.core.profile["layers"]), ["main"])

    def test_recovery(self):
        self.core.apply(20)
        self.until(self.window.banner.isVisible)
        self.window.go("Recovery")
        page = self.window.pages["Recovery"]
        self.until(lambda: page.backups.count() == 1)
        self.assertIn("the original", page.backups.itemText(0))
        page.look()
        self.until(lambda: "overload(control, esc)" in page.view.toPlainText())
        page.stop.click()
        self.until(lambda: not self.core.status["keyd"]["active"])
        self.assertIn("systemctl disable --now keyd.service", self.world.calls())

    def test_mouse(self):
        self.window.go("Live view")
        self.window.pages["Live view"].mouse.click()
        flag = self.world.dir / "sys/class/input/input31/inhibited"
        self.until(lambda: flag.read_text() == "1")

    def test_helper_goes_and_comes_back(self):
        self.running.close()
        self.until(lambda: not self.core.helper())
        self.until(lambda: not self.window.reset.isEnabled())
        self.running = Running(self.world)
        self.addCleanup(self.running.close)
        self.until(self.core.helper)
        self.until(self.window.reset.isEnabled)

    def test_broken_profile_is_reported(self):
        config.save("Bad", config.empty())
        (config.base() / "profiles/Bad.json").write_text("{")
        self.assertFalse(self.core.open("Bad"))
        self.assertTrue(self.said)


class WithoutHelper(GuiTest):
    with_helper = False

    def test_editing_still_works(self):
        self.window.keys.store("main", "f13", "C-t")
        self.assertEqual(config.load("Default")["layers"]["main"], {"f13": "C-t"})
        review = pages.ReviewDialog(self.core)
        self.assertFalse(review.tries[0].isEnabled())
        self.core.apply(20)
        self.assertIn("helper", self.said[-1])
        self.assertFalse(self.window.reset.isEnabled())

    def test_capture_from_the_window(self):
        got = []
        capture = KeyCapture(self.core)
        capture.picked.connect(got.append)
        capture.show()
        capture.begin()
        self.press(capture, 15)
        self.assertEqual(got, ["tab"])


if __name__ == "__main__":
    unittest.main()
