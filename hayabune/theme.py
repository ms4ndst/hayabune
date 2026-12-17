"""Themes: a built-in default, or a theme file that another tool keeps updated.

Hayabune reads its theme by name from ~/.config/hayabune/config.toml:

    theme = "hayabune"        # built-in dark default (also "hayabune-light")
    theme = "rice"            # ~/.config/hayabune/themes/rice.toml

Any name that isn't built in is looked up as ~/.config/hayabune/themes/<name>.toml.
A theme file holds plain color tokens; missing ones fall back to the default:

    base mantle surface overlay text subtext accent
    red green yellow blue magenta cyan

The linux-postinstall niri and sway rices write themes/rice.toml from the active
desktop theme on every switch (app-theme-sync.sh) and select it. Hayabune
watches both files and recolors live. Standalone, nothing writes them and the
built-in theme is used. HAYABUNE_THEME=<name> overrides the config.
"""
import os
import re
import tomllib

from gi.repository import Gio, GLib

CONFIG_DIR = os.path.join(GLib.get_user_config_dir(), "hayabune")
THEMES_DIR = os.path.join(CONFIG_DIR, "themes")
CONFIG_FILE = os.path.join(CONFIG_DIR, "config.toml")
DEFAULT = "hayabune"

TOKENS = ("base", "mantle", "surface", "overlay", "text", "subtext", "accent",
          "red", "green", "yellow", "blue", "magenta", "cyan")

BUILTIN = {
    # Night sea and a vermilion sail: Hayabune's own look.
    "hayabune": {
        "base": "#15171d", "mantle": "#101217", "surface": "#22252e", "overlay": "#464b58",
        "text": "#e8e2d4", "subtext": "#b5ae9f", "accent": "#e8603c",
        "red": "#e2616a", "green": "#93b979", "yellow": "#e7b75a",
        "blue": "#74a0d6", "magenta": "#c592c9", "cyan": "#6fbab4",
    },
    # Washi paper, sumi ink, the same vermilion.
    "hayabune-light": {
        "base": "#f4efe4", "mantle": "#ebe4d6", "surface": "#ddd5c4", "overlay": "#a69d8a",
        "text": "#2a2a33", "subtext": "#555463", "accent": "#c8452a",
        "red": "#c03c46", "green": "#4f7d3a", "yellow": "#a87612",
        "blue": "#3866a6", "magenta": "#8d4f91", "cyan": "#2f7f7a",
    },
}


def _hex(c):
    if not isinstance(c, str):
        return None
    c = c.strip().lstrip("#")
    if len(c) == 8:  # #rrggbbaa
        c = c[:6]
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    return "#" + c.lower() if re.fullmatch(r"[0-9a-fA-F]{6}", c) else None


def _rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def mix(a, b, t):
    """Blend a toward b by t (0..1)."""
    ra, rb = _rgb(a), _rgb(b)
    return "#%02x%02x%02x" % tuple(round(x + (y - x) * t) for x, y in zip(ra, rb))


def rgba(h, alpha):
    r, g, b = _rgb(h)
    return f"rgba({r},{g},{b},{alpha})"


