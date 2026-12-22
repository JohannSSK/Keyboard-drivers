# Test plan for the real keyboard

Go through it in order. Each step says what to run, what you should see, and how to get
back. All commands work in fish. Have a mouse at hand: Keep and Undo are clicked.

**Always works:** hold **Backspace + Escape + Enter**. Try that first, in step 0.

## 0. Before installing

```sh
keyd --version; systemctl is-active keyd; sudo cat /etc/keyd/default.conf; sudo cp -a /etc/keyd ~/keyd-before
```

* Expect a version, `active`, and your own file. You now have a private copy of it.
* Hold Backspace + Escape + Enter, then run `systemctl is-active keyd`. Expect `inactive` or
  `failed`, with a keyboard that still types. Start keyd again: `sudo systemctl start keyd`.
* If keyd does **not** stop, do not go on. Send the output of `journalctl -u keyd -n 30`.

## 1. Install

```sh
sh ~/Keyboard-drivers/install.sh --hyprland; systemctl status keyboard-control --no-pager; sudo diff -r /etc/keyd ~/keyd-before; and echo unchanged
```

* Expect `active (running)`, `ready for uid …`, and `unchanged`.
* If it fails: `journalctl -u keyboard-control -n 30`. Go back with `sh install.sh remove`.

## 2. Status

```sh
~/.local/bin/keyboard-control
```

* Expect "Ready", seven nodes (event7 to event11, hidraw2 and hidraw3, or other numbers),
  the keyd version, and `default.conf`.
* Press Caps Lock. Within 4 seconds "Caps" changes. Untick the light: only the light goes off.
* Unplug the keyboard and plug it in: "Keyboard not found", then "Ready".

## 3. Live view

* Every key lights up when pressed, including those keyd remaps, which show as the real key.
* Press each extra and media key. Each gets a row with a code. Write down any that shows
  only raw data, or nothing at all: those cannot be remapped.
* On another page, `journalctl -u keyboard-control -n 5` shows when watching started.

## 4. A first key, and undo

1. Keys → Add a key… → Press a key… → press F13, or another extra key → "Media key" → Mute → Save.
2. Review and try… → read the text. Your own mappings must be in it. → Try for 20 seconds.
3. The key mutes, your own mappings still work. **Do not click Keep.** After 20 seconds:
   "The previous keys are back", and the key does what it did before.

```sh
sudo diff -r -x backups /etc/keyd ~/keyd-before; and echo "back as before"
```

## 5. Undo when the app is gone

Try again for 20 seconds, and at once run `pkill -f gui/keyboard-control`. After 20 seconds
the same `diff` must say "back as before".

## 6. Keep, and reset

Try, click Keep, restart the computer: the key still mutes. Then click Reset my keys: the
`diff` says "back as before". Also try `sudo keyboard-controld reset`.

## 7. Panic during a trial

Try for 60 seconds, then hold Backspace + Escape + Enter. The keyboard is plain at once.
Status says "keyd is stopped". After the minute your files are back; click Start keyd.

## 8. Layers, combinations, macros

| Do | Expect |
|---|---|
| Add layer `nav`; in it H → Left. In Normal keys: Caps Lock → layer, held `nav`, tapped Esc | Tap: Esc. Caps + H: Left |
| Key J, together with K → Esc | J and K at once: Esc. One after the other: jk |
| Key X with Alt ticked → Macro | Alt + X runs it |
| A one-time layer | It holds for exactly one key |
| Macros → Record → type `Ctrl+C`, wait, `Ctrl+V` → stop → Give it a key | The steps and the pause are listed, and the key repeats them |

If a macro goes wrong while it runs, the panic keys stop it.

## 9. Programs and windows (needs the agent)

* Programs: add `term` with the command `foot` (or your terminal) → Test. Give it a key, try,
  keep. The key opens it. In that terminal `id -u` must **not** print 0.
* Make a second profile that maps the same key to `Ctrl+T`. Add a rule for `firefox` with it, then
  Review and try. In Firefox the key opens a tab, elsewhere it opens the terminal.
* If not: run `~/.local/bin/keyboard-agent` in a terminal after `pkill -f 'keyboard-agent$'`, and read
  what it says when you change windows.

## 10. Built-in mouse

Live view → switch off. `cat /sys/class/input/event11/device/inhibited` prints `1` (use the number
from Status). It stays off after replugging. Your normal mouse and all media keys still work. Switch
it on again: `0`.

## 11. The controller still works

```sh
systemctl is-active shanwan-ffd
```

* Expect `active`, and the pad works in Controller Settings as before.

## 12. Lighting, reading only

```sh
sudo python3 ~/Keyboard-drivers/tools/probe_feature.py --log ~/probe.log
```

* Expect a descriptor, then either "Not a layout we know" or the bytes of reports 10 and 9.
  Nothing changes on the keyboard.
* If keys misbehave afterwards, replug it. **Send `~/probe.log` before trying `--write`.**

## Undo everything

```sh
sh ~/Keyboard-drivers/install.sh remove; sudo diff -r -x backups /etc/keyd ~/keyd-before; and echo "back as before"
```
