# Keyboard Control

A settings app for the wired SINO WEALTH keyboard (USB `258a:002a`) on Arch Linux
with Hyprland. It remaps keys with [keyd](https://github.com/rvaiya/keyd), records
macros, shows every key live (extra and media keys too) and can switch off the
keyboard's built-in mouse. It needs no internet once installed.

## If the keyboard stops working

1. **Hold Backspace + Escape + Enter.** keyd ends at once and the keyboard is plain again.
2. Or wait. A new configuration is on trial: unless you click **Keep**, the previous one
   comes back after 20 or 60 seconds, even if the app has crashed.
3. Or click **Reset my keys**, on every page. It removes only the file this app wrote.
4. Or, from another terminal or over SSH:

   ```sh
   sudo keyboard-controld reset                  # your own keyd files are back
   sudo systemctl disable --now keyd             # keyd off, also after a restart
   ```

5. By hand, if the helper is gone too: every state of `/etc/keyd` is in `/etc/keyd/backups/`,
   and the one ending in `-original` is from before the first change.

   ```sh
   sudo rm /etc/keyd/keyboard-control.conf
   sudo cp /etc/keyd/backups/*-original/*.conf /etc/keyd/
   sudo systemctl restart keyd
   ```

After the panic keys keyd stays off until you start it: the Status page has a button.

## Install

You need `keyd` (2.6.0 or newer is best: older versions cannot check a file before it is
used) and a PySide6 that loads. No system upgrade is needed.

```sh
git clone -b arena/408eaf5f-keyboard-drivers https://github.com/JohannSSK/Keyboard-drivers ~/Keyboard-drivers
sh ~/Keyboard-drivers/install.sh --hyprland
```

Run it as yourself. It asks for your password to install the helper. If the system PySide6
does not load, the app uses `~/shanwan-venv`; if there is none, the installer makes its own
virtualenv, which does need internet once.

| | |
|---|---|
| `sh install.sh` | app menu entry, root helper and its service |
| `sh install.sh --hyprland` | also starts the agent at login, and Super+K opens the app if that is free |
| `sh install.sh --no-helper` | the app alone: look and edit, change nothing |
| `sh install.sh remove` | removes all of it and puts your own keyd files back |

Installing does not change `/etc/keyd`. That happens only when you try a profile.
After `git pull`, run `install.sh` again to update the helper.

## How it works

```
 keyboard-control (app)  ─┐
                          ├─ /run/keyboard-control/control.sock ─ keyboard-controld (root) ─ /etc/keyd, keyd,
 keyboard-agent (you)    ─┘    one JSON object per line                                      /dev/input, /dev/hidraw
```

* **Your keyd files stay yours.** The app writes one file, `/etc/keyd/keyboard-control.conf`,
  for this keyboard only. keyd uses one file per keyboard, so mappings from the file that
  applied before (such as `default.conf`) are copied into it; untick "Keep the mappings" to
  leave them out. If your file names this keyboard itself, that one line is commented out
  while a profile is in use, and Reset puts it back exactly. Other devices are unaffected.
* **Before a change:** `keyd check`, then a backup of the folder, then the trial.
  A configuration you kept before is applied without a trial.
* **Profiles** are JSON files in `~/.config/keyboard-control/profiles/`. Edits are saved at
  once, but reach the keyboard only through "Review and try".
* **Programs** run as you, through the agent. keyd would run a `command()` as root, so the
  helper refuses any that is not already in your own files.
* **Keys for one window:** the agent asks Hyprland which window is in front and adds the keys
  of another profile with `keyd bind`. That is a temporary change to *every* keyboard keyd
  handles, and it goes away with the window, the agent or the helper.

### Privacy

The live view, key capture and macro recorder get real key presses from the root helper.
Only your user can open its socket, but that means any program running as you could ask for
them too, which Wayland otherwise prevents. The helper logs each time watching starts
(`journalctl -u keyboard-control`). If you do not want this, use `--no-helper`, or stop
`keyboard-control.service` when you are done; your keys keep working without it.

## Lighting and onboard memory

Not supported yet. Other keyboards with the same USB id use report 10 for effect, speed and
brightness, but the id is shared by many different boards, and wrong reports have permanently
broken some with this chip. **Do not use OpenRGB or tools for other models on it.**

```sh
sudo python3 ~/Keyboard-drivers/tools/probe_feature.py
```

only reads two reports, and refuses if the keyboard describes itself differently from the
known boards. With `--write` it also tries the brightness byte, one step at a time, asking
after each and restoring the original. Read its `--help` first: that step has a small risk
of damage that replugging does not undo.

Storing macros or profiles in the keyboard is not supported: no safe way is known for yours.

## Limits

* The Fn key, and any Fn combination handled inside the keyboard, cannot be remapped if the
  live view shows nothing for it.
* keyd cannot remap a key whose code is 256 or higher. The live view says so.
* Macro text is typed for a US layout, so Greek text will not work in a macro. Shortcuts and
  single keys do not depend on the layout.
* keyd takes over the built-in mouse node together with the keys. Its movement passes through.
* On kernels from 7.0.8 on, a Machenike K500 with this USB id was
  [reported](https://github.com/zen-kernel/zen-kernel/issues/414) to get a stuck Shift when
  another USB device is unplugged. If yours does that, replug the keyboard. It is not caused
  by this app.

## What has been tested

| | |
|---|---|
| Real keyd 2.6.0 and 2.5.0 with an emulated `258a:002a` keyboard, in a Linux 6.12 virtual machine (`tests/vm_test.py`) | trial, undo, crash and panic recovery, backups, id handling, layers, combinations, macros, media keys, window keys, launcher, live view, lights, mouse switch, replug, the probe |
| Real helper and app against pretend devices (`tests/`) | every page except how it looks on Hyprland, the agent, the dialogs |
| Installer in a scratch home with a stand-in for `systemctl` | install, launch through a virtualenv, remove |
| **Not tested** | **your actual keyboard**, its Fn and extra keys and its lighting, Hyprland itself, Arch, Python 3.14, the service under a real systemd |

The emulated keyboard uses the descriptor of another `258a:002a` board. It produces the same
five event devices, with the same names, as yours.

[docs/TEST_PLAN.md](docs/TEST_PLAN.md) has the steps for the rest.

```sh
python3 -m unittest discover -s tests         # needs no root and touches nothing outside /tmp
```

Key names come from keyd's own table (MIT licence, © Raheman Vaiya).
