"""Profiles as JSON, and the keyd file made from them. No Qt, no root."""
import hashlib
import json
import os
import re
from pathlib import Path

from . import keys

HEADER = "# Written by Keyboard Control"      # the helper refuses files without it
LAUNCHER = "/usr/local/bin/keyboard-controld launch"
IDS = "k:258a:002a"             # keyd also takes the mouse node with this; it still works
NAME = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9 _-]{0,39}")
WORD = re.compile(r"[A-Za-z0-9_-]{1,40}")     # macros and programs
LAYER = re.compile(r"[a-z][a-z0-9_]{0,30}")
BUILTIN = ("control", "shift", "alt", "altgr", "meta")
SETTINGS = {
    "chord_timeout": (50, "Time to press a combination of keys together (ms)"),
    "oneshot_timeout": (0, "Forget a one-time layer after (ms, 0 = never)"),
    "overload_tap_timeout": (0, "Longest press that still counts as a tap (ms, 0 = any)"),
}

MEDIA = [("Play / pause", "playpause"), ("Next track", "nextsong"),
         ("Previous track", "previoussong"), ("Stop", "stopcd"), ("Mute", "mute"),
         ("Volume up", "volumeup"), ("Volume down", "volumedown"),
         ("Mute microphone", "micmute"), ("Brightness up", "brightnessup"),
         ("Brightness down", "brightnessdown"), ("Calculator", "calc"),
         ("Print screen", "sysrq"), ("Nothing (switch the key off)", "noop")]
MACRO_PRESETS = {
    "Copy": [{"key": "C-c"}],
    "Paste": [{"key": "C-v"}],
    "Copy the whole line": [{"key": "home"}, {"key": "S-end"}, {"key": "C-c"}],
    "New browser tab": [{"key": "C-t"}],
    "Reopen closed tab": [{"key": "C-S-t"}],
    "Volume up a lot": [{"key": "volumeup"}] * 5,
    "Volume down a lot": [{"key": "volumedown"}] * 5,
}


def base():
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "keyboard-control"


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    tmp.replace(path)


# -- profiles ----------------------------------------------------------------
def empty():
    return {"version": 1, "carry_over": True, "settings": {}, "layers": {"main": {}},
            "macros": {}}


def _path(name):
    if not NAME.fullmatch(name):
        raise ValueError("Use up to 40 letters, digits, spaces, - or _.")
    return base() / "profiles" / f"{name}.json"


def names():
    return sorted(p.stem for p in (base() / "profiles").glob("*.json") if NAME.fullmatch(p.stem))


def save(name, profile):
    validate(profile)
    write_json(_path(name), profile)


def load(name):
    data = json.loads(_path(name).read_text())
    if not isinstance(data, dict) or data.get("version") != 1:
        raise ValueError("Not a Keyboard Control profile.")
    profile = {**empty(), **data}
    try:
        validate(profile)
    except (AttributeError, TypeError, KeyError) as error:
        raise ValueError(f"The profile {name!r} is damaged: {error}") from error
    return profile


def delete(name):
    _path(name).unlink(missing_ok=True)


# -- actions -----------------------------------------------------------------
# An action is a string: a keyd expression, or "@macro NAME" / "@program NAME".
def macro_text(macro):
    """The keyd expression for a macro. Everything is spelled as key names, so
    text such as "esc" is typed as three letters, not as the Escape key."""
    words = []
    for step in macro["steps"]:
        if "key" in step:
            parts = step["key"].split("+")
            for part in parts:
                keys.split_combo(part)
            if len(parts) > 1 and any(keys.split_combo(p)[0] for p in parts):
                raise ValueError(f"{step['key']!r}: use either a+b or C-a, not both.")
            words.append(step["key"])
        elif "wait" in step:
            left = int(step["wait"])
            if not 0 < left <= 60000:
                raise ValueError("A pause must be between 1 and 60000 ms.")
            while left:                       # keyd stores at most 1023 ms per pause
                words.append(f"{min(left, 1000)}ms")
                left -= min(left, 1000)
        else:
            words += [keys.type_char(c) for c in step["text"]]
    if not words:
        raise ValueError("The macro is empty.")
    text = f"macro({' '.join(words)})"
    if len(words) > 250 or len(text) > 1000:
        raise ValueError("The macro is too long for keyd (about 250 keys).")
    repeat = int(macro.get("repeat") or 0)
    return f"macro2(400, {min(max(repeat, 10), 5000)}, {text})" if repeat else text