def luminance(h):
    def ch(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (ch(v) for v in _rgb(h))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _toml(path):
    try:
        with open(path, "rb") as f:
            return tomllib.load(f)
    except (OSError, tomllib.TOMLDecodeError):
        return {}


def selected():
    return (os.environ.get("HAYABUNE_THEME") or _toml(CONFIG_FILE).get("theme") or DEFAULT).strip()


def set_selected(name):
    """Write `theme = "<name>"` to config.toml, keeping every other line."""
    os.makedirs(CONFIG_DIR, exist_ok=True)
    try:
        with open(CONFIG_FILE) as f:
            lines = f.read().splitlines()
    except OSError:
        lines = []
    new = f'theme = "{name}"'
    for i, ln in enumerate(lines):
        if re.match(r"\s*theme\s*=", ln):
            lines[i] = new
            break
    else:
        lines.insert(0, new)
    tmp = CONFIG_FILE + ".tmp"
    with open(tmp, "w") as f:
        f.write("\n".join(lines) + "\n")
    os.replace(tmp, CONFIG_FILE)


def available():
    names = list(BUILTIN)
    try:
        names += sorted(f[:-5] for f in os.listdir(THEMES_DIR) if f.endswith(".toml") and f[:-5] not in BUILTIN)
    except OSError:
        pass
    return names


def load(name=None):
    name = name or selected()
    p = dict(BUILTIN[DEFAULT])
    if name in BUILTIN:
        p.update(BUILTIN[name])
    else:
        data = _toml(os.path.join(THEMES_DIR, f"{name}.toml"))
        if not data:
            name = DEFAULT  # missing or broken file: stay usable
        if "surface0" in data and "surface" not in data:
            data["surface"] = data["surface0"]
        for k in TOKENS:
            v = _hex(data.get(k))
            if v:
                p[k] = v
    return derive(p, name)


def derive(p, name):
    p["surface0"] = p["surface"]
    p["dark"] = luminance(p["base"]) < 0.4
    p["crust"] = mix(p["mantle"], "#000000" if p["dark"] else "#ffffff", 0.25)
    p["surface1"] = mix(p["surface"], p["text"], 0.08)
    p["muted"] = mix(p["subtext"], p["base"], 0.35)
    p["border"] = mix(p["overlay"], p["base"], 0.15)
    p["on_accent"] = "#000000" if luminance(p["accent"]) > 0.45 else "#ffffff"
    if luminance(p["accent"]) > 0.25 and p["dark"]:
        p["on_accent"] = p["base"]
    # Paper for HTML mail: most newsletters assume a light page.
    p["paper"] = mix(p["text"], "#ffffff", 0.55) if p["dark"] else "#ffffff"
    p["ink"] = "#1f1f1f"
    p["name"] = name
    return p


# Calendar color cycle taken from the palette, so calendars match the rice.
def cycle(p):
    return [p["accent"], p["cyan"], p["green"], p["yellow"], p["magenta"],
            p["blue"], p["red"]]


def css(p):
    P = p
    return f"""
* {{ outline-color: {P['accent']}; }}
window, .root {{
  background-color: {P['base']};
  color: {P['text']};
  font-family: "JetBrainsMono Nerd Font", "JetBrains Mono", monospace;
  font-size: 10.5pt;
}}
tooltip, tooltip.background {{
  background-color: {P['mantle']}; color: {P['text']};
  border: 1px solid {P['border']}; border-radius: 6px;
}}
tooltip label {{ color: {P['text']}; }}
headerbar, .topbar {{
  background-color: {P['mantle']};
  border-bottom: 1px solid {P['surface0']};
  box-shadow: none; min-height: 42px; padding: 0 8px;
}}
headerbar windowcontrols button {{ color: {P['subtext']}; min-width: 22px; min-height: 22px; padding: 0; }}
headerbar windowcontrols button:hover {{ color: {P['red']}; background: none; }}
scrollbar {{ background: transparent; border: none; }}
scrollbar slider {{ background-color: {P['surface1']}; min-width: 4px; min-height: 4px; border-radius: 4px; border: none; }}
scrollbar slider:hover {{ background-color: {P['overlay']}; }}
paned > separator {{ background-color: {P['surface0']}; min-width: 1px; min-height: 1px; }}
separator {{ background-color: {P['surface0']}; }}

/* ── inputs (rofi inputbar look) ─────────────────────────────── */
entry, .searchbar {{
  background-color: {P['crust']}; color: {P['text']};
  border: 1px solid {P['surface0']}; border-radius: 8px;
  padding: 4px 10px; min-height: 26px; box-shadow: none;
  caret-color: {P['accent']};
}}
entry:focus-within {{ border-color: {P['accent']}; }}
entry > text > placeholder, text > placeholder {{ color: {P['muted']}; }}
entry image {{ color: {P['accent']}; }}
textview, textview text {{ background-color: {P['crust']}; color: {P['text']}; caret-color: {P['accent']}; }}
selection {{ background-color: {rgba(P['accent'], 0.35)}; color: {P['text']}; }}

/* ── buttons ─────────────────────────────────────────────────── */
button {{
  background: none; background-color: transparent; color: {P['subtext']};
  border: 1px solid transparent; border-radius: 6px; box-shadow: none;
  padding: 3px 9px; min-height: 22px; text-shadow: none;
}}
button:hover {{ background-color: {P['surface0']}; color: {P['text']}; }}
button:active, button:checked {{ background-color: {P['surface1']}; color: {P['accent']}; }}
button.icon {{ padding: 3px 7px; font-size: 11.5pt; }}
button.outlined {{ border-color: {P['border']}; }}
button.outlined:hover {{ border-color: {P['accent']}; }}
button.primary {{
  background-color: {P['accent']}; color: {P['on_accent']}; font-weight: bold;
  border-color: {P['accent']};
}}
button.primary:hover {{ background-color: {mix(P['accent'], P['text'], 0.18)}; color: {P['on_accent']}; }}
button.danger:hover {{ color: {P['red']}; border-color: {P['red']}; }}
button.pill {{ border-radius: 999px; border-color: {P['border']}; padding: 2px 12px; }}
button.pill.on {{ border-color: {P['accent']}; color: {P['accent']}; background-color: {rgba(P['accent'], 0.12)}; }}
button.yes.on {{ border-color: {P['green']}; color: {P['green']}; background-color: {rgba(P['green'], 0.12)}; }}
button.no.on {{ border-color: {P['red']}; color: {P['red']}; background-color: {rgba(P['red'], 0.12)}; }}
button.maybe.on {{ border-color: {P['yellow']}; color: {P['yellow']}; background-color: {rgba(P['yellow'], 0.12)}; }}

/* ── fieldset (box with the label cut into its border) ───────── */
.fieldset {{
  border: 1px solid {P['border']}; border-radius: 6px;
  padding: 14px 10px 10px 10px;
}}
.fieldset.accent {{ border-color: {P['accent']}; }}
.fieldset-title {{
  color: {P['subtext']}; font-size: 9pt; letter-spacing: 1px;
  padding: 0 6px; background-color: {P['base']};
}}
.on-mantle .fieldset-title {{ background-color: {P['mantle']}; }}
.fieldset.accent + .fieldset-title, .fieldset-title.accent {{ color: {P['accent']}; font-weight: bold; }}

/* ── sidebar ─────────────────────────────────────────────────── */
.sidebar {{ background-color: {P['mantle']}; border-right: 1px solid {P['surface0']}; }}
.brand {{ color: {P['accent']}; font-weight: 800; letter-spacing: 3px; font-size: 11pt; }}
.brand-sub {{ color: {P['muted']}; font-size: 9pt; }}
.nav {{ background: transparent; }}
.nav row {{
  background: transparent; color: {P['subtext']};
  border-radius: 6px; padding: 5px 10px; margin: 1px 0;
  border-left: 2px solid transparent;
}}
.nav row:hover {{ background-color: {P['surface0']}; color: {P['text']}; }}
.nav row:selected {{
  background-color: {rgba(P['accent'], 0.13)}; color: {P['accent']};
  border-left-color: {P['accent']};
}}
.nav row:selected label {{ color: {P['accent']}; }}
.nav .glyph {{ min-width: 18px; }}
.count {{ color: {P['accent']}; font-weight: bold; font-size: 9pt; }}
.nextup-time {{ color: {P['cyan']}; font-weight: bold; }}
.nextup-title {{ color: {P['text']}; }}
.nextup-meta {{ color: {P['muted']}; font-size: 9pt; }}

/* ── message list ────────────────────────────────────────────── */
.list-pane {{ background-color: {P['base']}; }}
.list-header {{ padding: 10px 14px 6px 14px; }}
.view-title {{ color: {P['accent']}; font-weight: bold; letter-spacing: 2px; }}
.view-meta {{ color: {P['muted']}; font-size: 9pt; }}
list.threads {{ background: transparent; }}
list.threads row {{
  padding: 9px 14px 9px 12px; border-bottom: 1px solid {rgba(P['surface0'], 0.7)};
  border-left: 2px solid transparent; background: transparent;
}}
list.threads row:hover {{ background-color: {rgba(P['surface0'], 0.55)}; }}
list.threads row:selected {{ background-color: {P['surface0']}; border-left-color: {P['accent']}; }}
.t-from {{ color: {P['subtext']}; }}
.unread .t-from {{ color: {P['text']}; font-weight: bold; }}
.t-date {{ color: {P['muted']}; font-size: 9pt; }}
.unread .t-date {{ color: {P['accent']}; }}
.t-subject {{ color: {P['subtext']}; }}
.unread .t-subject {{ color: {P['text']}; }}
.t-snippet {{ color: {P['muted']}; font-size: 9.5pt; }}
.t-count {{ color: {P['muted']}; font-size: 9pt; }}
.t-dot {{ color: {P['accent']}; font-size: 8pt; }}
.t-star {{ color: {P['yellow']}; }}
.t-att {{ color: {P['muted']}; }}
.chip {{
  color: {P['cyan']}; border: 1px solid {rgba(P['cyan'], 0.45)}; border-radius: 4px;
  padding: 0 5px; font-size: 8.5pt;
}}
.more {{ color: {P['muted']}; font-size: 9pt; }}

/* ── reader ──────────────────────────────────────────────────── */
.reader-head {{ padding: 12px 18px 8px 18px; border-bottom: 1px solid {P['surface0']}; }}
.subject {{ color: {P['text']}; font-weight: bold; font-size: 13pt; }}
.empty-glyph {{ color: {P['surface1']}; font-size: 54pt; }}
.empty-title {{ color: {P['subtext']}; font-weight: bold; letter-spacing: 2px; }}
.empty-hint {{ color: {P['muted']}; font-size: 9.5pt; }}
.banner {{ background-color: {rgba(P['yellow'], 0.10)}; color: {P['yellow']}; border-radius: 6px; padding: 4px 10px; font-size: 9.5pt; }}

/* ── footer (popup-style key hints) ──────────────────────────── */
.footer {{ background-color: {P['mantle']}; border-top: 1px solid {P['surface0']}; padding: 5px 14px; }}
.status {{ color: {P['green']}; font-weight: bold; font-size: 9.5pt; }}
.status.busy {{ color: {P['yellow']}; }}
.status.error {{ color: {P['red']}; }}
.hints {{ color: {P['muted']}; font-size: 9.5pt; }}
.key {{ color: {P['subtext']}; }}

/* ── calendar ────────────────────────────────────────────────── */
.cal-title {{ color: {P['accent']}; font-weight: bold; letter-spacing: 2px; }}
.cal-range {{ color: {P['text']}; font-weight: bold; font-size: 12pt; }}
.day-col {{ min-width: 120px; }}
.day-col.today .fieldset {{ border-color: {P['accent']}; }}
.day-col.today .fieldset-title {{ color: {P['accent']}; font-weight: bold; }}
.day-col.past {{ opacity: 0.6; }}
.event {{
  background-color: {P['mantle']}; border-radius: 5px; padding: 5px 8px 5px 8px;
  border-left: 3px solid {P['accent']};
}}
.event:hover {{ background-color: {P['surface0']}; }}
.event-time {{ color: {P['muted']}; font-size: 8.5pt; }}
.event-title {{ color: {P['text']}; font-size: 9.5pt; }}
.event.declined .event-title {{ text-decoration: line-through; color: {P['muted']}; }}
.event.tentative {{ border-left-style: dashed; }}
.allday {{ border-radius: 4px; padding: 2px 7px; font-size: 9pt; }}
.now-line {{ color: {P['red']}; font-size: 8.5pt; font-weight: bold; }}
.mini-head {{ color: {P['muted']}; font-size: 8.5pt; }}
.mini button {{ min-width: 26px; min-height: 22px; padding: 0; font-size: 9pt; color: {P['subtext']}; border-radius: 5px; }}
.mini button.other {{ color: {P['surface1']}; }}
.mini button.inweek {{ background-color: {rgba(P['accent'], 0.10)}; }}
.mini button.today {{ color: {P['on_accent']}; background-color: {P['accent']}; font-weight: bold; }}
.mini-month {{ color: {P['text']}; font-weight: bold; }}
.calrow label.dot {{ font-size: 11pt; }}
.calrow label.name {{ color: {P['subtext']}; }}
.calrow.off label.name {{ color: {P['muted']}; }}
/* the popover node also covers the shadow's margin: a system theme that paints it
   would draw a second, bigger box around the contents */
popover, popover.background {{ background: none; border: none; box-shadow: none; padding: 0; }}
popover > contents {{
  background-color: {P['mantle']}; color: {P['text']}; border: 1px solid {P['border']};
  border-radius: 8px; padding: 12px; box-shadow: 0 6px 24px rgba(0,0,0,0.35);
}}
popover > arrow {{ background-color: {P['mantle']}; border: 1px solid {P['border']}; }}
.pop-title {{ font-weight: bold; font-size: 12pt; color: {P['text']}; }}
.pop-meta {{ color: {P['subtext']}; }}
.pop-dim {{ color: {P['muted']}; font-size: 9pt; }}
.accent-text {{ color: {P['accent']}; }}
.green {{ color: {P['green']}; }}
.red {{ color: {P['red']}; }}
.yellow {{ color: {P['yellow']}; }}
.cyan {{ color: {P['cyan']}; }}
.muted {{ color: {P['muted']}; }}

{{CALS}}
button.bare {{ padding: 0; border: none; background: none; }}
button.event {{ padding: 5px 8px; min-height: 0; }}
button.calrow {{ padding: 3px 6px; }}
button.seg {{ border-radius: 0; padding: 2px 12px; border-color: {P['border']}; color: {P['subtext']}; }}
button.seg.first {{ border-radius: 6px 0 0 6px; }}
button.seg.last {{ border-radius: 0 6px 6px 0; }}
button.seg.on {{ color: {P['accent']}; border-color: {P['accent']}; background-color: {rgba(P['accent'], 0.12)}; }}
.month-cell {{ background-color: {P['mantle']}; border: 1px solid {P['surface0']}; border-radius: 6px; padding: 4px 5px; }}
.month-cell.other {{ opacity: 0.45; }}
.month-cell.today {{ border-color: {P['accent']}; }}
.month-day {{ color: {P['subtext']}; font-size: 9pt; font-weight: bold; }}
.month-cell.today .month-day {{ color: {P['accent']}; }}
button.chip {{ padding: 0 4px; min-height: 0; border-width: 0 0 0 2px; border-style: solid; border-radius: 3px; background: none; }}
button.chip:hover {{ background-color: {P['surface0']}; }}
button.chip label {{ font-size: 8.5pt; color: {P['text']}; }}
button.chip.declined label {{ text-decoration: line-through; color: {P['muted']}; }}
button.more-link {{ padding: 0 4px; min-height: 0; border: none; background: none; color: {P['muted']}; font-size: 8.5pt; }}
button.agenda-row {{ padding: 5px 8px; border-width: 0 0 0 3px; border-style: solid; border-radius: 5px; background-color: {P['mantle']}; }}
button.agenda-row:hover {{ background-color: {P['surface0']}; }}
.agenda-time {{ color: {P['subtext']}; font-size: 9.5pt; min-width: 120px; }}
.agenda-title {{ color: {P['text']}; }}
.agenda-loc {{ color: {P['muted']}; font-size: 9pt; }}
.agenda-day.today .fieldset {{ border-color: {P['accent']}; }}
.agenda-day.today .fieldset-title {{ color: {P['accent']}; font-weight: bold; }}
menubutton.outlined > button {{ border: 1px solid {P['border']}; border-radius: 6px; padding: 2px 10px; }}
dropdown > button {{ border: 1px solid {P['border']}; border-radius: 6px; padding: 2px 10px; background-color: {P['base']}; }}
dropdown > button:hover {{ border-color: {P['accent']}; }}
.busy-row-name {{ color: {P['subtext']}; font-size: 9pt; }}
.slot {{ color: {P['green']}; font-weight: bold; }}

/* ── compose ─────────────────────────────────────────────────── */
.compose {{ padding: 14px 16px 10px 16px; }}
.field-label {{ color: {P['muted']}; font-size: 9pt; min-width: 64px; }}
.compose textview {{ padding: 10px; border-radius: 8px; }}
.compose-body {{ border: 1px solid {P['surface0']}; border-radius: 8px; }}
.formatbar {{ padding: 2px 0; }}
.formatbar button.fmt {{ padding: 2px 8px; min-height: 24px; font-size: 10.5pt; }}
.formatbar separator {{ background-color: {P['surface1']}; min-width: 1px; margin-top: 5px; margin-bottom: 5px; }}
checkbutton {{ color: {P['subtext']}; padding: 2px 0; }}
checkbutton check {{
  background-color: {P['crust']}; border: 1px solid {P['border']}; border-radius: 4px;
  min-width: 14px; min-height: 14px; margin-right: 6px; color: {P['on_accent']};
}}
checkbutton check:checked {{ background-color: {P['accent']}; border-color: {P['accent']}; }}
checkbutton:hover check {{ border-color: {P['accent']}; }}
emoji-chooser, popover.emoji-picker > contents {{ background-color: {P['mantle']}; }}
popover.emoji-picker entry {{ margin-bottom: 4px; }}
popover.emoji-picker scrolledwindow {{ background-color: {P['mantle']}; }}
popover.emoji-picker .emoji-toolbar button {{ min-width: 28px; }}
popover.emoji-picker emoji {{ border-radius: 6px; }}
popover.emoji-picker emoji:hover, popover.emoji-picker emoji:focus {{ background-color: {P['surface0']}; }}
popover.suggest > contents {{ padding: 4px; }}
button.suggest-row, button.pick-row {{ padding: 4px 8px; border: none; background: none; border-radius: 5px; min-height: 0; }}
button.suggest-row.sel, button.pick-row.sel, button.suggest-row:hover, button.pick-row:hover, button.pick-row:focus-visible {{ background-color: {rgba(P['accent'], 0.14)}; }}
.suggest-name {{ color: {P['text']}; }}
.suggest-addr {{ color: {P['muted']}; font-size: 9pt; }}
button.more-btn {{ margin: 8px 14px 12px 14px; border: 1px dashed {P['border']}; color: {P['subtext']}; background: none; border-radius: 6px; }}
button.more-btn:hover {{ border-color: {P['accent']}; color: {P['accent']}; }}
.tabs {{ padding: 0 10px 6px 10px; border-bottom: 1px solid {rgba(P['surface0'], 0.7)}; }}
button.tab {{ padding: 2px 8px; min-height: 0; border: none; border-bottom: 2px solid transparent; border-radius: 0;
  background: none; color: {P['subtext']}; font-size: 9.5pt; }}
button.tab:hover {{ color: {P['text']}; }}
button.tab.on {{ color: {P['accent']}; border-bottom-color: {P['accent']}; }}
.tab-count {{ color: {P['on_accent']}; background-color: {P['accent']}; border-radius: 999px; padding: 0 5px; font-size: 8pt; }}
list.threads row.checked {{ background-color: {rgba(P['accent'], 0.10)}; }}
list.threads row.checked:selected {{ background-color: {rgba(P['accent'], 0.18)}; }}
.t-check {{ color: {P['accent']}; font-size: 9pt; }}
.day-col.drop-hover .fieldset, .month-cell.drop-hover {{ border-color: {P['accent']}; background-color: {rgba(P['accent'], 0.08)}; }}
button.undo {{ padding: 0 10px; min-height: 0; border: 1px solid {P['accent']}; color: {P['accent']}; background: none; border-radius: 999px; font-size: 9pt; }}
window.preview {{ background-color: {P['base']}; }}
.preview-head {{ padding: 8px 12px; background-color: {P['mantle']}; border-bottom: 1px solid {P['border']}; }}
.preview-name {{ font-weight: bold; color: {P['text']}; }}
.preview-paper {{ box-shadow: 0 2px 10px {rgba('#000000', 0.35)}; }}
textview.preview-text, textview.preview-text text {{ background-color: {P['base']}; color: {P['text']}; padding: 16px; }}
.preview-icon {{ font-size: 48pt; color: {P['muted']}; }}
.drop-zone {{ background-color: {rgba(P['accent'], 0.12)}; border: 2px dashed {P['accent']}; border-radius: 10px; margin: 10px; }}
.drop-zone label {{ color: {P['accent']}; font-size: 14pt; font-weight: bold; }}
.attach-chip {{ background-color: {P['surface0']}; border-radius: 6px; padding: 2px 4px 2px 10px; color: {P['subtext']}; font-size: 9pt; }}

/* ── help overlay ────────────────────────────────────────────── */
.help {{ background-color: {rgba(P['crust'], 0.985)}; }}
.help-title {{ color: {P['magenta']}; font-weight: bold; }}
.help-key {{ color: {P['magenta']}; }}
.help-desc {{ color: {P['text']}; }}

/* ── onboarding ──────────────────────────────────────────────── */
.onboard-title {{ color: {P['accent']}; font-weight: 800; letter-spacing: 4px; font-size: 16pt; }}
.onboard-text {{ color: {P['subtext']}; }}
"""


def css_full(p):
    cals = []
    for i, c in enumerate(cycle(p)):
        cals.append(f".cal{i} {{ border-left-color: {c}; }}\n"
                    f"label.dot.cal{i}, .pop-dim.cal{i} {{ color: {c}; }}\n"
                    f".allday.cal{i} {{ background-color: {rgba(c, 0.16)}; color: {c}; }}")
    return css(p).replace("{CALS}", "\n".join(cals))


class Watcher:
    """Calls back with a fresh palette when config.toml or a theme file changes."""

    def __init__(self, callback):
        self._cb = callback
        self._pending = 0
        self._monitors = []
        for d in (CONFIG_DIR, THEMES_DIR):
            os.makedirs(d, exist_ok=True)
            try:
                m = Gio.File.new_for_path(d).monitor_directory(Gio.FileMonitorFlags.WATCH_MOVES, None)
            except GLib.Error:
                continue
            m.connect("changed", self._changed)
            self._monitors.append(m)

    def _changed(self, _m, f, other, _ev):
        names = {x.get_basename() for x in (f, other) if x}
        if not any(n and n.endswith(".toml") for n in names):
            return
        if self._pending:
            GLib.source_remove(self._pending)
        self._pending = GLib.timeout_add(250, self._fire)

    def _fire(self):
        self._pending = 0
        self._cb(load())
        return False
