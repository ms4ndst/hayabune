#!/usr/bin/env bash
# Install Hayabune for the current user: launcher in ~/.local/bin, app-menu
# entry, and the Fedora packages it needs (sudo only if something is missing).
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"

pkgs=(python3-gobject gtk4 webkitgtk6.0 gnome-online-accounts gnome-control-center)
missing=()
for p in "${pkgs[@]}"; do rpm -q "$p" >/dev/null 2>&1 || missing+=("$p"); done
if ((${#missing[@]})); then
  echo "Installing: ${missing[*]}"
  sudo dnf install -y "${missing[@]}"
fi

mkdir -p ~/.local/bin ~/.local/share/applications ~/.config/hayabune/themes
ln -sf "$here/bin/hayabune" ~/.local/bin/hayabune
sed "s|@BIN@|$HOME/.local/bin/hayabune|" "$here/hayabune.desktop.in" \
  > ~/.local/share/applications/dev.mgns.Hayabune.desktop

# Earlier builds were called "mail-app": carry settings over, drop old entries.
if [ -f ~/.config/mail-app/settings.json ] && [ ! -f ~/.config/hayabune/settings.json ]; then
  mv -f ~/.config/mail-app/settings.json ~/.config/hayabune/settings.json
fi
rmdir ~/.config/mail-app 2>/dev/null || true
rm -rf ~/.cache/mail-app
rm -f ~/.local/share/applications/dev.mgns.MailApp.desktop
if [ -L ~/.local/bin/mail-app ]; then rm -f ~/.local/bin/mail-app; fi
update-desktop-database ~/.local/share/applications >/dev/null 2>&1 || true

# Inside the linux-postinstall niri rice: generate the rice theme right away.
if [ -x ~/.local/bin/app-theme-sync.sh ]; then ~/.local/bin/app-theme-sync.sh >/dev/null 2>&1 || true; fi

echo "Installed. Run 'hayabune' or pick Hayabune in your launcher."
theme="$(sed -n 's/^theme *= *"\(.*\)"/\1/p' ~/.config/hayabune/config.toml 2>/dev/null || true)"
echo "Theme: ${theme:-hayabune (built-in default)}"
