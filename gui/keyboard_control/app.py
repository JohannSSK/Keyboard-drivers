"""The main window."""
import sys

from PySide6.QtCore import QSettings, QSize, Qt, QTimer
from PySide6.QtWidgets import (QApplication, QComboBox, QFrame, QHBoxLayout, QLabel, QListWidget,
                               QMainWindow, QScrollArea, QStackedWidget, QVBoxLayout, QWidget)

from . import theme
from .core import Core
from .pages import (AppsPage, KeysPage, LightingPage, LivePage, MacrosPage, RecoveryPage,
                    StatusPage)
from .ui import button, label


class Window(QMainWindow):
    def __init__(self, path=None):
        super().__init__()
        self.setWindowTitle("Keyboard Control")
        self.resize(1060, 760)
        self.core = core = Core(path, self)
        self.settings = QSettings("keyboard-control", "keyboard-control")

        self.sidebar = QListWidget(objectName="sidebar")
        self.stack = QStackedWidget()
        self.keys = KeysPage(core)
        self.pages = {"Status": StatusPage(core, self.go),
                      "Live view": LivePage(core, lambda key: (self.go("Keys"),
                                                               self.keys.add(key, layer="main"))),
                      "Keys": self.keys,
                      "Macros": MacrosPage(core, lambda action: (
                          self.go("Keys"), self.keys.add(action=action, layer="main"))),
                      "Programs and windows": AppsPage(core),
                      "Lighting": LightingPage(core),
                      "Recovery": RecoveryPage(core)}
        for name, page in self.pages.items():
            self.sidebar.addItem(name)
            self.sidebar.item(self.sidebar.count() - 1).setSizeHint(QSize(0, 38))
            area = QScrollArea()
            area.setWidgetResizable(True)
            area.setFrameShape(QFrame.Shape.NoFrame)
            area.setWidget(page)
            self.stack.addWidget(area)
        self.sidebar.currentRowChanged.connect(self.stack.setCurrentIndex)
        self.sidebar.setCurrentRow(0)

        side = QWidget(objectName="side")
        side.setFixedWidth(200)
        column = QVBoxLayout(side)
        column.setContentsMargins(0, 8, 0, 12)
        column.addWidget(self.sidebar, 1)
        foot = QVBoxLayout()
        foot.setContentsMargins(12, 0, 12, 0)
        foot.addWidget(label("Keyboard stuck?", "heading"))
        foot.addWidget(label("Hold Backspace + Escape + Enter, or:", "muted", wrap=True))
        self.reset = button("Reset my keys", lambda: core.do(
            "reset", "Your own keyd files are back."))
        foot.addWidget(self.reset)
        self.theme = QComboBox()
        self.theme.addItems(["system", "dark", "light"])
        self.theme.setCurrentText(str(self.settings.value("theme", "system")))
        self.theme.setAccessibleName("Theme")
        self.theme.textActivated.connect(self.set_theme)
        foot.addWidget(self.theme)
        column.addLayout(foot)

        self.banner = QFrame(objectName="banner")
        line = QHBoxLayout(self.banner)
        self.count = QLabel()
        self.keep = button("Keep", lambda: core.do("keep"))
        self.undo = button("Undo now", lambda: core.do("revert"))
        for b in (self.keep, self.undo):  # a runaway key must not be able to press these
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        line.addWidget(self.count, 1)
        line.addWidget(self.keep)
        line.addWidget(self.undo)
        self.banner.hide()

        body = QWidget()
        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.addWidget(self.banner)
        right.addWidget(self.stack, 1)
        self.toast = label("", "toast", wrap=True)
        self.toast.hide()
        right.addWidget(self.toast)
        layout = QHBoxLayout(body)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(side)
        layout.addLayout(right, 1)
        self.setCentralWidget(body)

        self.left = 0
        self.second = QTimer(self, interval=1000)
        self.second.timeout.connect(lambda: self.show_trial(self.left - 1))
        self.hide_toast = QTimer(self, singleShot=True)
        self.hide_toast.timeout.connect(self.toast.hide)
        core.trial.connect(self.trial)
        core.message.connect(self.say)
        core.status_changed.connect(self.show_status)
        self.show_status()

    def go(self, name):
        self.sidebar.setCurrentRow(list(self.pages).index(name))

    def set_theme(self, name):
        self.settings.setValue("theme", name)
        theme.apply(QApplication.instance(), name)

    def say(self, text):
        if text:
            self.toast.setText(text)
            self.toast.show()
            self.hide_toast.start(max(5000, 60 * len(text)))

    def show_status(self):
        self.reset.setEnabled(self.core.helper())
        left = self.core.status["trial"]
        if left and not self.second.isActive():
            self.trial(left, "")          # opened, or reconnected, during a trial
        elif not left and self.left <= 0:
            self.trial(0, "")

    def trial(self, left, result):
        if left:
            self.second.start()
            self.show_trial(left)
            return
        self.second.stop()
        self.left = 0
        self.banner.hide()
        if result:
            self.say("Kept." if result == "kept" else "The previous keys are back.")

    def show_trial(self, left):
        self.left = left
        self.banner.show()
        self.count.setText(f"<b>Trying new keys.</b> They go back in {max(left, 0)} seconds "
                           "unless you click Keep.")


    def closeEvent(self, event):
        self.core.close()
        super().closeEvent(event)


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("keyboard-control")
    app.setDesktopFileName("keyboard-control")     # Wayland app id, for window rules
    window = Window()
    theme.apply(app, str(window.settings.value("theme", "system")))
    window.show()
    return app.exec()
