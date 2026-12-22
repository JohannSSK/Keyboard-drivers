#!/usr/bin/env python3
"""Find out whether this keyboard's lighting speaks a protocol we know.

    sudo python3 tools/probe_feature.py            only reads (start here)
    sudo python3 tools/probe_feature.py --write    changes the brightness byte, asking each time

RISK. Boards with a SINO WEALTH chip have been killed by programs that sent
them the wrong report: some needed the chip reprogrammed with special hardware.
Unplugging does not always help. Reading is much safer than writing, but no
probe of an undocumented device is free of risk. If you need this keyboard to
work tomorrow, only run the reading part, or do not run this at all.

What it does to stay safe:
  * it stops unless the keyboard's own report descriptor declares report 10 with
    41 bytes and report 9 with 504, as on the 258a:002a boards whose lighting is
    known (HATOR Starfall, Fantech MK853, HP GK400F);
  * it touches reports 9 and 10 only. Report 5 starts the firmware updater and
    can erase the chip; reports 11 and 12 are not understood. None of them is
    ever read or written;
  * a write is the report just read from this keyboard with one byte changed: the
    brightness, 0 to 5. The original is written back after every step.

It never runs by itself, and nothing else in this project writes to these reports.
"""
import argparse
import fcntl
import glob
import os
import sys
import time

USB_ID = "0003:0000258A:0000002A"
LIGHTING, KEYMAP = 10, 9
EXPECTED = {LIGHTING: 41, KEYMAP: 504}
BRIGHTNESS, BRIGHTEST = 4, 5


def features(descriptor):
    """{report id: bytes} of the feature reports in a HID report descriptor."""
    found, stack = {}, []
    size = count = report = 0
    i = 0
    while i < len(descriptor):
        prefix = descriptor[i]
        if prefix == 0xFE:                          # long item
            i += 3 + (descriptor[i + 1] if i + 1 < len(descriptor) else 0)
            continue
        length = (0, 1, 2, 4)[prefix & 3]
        value = int.from_bytes(descriptor[i + 1:i + 1 + length], "little")
        tag = prefix & 0xFC
        if tag == 0x74:
            size = value
        elif tag == 0x94:
            count = value
        elif tag == 0x84:
            report = value
        elif tag == 0xA4:
            stack.append((size, count, report))
        elif tag == 0xB4 and stack:
            size, count, report = stack.pop()
        elif tag == 0xB0:
            found[report] = found.get(report, 0) + size * count
        i += 1 + length
    return {n: (bits + 7) // 8 for n, bits in found.items()}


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

    def set_lighting(self, data):
        if len(data) != 1 + EXPECTED[LIGHTING] or data[0] != LIGHTING:
            raise ValueError("refusing to send anything but report 10")
        ioctl(self.fd, 0x06, bytearray(data))


def explain(data):
    return (f"mode {data[1]}, constant {data[2]}, speed {data[3]}, brightness {data[4]} "
            "(if it is like the known boards)")


def probe_write(board, say, ask):
    original = board.steady(LIGHTING)
    if original[BRIGHTNESS] > BRIGHTEST:
        say(f"Byte 4 is {original[BRIGHTNESS]}, not a brightness of 0 to 5: this is not the "
            "protocol we know. Nothing was written.")
        return 1
    if any(original[16:]):
        say("Unexpected data after byte 16. Nothing was written.")
        return 1
    say(__doc__.split("\n\n")[2])
    if ask("Type yes to accept that risk and go on: ").strip().lower() != "yes":
        say("Nothing was written.")
        return 0
    try:
        for value in [v for v in (1, BRIGHTEST, 3) if v != original[BRIGHTNESS]][:2]:
            data = bytearray(original)
            data[BRIGHTNESS] = value
            say(f"writing  {bytes(data).hex(' ')}")
            board.set_lighting(data)
            time.sleep(0.3)
            say(f"reads as {board.steady(LIGHTING).hex(' ')}")
            answer = ask(f"Brightness {value} of 5. What changed? "
                         "(n = nothing, q = stop, or describe): ").strip() or "n"
            say(f"answer: {answer}")
            board.set_lighting(original)
            time.sleep(0.3)
            if answer == "q":
                break
    finally:
        try:
            board.set_lighting(original)
            time.sleep(0.3)
            back = board.steady(LIGHTING) == original
        except OSError as error:
            say(f"error: {error}")
            back = False
        say("The original setting is back." if back else
            "COULD NOT CONFIRM THE ORIGINAL SETTING. Stop here. Unplug the keyboard, wait ten "
            "seconds, plug it in again. If it types normally, all is well; its own Fn keys "
            "for the lighting set it again.")
    return 0 if back else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--write", action="store_true", help="try the brightness byte")
    parser.add_argument("--log", default="probe_feature.log", help="where to keep the results")
    args = parser.parse_args()

    log = open(args.log, "a")
    if os.environ.get("SUDO_UID"):
        os.fchown(log.fileno(), int(os.environ["SUDO_UID"]), int(os.environ["SUDO_GID"]))

    def say(text):
        print(text, flush=True)
        log.write(text + "\n")
        log.flush()

    say(time.strftime("== %F %T ") + ("write" if args.write else "read only"))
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

    fd = os.open(chosen, os.O_RDWR)
    try:
        board = Board(fd)
        lighting = board.steady(LIGHTING)
        say(f"report 10: {lighting.hex(' ')}\n  {explain(lighting)}")
        if args.write:
            return probe_write(board, say, lambda q: (log.write(q), input(q))[1])
        say(f"report 9 (key map): {board.get(KEYMAP).hex(' ')}")
        say("Only reading was done.")
    except OSError as error:
        say(f"The keyboard refused: {error}. Stopping. If it misbehaves, unplug it and plug it "
            "in again.")
        return 1
    except (EOFError, KeyboardInterrupt):
        say("Stopped.")
        return 1
    finally:
        os.close(fd)
        print(f"Log: {os.path.abspath(args.log)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
