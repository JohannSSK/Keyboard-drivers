#!/usr/bin/env python3
"""EXPERIMENTAL: put back a lighting state this keyboard has been in before.

RISK. Wrong reports have permanently broken other keyboards with a SINO WEALTH
chip; unplugging does not repair that. Three other keyboards with this USB id
(258a:002a) accept what this tool sends, and none is known to have been damaged by
it, but nobody has tried it on yours. If you need this keyboard, do not write.
Its own Fn keys change the lighting with no risk at all.

Reading (nothing is changed on the keyboard):
    sudo python3 tools/set_lighting.py show
    sudo python3 tools/set_lighting.py record NAME     save the state it is in now
    sudo python3 tools/set_lighting.py list

    Choose the lighting with the keyboard's own Fn keys, then record it.

Writing (in this order):
    sudo python3 tools/set_lighting.py test       --i-accept-the-risk
    sudo python3 tools/set_lighting.py apply NAME --i-accept-the-risk
    sudo python3 tools/set_lighting.py restore    --i-accept-the-risk

    test     sends back exactly what was just read, so nothing should change; refused
             until two different states are recorded
    apply    sends a state you recorded; refused until 'test' has succeeded
    restore  sends the state from before the last write

What protects the keyboard:
  * It can only send whole states recorded from this very keyboard. There is no way to
    give it a mode, a speed or a brightness, so it never sends a value the keyboard did
    not choose itself.
  * Only report 10 is ever sent. Report 5 (firmware updater), 9, 11 and 12 never are.
  * The descriptor must be the known one, and the same as when the state was recorded.
  * The present state is saved to disk first, and read back after the write. If the two
    differ, or you do not confirm within 20 seconds, the old state is sent back.
  * It needs root, a real terminal, the long option and a typed word, so nothing can
    run it at startup. Keyboards of this kind keep the setting in flash memory, which
    wears out: do not put it in a loop.

If something goes wrong: stop, do not try again. Unplug the keyboard, wait ten seconds,
plug it in, and use its own Fn keys to choose a lighting. Files: /var/lib/keyboard-control-lighting
"""
import argparse
import hashlib
import json
import os
import re
import select
import sys
import time

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from probe_feature import LIGHTING, Board, explain, features, find, ioctl, refuse  # noqa: E402

STORE = "/var/lib/keyboard-control-lighting"
SIZE = 42
NAME = re.compile(r"[A-Za-z0-9_-]{1,40}")
CONFIRM_SECONDS = 20


class Stop(Exception):
    """Nothing more is sent; the text says why."""


def plausible(data):
    """Why this is not a state we would ever send, or None."""
    if len(data) != SIZE or data[0] != LIGHTING:
        return "it is not a report 10"
    if any(data[5:]):
        return "it has data after byte 4, which the known boards leave empty"
    if data[4] > 5 or data[3] > 5 or data[1] > 0x1f:
        return "its values are outside the range of the known boards"
    return None


class Store:
    """Root's own files, so nobody else decides what gets sent."""

    def __init__(self, folder, board_id):
        self.path, self.board = os.path.join(folder, "states.json"), board_id
        try:
            with open(self.path) as f:
                self.data = json.load(f)
        except FileNotFoundError:
            self.data = {}
        except ValueError as error:
            raise Stop(f"{self.path} is damaged: {error}") from error
        if self.data.get("board", board_id) != board_id:
            raise Stop("The saved states belong to a different keyboard or firmware. Nothing was "
                       f"sent. Move {self.path} away to start again.")
        self.data = {"board": board_id, "states": {}, "tested": False, "previous": None, **self.data}

    def save(self, **values):
        self.data.update(values)
        os.makedirs(os.path.dirname(self.path), 0o700, exist_ok=True)
        with open(self.path + ".tmp", "w") as f:
            json.dump(self.data, f, indent=1)
            f.flush()
            os.fsync(f.fileno())
        os.replace(self.path + ".tmp", self.path)

    def state(self, name):
        try:
            data = bytes.fromhex(self.data["previous"] if name is None
                                 else self.data["states"][name])
        except (KeyError, TypeError, ValueError):
            raise Stop("There is nothing to restore." if name is None else
                       f"There is no recorded state called {name!r}.") from None
        why = plausible(data)
        if why:
            raise Stop(f"The saved state is not usable: {why}.")
        return data


def send(board, data):
    """The only place in this project that writes to the keyboard's lighting."""
    why = plausible(data)
    if why:
        raise Stop(f"Refused: {why}.")
    ioctl(board.fd, 0x06, bytearray(data))


def read_state(board):
    # right after a change the report can carry leftovers, so look again a few times
    for _ in range(10):
        data = board.steady(LIGHTING)
        why = plausible(data)
        if not why:
            return data
        time.sleep(0.1)
    raise Stop(f"The keyboard's present state cannot be used: {why}.\n  {data.hex(' ')}")


