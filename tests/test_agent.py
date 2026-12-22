import os
import tempfile
import time
import unittest

from common import Client, Running, World
from keyboard_control import agent, config


class AgentTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        os.environ["XDG_CONFIG_HOME"] = folder.name + "/config"
        self.world = World(folder.name)
        self.running = Running(self.world)
        self.addCleanup(self.running.close)
        self.window = "foot"
        self.agent = agent.Agent(self.world.socket, lambda: self.window)
        self.agent.log = lambda text: None
        self.addCleanup(self.agent.drop)
        self.out = folder.name + "/ran"

    def spin(self, until, seconds=5):
        end = time.time() + seconds
        while not until():
            self.assertLess(time.time(), end, self.world.calls())
            self.agent.tick(.02)

    def binds(self):
        return [c for c in self.world.calls() if c.startswith("bind")]

    def test_opens_programs(self):
        config.save_apps({"programs": {"note": f"echo $HOME > {self.out}"}, "rules": []})
        self.spin(lambda: self.agent.sock)
        self.agent.handle({"event": "launch", "name": "gone"})
        self.running.helper.broadcast({"event": "launch", "name": "note"})
        self.spin(lambda: os.path.exists(self.out) and os.path.getsize(self.out))

    def test_follows_windows(self):
        config.save("web", {**config.empty(), "layers": {"main": {"f13": "C-t"}}})
        config.save_apps({"programs": {}, "rules": [{"window": "FireFox", "profile": "web"},
                                                    {"window": "gone", "profile": "missing"}]})
        self.spin(lambda: self.agent.sock)
        self.window = "firefox-esr"
        self.spin(lambda: self.binds() == ["bind reset main.f13 = C-t"])
        self.window = "keyboard-control"
        self.agent.poll_at = 0
        self.agent.tick()
        self.assertEqual(len(self.binds()), 1)        # our own window changes nothing
        client = Client(self.world.socket)
        self.addCleanup(client.close)
        self.window = "firefox"
        self.assertTrue(client.ask("keyd", action="restart")["ok"])
        self.spin(lambda: len(self.binds()) == 2)     # a restart forgets them, so again
        self.window = "gone"
        self.spin(lambda: self.binds()[-1] == "bind reset")

    def test_no_rules_no_binds(self):
        self.spin(lambda: self.agent.sock)
        for _ in range(5):
            self.agent.poll_at = 0
            self.agent.tick(.01)
        self.assertEqual(self.binds(), [])


if __name__ == "__main__":
    unittest.main()
