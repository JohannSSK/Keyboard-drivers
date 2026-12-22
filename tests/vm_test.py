#!/usr/bin/env python3
"""End-to-end test with the real keyd and an emulated 258a:002a keyboard.

NOT for your own machine: it takes over /etc/keyd. It is meant for a throwaway
virtual machine, runs as root, needs /dev/uhid and /dev/uinput, and refuses to
start unless KEYBOARD_CONTROL_VM=1 is set.

The emulated keyboard uses the report descriptor of another board with the same
USB id (Redragon K617), so it says nothing about the lighting of yours.
"""
import glob
import os
import pty
import struct
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import Mock

if os.environ.get("KEYBOARD_CONTROL_VM") != "1" or os.getuid():
    sys.exit(__doc__)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import Client, controld                       # noqa: E402
from keyboard_control import config, keys                 # noqa: E402

BOOT = bytes.fromhex("05010906a101050719e029e71500250175019508810295017508810395057501050819012905"
                     "91029501750391039506750815002565050719002965810 0c0".replace(" ", ""))
EXTRA = bytes.fromhex(
    "05010980a1018501198129831500250175019503810295058101c0050c0901a101850219002a3c0215"
    "00263c02950175108100c00600ff0901a1018505150026ff001901290275089505b102c005010906a1"
    "01850605071904297015002501750195788102c00600ff0901a1018509150026ff000900750896f801"
    "b102c00600ff0901a101850a150026ff00090075089529b102c00600ff0901a101850b150026ff0009"
    "007508957eb102c005010902a101850d0901a10005091500250119012905750195058102950381010501"
    "16008026ff7f093009317510950281061581257f0938750895018106050c0a380295018106c0c00600"
    "ff0901a101850c150026ff0009007508968007b102c0")
USAGE = {**{chr(97 + i): 4 + i for i in range(26)}, "enter": 0x28, "esc": 0x29, "backspace": 0x2a,
         "capslock": 0x39, "scrolllock": 0x47, "f1": 0x3a, "f4": 0x3d, "f7": 0x40, "f13": 0x68, "f14": 0x69}


class Uhid:
    """One USB interface of the keyboard."""

    def __init__(self, name, descriptor, features=None, product=(0x258A, 0x002A)):
        self.features = features or {}
        self.outputs, self.sets = [], []
        self.fd = os.open("/dev/uhid", os.O_RDWR)
        self.write(11, struct.pack("<128s64s64sHHIIII4096s", name.encode(), b"", b"",
                                   len(descriptor), 3, *product, 0x5031, 0, descriptor))
        threading.Thread(target=self.serve, daemon=True).start()

    def write(self, kind, body):
        os.write(self.fd, (struct.pack("<I", kind) + body).ljust(4380, b"\0"))

    def serve(self):
        while True:
            try:
                event = os.read(self.fd, 4380)
            except OSError:
                return
            kind = struct.unpack_from("<I", event)[0]
            if kind == 6:                                  # OUTPUT, e.g. lock lights
                size = struct.unpack_from("<H", event, 4 + 4096)[0]
                self.outputs.append(event[4:4 + size])
            elif kind == 9:                                # GET_REPORT
                ident, number = struct.unpack_from("<IB", event, 4)
                data = self.features.get(number)
                self.write(10, struct.pack("<IHH4096s", ident, 0 if data else 5,
                                           len(data or b""), bytes(data or b"")))
            elif kind == 13:                               # SET_REPORT
                ident, number, _type, size = struct.unpack_from("<IBBH", event, 4)
                data = event[12:12 + size]
                self.sets.append(data)
                if number in self.features:
                    self.features[number] = bytearray(data)
                self.write(14, struct.pack("<IH", ident, 0))

    def report(self, data):
        self.write(12, struct.pack("<H4096s", len(data), data))

    def close(self):
        self.write(1, b"")                                 # DESTROY: unplugged


