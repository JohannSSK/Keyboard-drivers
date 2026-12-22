#!/bin/sh
# Installs Keyboard Control. Run it as yourself, not with sudo; it asks for your
# password only for the small root helper.
#   sh install.sh              app menu entry, the helper and its service
#   sh install.sh --hyprland   also start the agent at login, and Super+K opens the app
#   sh install.sh --no-helper  only the app: look and edit, but change nothing
#   sh install.sh remove       undo all of it and put your own keyd files back
# It does not touch /etc/keyd: that happens only when you try a profile in the app.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
apps=${XDG_DATA_HOME:-$HOME/.local/share}/applications
config=${XDG_CONFIG_HOME:-$HOME/.config}
hypr=$config/hypr/hyprland.conf
bin=$HOME/.local/bin
own=$HOME/.local/share/keyboard-control/venv
helper=/usr/local/bin/keyboard-controld
unit=keyboard-control.service

[ "$(id -u)" != 0 ] || { echo "Run this as your own user, without sudo."; exit 1; }

# drop the block we added to hyprland.conf, and nothing else
unbind() {
	if [ -f "$hypr" ] && grep -q '^# >>> keyboard-control' "$hypr"; then
		sed -i --follow-symlinks '/^# >>> keyboard-control/,/^# <<< keyboard-control/d' "$hypr"
	fi
}

# true only if Hyprland says nothing uses Super+K yet
super_k_free() {
	hyprctl binds -j 2>/dev/null | python3 -c '
import json, sys
binds = json.load(sys.stdin)
sys.exit(any(b.get("modmask") == 64 and str(b.get("key", "")).lower() == "k" for b in binds))
' 2>/dev/null
}

if [ "${1:-}" = remove ]; then
	if [ -e "$helper" ]; then
		sudo systemctl disable --now "$unit" || true
		sudo "$helper" reset || {
			echo "Your keyd files could not be put back, so the helper stays installed."
			echo "Look at /etc/keyd and /etc/keyd/backups, then run this again."
			exit 1
		}
		sudo rm -f "$helper" "/etc/systemd/system/$unit"
		sudo rm -rf /var/lib/keyboard-control
		sudo systemctl daemon-reload
	fi
	pkill -u "$(id -u)" -f 'keyboard-agent$' 2>/dev/null || true
	rm -f "$apps/keyboard-control.desktop" "$bin/keyboard-control" "$bin/keyboard-agent"
	unbind
	rm -rf "$own"
	echo "Removed. Your profiles stay in $config/keyboard-control, backups in /etc/keyd/backups."
	exit 0
fi

works() {
	"$1" -c 'import PySide6.QtWidgets, PySide6.QtNetwork' >/dev/null 2>&1
}

if works python3; then
	:
elif works "$own/bin/python" || works "$HOME/shanwan-venv/bin/python"; then
	echo "System PySide6 does not load; using the existing virtualenv."
else
	echo "System PySide6 does not load; creating $own with its own Qt."
	python3 -m venv "$own"
	"$own/bin/pip" install --quiet PySide6-Essentials
	works "$own/bin/python" || { echo "PySide6 still does not load:"; "$own/bin/python" -c 'import PySide6.QtWidgets'; }
fi

if [ "${1:-}" != --no-helper ]; then
	command -v keyd >/dev/null 2>&1 || { echo "keyd is missing. Install it: sudo pacman -S keyd"; exit 1; }
	echo "Installing the root helper ($helper and $unit)."
	sudo install -Dm755 "$here/daemon/keyboard-controld" "$helper"
	sed "s/@UID@/$(id -u)/" "$here/daemon/$unit" | sudo tee "/etc/systemd/system/$unit" >/dev/null
	sudo chmod 644 "/etc/systemd/system/$unit"
	sudo mkdir -p /etc/keyd
	sudo systemctl daemon-reload
	sudo systemctl enable "$unit"
	sudo systemctl restart "$unit"
fi

mkdir -p "$apps" "$bin"
ln -sf "$here/gui/keyboard-control" "$bin/keyboard-control"
ln -sf "$here/gui/keyboard-agent" "$bin/keyboard-agent"
cat > "$apps/keyboard-control.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=Keyboard Control
Comment=Remap keys, macros and extra keys
Keywords=keyboard;keyd;macro;remap;keys;
Exec="$here/gui/keyboard-control"
Icon=input-keyboard
Terminal=false
Categories=Settings;HardwareSettings;
StartupWMClass=keyboard-control
DESKTOP
if command -v fish >/dev/null 2>&1; then
	fish -c 'fish_add_path "$HOME/.local/bin"' >/dev/null 2>&1 || true
fi

key=""
if [ "${1:-}" = --hyprland ]; then
	if [ -f "$config/hypr/hyprland.lua" ] || [ ! -f "$hypr" ]; then
		echo "No hyprland.conf in use, so nothing was added to Hyprland."
		echo "Bind a key to $bin/keyboard-control and autostart $bin/keyboard-agent."
	else
		ours=""
		grep -q '^bind = SUPER, K, exec, .*keyboard-control' "$hypr" && ours=yes
		unbind
		{
			echo "# >>> keyboard-control (remove with: sh $here/install.sh remove)"
			if [ -n "$ours" ] || super_k_free; then
				echo "bind = SUPER, K, exec, $bin/keyboard-control"
			fi
			echo "exec-once = $bin/keyboard-agent"
			echo "# <<< keyboard-control"
		} >> "$hypr"
		if grep -q '^bind = SUPER, K, exec, .*keyboard-control' "$hypr"; then
			key=" or press Super+K"
		else
			echo "Super+K is already used (or could not be checked); no key was added."
		fi
	fi
fi

# an agent left over from an older version would keep the old code
pkill -u "$(id -u)" -f 'keyboard-agent$' 2>/dev/null || true
if [ -n "${HYPRLAND_INSTANCE_SIGNATURE:-}" ] && [ "${1:-}" = --hyprland ]; then
	setsid "$bin/keyboard-agent" >/dev/null 2>&1 </dev/null &
fi
echo "Done. Open \"Keyboard Control\" from your app menu, or type: $bin/keyboard-control$key"
