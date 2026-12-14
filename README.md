# Hayabune

*Hayabune (早舟, "fast boat"): the express boats that carried urgent messages in Edo-era Japan.*

A keyboard-first Gmail and Google Calendar client for Linux. It uses the
[linux-postinstall](https://github.com/ms4ndst/linux-postinstall) look: JetBrainsMono, boxed panels with
the title cut into the border, and footer key hints. On its own it uses its
built-in theme; inside the linux-postinstall niri rice it follows the desktop
theme live.

![Hayabune mail view](docs/screenshots/mail.png)

| Calendar | Light theme |
|---|---|
| ![Week view](docs/screenshots/calendar.png) | ![hayabune-light](docs/screenshots/light.png) |

*Screenshots use the built-in `--demo` data.*

## Sign-in: no API keys

Hayabune signs in to Google through **GNOME Online Accounts**. You sign in once in
the browser and grant access, the same way Outlook or Thunderbird connect Gmail.
GNOME keeps the refresh token in your keyring and gives the app short-lived
access tokens over D-Bus. The app stores no client ID, secret or password.

- **No account yet?** The app's first screen has a *connect google account*
  button. It opens Settings → Online Accounts → Google. Keep **Mail** and
  **Calendar** turned on. The app continues as soon as the account appears.
- **Mail** uses IMAP and SMTP with OAuth (XOAUTH2), plus Gmail's IMAP
  extensions: real conversations (`X-GM-THRID`), labels (`X-GM-LABELS`) and
  Gmail search syntax (`X-GM-RAW`). Folders are found by role, so localized
  names such as `[Gmail]/Skickat` work.
- **Calendar** uses the Google Calendar API with the same token.

## Install

```bash
git clone https://github.com/ms4ndst/hayabune ~/.local/share/hayabune
cd ~/.local/share/hayabune
./install.sh        # installs missing Fedora deps, ~/.local/bin/hayabune, app-menu entry
hayabune            # or: hayabune --demo  (offline sample data)
```

Requirements: `python3-gobject gtk4 webkitgtk6.0 gnome-online-accounts`, plus
`gnome-control-center` for the one-time sign-in. The app needs no pip packages.
Update with `git pull` in the clone; the launcher runs straight from it.

The [linux-postinstall](https://github.com/ms4ndst/linux-postinstall) niri and
sway setups can install Hayabune for you (they ask at the start).

## Features

- Conversations, labels, unread counts, stars, archive, trash, spam, read/unread.
- Gmail search syntax in the top bar: `from:ada has:attachment newer_than:7d`.
- Rich HTML composer: bold, italic, underline, strikethrough, lists, quotes,
  links (`ctrl+k`), inline images, and emoji (`ctrl+.` or the picker). Messages
  go out as HTML with a plain-text alternative. Embedded images become inline
  attachments, so Gmail shows them. Replies quote the original with its
  formatting, Gmail-style; remote images in the quote don't load while you write.
- Compose, reply, reply all and forward (forward keeps attachments), file
  attachments, and drafts saved to Gmail. Closing a message you've written asks
  whether to keep it as a draft.
- Email signature (settings, `,`): format it, add a logo, or paste the
  signature you use in Gmail. Choose whether it goes on new messages,
  replies and forwards.
- New-mail desktop notifications. The inbox loads instantly from a local cache
  (`~/.cache/hayabune`, readable only by you).
- Safe HTML mail: each message renders in a sandboxed frame with scripts off.
  Remote images (and tracking pixels) are blocked until you click *show images*.
  Links open in your browser.
- Week calendar: one bordered panel per day, a *now* marker, Meet links,
  yes/maybe/no replies, delete, and natural-language quick add
  (`lunch with Mira friday 12:00`). A mini month picks the week, and you can
  show or hide each calendar (it starts from your Google Calendar settings).
  The sidebar's *NEXT UP* card shows your next meeting.

## Keys

| key | action | key | action |
|---|---|---|---|
| `j` / `k` | next / previous | `c` | compose |
| `e` | archive | `/` | search |
| `#` / `Del` | trash | `r` `a` `f` | reply / all / forward |
| `s` | star | `U` / `I` | unread / read |
| `!` | spam | `g i/s/t/d/a` | inbox, starred, sent, drafts, all |
| `g c` | calendar | `h` `l` `t` `n` | calendar: prev, next, today, new |
| `ctrl+r` | sync | `?` | all keys |
| `,` | settings (signature) | `ctrl+.` / `ctrl+k` | compose: emoji / link |

## Theming

Pick a theme in `~/.config/hayabune/config.toml`:

```toml
theme = "hayabune"         # built-in default: night sea + vermilion
# theme = "hayabune-light" # built-in: washi paper + sumi ink
# theme = "rice"           # any themes/<name>.toml file
```

A theme file in `~/.config/hayabune/themes/<name>.toml` is a list of colors.
Any it leaves out come from the default:

```toml
base = "#15171d"
mantle = "#101217"
surface = "#22252e"
overlay = "#464b58"
text = "#e8e2d4"
subtext = "#b5ae9f"
accent = "#e8603c"
red = "#e2616a"
green = "#93b979"
yellow = "#e7b75a"
blue = "#74a0d6"
magenta = "#c592c9"
cyan = "#6fbab4"
```

Hayabune watches both files and recolors without a restart. `HAYABUNE_THEME=<name>`
overrides the config for one run.

**With the linux-postinstall niri rice**, `app-theme-sync.sh` writes
`themes/rice.toml` from the active desktop theme on every switch. It uses the
kitty palette, with the niri focus-ring color as the accent. If you haven't
chosen a theme yourself, it also sets `theme = "rice"`. A missing or broken
theme file falls back to the built-in theme.

## Layout

```
hayabune/
  account.py   GNOME Online Accounts: find the Google account, get tokens
  gmail.py     IMAP/SMTP backend (threads, labels, search, actions, send)
  gcal.py      Calendar API v3
  theme.py     built-in themes, theme files → GTK CSS, live reload
  render.py    conversation → sandboxed HTML for WebKit
  app.py       window, keys, sync loop, onboarding
  mailview.py  conversation list + reader
  calview.py   week view, mini month, event popovers
  compose.py   compose window
  editor.py    rich-text editor (WebKit contenteditable) + format bar
  mime.py      outgoing message: HTML + plain text, inline images
  settings.py  settings window (signature)
  sidebar.py   navigation, labels, next up
  demo.py      offline sample data (--demo)
```

## License

GPL-3.0, like linux-postinstall.
