"""The lighting tool against a pretend keyboard: when it writes, what, and what it undoes."""
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from common import ROOT, controld

sys.path.insert(0, str(ROOT / "tools"))
import probe_feature                                      # noqa: E402
import set_lighting                                       # noqa: E402

NOW = bytes([10, 9, 7, 0, 2]) + bytes(37)                 # what the user's keyboard reported
OTHER = bytes([10, 1, 10, 2, 5]) + bytes(37)


class Fake(probe_feature.Board):
    """Answers the real ioctl numbers."""

    def __init__(self, state=NOW):
        super().__init__(-1)
        self.state, self.sent, self.broken = state, [], False

    def ioctl(self, _fd, number, data):
        if number == 7:
            data[:] = self.state
        else:
            assert number == 6
            self.sent.append(bytes(data))
            if not self.broken:
                self.state = bytes(data)


class LightingTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder, self.board, self.said = folder.name, Fake(), []
        self.store = set_lighting.Store(folder.name, "board")
        for module in (probe_feature, set_lighting):
            patch = mock.patch.object(module, "ioctl", self.board.ioctl)
            patch.start()
            self.addCleanup(patch.stop)
        patch = mock.patch("time.sleep")
        patch.start()
        self.addCleanup(patch.stop)

    def write(self, target, typed="WRITE", fine="y"):
        set_lighting.write(self.board, self.store, target, "x", ask=lambda _q: typed,
                           confirm=lambda _s: fine, say=self.said.append)

    def test_confirmed(self):
        self.write(OTHER)
        self.assertEqual(self.board.sent, [OTHER])
        self.assertEqual(set_lighting.Store(self.folder, "board").state(None), NOW)

    def test_nothing_is_sent_without_the_word(self):
        for typed in ("", "y", "write"):
            with self.assertRaises(set_lighting.Stop):
                self.write(OTHER, typed)
        self.assertEqual(self.board.sent, [])

    def test_undone_without_an_answer(self):
        for fine in (None, "", "n"):
            with self.assertRaisesRegex(set_lighting.Stop, "old state is back"):
                self.write(OTHER, fine=fine)
        self.assertEqual(self.board.state, NOW)

    def test_undone_when_it_reads_back_differently(self):
        self.board.broken = True
        with self.assertRaisesRegex(set_lighting.Stop, "instead"):
            self.write(OTHER)
        self.assertEqual(self.board.sent, [OTHER, NOW])

    def test_the_test_write_is_never_repeated(self):
        with self.assertRaisesRegex(set_lighting.Stop, "nothing to put back"):
            self.write(NOW, fine=None)
        self.assertEqual(self.board.sent, [NOW])

    def test_only_plausible_reports_can_be_sent(self):
        for bad in (b"", NOW[:-1], bytes([5]) + NOW[1:], bytes([9]) + NOW[1:], NOW[:-1] + b"\1",
                    bytes([10, 9, 7, 0, 6]) + bytes(37), bytes([10, 0x75]) + bytes(40)):
            with self.assertRaises(set_lighting.Stop):
                set_lighting.send(self.board, bad)
        self.assertEqual(self.board.sent, [])

    def test_states_of_another_board_are_refused(self):
        self.store.save(states={"a": OTHER.hex(), "bad": "05"})
        with self.assertRaisesRegex(set_lighting.Stop, "different keyboard"):
            set_lighting.Store(self.folder, "someone else")
        for name in ("bad", "gone"):
            with self.assertRaises(set_lighting.Stop):
                self.store.state(name)

    def test_the_command_line_gate(self):
        tool = str(ROOT / "tools/set_lighting.py")
        for args, words in ((["apply", "x"], "i-accept"), (["test"], "i-accept"), (["apply"], "NAME"),
                            (["show"], "root"), (["record", "../x"], "letters")):
            if args == ["show"] and not os.getuid():
                continue
            done = subprocess.run([sys.executable, tool, *args], capture_output=True, text=True)
            self.assertEqual(done.returncode, 2)
            self.assertIn(words, done.stderr)

    def test_no_other_code_writes_reports(self):
        """SET_FEATURE is request 6. Only send() may use it."""
        for path in [ROOT / "daemon/keyboard-controld", ROOT / "tools/probe_feature.py",
                     *(ROOT / "gui").rglob("*.py")]:
            text = path.read_text()
            self.assertNotIn("0x06,", text, path)
            self.assertNotIn("| 6", text, path)
        self.assertEqual((ROOT / "tools/set_lighting.py").read_text().count("0x06,"), 1)

    def test_descriptor(self):
        nine, ten = "8509150026ff000900750896f801b102", "850a150026ff00090075089529b102"
        self.assertEqual(controld.features(bytes.fromhex(nine + ten)), {9: 504, 10: 41})
        self.assertIsNone(probe_feature.refuse({5: 5, 9: 504, 10: 41, 11: 126, 12: 1920}))
        for other in ({}, {10: 41}, {9: 504, 10: 40}, {5: 5, 6: 1031}):
            self.assertIsNotNone(probe_feature.refuse(other))


if __name__ == "__main__":
    unittest.main()
