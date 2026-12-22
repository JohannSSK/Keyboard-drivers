import json
import os
import tempfile
import time
import unittest

from common import DEFAULT, Client, Running, World, controld
from keyboard_control import config

OWN = "keyboard-control.conf"


def text(body="[main]\na = b\n", carried=""):
    return f"{config.HEADER}\n[ids]\nk:258a:002a\n\n{carried}\n{body}"


class HelperTest(unittest.TestCase):
    default = DEFAULT

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.world = World(folder.name, self.default)
        self.run = None
        self.start()

    def start(self):
        self.running = Running(self.world)
        self.client = Client(self.world.socket)
        self.addCleanup(self.running.close)
        self.addCleanup(self.client.close)

    def file(self, name):
        path = self.world.etc / name
        return path.read_text() if path.exists() else None

    def ask(self, do, **args):
        reply = self.client.ask(do, **args)
        self.assertTrue(reply["ok"], reply)
        return reply

    def refused(self, do, **args):
        reply = self.client.ask(do, **args)
        self.assertFalse(reply["ok"], reply)
        return reply["error"]

    def reconnect(self):
        self.client.close()
        self.client = Client(self.world.socket)
        self.addCleanup(self.client.close)

    def end_trial_now(self):
        self.running.helper.deadline = 1


class Basics(HelperTest):
    def test_looking_changes_nothing(self):
        before = sorted(os.listdir(self.world.etc))
        status = self.ask("status")
        self.assertEqual(sorted(os.listdir(self.world.etc)), before)
        self.assertEqual(self.file("default.conf"), DEFAULT)
        self.assertEqual([d["kind"] for d in status["devices"]],
                         ["keyboard", "extra", "extra", "extra", "mouse", "hidraw", "hidraw"])
        self.assertEqual(status["devices"][0]["name"], "SINO WEALTH Gaming KB ")
        self.assertEqual(status["devices"][-1]["name"], "interface 1")
        self.assertEqual(status["leds"], {"numlock": True, "capslock": False, "scrolllock": False})
        self.assertEqual(status["files"][0]["match"], "wildcard")
        self.assertTrue(status["keyd"]["active"])

    def test_socket_is_private(self):
        self.assertEqual(os.stat(self.world.socket).st_mode & 0o777, 0o600)

    def test_garbage(self):
        for line in (b"nonsense", b"[]", b"3", b'{"do": 4}', b'{"do":"apply"}', b"\xff\xfe",
                     b'{"do":"apply","text":7}', b'{"do":"restore","name":"../../x"}',
                     b'{"do":"bind","set":["-x"]}', b'{"do":"watch_"}'):
            self.client.sock.sendall(line + b"\n")
            self.assertFalse(json.loads(self.client.file.readline())["ok"], line)
        self.ask("status")

    def test_only_root_can_launch(self):
        if os.getuid():
            self.assertIn("Only keyd", self.refused("launch", name="x"))
            self.running.helper.peers[next(iter(self.running.helper.peers))].uid = 0
        self.ask("launch", name="editor")
        self.assertEqual(self.client.event("launch")["name"], "editor")
        self.refused("launch", name="a b")

    def test_mouse_switch_survives_replug(self):
        flag = self.world.dir / "sys/class/input/input31/inhibited"
        self.ask("mouse", off=True)
        self.assertEqual(flag.read_text(), "1")
        flag.write_text("0\n")
        time.sleep(.3)
        self.assertEqual(flag.read_text(), "1")
        self.assertEqual((self.world.dir / "sys/class/input/input27/inhibited").read_text(), "0\n")
        self.running.close()
        self.assertEqual(flag.read_text(), "0")       # released when the helper stops


