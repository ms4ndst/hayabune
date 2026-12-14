# Hayabune

*Hayabune (早舟, "fast boat"): the express boats that carried urgent messages in Edo-era Japan.*

A keyboard-first Gmail and Google Calendar client for Linux. It uses the
[linux-postinstall](https://github.com/ms4ndst/linux-postinstall) look: JetBrainsMono, boxed panels with
the title cut into the border, and footer key hints. On its own it uses its
built-in theme; inside the linux-postinstall niri or sway rice it follows the
desktop theme live (see [Theming](#theming)).

![Hayabune mail view](docs/screenshots/mail.png)

| Week | Month |
|---|---|
| ![Week view](docs/screenshots/calendar.png) | ![Month view](docs/screenshots/month.png) |

| Light theme, with a meeting invitation |
|---|
| ![hayabune-light](docs/screenshots/light.png) |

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
  names such as `[Gmail]/Skickat` work. New mail arrives over IMAP IDLE.
- **Calendar** uses the Google Calendar API with the same token, and Google
  Contacts are read over CardDAV for autocomplete. (Google keeps its Gmail and
  People APIs closed to GNOME's sign-in, which is why mail goes over IMAP.)

## Install

```bash
git clone https://github.com/ms4ndst/hayabune ~/.local/share/hayabune
cd ~/.local/share/hayabune
./install.sh
hayabune
```

`install.sh` installs missing Fedora packages, links `~/.local/bin/hayabune` and
`~/.local/bin/hayabune-waybar`, adds the app-menu entry, and makes Hayabune the
handler for `mailto:` links if no other mail app has claimed them.

Requirements: `python3-gobject gtk4 webkitgtk6.0 gnome-online-accounts`, plus
`gnome-control-center` for the one-time sign-in. The app needs no pip packages.
Update with `git pull` in the clone; the launcher runs straight from it.

The [linux-postinstall](https://github.com/ms4ndst/linux-postinstall) niri and
sway setups can install Hayabune for you (they ask at the start).

### Not on GNOME?

Hayabune runs under any desktop: niri, sway, Hyprland, KDE, Xfce. It doesn't
need GNOME itself, only three small GNOME parts that run anywhere:

| part | what it does | when it runs |
|---|---|---|
| GNOME Online Accounts (`goa-daemon`) | keeps your Google sign-in, hands Hayabune short-lived tokens | started on demand over D-Bus |
| GNOME Keyring | stores that sign-in encrypted | started at login (step 2) |
| GNOME Settings (`gnome-control-center`) | the screen where you add the Google account | once, at sign-in |

**1. Install them** (with Hayabune's own libraries):

| distribution | packages |
|---|---|
| Fedora | `sudo dnf install python3-gobject gtk4 webkitgtk6.0 poppler-glib gnome-online-accounts gnome-control-center gnome-keyring` |
| Debian 13 / Ubuntu 24.04+ | `sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-webkit-6.0 gir1.2-poppler-0.18 gir1.2-goa-1.0 gnome-online-accounts gnome-control-center gnome-keyring` |
| Arch | `sudo pacman -S python-gobject gtk4 webkitgtk-6.0 poppler-glib gnome-online-accounts gnome-control-center gnome-keyring` |
| openSUSE | `sudo zypper install python3-gobject typelib-1_0-Gtk-4_0 typelib-1_0-WebKit-6_0 typelib-1_0-Poppler-0_18 typelib-1_0-Goa-1_0 gnome-online-accounts gnome-control-center gnome-keyring` |

`install.sh` does this for you on Fedora. Package names on other
distributions can differ between releases; Hayabune is tested on Fedora.

**2. Unlock the keyring at login.** GNOME Online Accounts keeps your sign-in in
the keyring, and the keyring needs your login password to open.

- **GDM or LightDM** (Fedora's and Ubuntu's usual login screens) already do
  this: nothing to change.
- **SDDM, greetd or a console login:** let PAM unlock it. Add these two lines
  to the login manager's PAM file (`/etc/pam.d/sddm`, `/etc/pam.d/greetd` or
  `/etc/pam.d/login`), after the existing `auth` and `session` lines:

  ```
  auth     optional  pam_gnome_keyring.so
  session  optional  pam_gnome_keyring.so auto_start
  ```

- **Can't change PAM?** Start it from your desktop's startup instead. It then
  asks for your password once per login:

  ```
  spawn-at-startup "gnome-keyring-daemon" "--start" "--components=secrets"   // niri
  exec gnome-keyring-daemon --start --components=secrets                    # sway
  exec-once = gnome-keyring-daemon --start --components=secrets             # Hyprland
  ```

On KDE, the KDE Wallet can take the keyring's place in recent Plasma versions,
but installing GNOME Keyring as well is the sure way.

**3. Add your Google account.** Start Hayabune and press *connect google
account*. It opens the Online Accounts screen of GNOME Settings (outside GNOME
it's started with `XDG_CURRENT_DESKTOP=GNOME`, which it needs). Pick Google,
sign in in the browser window, and keep **Mail** and **Calendar** on. Hayabune
continues by itself. To open that screen by hand:

```bash
XDG_CURRENT_DESKTOP=GNOME gnome-control-center online-accounts
```

**If Hayabune says it finds no Google account:**

- Check that the account is there: `gdbus call --session --dest
  org.gnome.OnlineAccounts --object-path /org/gnome/OnlineAccounts --method
  org.freedesktop.DBus.ObjectManager.GetManagedObjects | grep -o "'Google'"`
  prints `'Google'` once it is.
- *Sign-in expired* or no accounts after a restart usually means the keyring
  didn't unlock: `pgrep -a gnome-keyring` should show it running (step 2).
- Hayabune needs a D-Bus session bus, which every graphical login has. It
  won't sign in over plain SSH.

Without these GNOME parts Hayabune can't sign in. A Google app password would
reach mail over IMAP but not Google Calendar, and a sign-in of its own would
need a Google API client ID: the setup Hayabune exists to avoid.

Command line:

```bash
hayabune                       # open the inbox
hayabune --view calendar       # open the calendar
hayabune --demo                # offline sample data, no account needed
hayabune 'mailto:ada@example.org?subject=Hi'   # compose (also in a running Hayabune)
hayabune --background          # start without a window, e.g. at login
hayabune --quit                # quit a Hayabune running in the background
```

Closing the window keeps Hayabune running in the background, so new-mail
notifications, meeting reminders and the waybar module keep working; `hayabune`
(or a click on the bar module) brings the window back at once. `ctrl+q` quits.
While hidden, Hayabune frees the mail reader's web engine to save memory.
Prefer the old way? Set *when closed* to *quit* in settings.

To start it at login, add `spawn-at-startup "hayabune" "--background"` to your
niri config, or `exec hayabune --background` to your sway config (the
[linux-postinstall](https://github.com/ms4ndst/linux-postinstall) niri and sway
setups do this for you). At login it stays out of the way until you've signed
in, and doesn't start at all with *when closed* set to *quit*.

## Features

### Mail

- Conversations, labels, unread counts, stars, archive, trash, spam, read/unread.
- Instant new mail: Gmail pushes changes over IMAP IDLE, so new messages show
  up within seconds (a 60-second check stays as a fallback).
- New-mail notifications: click one to open that conversation, or archive it
  or mark it read from the notification without opening Hayabune. (Under
  dunst, buttons are in the notification's context menu; the linux-postinstall
  rice opens it with a middle click.)
- Inbox tabs like Gmail's: *primary*, *promotions*, *social*, *updates* and
  *forums*, shown when Gmail sorts your mail into categories (`[` `]` switch).
  The unread count, the bar module and new-mail notifications then follow
  Primary only, like Gmail.
- The inbox loads instantly from a local cache; scroll to the bottom of any
  list or search to load older mail, page by page.
- Gmail search syntax in the top bar: `from:ada has:attachment newer_than:7d`.
- Labels from the keyboard: `l` adds or removes labels, `v` moves a
  conversation to a label. Type to filter, or to create a new label.
- Several at once: pick conversations with `x` or ctrl+click (shift+click picks
  a range, `ctrl+a` all, `esc` clears), then archive, trash, spam, star, label,
  move or mark read/unread them together, with undo.
- Snooze (`b`): put a conversation away until later today, tomorrow, the
  weekend, next week or a date and time you pick. It comes back to the top of
  the inbox, unread, with a notification. *Snoozed* in the sidebar lists what's
  waiting and when; `b` there brings it back now. Gmail's own snooze can't be
  reached by other mail apps, so Hayabune does it itself: a snoozed
  conversation leaves the inbox with the label *Hayabune/Snoozed* (so Gmail on
  the web and your phone show where it went), and Hayabune brings it back,
  or at its next start if it wasn't running then. Take the label off anywhere
  and it stays where it is.
- Undo: archive, trash, spam, move and snooze wait 6 seconds before they reach Gmail,
  and sending waits 10. Press `z` or click *undo* in the status bar. Closing
  Hayabune carries out anything still waiting.
- Read state your way: opening a conversation marks it read (like Gmail), or,
  with *mark read → only when I mark it* in settings, it stays unread until you
  press `ctrl+i` (or `I`).

### Reading

- Conversations show the newest message on top; older ones are collapsed.
- The recipient line is one short line ("to me, Ada, Kenji +7 more"); click it
  for everyone with their addresses.
- Safe HTML mail: each message renders in a sandboxed frame with scripts off,
  sized to its content. Mail always shows in light mode on a paper background,
  whatever the app theme, since most mail is designed for that.
- Remote images load automatically, like in Gmail, but never in spam, and
  without cookies or a referrer. Prefer to block tracking pixels? Set *images*
  to *ask first* in settings: then *show images* loads them once, and *always
  for this sender* trusts that sender for good. Links open in your browser.
- Meeting invitations show a card with the time, place and organizer, and
  yes/maybe/no buttons that answer in Google Calendar.
- Attachments: pictures show as thumbnails under the message. Click any
  attachment to preview it in Hayabune: pictures, PDFs (page by page) and text
  files, with `←` `→` through all of the conversation's attachments, `s` to
  save and `o` to open it in its own app. Other files open in their app or
  save from there.
- Unsubscribe: newsletters get an *unsubscribe* button (from their
  List-Unsubscribe header). Most lists support one click: Hayabune tells the
  list directly, with no browser and no cookies. Otherwise it sends the list's
  unsubscribe email, or opens its page. It asks first, can archive the mail at
  the same time, and never shows in spam, where unsubscribing only confirms
  your address to the sender.

### Writing

- Rich HTML composer: bold, italic, underline, strikethrough, lists, quotes,
  links (`ctrl+k`), inline images, and emoji (`ctrl+.` or the picker). Messages
  go out as HTML with a plain-text alternative. Embedded images become inline
  attachments, so Gmail shows them.
- Reply, reply all and forward quote the original with its formatting,
  Gmail-style; forward keeps attachments. Attach files with *attach* or by
  dragging them onto the message. Drafts are saved to Gmail, and closing a
  message you've written asks whether to keep it as a draft.
- Send later (`ctrl+shift+enter` or *later*): tomorrow morning, tomorrow
  afternoon, Monday morning, or a date and time you pick. The message waits
  as a draft in Gmail, so you see it on the web and your phone too, and
  Hayabune sends it at that time (or at its next start, telling you it went
  out late). *Scheduled* in the sidebar lists what's waiting; `b` there keeps a
  message as a plain draft instead. Edit or delete the draft anywhere else and
  it isn't sent: Hayabune tells you it stayed unsent.
- Recipient autocomplete in To, Cc, Bcc and event guests. Hayabune learns from
  the people you write to and hear from, plus your Google Contacts.
- Email signature (settings): format it, add a logo, or paste the signature you
  use in Gmail. Choose whether it goes on new messages, replies and forwards.
- Spell checking as you write, in one or several languages (settings →
  *spelling*), from the Hunspell dictionaries on your system. Right-click a
  word for suggestions. More languages: `sudo dnf install hunspell-sv`
  (Swedish; `hunspell-de`, `hunspell-nb` and so on likewise).

### Calendar

- Three views: week (one bordered panel per day, a *now* marker), month, and a
  30-day agenda (`w` `m` `d`). A mini month picks the date, and you can show or
  hide each calendar (it starts from your Google Calendar settings).
- Meet links, yes/maybe/no replies, delete, and natural-language quick add
  (`lunch with Mira friday 12:00`).
- Change your events: *edit* in an event's popup opens it in the event form
  (title, time, guests, place, notes, add a Meet link); only what you change is
  sent, and guests are notified. Or drag an event to another day in the week
  or month view: same time, new day, with `z` to undo. A repeating event
  changes only that occurrence.
- New-event form (`N` or *+ event*): title, calendar, time, guests, place,
  notes and a Google Meet link. *Find a time* checks when you and your guests
  are free (Google free/busy) and proposes the first common slot.
- The sidebar's *NEXT UP* card shows your next meeting, and a desktop
  notification comes a few minutes before each one, with a *Join Meet* button.
  When the linux-postinstall rice's calendar reminder daemon is running, it
  already reminds of every calendar (click its reminder to join a Meet, Teams
  or Zoom call), so Hayabune leaves reminders to it unless you pick a reminder
  time in Hayabune's settings.

### Desktop

- Default mail app: `mailto:` links anywhere open Hayabune's compose window.
- [Waybar module](#waybar-module) with unread mail and your next meeting.
- Themes that follow your desktop ([Theming](#theming)).

## Settings

Open with `,` or the gear button. Changes apply at once; the signature is saved
with `ctrl+s` or when you close the window.

| setting | choices |
|---|---|
| signature | rich text and images; on new messages, on replies and forwards |
| theme | any built-in theme or theme file (see [Theming](#theming)) |
| reminders | off, or 1 / 5 / 10 / 15 / 30 minutes before meetings |
| mark read | when I open it · only when I mark it |
| images | load automatically · ask first |
| mail links | make Hayabune the default mail app |
| spelling | any installed dictionaries, several at once, or off |
| when closed | keep running (in the background) · quit |
| inbox tabs | when Gmail sorts mail · always · off |

They're stored in `~/.config/hayabune/settings.json` (the theme in
`config.toml`).

## Keys

| key | action | key | action |
|---|---|---|---|
| `j` / `k` | next / previous | `c` | compose |
| `e` | archive | `/` | search |
| `#` / `Del` | trash | `r` `a` `f` | reply / all / forward |
| `s` | star | `U` / `I`, `ctrl+i` | unread / read |
| `l` / `v` | labels / move to | `z` | undo |
| `!` | spam | `g i/s/t/d/a` | inbox, starred, sent, drafts, all |
| `g c` | calendar | `h` `l` `t` | calendar: prev, next, today |
| `n` / `N` | calendar: quick add / event form | `w` `m` `d` | calendar: week, month, agenda |
| `ctrl+r` | sync | `?` | all keys |
| `,` | settings | `ctrl+.` / `ctrl+k` | compose: emoji / link |
| `x` / ctrl+click | pick conversations | `ctrl+a` / `esc` | pick all / clear |
| `[` / `]` | inbox tabs | `ctrl+q` | quit |
| `b` | snooze (Snoozed: back now; Scheduled: don't send) | | |
| `ctrl+enter` | compose: send | `ctrl+s` | compose: save draft |
| `ctrl+shift+enter` | compose: send later | `←` `→` `s` `o` | attachment preview: move, save, open |

## Theming

A theme is a short list of 13 colors. Hayabune derives everything else (hover
shades, borders, dim text, the color on accent buttons) from them, so a theme
file stays small and every theme looks finished.

### Pick a theme

Three ways, from easiest:

1. **Settings** (`,`) → *theme*. Switches live.
2. **`~/.config/hayabune/config.toml`**:

   ```toml
   theme = "hayabune"         # built-in default: night sea + vermilion
   # theme = "hayabune-light" # built-in: washi paper + sumi ink
   # theme = "nord"           # any ~/.config/hayabune/themes/<name>.toml
   ```

3. **For one run:** `HAYABUNE_THEME=hayabune-light hayabune`.

Hayabune watches `config.toml` and the `themes/` folder, so edits show up
without a restart. That makes it easy to tune a theme: keep Hayabune open,
edit the file, save, look.

### Make your own

Create `~/.config/hayabune/themes/<name>.toml`, then pick `<name>` in settings.
Colors are `#rrggbb` (`#rgb` and `#rrggbbaa` work too; alpha is ignored). Any
color you leave out comes from the built-in `hayabune` theme, so you can start
from just `base`, `text` and `accent`.

| color | used for |
|---|---|
| `base` | window background, conversation list, reader |
| `mantle` | sidebar, footer, popovers, panel titles, month cells |
| `surface` | hover and selection, separators, the reader header |
| `overlay` | scrollbars; the basis for borders |
| `text` | main text: subjects, unread senders, event titles |
| `subtext` | secondary text: read senders, dates, panel labels |
| `accent` | the brand color: primary buttons, focus, selection, unread dots, today |
| `red` | errors, the *now* line in the calendar, *declined*, trash hover |
| `green` | the status line, *going*, free slots in *find a time* |
| `yellow` | stars, *maybe*, *busy* status, warnings |
| `blue` `magenta` `cyan` | calendar colors (and help-overlay keys, *next up* time) |

Calendars are colored in this order: `accent`, `cyan`, `green`, `yellow`,
`magenta`, `blue`, `red`, then the cycle repeats.

What Hayabune works out for you:

- **Dark or light:** from how bright `base` is. That picks GTK's dark or light
  variant for scrollbars, text fields and dialogs.
- **Derived shades:** borders blend `overlay` into `base`, dim text blends
  `subtext` into `base`, and the text on accent buttons is black, white or
  `base`, whichever reads best on your `accent`.
- **Mail paper:** HTML mail always shows on a light page, a soft tint of `text`
  in dark themes and white in light ones. Newsletters are designed for light
  pages, and their own colors stay readable that way.

An example, a Nord-style theme in `~/.config/hayabune/themes/nord.toml`:

```toml
base = "#2e3440"
mantle = "#272c36"
surface = "#3b4252"
overlay = "#4c566a"
text = "#eceff4"
subtext = "#d8dee9"
accent = "#88c0d0"
red = "#bf616a"
green = "#a3be8c"
yellow = "#ebcb8b"
blue = "#81a1c1"
magenta = "#b48ead"
cyan = "#8fbcbb"
```

Tips:

- Keep `mantle` a step darker than `base` in a dark theme (a step lighter in a
  light one), and `surface` a step the other way. That's what separates the
  sidebar, the list and the hover states.
- Check `subtext` against `base`: it's also the source of the dimmest text, so
  if it's close to `base`, hints and dates get hard to read.
- A bright `accent` (yellow, cyan) is fine: button text switches to dark
  automatically.
- A file that's missing or not valid TOML falls back to the built-in theme, so
  a typo never leaves you with a broken window. Check the file with
  `python3 -c 'import tomllib; tomllib.load(open("nord.toml", "rb"))'`.

### Follow your desktop (linux-postinstall)

With the linux-postinstall niri or sway rice, `app-theme-sync.sh` writes
`themes/rice.toml` from the active desktop theme on every theme switch, and
Hayabune recolors on the spot. It maps the kitty palette like this:

| Hayabune | from |
|---|---|
| `base` | kitty `background` |
| `mantle` | `background`, 25% darker |
| `surface` | halfway between `background` and `color0` |
| `overlay` | `color8` |
| `text` / `subtext` | kitty `foreground` / `color15` |
| `accent` | the niri focus-ring color (sway: `client.focused`) |
| `red` `green` `yellow` `blue` `magenta` `cyan` | `color1` … `color6` |

If you haven't chosen a theme yourself, the rice also sets `theme = "rice"`. To
leave the rice's colors, pick another theme in settings; `rice` stays in the
list for when you want it back.

Any other tool can do the same: write a theme file (ideally to a temporary
file, then rename it into place) and Hayabune follows.

## Waybar module

`bin/hayabune-waybar` (linked to `~/.local/bin`) shows unread mail and your next
meeting in the bar, and updates the moment Hayabune sees a change: Hayabune
writes `~/.cache/hayabune/status.json` and pokes waybar with `SIGRTMIN+12`. The
linux-postinstall rice puts it next to the clock in every bar theme. For your
own waybar config:

```jsonc
"custom/hayabune": {
    "exec": "~/.local/bin/hayabune-waybar",  // --compact, --plain, --vertical
    "return-type": "json",
    "interval": 60,
    "signal": 12,
    "on-click": "hayabune"
}
```

`--compact` shows the count plus minutes to a meeting that's close, `--plain`
drops the icons, and `--vertical` stacks the text for side bars. Classes for
CSS: `unread`, `soon` (meeting within 15 minutes), `now`, and `stale` (Hayabune
is closed, so the numbers are from when it last ran). The module stays hidden
until Hayabune has run once.

## Files and privacy

| path | what |
|---|---|
| `~/.config/hayabune/config.toml` | the theme name |
| `~/.config/hayabune/themes/` | theme files |
| `~/.config/hayabune/settings.json` | settings, hidden calendars, trusted image senders, lists you left |
| `~/.config/hayabune/snoozed.json` | snoozed conversations: when each comes back, and its subject |
| `~/.config/hayabune/scheduled.json` | messages to send later: when, subject, recipients (the message itself stays in Gmail) |
| `$XDG_RUNTIME_DIR/hayabune/open/` | attachments you opened in another app (readable only by you, gone at logout) |
| `~/.cache/hayabune/` | inbox cache, address book, waybar status (readable only by you) |

Nothing leaves your machine except the connections to Google, remote images
in mail when they're allowed (without cookies or a referrer), and an
unsubscribe request to a mailing list when you ask for one.

## Layout

```
bin/
  hayabune         launcher (runs the package from the clone)
  hayabune-waybar  waybar module
hayabune/
  account.py    GNOME Online Accounts: find the Google account, get tokens
  gmail.py      IMAP/SMTP backend (threads, labels, search, actions, IDLE, send)
  gcal.py       Calendar API v3 (events, invitations, free/busy)
  contacts.py   address book for autocomplete (mail headers + CardDAV)
  ics.py        meeting invitations (text/calendar) in mail
  theme.py      built-in themes, theme files → GTK CSS, live reload
  render.py     conversation → sandboxed HTML for WebKit
  app.py        window, keys, sync loop, undo, reminders, onboarding
  mailview.py   conversation list + reader
  calview.py    week, month and agenda views, mini month, event popovers
  eventform.py  new-event form with free/busy "find a time"
  compose.py    compose window
  editor.py     rich-text editor (WebKit contenteditable) + format bar
  recipients.py recipient field with suggestions
  mime.py       outgoing message: HTML + plain text, inline images
  labels.py     label / move-to picker
  snooze.py     snooze and send-later times, menu, wake-ups
  preview.py    attachment preview (pictures, PDFs, text) and thumbnails
  settings.py   settings window
  spell.py      spell-check languages (Hunspell dictionaries)
  sidebar.py    navigation, labels, next up
  status.py     status file for the waybar module
  textutil.py   HTML ↔ text, sanitizing quoted mail, links
  widgets.py    small GTK helpers (the bordered panel with its title)
  worker.py     background threads that report back to the UI
  demo.py       offline sample data (--demo)
```

## License

GPL-3.0, like linux-postinstall.