def answer_in_time(seconds):
    """A line typed within the time, or None. The keyboard may be the broken one."""
    if select.select([sys.stdin], [], [], seconds)[0]:
        return sys.stdin.readline().strip().lower()
    return None


def write(board, store, target, what, ask=input, confirm=answer_in_time, say=print):
    """One write, checked, and undone unless somebody says it is fine."""
    before = read_state(board)
    say(f"now     {before[:5].hex(' ')}  {explain(before)}")
    say(f"send    {target[:5].hex(' ')}  {explain(target)}")
    if ask(f"This writes to the keyboard ({what}). Type WRITE to go on: ").strip() != "WRITE":
        raise Stop("Nothing was sent.")
    store.save(previous=before.hex())
    try:
        send(board, target)
        time.sleep(0.3)
        after = read_state(board)
        if after != target:
            raise Stop(f"The keyboard kept {after[:5].hex(' ')} instead.")
        say(f"Is everything all right? Type y and Enter within {CONFIRM_SECONDS} seconds, or "
            "the old state is sent back.")
        if confirm(CONFIRM_SECONDS) != "y":
            raise Stop("Not confirmed.")
    except (Exception, KeyboardInterrupt) as error:
        reason = str(error) or "Interrupted."
        if target == before:
            raise Stop(f"{reason} Nothing was changed, so there is nothing to put back.") from error
        try:
            send(board, before)
            time.sleep(0.3)
            back = read_state(board) == before
        except (OSError, Stop):
            back = False
        raise Stop(reason + (" The old state is back." if back else
                             " THE OLD STATE COULD NOT BE CONFIRMED. Do not try again: unplug the "
                             "keyboard, wait ten seconds, plug it in, and use its own Fn keys.")
                   ) from error
    say("Done.")


def open_board():
    for node, descriptor in find():
        sizes = features(descriptor)
        if sizes:
            why = refuse(sizes)
            if why:
                raise Stop(f"Not a layout we know: {why}. Nothing was sent.")
            return Board(os.open(node, os.O_WRONLY)), hashlib.sha256(descriptor).hexdigest()
    raise Stop("No 258a:002a keyboard with lighting reports was found.")


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=["show", "record", "list", "test", "apply", "restore"])
    parser.add_argument("name", nargs="?", help="for record and apply")
    parser.add_argument("--i-accept-the-risk", action="store_true", dest="accepted")
    parser.add_argument("--store", default=STORE, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if (args.name is not None) != (args.action in ("record", "apply")):
        parser.error("record and apply need a NAME; the others take none")
    if args.name and not NAME.fullmatch(args.name):
        parser.error("use letters, digits, - and _ for the name")
    writes = args.action in ("test", "apply", "restore")
    if writes and not args.accepted:
        parser.error("this writes to the keyboard. Read --help, then add --i-accept-the-risk")
    if os.getuid():
        parser.error("this needs root: run it with sudo")
    if writes and not (sys.stdin.isatty() and sys.stdout.isatty()):
        parser.error("writing needs somebody at a terminal; it cannot run from a script")

    board = None
    try:
        board, board_id = open_board()
        store = Store(args.store, board_id)
        if args.action == "list":
            for name, data in sorted(store.data["states"].items()):
                print(f"{name:20} {explain(bytes.fromhex(data))}")
            print(f"{len(store.data['states'])} recorded; test write "
                  f"{'succeeded' if store.data['tested'] else 'not done'}.")
        elif args.action == "show":
            data = board.steady(LIGHTING)
            print(f"{data.hex(' ')}\n{explain(data)}")
        elif args.action == "record":
            data = read_state(board)
            store.save(states={**store.data["states"], args.name: data.hex()})
            print(f"{args.name}: {data[:5].hex(' ')}  {explain(data)}\nOnly reading was done.")
        elif args.action == "test":
            if len(set(store.data["states"].values())) < 2:
                raise Stop("Record two different states first. If changing the lighting with the "
                           "keyboard's own keys does not change what 'show' says, this report is "
                           "not your lighting, and nothing should be written to it.")
            write(board, store, read_state(board), "the same bytes it already has")
            store.save(tested=True)
        elif args.action == "apply":
            if not store.data["tested"]:
                raise Stop("Run 'test' first: it sends back what the keyboard already has.")
            write(board, store, store.state(args.name), f"the recorded state {args.name}")
        else:
            write(board, store, store.state(None), "the state from before the last write")
    except Stop as stop:
        print(stop)
        return 1
    except OSError as error:
        print(f"The keyboard refused: {error}. Nothing more is sent. If it misbehaves, unplug it, "
              "wait ten seconds and plug it in.")
        return 1
    finally:
        if board:
            os.close(board.fd)
    return 0


if __name__ == "__main__":
    sys.exit(main())
