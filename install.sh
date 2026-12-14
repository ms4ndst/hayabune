#!/usr/bin/env bash
# Install Hayabune for the current user: launcher in ~/.local/bin, app-menu
# entry, and its dependencies (installed automatically on Fedora).
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"

# What Hayabune needs at runtime, checked by loading it (works on any distro).
deps_ok() {
  python3 - <<'PY' 2>/dev/null
import gi
for ns, v in (("Gtk", "4.0"), ("WebKit", "6.0"), ("Goa", "1.0")):
    gi.require_version(ns, v)
from gi.repository import Gtk, WebKit, Goa  # noqa: F401
PY
}
if ! deps_ok; then
  if command -v dnf >/dev/null 2>&1 && [ -f /etc/fedora-release ]; then
    echo "Installing dependencies..."
    sudo dnf install -y python3-gobject gtk4 webkitgtk6.0 poppler-glib gnome-online-accounts gnome-control-center
  fi
  if ! deps_ok; then
    echo "Missing dependencies: PyGObject with GTK 4, WebKitGTK 6.0 and GNOME Online Accounts (Goa 1.0)." >&2
    echo "Install them with your package manager, then run ./install.sh again." >&2
    exit 1
  fi
fi
command -v gnome-control-center >/dev/null 2>&1 \
  || echo "Note: gnome-control-center is needed once, to add your Google account."

mkdir -p ~/.local/bin ~/.local/share/applications ~/.config/hayabune/themes
ln -sf "$here/bin/hayabune" ~/.local/bin/hayabune
ln -sf "$here/bin/hayabune-waybar" ~/.local/bin/hayabune-waybar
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

# Default mail app (mailto: links) only if nothing else has claimed it yet;
# otherwise Settings in Hayabune has a button for it.
if command -v xdg-mime >/dev/null 2>&1 && [ -z "$(xdg-mime query default x-scheme-handler/mailto 2>/dev/null)" ]; then
  xdg-mime default dev.mgns.Hayabune.desktop x-scheme-handler/mailto 2>/dev/null || true
fi

echo "Installed. Run 'hayabune' or pick Hayabune in your launcher."
theme="$(sed -n 's/^theme *= *"\(.*\)"/\1/p' ~/.config/hayabune/config.toml 2>/dev/null || true)"
echo "Theme: ${theme:-hayabune (built-in default)}"