class Trials(HelperTest):
    def test_kept(self):
        reply = self.ask("apply", text=text())
        self.assertEqual(reply["trial"], 20)
        self.assertEqual(self.file(OWN), text())
        self.assertIn("reload", self.world.calls())
        self.ask("keep")
        self.end_trial_now()
        self.ask("status")
        self.assertEqual(self.file(OWN), text())
        self.assertEqual(self.file("default.conf"), DEFAULT)

    def test_undone_when_nobody_answers(self):
        self.ask("apply", text=text())
        self.client.events.clear()
        self.end_trial_now()
        self.assertEqual(self.client.event("trial")["result"], "reverted")
        self.assertIsNone(self.file(OWN))
        self.assertIn("nothing on trial", self.refused("keep"))

    def test_undone_when_the_app_dies(self):
        self.ask("apply", text=text())
        self.client.close()
        self.end_trial_now()
        time.sleep(.5)
        self.reconnect()
        self.ask("status")
        self.assertIsNone(self.file(OWN))

    def test_undone_after_a_crash(self):
        self.ask("apply", text=text())
        self.running.helper.close = lambda: None      # killed: no clean-up
        self.running.close()
        self.assertIsNotNone(self.file(OWN))
        self.start()
        self.assertIsNone(self.file(OWN))

    def test_undone_when_the_helper_is_stopped(self):
        self.ask("apply", text=text())
        self.running.close()
        self.assertIsNone(self.file(OWN))

    def test_second_trial_returns_to_the_kept_files(self):
        self.ask("apply", text=text("[main]\na = 1\n"))
        self.ask("keep")
        self.ask("apply", text=text("[main]\na = 2\n"))
        self.ask("apply", text=text("[main]\na = 3\n"))
        self.ask("revert")
        self.assertEqual(self.file(OWN), text("[main]\na = 1\n"))

    def test_known_configuration_needs_no_trial(self):
        for n in "12":
            self.ask("apply", text=text(f"[main]\na = {n}\n"))
            self.ask("keep")
        self.assertEqual(self.ask("apply", text=text("[main]\na = 1\n"))["trial"], 0)
        self.assertIsNone(self.running.helper.deadline)
        self.assertEqual(self.file(OWN), text("[main]\na = 1\n"))

    def test_panic_keys_leave_keyd_stopped(self):
        self.ask("apply", text=text())
        (self.world.dir / "active").unlink()
        self.client.events.clear()
        self.end_trial_now()
        self.client.event("trial")
        self.assertFalse(self.ask("status")["keyd"]["active"])
        self.assertIsNone(self.file(OWN))
        self.assertNotIn("systemctl start keyd.service", self.world.calls())

    def test_failed_reload_undoes_everything(self):
        (self.world.dir / "reload-fails").touch()
        self.assertIn("previous configuration is back", self.refused("apply", text=text()))
        self.assertIsNone(self.file(OWN))
        self.assertEqual(self.file("default.conf"), DEFAULT)

    def test_rejected_text_is_never_written(self):
        self.assertIn("rejected", self.refused("apply", text=text("[main]\nBROKEN = b\n")))
        self.assertEqual(os.listdir(self.world.etc), ["default.conf"])


class Commands(HelperTest):
    def test_no_root_commands(self):
        for bad in ("a = command(id)", "a = overload(control, command(id))",
                    "a = command  (id)", "include evil", "  include evil",
                    f"a = command({controld.SELF} launch x; id)",
                    f"a = command({controld.SELF} launch x) # command(id)"):
            self.refused("apply", text=text(f"[main]\n{bad}\n"))
        self.refused("bind", set=["a = command(id)"])
        self.assertEqual(os.listdir(self.world.etc), ["default.conf"])

    def test_launcher_and_existing_commands(self):
        self.ask("apply", text=text(f"[main]\na = command({controld.SELF} launch editor)\n",
                                    "[main]\nf1 = command(echo hi)\n"))

    def test_bind(self):
        self.ask("bind", set=["main.a = b"])
        self.assertIn("bind reset main.a = b", self.world.calls())
        count = self.world.calls().count("bind reset")
        self.reconnect()
        self.ask("status")
        self.assertEqual(self.world.calls().count("bind reset"), count + 1)


class Claimed(HelperTest):
    default = "[ids]\n258a:002a\r\n046d:c077\n# note\n[main]\na = b\n"

    def test_id_is_lent_and_given_back(self):
        before = (self.world.etc / "default.conf").read_bytes()
        self.assertEqual(self.ask("status")["files"][0]["match"], "explicit")
        self.ask("apply", text=text())
        self.assertIn("#keyboard-control# 258a:002a", self.file("default.conf"))
        self.assertIn("\n046d:c077", self.file("default.conf"))
        self.ask("keep")
        self.ask("reset")
        self.assertEqual((self.world.etc / "default.conf").read_bytes(), before)
        self.assertIsNone(self.file(OWN))

    def test_link_is_left_alone(self):
        path = self.world.etc / "default.conf"
        target = self.world.dir / "dotfiles.conf"
        path.rename(target)
        path.symlink_to(target)
        self.assertIn("is a link", self.refused("apply", text=text()))
        self.assertTrue(path.is_symlink())
        self.assertIsNone(self.file(OWN))


class Backups(HelperTest):
    def test_first_backup_is_the_original_and_stays(self):
        for n in range(controld.KEEP_BACKUPS + 5):
            self.running.helper.files.backup("apply")
        names = self.ask("status")["backups"]
        self.assertEqual(len(names), controld.KEEP_BACKUPS + 1)
        self.assertTrue(names[-1].endswith("-original"))
        self.assertEqual(self.ask("backup_text", name=names[-1])["files"],
                         {"default.conf": DEFAULT})

    def test_restore(self):
        self.ask("apply", text=text())
        self.ask("keep")
        original = self.ask("status")["backups"][-1]
        (self.world.etc / "default.conf").write_text("[ids]\n*\n")
        self.ask("restore", name=original)
        self.assertEqual(self.file("default.conf"), DEFAULT)
        self.assertIsNone(self.file(OWN))
        newest = self.ask("status")["backups"][0]
        self.assertEqual(self.ask("backup_text", name=newest)["files"]["default.conf"],
                         "[ids]\n*\n")

    def test_permissions_survive(self):
        path = self.world.etc / "default.conf"
        path.chmod(0o600)
        original = self.running.helper.files.backup("apply")
        path.write_text("x")
        self.ask("restore", name=original)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)


if __name__ == "__main__":
    unittest.main()
