#!/usr/bin/env python3
"""Read this keyboard's lighting reports. It never writes to the keyboard.

    sudo python3 tools/probe_feature.py

It stops unless the keyboard's own report descriptor declares report 10 with 41
bytes and report 9 with 504, as on the 258a:002a boards whose lighting is known
(HATOR Starfall, Fantech MK853, HP GK400F). It reads reports 9 and 10 only.
Report 5 starts the firmware updater and can erase the chip; reports 11 and 12
are not understood. None of them is ever touched.

Reading is much safer than writing, but no access to an undocumented device is
free of risk. If the keyboard misbehaves afterwards, unplug it and plug it in.
Writing is a separate, experimental tool: tools/set_lighting.py.
"""
import argparse
import fcntl
import glob
import importlib.machinery
import importlib.util
import os
import sys
import time

USB_ID = "0003:0000258A:0000002A"
LIGHTING, KEYMAP = 10, 9

sys.dont_write_bytecode = True          # as root this would leave files you cannot delete
_loader = importlib.machinery.SourceFileLoader("controld", os.path.join(
    os.path.dirname(os.path.realpath(__file__)), "../daemon/keyboard-controld"))
_helper = importlib.util.module_from_spec(importlib.util.spec_from_loader("controld", _loader))
_loader.exec_module(_helper)
features, EXPECTED = _helper.features, _helper.LIGHTING_SIZES


def find():
    """[(node, descriptor)] for each interface of the keyboard."""
    out = []
    for path in sorted(glob.glob("/sys/class/hidraw/hidraw*")):
        try:
            with open(path + "/device/uevent") as f:
                if f"HID_ID={USB_ID}" not in f.read().upper():
                    continue
            with open(path + "/device/report_descriptor", "rb") as f:
                out.append(("/dev/" + os.path.basename(path), f.read()))
        except OSError:
            continue
    return out


def refuse(node_features):
    """Why this keyboard must not be probed, or None."""
    for report, size in EXPECTED.items():
        if node_features.get(report) != size:
            return (f"report {report} should have {size} bytes, but this keyboard says "
                    f"{node_features.get(report, 'it does not exist')}")
    return None


def ioctl(fd, number, data):
    fcntl.ioctl(fd, 3 << 30 | len(data) << 16 | ord("H") << 8 | number, data)


class Board:
    def __init__(self, fd):
        self.fd = fd

    def get(self, report):
        data = bytearray(1 + EXPECTED[report])
        data[0] = report
        ioctl(self.fd, 0x07, data)
        return bytes(data)

    def steady(self, report):
        """Read until two reads agree: right after a change they may not."""
        last = self.get(report)
        for _ in range(5):
            time.sleep(0.05)
            now = self.get(report)
            if now == last:
                return now
            last = now
        raise OSError("the keyboard gives a different answer every time")


def explain(data):
    return (f"mode {data[1]}, map or constant {data[2]}, speed {data[3]}, brightness {data[4]} "
            "(if it is like the known boards)")


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--log", default="probe_feature.log", help="where to keep the results")
    args = parser.parse_args()

    log = open(args.log, "a")
    if os.environ.get("SUDO_UID"):
        os.fchown(log.fileno(), int(os.environ["SUDO_UID"]), int(os.environ["SUDO_GID"]))

    def say(text):
        print(text, flush=True)
        log.write(text + "\n")
        log.flush()

    say(time.strftime("== %F %T read only"))
    boards = find()
    if not boards:
        say("No 258a:002a keyboard found.")
        return 1
    chosen = None
    for node, descriptor in boards:
        sizes = features(descriptor)
        say(f"{node}: feature reports {sizes or 'none'}")
        say(f"  descriptor {descriptor.hex()}")
        if sizes:
            why = refuse(sizes)
            if why:
                say(f"  Not a layout we know: {why}. Nothing was sent.")
            else:
                chosen = node
    if not chosen:
        say("Stopping. Send this log along; it is enough to see what the keyboard is.")
        return 1
    if os.getuid():
        say("The rest needs root: run it with sudo.")
        return 1

    fd = os.open(chosen, os.O_WRONLY)       # enough for this, and cannot see key presses
    try:
        board = Board(fd)
        lighting = board.steady(LIGHTING)
        say(f"report 10: {lighting.hex(' ')}\n  {explain(lighting)}")
        say(f"report 9 (key map): {board.get(KEYMAP).hex(' ')}")
        say("Only reading was done.")
    except OSError as error:
        say(f"The keyboard refused: {error}. Stopping. If it misbehaves, unplug it and plug it "
            "in again.")
        return 1
    finally:
        os.close(fd)
        print(f"Log: {os.path.abspath(args.log)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
