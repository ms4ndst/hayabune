"""Spell checking in the composer and the signature editor (WebKit + Hunspell).

WebKit ships with spell checking off; it needs an explicit language list.
The choice is the "spell_langs" setting: a list of Hunspell codes such as
["en_GB", "sv_SE"]; an empty list turns spelling off. Unset, Hayabune uses
the dictionary that matches your locale.
"""
import locale
import os

DIRS = ("/usr/share/hunspell", "/usr/share/myspell")

NAMES = {
    "en_US": "English (US)", "en_GB": "English (UK)", "en_AU": "English (Australia)",
    "en_CA": "English (Canada)", "en_ZA": "English (South Africa)",
    "sv_SE": "Svenska", "sv_FI": "Svenska (Finland)", "nb_NO": "Norsk bokmål",
    "nn_NO": "Norsk nynorsk", "da_DK": "Dansk", "fi_FI": "Suomi", "is_IS": "Íslenska",
    "de_DE": "Deutsch", "de_AT": "Deutsch (Österreich)", "de_CH": "Deutsch (Schweiz)",
    "fr_FR": "Français", "es_ES": "Español", "it_IT": "Italiano", "nl_NL": "Nederlands",
    "pl_PL": "Polski", "pt_PT": "Português", "pt_BR": "Português (Brasil)",
    "ja_JP": "日本語",
}


def installed():
    """Codes of the dictionaries on this system. Distributions add many regional
    symlinks (en_AG -> en_GB); only real files are listed."""
    found = set()
    for d in DIRS:
        try:
            files = os.listdir(d)
        except OSError:
            continue
        for f in files:
            if f.endswith(".dic") and not os.path.islink(os.path.join(d, f)) \
                    and os.path.exists(os.path.join(d, f[:-4] + ".aff")):
                found.add(f[:-4])
    return sorted(found, key=lambda c: name(c).lower())


def name(code):
    return NAMES.get(code, code)


def default():
    have = installed()
    loc = (locale.getlocale()[0] or os.environ.get("LANG", "")).split(".")[0]
    if loc in have:
        return [loc]
    same = [c for c in have if c.split("_")[0] == loc.split("_")[0]]
    return same[:1] or have[:1]


def chosen(settings):
    langs = settings.get("spell_langs")
    if langs is None:
        return default()
    have = set(installed())
    return [c for c in langs if c in have]


def apply(settings):
    """Set WebKit's spelling languages; open editors pick it up at once."""
    import gi
    gi.require_version("WebKit", "6.0")
    from gi.repository import WebKit
    ctx = WebKit.WebContext.get_default()
    langs = chosen(settings)
    if langs:
        ctx.set_spell_checking_languages(langs)
    ctx.set_spell_checking_enabled(bool(langs))
    return langs