def expand(action, macros):
    if action.startswith("@macro "):
        name = action[7:]
        if name not in macros:
            raise ValueError(f"The macro {name!r} does not exist.")
        return macro_text(macros[name])
    if action.startswith("@program "):
        name = action[9:]
        if not WORD.fullmatch(name):
            raise ValueError(f"Bad program name {name!r}.")
        return f"command({LAUNCHER} {name})"
    return action


def describe(action):
    """What an action does, in words."""
    if action.startswith("@macro "):
        return f"Macro: {action[7:]}"
    if action.startswith("@program "):
        return f"Open: {action[9:]}"
    try:
        return keys.combo_label(action)
    except ValueError:
        pass
    for pattern, text in ((r"layer\((\w+)\)", "Layer {} while held"),
                          (r"oneshot\((\w+)\)", "Layer {} for the next key"),
                          (r"toggle\((\w+)\)", "Layer {} on / off")):
        match = re.fullmatch(pattern, action)
        if match:
            return text.format(match[1])
    match = re.fullmatch(r"overload\((\w+), ([^(),]+)\)", action)
    if match:
        try:
            return f"Tap: {keys.combo_label(match[2])}. Hold: layer {match[1]}"
        except ValueError:
            pass
    return action


def describe_key(layer, key):
    parts = layer.split("+") if layer != "main" else []
    words = {v: keys.MOD_WORDS[k] for k, v in keys.MOD_LAYERS.items()}
    held = [words[p] for p in parts if p in words]
    return " + ".join(held + [keys.label(k) for k in key.split("+")])


def split_layer(header):
    """'nav:C' -> 'nav'. The part after the colon is held while the layer is."""
    return header.partition(":")[0]


def validate(profile, carried=None):
    """Refuse anything that could break out of its line in the generated file.
    `carried` are the layers of the user's own file. Without it, a layer that is
    missing here is let through: it may be in that file."""
    layers = profile["layers"]
    if "main" not in layers:
        raise ValueError("The profile has no main layer.")
    known = {split_layer(h) for h in layers} | set(BUILTIN) | set(carried or ())
    if len(known) > 28:
        raise ValueError("keyd allows about 30 layers.")
    for header, mapping in layers.items():
        name, _, mods = header.partition(":")
        if not re.fullmatch(r"([CMASG](-[CMASG])*)?", mods):
            raise ValueError(f"Bad layer {header!r}.")
        for part in name.split("+"):
            if not LAYER.fullmatch(part):
                raise ValueError(f"Bad layer name {header!r}: use small letters, digits and _.")
            if carried is not None and "+" in name and part not in known:
                raise ValueError(f"The layer {header!r} needs {part!r}, which does not exist.")
        for key, action in mapping.items():
            for part in key.split("+"):
                if part not in keys.NAME_TO_CODE:
                    raise ValueError(f"{part!r} is not a key keyd knows.")
            if not isinstance(action, str) or not action.strip() or not action.isprintable():
                raise ValueError(f"The action for {key!r} is empty or has odd characters.")
            text = expand(action, profile["macros"])
            if re.search(r"command\s*\(", action):
                raise ValueError("keyd runs command() as root. Use \"Open a program\" instead.")
            for used in re.findall(r"\b(?:layer|oneshot|toggle|overload|lettermod)\((\w+)", text):
                if carried is not None and used not in known:
                    raise ValueError(f"{describe_key(name, key)} uses the layer {used!r}, "
                                     "which does not exist.")
    for name, macro in profile["macros"].items():
        if not WORD.fullmatch(name):
            raise ValueError("Macro names can use letters, digits, - and _.")
        macro_text(macro)
    for name, value in profile["settings"].items():
        if name not in SETTINGS or not isinstance(value, int) or not 0 <= value <= 5000:
            raise ValueError(f"Bad setting {name!r}.")