class Board:
    def __init__(self):
        self.held = set()
        lighting = {10: bytearray([10, 3, 13, 2, 4] + [0] * 37), 9: bytearray([9] + [0] * 504)}
        self.main = Uhid("SINO WEALTH Gaming KB ", BOOT)
        self.extra = Uhid("SINO WEALTH Gaming KB ", EXTRA, lighting)
        wait(lambda: len(controld.Devices().nodes()) == 7, "device nodes")
        for node in controld.Devices().nodes():
            path = node["node"]
            if not os.path.exists(path):                   # no udev in the VM
                sysdir = "input" if "event" in path else "hidraw"
                numbers = Path(f"/sys/class/{sysdir}/{os.path.basename(path)}/dev").read_text()
                os.makedirs(os.path.dirname(path), exist_ok=True)
                os.mknod(path, 0o20600, os.makedev(*map(int, numbers.split(":"))))

    def send(self):
        plain = [USAGE[k] for k in self.held if USAGE.get(k, 0xff) < 0x66]
        mods = sum(1 << b for b, k in enumerate(("leftcontrol", "leftshift", "leftalt", "leftmeta",
                                                 "rightcontrol", "rightshift", "rightalt",
                                                 "rightmeta")) if k in self.held)
        self.main.report(bytes([mods, 0, *plain[:6]]).ljust(8, b"\0"))
        bits = sum(1 << (USAGE[k] - 4) for k in self.held if USAGE.get(k, 0) >= 0x66)
        self.extra.report(bytes([6]) + bits.to_bytes(15, "little"))

    def key(self, name, down):
        (self.held.add if down else self.held.discard)(name)
        self.send()
        time.sleep(.02)

    def tap(self, *names):
        for name in names:
            self.key(name, True)
        for name in reversed(names):
            self.key(name, False)

    def media(self, usage):
        self.extra.report(struct.pack("<BH", 2, usage))
        time.sleep(.02)

    def close(self):
        self.main.close()
        self.extra.close()


class OtherBoard(Board):
    """A second, unrelated keyboard."""

    def __init__(self):
        self.held = set()
        self.main = Uhid("Other Keyboard", BOOT, product=(0x1234, 0x5678))
        self.extra = Mock()
        time.sleep(.5)


class Listener:
    """Reads what applications would see: every node nobody has grabbed."""

    def __init__(self):
        self.fds = {}

    def refresh(self):
        for path in glob.glob("/dev/input/event*"):
            if path not in self.fds:
                self.fds[path] = os.open(path, os.O_RDONLY | os.O_NONBLOCK)

    def typed(self, settle=.15):
        time.sleep(settle)
        out = []
        for path, fd in list(self.fds.items()):
            try:
                while True:
                    _s, _u, kind, code, value = struct.unpack("llHHi", os.read(fd, 24))
                    if kind == 1 and value < 2:
                        out.append(("+" if value else "-") + keys.CODE_TO_KEYD.get(code, str(code)))
                    elif kind == 2:
                        out.append(f"rel{code}:{value}")
            except BlockingIOError:
                pass
            except OSError:
                os.close(self.fds.pop(path))
        return out


def wait(test, what, seconds=8):
    end = time.time() + seconds
    while time.time() < end:
        if test():
            return
        time.sleep(.05)
    sys.exit(f"FAILED: timed out waiting for {what}")


count = 0


def check(what, got, expected):
    global count
    if got != expected:
        print(f"FAILED {what}\n  got      {got}\n  expected {expected}", flush=True)
        for log in ("/run/keyd.log", "/run/helper.log"):
            print(f"--- {log}\n" + "\n".join(Path(log).read_text().splitlines()[-25:]))
        sys.exit(1)
    count += 1
    print(f"ok {what}", flush=True)


def presses(events):
    return " ".join(e[1:] for e in events if e[0] == "+")


SYSTEMCTL = """#!/bin/sh
# just enough of systemctl to run keyd
case "$1" in
is-active) pidof keyd >/dev/null && echo active || echo inactive;;
is-enabled) echo enabled;;
start|enable) pidof keyd >/dev/null || (setsid keyd >>/run/keyd.log 2>&1 &); sleep .5;;
stop|disable) pkill -x keyd; sleep .3;;
restart) $0 stop; $0 start;;
esac
"""


