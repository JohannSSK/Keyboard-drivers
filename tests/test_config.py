import json
import os
import subprocess
import tempfile
import unittest

from common import DEFAULT, REAL_KEYD, controld
from keyboard_control import config, keys


def file(text, name="default.conf"):
    return {"name": name, "text": text, "match": controld.match_kind(text),
            "held": controld.HELD in text}


def profile(main=None, **more):
    return {**config.empty(), "layers": {"main": main or {}}, **more}


class ConfigTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        os.environ["XDG_CONFIG_HOME"] = folder.name

    def check(self, text):
        """Let the real keyd judge, when there is one."""
        self.assertEqual(controld.match_kind(text), "explicit")
        if REAL_KEYD:
            path = os.path.join(os.environ["XDG_CONFIG_HOME"], "x.conf")
            with open(path, "w") as f:
                f.write(text)
            done = subprocess.run([REAL_KEYD, "check", path], capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr + text)

    def test_everything_at_once(self):
        p = profile({"capslock": "overload(nav, esc)", "f13": "@macro sign", "j+k": "esc",
                     "=": "@program editor", "[": "oneshot(shift)", "f14": "toggle(nav)"},
                    settings={"chord_timeout": 80})
        p["layers"]["control+alt"] = {"m": "@macro sign"}
        p["layers"]["nav:C"] = {"h": "left", "f13": "noop"}
        p["layers"]["nav+shift"] = {"h": "C-left"}
        p["macros"]["sign"] = {"steps": [{"key": "C-a"}, {"wait": 2500}, {"key": "a+b"},
                                         {"text": "Esc 100ms C-c (a, b) \\ [x] = \"+\"#!\n"}],
                               "repeat": 80}
        text = config.generate("Test one", p, [file(DEFAULT)])
        self.check(text)
        self.assertIn("capslock = overload(control, esc)", text)      # theirs, first
        self.assertLess(text.index("overload(control, esc)"), text.index("overload(nav, esc)"))
        self.assertIn("1000ms 1000ms 500ms", text)
        self.assertEqual(config.installed_info([file(DEFAULT), file(text, controld.OWN)]),
                         ("Test one", False))
        changed = file(DEFAULT + "\nx = y\n")
        self.assertEqual(config.installed_info([changed, file(text, controld.OWN)]),
                         ("Test one", True))

    def test_every_key_can_be_mapped_both_ways(self):
        names = [n for c, n in keys.SAFE.items() if keys.from_evdev(c)]
        self.assertGreater(len(names), 230)
        # keyd refuses a bare modifier as an action; the editor offers layers for that
        targets = [n for n in names if n not in keys.MODIFIERS]
        self.check(config.generate("x", profile({n: targets[i % len(targets)]
                                                 for i, n in enumerate(names)})))

    def test_every_typeable_character(self):
        chars = "".join(map(chr, range(32, 127))) + "\t\n"
        p = profile({"a": "@macro m"}, macros={"m": {"steps": [{"text": chars}]}})
        self.check(config.generate("x", p))
        with self.assertRaisesRegex(ValueError, "US"):
            config.macro_text({"steps": [{"text": "γ"}]})

    def test_bad_profiles(self):
        bad = [profile({"a": "b\n[ids]\n*"}), profile({"a\nb": "c"}), profile({"a": "command(id)"}),
               profile({"a": "layer(gone)"}), profile({"a": "@macro gone"}),
               profile({"a": "@program x;y"}), profile({"a": ""}),
               {**profile(), "layers": {"main": {}, "Bad": {}}}, {**profile(), "layers": {}},
               {**profile(), "layers": {"main": {}, "a+b": {}}},
               profile(settings={"x\n": 1}), profile(macros={"m": {"steps": []}}),
               profile(macros={"m": {"steps": [{"text": "x" * 251}]}})]
        for p in bad:
            with self.assertRaises(ValueError, msg=p):
                config.generate("x", p)
        with self.assertRaises(ValueError):
            config.save("../x", config.empty())

    def test_save_load(self):
        p = profile({"a": "@macro m"}, macros={"m": {"steps": [{"text": "hi"}]}})
        config.save("My keys", p)
        self.assertEqual(config.names(), ["My keys"])
        self.assertEqual(config.load("My keys"), p)
        path = config.base() / "profiles/My keys.json"
        for text in ("[]", '{"version": 1, "layers": 3}', '{"version":1,"macros":{"m":{}}}'):
            path.write_text(text)
            with self.assertRaises(ValueError):
                config.load("My keys")

    def test_which_file_applies(self):
        wild, mine = file(DEFAULT), file("[ids]\n258a:002a\n[main]\na=b\n", "z.conf")
        other = file("[ids]\n*\n-258a:002a\n", "o.conf")
        prefix = file("[ids]\nk:258a:002a:abcd1234\n", "p.conf")
        self.assertEqual([f["match"] for f in (wild, mine, other, prefix)],
                         ["wildcard", "explicit", "", "explicit"])
        self.assertIs(config.governing([wild, mine]), mine)
        self.assertIs(config.governing([other, wild]), wild)
        self.assertIsNone(config.governing([other]))
        held = file(controld.hold_ids(mine["text"]), "z.conf")
        self.assertEqual(held["match"], "")
        self.assertIs(config.governing([wild, held]), held)
        self.assertEqual(controld.release_ids(held["text"]), mine["text"])

    def test_scroll_lock_media_layer(self):
        """The user's own file: hold or tap Scroll Lock, and media keys on F1-F12."""
        path = os.path.join(os.path.dirname(__file__), "data/scrolllock-media.conf")
        with open(path) as f:
            own = file(f.read())
        self.assertEqual(own["match"], "wildcard")
        text = config.generate("x", profile({"f13": "C-t"}), [own])
        self.check(text)
        body = own["text"][own["text"].index("[main]"):].strip()
        self.assertIn(body, text)                     # word for word
        self.assertEqual(config.replaced(profile({"f13": "C-t"}), [own]), [])

        more = profile({"f13": "toggle(media)", "scrolllock": "esc"})
        more["layers"]["media"] = {"escape": "toggle(media)", "f4": "micmute"}
        self.check(config.generate("x", more, [own]))
        self.assertEqual(config.replaced(more, [own]), ["Scroll Lock", "F4 on layer media"])
        config.save("more", more)                     # saved without seeing the other file
        self.assertEqual(config.load("more"), more)
        with self.assertRaisesRegex(ValueError, "'media', which does not exist"):
            config.generate("x", profile({"f13": "toggle(media)"}, carry_over=False), [own])
        web = {**config.empty(), "layers": {"main": {}, "media": {"a": "b"}}}
        self.assertNotIn("window rule", config.generate("x", profile(), [own], [web]))

    def test_reading_a_foreign_file(self):
        text = "[ids]\n*\n[main]\n= = a\n#x = y\nj+k = esc\nescape = b\ninclude z\nodd\n" \
               "[nav:C]\na = b\n[global]\nx = 1\n[]\n"
        self.assertEqual(config.own_keys(text), {"main": {"equal", "j+k", "esc", "odd"},
                                                 "nav": {"a"}})
        self.assertEqual(config.replaced(profile({"k+j": "x"}), [file(text)]), ["K + J"])

    def test_window_rules(self):
        browser = profile({"f13": "C-t", ".": "a"})
        browser["layers"]["web"] = {"h": "left"}
        text = config.generate("x", profile({"f13": "b"}), linked=[browser])
        self.check(text)
        self.assertIn("[web]", text)
        self.assertEqual(config.overlay(browser), ["main.f13 = C-t", "main.dot = a", "web.h = left"])

    def test_recording(self):
        r = config.Recorder()
        for name, pressed, at in (("leftcontrol", 1, 0), ("a", 1, .1), ("a", 0, .15),
                                  ("leftcontrol", 0, .2), ("rightshift", 1, .5), ("b", 1, .604),
                                  ("rightshift", 0, .7), ("b", 0, .8), ("leftmeta", 1, 1.6),
                                  ("leftmeta", 0, 1.61)):
            r.feed(name, pressed, at)
        self.assertEqual(r.steps, [{"key": "C-a"}, {"wait": 500}, {"key": "S-b"},
                                   {"wait": 1010}, {"key": "leftmeta"}])
        self.check(config.generate("x", profile({"a": "@macro m"}, macros={"m": {"steps": r.steps}})))

    def test_words(self):
        for action, words in (("C-S-t", "Ctrl + Shift + T"), ("layer(nav)", "Layer nav while held"),
                              ("overload(nav, esc)", "Tap: Esc. Hold: layer nav"),
                              ("@macro x", "Macro: x"), ("lettermod(a, b, 1, 2)",) * 2):
            self.assertEqual(config.describe(action), words)
        self.assertEqual(config.describe_key("control+alt", "m"), "Ctrl + Alt + M")

    def test_apps_file(self):
        config.save_apps({"programs": {"ed": "foot"}, "rules": [{"window": "x", "profile": "y"}]})
        self.assertEqual(config.load_apps()["programs"], {"ed": "foot"})
        (config.base() / "apps.json").write_text(json.dumps({"programs": {"a b": "x"}, "rules": 3}))
        self.assertEqual(config.load_apps(), {"programs": {}, "rules": []})


if __name__ == "__main__":
    unittest.main()
