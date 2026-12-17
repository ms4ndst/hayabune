"""Small text helpers shared by the mail parser, renderer and composer."""
import html as _html
import re
from html.parser import HTMLParser


def squash(s):
    return re.sub(r"\s+", " ", s or "").strip()


def show_addr(name, addr):
    """'Name <addr>' for people to read and edit. email.utils.formataddr is for
    mail headers: it turns "Sandström" into =?utf-8?q?Sandstr=C3=B6m?=."""
    if not name:
        return addr
    if re.search(r'[][\\()<>@,:;".]', name):
        name = '"' + re.sub(r'(["\\])', r"\\\1", name) + '"'
    return f"{name} <{addr}>"


class _Text(HTMLParser):
    BLOCK = {"p", "div", "br", "tr", "li", "h1", "h2", "h3", "h4", "h5", "h6",
             "blockquote", "table", "section", "article", "header", "footer"}
    SKIP = {"style", "script", "head", "title"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.skip += 1
        elif tag in self.BLOCK:
            self.out.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP:
            self.skip = max(0, self.skip - 1)
        elif tag in self.BLOCK:
            self.out.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.out.append(data)


def html_to_text(h):
    if not h:
        return ""
    p = _Text()
    try:
        p.feed(h)
        p.close()
    except Exception:
        return squash(re.sub(r"<[^>]+>", " ", h))
    text = "".join(p.out).replace("\xa0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n\s*\n+", "\n\n", text)
    return text.strip()


URL = re.compile(r"(https?://[^\s<>\"']+[^\s<>\"'.,;:!?)\]])")


def linkify(text):
    out = []
    for line in (text or "").splitlines():
        esc = _html.escape(line)
        esc = URL.sub(r'<a href="\1">\1</a>', esc)
        cls = "quote" if line.lstrip().startswith(">") else ""
        out.append(f'<span class="{cls}">{esc}</span>' if cls else esc)
    return "\n".join(out)


def human_size(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024


# ── sanitizing received HTML before it goes into the composer ─────────────
_DROP = {"script", "style", "head", "title", "meta", "link", "base", "iframe", "frame",
         "frameset", "object", "embed", "applet", "form", "input", "button", "select",
         "textarea", "svg", "math", "template", "noscript"}
_VOID = {"br", "hr", "img", "col", "area", "wbr"}
_URL_ATTRS = {"href", "src", "background", "action", "poster", "srcset"}


class _Sanitizer(HTMLParser):
    def __init__(self, park_remote):
        super().__init__(convert_charrefs=False)
        self.out, self.skip, self.park = [], 0, park_remote

    def handle_starttag(self, tag, attrs):
        if tag in _DROP:
            if tag not in _VOID:
                self.skip += 1
            return
        if self.skip or tag in ("html", "body"):
            return
        keep = []
        for k, v in attrs:
            k = k.lower()
            v = v or ""
            if k.startswith("on") or k in ("srcset", "formaction"):
                continue
            if k in _URL_ATTRS and re.match(r"\s*(javascript|vbscript|data:text/html)", v, re.I):
                continue
            if k == "style" and re.search(r"expression\(|javascript:|url\(\s*['\"]?\s*https?:", v, re.I):
                continue
            if self.park and tag == "img" and k == "src" and re.match(r"\s*https?:", v, re.I):
                k = "data-hb-src"  # remote image: not loaded while composing, restored on send
            keep.append(f' {k}="{_html.escape(v, quote=True)}"')
        self.out.append(f"<{tag}{''.join(keep)}>")

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if tag in _DROP:
            self.skip = max(0, self.skip - 1)
            return
        if self.skip or tag in ("html", "body") or tag in _VOID:
            return
        self.out.append(f"</{tag}>")

    def handle_data(self, data):
        if not self.skip:
            self.out.append(_html.escape(data, quote=False))

    def handle_entityref(self, name):
        if not self.skip:
            self.out.append(f"&{name};")

    def handle_charref(self, name):
        if not self.skip:
            self.out.append(f"&#{name};")


def sanitize_html(h, park_remote=True):
    """Body content of an email, safe to place inside our editor page."""
    p = _Sanitizer(park_remote)
    try:
        p.feed(h or "")
        p.close()
    except Exception:
        return _html.escape(html_to_text(h)).replace("\n", "<br>")
    return "".join(p.out)


def text_to_html(t):
    return linkify(t or "").replace("\n", "<br>")