def main():
    etc = Path("/etc/keyd")
    etc.mkdir(exist_ok=True)
    (etc / "default.conf").write_text("[ids]\n\n*\n\n[main]\n\ncapslock = esc\n")
    Path("/run/keyd.log").touch()
    tools = Path(tempfile.mkdtemp())
    (tools / "systemctl").write_text(SYSTEMCTL)
    (tools / "systemctl").chmod(0o755)
    os.makedirs("/run/keyboard-control", exist_ok=True)
    helper_log = open("/run/helper.log", "w")

    def start_helper():
        process = subprocess.Popen(
            [sys.executable, controld.SELF, "--systemctl", str(tools / "systemctl")],
            stdout=helper_log, stderr=helper_log)
        wait(lambda: os.path.exists("/run/keyboard-control/control.sock") and
             "ready" in Path("/run/helper.log").read_text(), "the helper")
        return process

    board, listener = Board(), Listener()
    subprocess.run([str(tools / "systemctl"), "start"])
    helper = start_helper()
    client = Client("/run/keyboard-control/control.sock")

    def ask(do, **args):
        reply = client.ask(do, **args)
        if not reply["ok"]:
            sys.exit(f"FAILED {do}: {reply['error']}\n" + Path("/run/helper.log").read_text())
        return reply

    def virtual():                        # make nodes for keyd's own devices
        for path in glob.glob("/sys/class/input/event*"):
            node = "/dev/input/" + os.path.basename(path)
            if not os.path.exists(node):
                os.mknod(node, 0o20600, os.makedev(*map(int, Path(path, "dev").read_text().split(":"))))
        listener.refresh()

    virtual()
    status = ask("status")
    print("devices:", *(f"{d['node']} {d['kind']}" for d in status["devices"]), sep="\n  ")
    print("keyd:", status["keyd"])
    check("status sees all seven nodes", [d["kind"] for d in status["devices"]],
          ["keyboard", "extra", "extra", "extra", "mouse", "hidraw", "hidraw"])
    listener.typed()
    board.tap("a")
    board.tap("capslock")
    check("the user's own file works before we do anything", presses(listener.typed()), "a esc")

    # live view while keyd has the keyboard
    ask("watch", on=True)
    time.sleep(.1)

    def held(*codes):                     # wait until exactly these are shown as held
        while True:
            seen = client.event("keys")["down"]
            if [code for code, _node in seen] == list(codes):
                return seen

    held()
    board.key("f13", True)
    seen = held(183)
    node = next(d["node"] for d in status["devices"] if d["name"].endswith(" Keyboard"))
    check("the extra key is seen raw, although keyd has grabbed it", seen, [[183, node]])
    board.key("f13", False)
    held()
    board.media(0xE9)
    held(115)
    board.media(0)
    held()
    check("a media key is seen going down and up", True, True)
    ask("watch", on=False)
    listener.typed()

    # a full profile, on trial
    profile = {**config.empty(), "layers": {
        "main": {"f13": "@macro sign", "f14": "@program editor", "j+k": "tab",
                 "s": "oneshot(nav)", "d": "overload(nav, d)", "volumeup": "volumedown"},
        "nav": {"h": "left"}, "control+alt": {"m": "@macro copy"}},
        "macros": {"sign": {"steps": [{"text": "Hi (esc)"}, {"wait": 1200}, {"key": "C-a"}]},
                   "copy": {"steps": [{"key": "C-c"}]}}}
    window = {**config.empty(), "layers": {"main": {"f13": "z"}, "web": {"h": "right"}}}
    text = config.generate("test", profile, status["files"], [window])
    check("a new configuration goes on trial", ask("apply", text=text, trial=30)["trial"], 30)
    listener.refresh()
    listener.typed()
    board.tap("capslock")
    check("the user's own mapping is carried over", presses(listener.typed()), "esc")
    board.tap("f13")
    check("a macro types text, not key names", presses(listener.typed(.6)),
          "leftshift h i space leftshift 9 e s c leftshift 0")
    check("then waits and presses Ctrl+A", presses(listener.typed(1.2)), "leftcontrol a")
    board.key("j", True), board.key("k", True), board.key("j", False), board.key("k", False)
    check("a combination of two keys", presses(listener.typed()), "tab")
    board.tap("s"), board.tap("h"), board.tap("h")
    check("one-time layer", presses(listener.typed()), "left h")
    board.key("d", True), board.tap("h"), board.key("d", False), board.tap("d")
    check("tap or hold", presses(listener.typed()), "left d")
    board.media(0xE9), board.media(0)
    check("a media key is remapped", presses(listener.typed()), "volumedown")
    board.key("leftcontrol", True), board.key("leftalt", True), board.tap("m")
    board.key("leftalt", False), board.key("leftcontrol", False)
    check("Ctrl+Alt+M runs its macro without Alt",
          [e for e in listener.typed() if e in ("+c", "+m", "-c")], ["+c", "-c"])
    client.events.clear()
    board.tap("f14")
    check("keyd's launcher reaches the user's agent", client.event("launch")["name"], "editor")
    listener.typed()

    # keep, window rules
    ask("keep")
    ask("bind", set=config.overlay(window))
    board.tap("f13")
    check("a window rule changes one key", presses(listener.typed()), "z")
    board.tap("s"), board.tap("h")
    check("and leaves the others", presses(listener.typed()), "left")
    client.close()
    client.__init__("/run/keyboard-control/control.sock")
    ask("status")
    board.tap("f13")
    check("without the agent the rule is gone", presses(listener.typed(.6))[:11], "leftshift h")
    listener.typed(1.3)

    # trials that are not kept
    worse = config.generate("worse", {**config.empty(), "layers": {"main": {"a": "noop"}}},
                            ask("status")["files"])
    ask("apply", text=worse, trial=10)
    board.tap("a")
    check("the bad trial really blocks a key", presses(listener.typed()), "")
    client.close()                        # the app dies, nobody can answer
    time.sleep(11)
    client.__init__("/run/keyboard-control/control.sock")
    board.tap("a")
    check("and undoes itself", presses(listener.typed()), "a")
    check("back to the kept profile", (etc / controld.OWN).read_text(), text)
    ask("apply", text=worse, trial=60)
    helper.kill()
    helper.wait()
    Path("/run/helper.log").write_text("")
    client.close()
    helper = start_helper()
    client.__init__("/run/keyboard-control/control.sock")
    board.tap("a")
    check("a killed helper undoes the trial when it returns", presses(listener.typed()), "a")

    # lights
    board.main.outputs.clear()
    ask("led", name="capslock", on=True)
    time.sleep(.3)
    check("a lock light can be set through keyd", board.main.outputs[-1:], [b"\x02"])
    check("and is shown", ask("status")["leds"]["capslock"], True)
    ask("led", name="capslock", on=False)

    # the built-in mouse
    listener.typed()
    board.extra.report(struct.pack("<BBhhbb", 13, 0, 5, 0, 0, 0))
    check("the mouse moves", listener.typed(), ["rel0:5"])
    ask("mouse", off=True)
    board.extra.report(struct.pack("<BBhhbb", 13, 0, 5, 0, 0, 0))
    check("the mouse is switched off", listener.typed(), [])
    board.tap("a"), board.media(0xE2), board.media(0)
    check("the keyboard is not", presses(listener.typed()), "a mute")
    ask("mouse", off=False)
    board.extra.report(struct.pack("<BBhhbb", 13, 0, 7, 0, 0, 0))
    check("the mouse is back", listener.typed(), ["rel0:7"])

    # unplug and plug in again
    ask("mouse", off=True)
    ask("watch", on=True)
    board.close()
    time.sleep(1)
    check("unplugged", ask("status")["devices"], [])
    for path in glob.glob("/dev/input/event*") + glob.glob("/dev/hidraw*"):
        if not os.path.exists(f"/sys/class/{'input' if 'event' in path else 'hidraw'}/"
                              + os.path.basename(path)):
            os.unlink(path)
    board = Board()
    time.sleep(3)
    check("mouse still off after plugging in", [d["off"] for d in ask("status")["devices"]
                                                if d["kind"] == "mouse"], [True])
    board.key("a", True)
    held(30)
    board.key("a", False)
    held()
    check("live view works again", True, True)
    ask("mouse", off=False)
    ask("watch", on=False)

    # reset and panic
    listener.typed()                      # drops the nodes that are gone
    virtual()
    ask("reset")
    check("reset removes only our file", [p.name for p in sorted(etc.glob("*.conf"))],
          ["default.conf"])
    time.sleep(.5)
    listener.typed()
    board.tap("capslock"), board.tap("f13")
    check("reset gives the user's own keys back", presses(listener.typed()), "esc f13")
    ask("apply", text=worse, trial=10)
    client.events.clear()
    board.tap("backspace", "esc", "enter")
    time.sleep(.5)
    check("the panic keys stop keyd", ask("status")["keyd"]["active"], False)
    listener.typed()
    board.tap("a")
    check("and the keyboard is plain again", presses(listener.typed()), "a")
    check("the trial still ends", client.event("trial", 15)["result"], "reverted")
    check("keyd was not started behind the user's back", ask("status")["keyd"]["active"], False)
    check("the file is gone", (etc / controld.OWN).exists(), False)

    # the same reset from a terminal, for when the app cannot be used
    subprocess.run([str(tools / "systemctl"), "start"])
    check("a configuration kept before needs no trial", ask("apply", text=text)["trial"], 0)
    done = subprocess.run([sys.executable, controld.SELF, "--systemctl", str(tools / "systemctl"),
                           "reset"], capture_output=True, text=True)
    check("reset from a terminal", (done.returncode, (etc / controld.OWN).exists()), (0, False))

    # the user's own file: Scroll Lock tapped switches the media keys on F1-F12
    own = Path(__file__).with_name("data") / "scrolllock-media.conf"
    (etc / "default.conf").write_bytes(own.read_bytes())
    subprocess.run([str(tools / "systemctl"), "restart"])
    other = OtherBoard()
    virtual()
    time.sleep(.5)

    def media_layer(keyboard):
        listener.refresh()
        listener.typed()
        keyboard.tap("f4"), keyboard.tap("scrolllock")
        keyboard.tap("f4"), keyboard.tap("f7"), keyboard.tap("scrolllock"), keyboard.tap("f4")
        keyboard.key("scrolllock", True)
        time.sleep(.4)                    # held for more than its 200 ms
        keyboard.tap("f1"), keyboard.tap("a")
        keyboard.key("scrolllock", False)
        keyboard.tap("f1")
        return presses(listener.typed())

    expected = "f4 mute playpause f4 f1 a f1"
    check("the media layer, before the app does anything", media_layer(board), expected)
    check("and on another keyboard", media_layer(other), expected)
    mixed = {**config.empty(), "layers": {"main": {"f13": "toggle(media)", "b": "x"}}}
    text = config.generate("mixed", mixed, ask("status")["files"])
    ask("apply", text=text, trial=60)
    virtual()
    check("the media layer, with a profile in use", media_layer(board), expected)
    check("another keyboard keeps the user's own file", media_layer(other), expected)
    board.tap("b"), other.tap("b")
    check("and does not get the profile", presses(listener.typed()), "x b")
    board.tap("f13"), board.tap("f4"), board.tap("f13"), board.tap("f4")
    check("a profile can use the user's own layer", presses(listener.typed()), "mute f4")
    check("the user's file is the same, byte for byte", (etc / "default.conf").read_bytes(),
          own.read_bytes())
    ask("keep")
    ask("reset")
    time.sleep(.5)
    virtual()
    check("the media layer, after a reset", media_layer(board), expected)
    check("the user's file is still the same", (etc / "default.conf").read_bytes(),
          own.read_bytes())
    other.main.close()

    # lighting, against the emulated board
    folder = Path(__file__).resolve().parent.parent / "tools"
    done = subprocess.run([sys.executable, folder / "probe_feature.py", "--log", "/run/probe.txt"],
                          capture_output=True, text=True)
    check("the probe reads", done.returncode, 0)
    lighting = board.extra.features
    check("the app reads the lighting", ask("lighting")["report"], bytes(lighting[10]).hex(" "))

    def tool(*args, answers=(), store="/run/lighting"):
        """Run the tool on a terminal, answering each question it asks."""
        pid, fd = pty.fork()
        if not pid:
            os.execv(sys.executable, [sys.executable, str(folder / "set_lighting.py"), *args,
                                      "--store", store])
        said, answers = "", list(answers)
        while True:
            try:
                said += os.read(fd, 4096).decode()
            except OSError:
                break
            if answers and answers[0][0] in said:
                os.write(fd, answers.pop(0)[1].encode() + b"\n")
        os.close(fd)
        return os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]), said

    risk = "--i-accept-the-risk"
    go, fine = ("Type WRITE", "WRITE"), ("seconds, or", "y")
    first = bytes(lighting[10])
    second = bytes([10, 9, 7, 0, 2]) + bytes(37)
    check("recording", tool("record", "one")[0], 0)
    check("no write before two states are known", tool("test", risk, answers=[go, fine])[0], 1)
    lighting[10] = bytearray(second)                       # as if changed with the Fn keys
    check("recording another", tool("record", "two")[0], 0)
    check("no apply before the test", tool("apply", "one", risk, answers=[go, fine])[0], 1)
    done = subprocess.run([sys.executable, folder / "set_lighting.py", "test", risk], text=True,
                          stdin=subprocess.DEVNULL, capture_output=True)
    check("no write without a terminal", done.returncode, 2)
    check("nothing was written so far", board.extra.sets, [])
    code, said = tool("test", risk, answers=[go, fine])
    print(said)
    check("the test sends what is there already", (code, board.extra.sets), (0, [second]))
    check("a recorded state", (tool("apply", "one", risk, answers=[go, fine])[0],
                               bytes(lighting[10])), (0, first))
    check("restore", (tool("restore", risk, answers=[go, fine])[0], bytes(lighting[10])),
          (0, second))
    code, said = tool("apply", "one", risk, answers=[go])  # nobody confirms
    print(said)
    check("undone after 20 seconds without an answer", (code, bytes(lighting[10])), (1, second))
    check("only whole recorded states were sent, all as report 10", board.extra.sets,
          [second, first, second, first, second])
    helper.terminate()
    helper.wait()
    print(f"ALL {count} CHECKS PASSED")


main()
