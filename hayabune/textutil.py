"""Small text helpers shared by the mail parser, renderer and composer."""
import html as _html
import re
from html.parser import HTMLParser


def squash(s):
    return re.sub(r"\s+", " ", s or "").strip()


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