# -- the keyd file -----------------------------------------------------------
def without_ids(text):
    out, inside = [], False
    for line in text.splitlines():
        bare = line.strip()
        if bare.startswith("[") and bare.endswith("]"):
            inside = bare == "[ids]"
        if not inside:
            out.append(line)
    return "\n".join(out).strip("\n")


def own_keys(text):
    """{layer: {key names}} of a keyd file, to see what a profile would replace.
    Lines we do not understand are skipped; keyd itself judges the file."""
    found, layer = {}, None
    for line in without_ids(text).splitlines():
        line = line.strip()
        if line.startswith("[") and line.endswith("]") and len(line) > 2:
            layer = split_layer(line[1:-1])
            if layer not in ("global", "aliases"):
                found.setdefault(layer, set())
        elif line and not line.startswith(("#", "include ")) and layer in found:
            # keyd splits at the first '=' that is not the first character
            found[layer].add(_plain(line[:line.find("=", 1)] if "=" in line[1:] else line))
    return found


def _plain(key):
    """One spelling per key, so 'escape' and 'esc' are the same."""
    parts = key.strip().split("+") if len(key.strip()) > 1 else [key.strip()]
    return "+".join(sorted(keys.SAFE.get(keys.NAME_TO_CODE.get(p), p) for p in parts))


def carried_layers(profile, files):
    """Layers the profile can use because the user's own file has them."""
    source = governing(files) if profile["carry_over"] else None
    return set(own_keys(source["text"])) - {"main"} if source else set()


def replaced(profile, files):
    """Keys the user's own file maps and this profile maps differently, in words."""
    source = governing(files) if profile["carry_over"] else None
    theirs = own_keys(source["text"]) if source else {}
    return [describe_key(split_layer(h), key) + ("" if split_layer(h) == "main" else
                                                 f" on layer {split_layer(h)}")
            for h, mapping in profile["layers"].items() for key in mapping
            if _plain(key) in theirs.get(split_layer(h), ())]


def governing(files):
    """The user's own file that keyd would use for this keyboard, or None.
    files: the helper's list of {name, text, match, held}."""
    others = [f for f in files if f["name"] != "keyboard-control.conf"
              and f["name"].endswith(".conf")]
    for test in (lambda f: f["match"] == "explicit" or f["held"],
                 lambda f: f["match"] == "wildcard"):
        for file in others:
            if test(file):
                return file
    return None


def fingerprint(text):
    return hashlib.sha256(without_ids(text).encode("utf-8", "replace")).hexdigest()[:16]


def _sections(layers):
    # keyd wants the parts of a combined layer before the combination
    return sorted(layers, key=lambda h: (h != "main", split_layer(h).count("+")))


