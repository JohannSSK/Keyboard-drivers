"""Saves a picture of every page: python tests/shots.py FOLDER"""
import os
import sys
import tempfile
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
folder = tempfile.mkdtemp()
os.environ["XDG_CONFIG_HOME"] = folder
from common import Running, World                          # noqa: E402
from PySide6.QtWidgets import QApplication                # noqa: E402
from keyboard_control import config, theme                # noqa: E402
from keyboard_control.app import Window                   # noqa: E402
from keyboard_control.pages import ReviewDialog           # noqa: E402
from keyboard_control.widgets import MappingDialog        # noqa: E402



def pause(ms):
    """Like QTest.qWait, but lets the helper's thread run."""
    end = time.monotonic() + ms / 1000
    while time.monotonic() < end:
        QApplication.processEvents()
        time.sleep(.005)


out = sys.argv[1]
os.makedirs(out, exist_ok=True)
app = QApplication([])
theme.apply(app, sys.argv[2] if len(sys.argv) > 2 else "dark")
config.save("Default", {**config.empty(), "layers": {
    "main": {"f13": "@macro sign-off", "capslock": "overload(nav, esc)", "f14": "@program terminal",
             "j+k": "esc", "f15": "playpause"},
    "nav": {"h": "left", "l": "right"}, "control+alt": {"m": "@macro sign-off"}},
    "macros": {"sign-off": {"steps": [{"text": "Kind regards,"}, {"key": "enter"}, {"wait": 200},
                                      {"key": "C-s"}]}}})
config.save("Browser", {**config.empty(), "layers": {"main": {"f13": "C-t"}}})
config.save_apps({"programs": {"terminal": "foot"}, "rules": [{"window": "firefox", "profile": "Browser"}]})
world = World(tempfile.mkdtemp())
running = Running(world)
window = Window(world.socket)
window.show()
pause(1500)
for name in window.pages:
    window.go(name)
    if name == "Live view":
        window.core.nodes.update({183: "/dev/input/event10", 582: "/dev/input/event9"})
        window.core.keys.emit([30, 42, 183, 582], [["/dev/hidraw3", "06 00 00 01"]])
    pause(300)
    window.grab().save(f"{out}/{name.replace(' ', '-')}.png")
review = ReviewDialog(window.core, window)
review.show()
mapping = MappingDialog(window.core, "main", "capslock", "overload(nav, esc)", window)
mapping.show()
pause(500)
review.grab().save(f"{out}/review.png")
mapping.grab().save(f"{out}/mapping.png")
review.close(), mapping.close()
window.go("Keys")
window.core.apply(20)
pause(1500)
window.grab().save(f"{out}/trial.png")
window.close()
running.close()