def generate(name, profile, files=(), linked=()):
    """The text of keyboard-control.conf. `linked` are the profiles that window
    rules use: layers only they have must exist before keyd can fill them."""
    if not NAME.fullmatch(name):
        raise ValueError("Bad profile name.")
    validate(profile, carried_layers(profile, files))
    source = governing(files) if profile["carry_over"] else None
    out = [HEADER + ". Edit it there: changes made here are lost.", f"# profile: {name}"]
    if source:
        out.append(f"# carried over: {source['name']} {fingerprint(source['text'])}")
    out += ["", "[ids]", IDS, ""]
    if source:
        text = without_ids(source["text"])
        if text:
            out += [f"# ---- from {source['name']}", text, "", f"# ---- from the profile {name}", ""]
    if profile["settings"]:
        out += ["[global]", *(f"{k} = {v}" for k, v in sorted(profile["settings"].items())), ""]
    for header in _sections(profile["layers"]):
        out.append(f"[{header}]")
        for key, action in profile["layers"][header].items():
            code = "+".join(keys.SAFE[keys.NAME_TO_CODE[k]] for k in key.split("+"))
            out.append(f"{code} = {expand(action, profile['macros'])}")
        out.append("")
    present = {split_layer(h) for h in profile["layers"]} | set(BUILTIN) | \
        carried_layers(profile, files)
    for other in linked:
        for header in _sections(other["layers"]):
            if split_layer(header) not in present:
                present.add(split_layer(header))
                out += ["# filled in by a window rule", f"[{header}]", ""]
    return "\n".join(out)


def overlay(profile):
    """The same mappings as 'keyd bind' expressions, for one window."""
    out = []
    for header in _sections(profile["layers"]):
        for key, action in profile["layers"][header].items():
            code = "+".join(keys.SAFE[keys.NAME_TO_CODE[k]] for k in key.split("+"))
            line = f"{split_layer(header)}.{code} = {expand(action, profile['macros'])}"
            if len(line) >= 500:
                raise ValueError(f"The macro on {describe_key(split_layer(header), key)} is too "
                                 "long for a window rule (about 100 keys).")
            out.append(line)
    return out


def installed_info(files):
    """(profile name or '', True if the user's own file changed since)."""
    own = next((f for f in files if f["name"] == "keyboard-control.conf"), None)
    if not own:
        return "", False
    name = re.search(r"^# profile: (.+)$", own["text"], re.M)
    carried = re.search(r"^# carried over: \S+ (\w+)$", own["text"], re.M)
    source = governing(files)
    stale = bool(carried and (not source or fingerprint(source["text"]) != carried[1]))
    return name[1] if name else "?", stale


# -- programs and window rules, used by the agent ------------------------------
def load_apps():
    try:
        data = json.loads((base() / "apps.json").read_text())
    except (OSError, ValueError):
        data = {}
    data = data if isinstance(data, dict) else {}
    programs, rules = data.get("programs"), data.get("rules")
    return {
        "programs": {k: v for k, v in (programs if isinstance(programs, dict) else {}).items()
                     if WORD.fullmatch(k) and isinstance(v, str) and v.strip()},
        "rules": [{"window": r["window"], "profile": r["profile"]}
                  for r in (rules if isinstance(rules, list) else [])
                  if isinstance(r, dict) and isinstance(r.get("window"), str) and r["window"]
                  and isinstance(r.get("profile"), str)]}


def save_apps(apps):
    write_json(base() / "apps.json", apps)


# -- recording -----------------------------------------------------------------
class Recorder:
    """Turns key presses into macro steps. Feed it (keyd name, pressed, seconds)."""

    def __init__(self, delays=True):
        self.delays = delays
        self.steps, self.held = [], []
        self.last = None
        self.lone = None                  # a modifier pressed with nothing after it

    def _add(self, combo, when):
        if self.delays and self.last is not None:
            wait = round((when - self.last) * 100) * 10
            if wait >= 30:
                self.steps.append({"wait": min(wait, 60000)})
        self.steps.append({"key": combo})
        self.last = when

    def feed(self, name, pressed, when):
        if name in keys.MODIFIERS:
            if pressed and name not in self.held:
                self.held.append(name)
                self.lone = name
            elif not pressed and name in self.held:
                self.held.remove(name)
                if self.lone == name:
                    self._add(name, when)
                self.lone = None
        elif pressed:
            self.lone = None
            mods = "".join(m for m in "CMGSA" if any(keys.MODIFIERS[h] == m for h in self.held))
            self._add("".join(m + "-" for m in mods) + name, when)
