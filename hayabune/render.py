"""A conversation as one HTML document for WebKit.

Safety model: every HTML mail sits in a sandboxed srcdoc iframe without
allow-scripts, and the page's Content-Security-Policy (inherited by the
iframes) forbids scripts other than our own nonce'd resizer, and forbids
remote images unless the user asks for them. Links never navigate the view:
the window opens them in the browser.
"""
import base64
import html
import re
import secrets
from datetime import datetime

from .textutil import human_size, linkify

REMOTE_IMG = re.compile(r"""(<img[^>]+src\s*=\s*["']?(https?:|//)|url\(\s*["']?(https?:|//))""", re.I)
# protocol-relative addresses (//host/x.png) would resolve against about:srcdoc
# Hayabune shows mail on light "paper"; a mail's dark-mode rules (WebKit reports
# dark because the desktop is) would turn its text light on that paper.
DARK_MQ = re.compile(r"prefers-color-scheme\s*:\s*dark", re.I)
# viewport units inside the frame follow the frame's own height, which we keep
# growing to fit: turn them into fixed sizes (a 900 px "viewport")
VH = re.compile(r"(?<![\w.-])(\d*\.?\d+)(d|s|l)?vh\b", re.I)
PROTO_REL = re.compile(r"""((?:\bsrc|\bbackground|\bsrcset)\s*=\s*["']?|url\(\s*["']?)//(?=[\w.-])""", re.I)


def has_remote_images(messages):
    return any(m.html and REMOTE_IMG.search(m.html) for m in messages)


def _inline_cids(m):
    h = m.html
    for cid, (ctype, data) in m.inline.items():
        uri = f"data:{ctype};base64,{base64.b64encode(data).decode()}"
        h = h.replace(f"cid:{cid}", uri)
    return h


def _when(d):
    now = datetime.now().astimezone()
    if d.date() == now.date():
        return d.strftime("%H:%M")
    if d.year == now.year:
        return d.strftime("%a %d %b · %H:%M")
    return d.strftime("%d %b %Y · %H:%M")


def _people(lst):
    return ", ".join(html.escape(n or a) for n, a in lst)


def _recipients(m, me="", shown=3):
    """One short line ("to Ada, Kenji, Mira +12 more"); click it for everyone, with addresses."""
    people = [(n, a) for n, a in m.to] + [(n, a) for n, a in m.cc]
    if not people:
        return '<div class="meta">to —</div>'
    me = me.lower()
    short = ", ".join("me" if a.lower() == me else html.escape(n.split(" ")[0] if n else a)
                      for n, a in people[:shown])
    more = len(people) - shown
    full_list = lambda lst: ", ".join(  # noqa: E731
        html.escape(f"{n} <{a}>" if n else a) for n, a in lst)
    full = "to " + full_list(m.to) + (f"<br>cc {full_list(m.cc)}" if m.cc else "")
    cc_note = " (incl. cc)" if m.cc and more <= 0 else ""
    hint = f' <span class="more">+{more} more</span>' if more > 0 else f' <span class="more">details</span>'
    return (f'<div class="meta rcpt" title="show all recipients"><span class="short">to {short}{cc_note}{hint}'
            f'</span><span class="full">{full} <span class="more">less</span></span></div>')


def _invite_card(i, inv, status):
    s, e = inv["DTSTART"], inv["DTEND"]
    if inv.get("DTSTART_ALLDAY"):
        when = s.strftime("%A %d %B %Y") + " · all day"
    elif s.date() == e.date():
        when = f"{s:%A %d %B %Y · %H:%M} – {e:%H:%M}"
    else:
        when = f"{s:%a %d %b %H:%M} – {e:%a %d %b %H:%M}"
    rows = [f'<div class="inv-title">\uf073 {html.escape(inv.get("SUMMARY") or "(no title)")}</div>',
            f'<div class="inv-meta">{html.escape(when)}</div>']
    if inv.get("LOCATION"):
        rows.append(f'<div class="inv-meta">\uf041 {html.escape(inv["LOCATION"])}</div>')
    if inv.get("ORGANIZER"):
        n = len(inv.get("ATTENDEES", []))
        rows.append(f'<div class="inv-meta">organizer {html.escape(inv["ORGANIZER"])}'
                    + (f" · {n} guests" if n else "") + "</div>")
    if status is None:
        acts = '<span class="inv-dim">not in your Google Calendar yet</span>'
    elif status == "":
        acts = '<span class="inv-dim">checking your calendar…</span>'
    else:
        acts = '<span class="inv-dim">going?</span>' + "".join(
            f'<a class="rsvp {cls}{" on" if status == st else ""}" href="hayabune-rsvp:{st}/{i}">{text}</a>'
            for st, text, cls in (("accepted", "yes", "yes"), ("tentative", "maybe", "maybe"),
                                  ("declined", "no", "no")))
    return f'<div class="invite">{"".join(rows)}<div class="inv-acts">{acts}</div></div>'


def thread_html(messages, p, show_images=False, me="", rsvp=None):
    rsvp = rsvp or {}
    nonce = secrets.token_hex(8)
    img = "data: https: http:" if show_images else "data:"
    csp = (f"default-src 'none'; style-src 'unsafe-inline' data: https:; img-src {img}; "
           f"font-src data:; script-src 'nonce-{nonce}'; frame-src about: data:;")
    parts = []
    last = len(messages) - 1
    for i, m in reversed(list(enumerate(messages))):  # newest on top
        opened = i == last or m.unread
        who = html.escape(m.from_name or m.from_email)
        addr = html.escape(m.from_email)
        snippet = html.escape(" ".join(m.body_text.split())[:160])
        if m.html:
            doc = DARK_MQ.sub("prefers-color-scheme: hayabune-never", PROTO_REL.sub(r"\1https://", _inline_cids(m)))
            doc = VH.sub(lambda mm: f"{float(mm.group(1)) * 9:g}px", doc)
            style = (f"<base target=\"_blank\"><meta name=\"referrer\" content=\"no-referrer\"><meta name=\"color-scheme\" content=\"light only\">"
                     f"<style>:root{{color-scheme:light only}} html{{background:{p['paper']};color:{p['ink']};}}"
                     "html,body{height:auto!important;min-height:0!important;overflow-y:hidden!important}"
                     "body{margin:0;padding:18px 20px;font-family:system-ui,sans-serif;"
                     "font-size:14px;line-height:1.5;overflow-wrap:anywhere;}"
                     "img{max-width:100%;height:auto;} table{max-width:100%!important;}</style>")
            if re.search(r"<head[^>]*>", doc, re.I):
                doc = re.sub(r"(<head[^>]*>)", lambda mm: mm.group(1) + style, doc, count=1, flags=re.I)
            else:
                doc = style + doc
            body = (f'<iframe class="paper" sandbox="allow-same-origin allow-popups '
                    f'allow-popups-to-escape-sandbox" srcdoc="{html.escape(doc, quote=True)}"></iframe>')
        else:
            body = f'<pre class="plain">{linkify(m.text)}</pre>'
        atts = ""
        if m.attachments:
            from .preview import thumbnail
            thumbs = ""
            for j, a in enumerate(m.attachments[:12]):
                t = thumbnail(a)
                if t:
                    b64 = base64.b64encode(t).decode()
                    thumbs += (f'<a class="thumb" href="hayabune-att:{i}/{j}" title="{html.escape(a.filename)}">'
                               f'<img src="data:image/png;base64,{b64}" alt=""></a>')
            chips = "".join(
                f'<a class="att" href="hayabune-att:{i}/{j}"> {html.escape(a.filename)}'
                f' <span>{human_size(a.size)}</span></a>'
                for j, a in enumerate(m.attachments))
            atts = (f'<div class="thumbs">{thumbs}</div>' if thumbs else "") + f'<div class="atts">{chips}</div>'
        star = '<span class="star"></span>' if m.starred else ""
        parts.append(f"""
<details class="msg"{' open' if opened else ''} data-i="{i}">
  <summary>
    <div class="row"><span class="from">{who}</span><span class="addr">&lt;{addr}&gt;</span>
      <span class="date">{star}{_when(m.date)}</span></div>
    {_recipients(m, me)}
    <div class="snip">{snippet}</div>
  </summary>
  <div class="body">{_invite_card(i, m.invite, rsvp.get(i, "")) if m.invite else ""}{body}{atts}
    <div class="acts"><a href="hayabune-act:reply/{i}"> reply</a>
      <a href="hayabune-act:replyall/{i}"> reply all</a>
      <a href="hayabune-act:forward/{i}"> forward</a></div>
  </div>
</details>""")
    font = '"JetBrainsMono Nerd Font","JetBrains Mono",monospace'
    return f"""<!doctype html><html><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="{csp}">
<meta name="referrer" content="no-referrer">
<style>
html,body{{background:{p['base']};color:{p['text']};}}
body{{margin:0;padding:6px 18px 60px 18px;font:13.5px/1.55 {font};}}
a{{color:{p['accent']};text-decoration:none}} a:hover{{text-decoration:underline}}
details.msg{{border:1px solid {p['border']};border-radius:6px;margin:12px 0;background:{p['base']};}}
details.msg[open]{{border-color:{p['border']};}}
summary{{list-style:none;cursor:pointer;padding:10px 14px;}}
summary::-webkit-details-marker{{display:none}}
.row{{display:flex;gap:8px;align-items:baseline}}
.from{{font-weight:bold;color:{p['text']}}}
.addr{{color:{p['muted']};font-size:12px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}}
.date{{margin-left:auto;color:{p['muted']};font-size:12px;white-space:nowrap}}
.star{{color:{p['yellow']};margin-right:8px}}
.meta{{color:{p['muted']};font-size:12px;margin-top:2px}}
.rcpt{{cursor:pointer}} .rcpt .full{{display:none}} .rcpt.open .short{{display:none}}
.rcpt.open .full{{display:inline;user-select:text}}
.rcpt .short{{display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}
.rcpt .more{{color:{p['accent']};margin-left:4px}} .rcpt:hover .more{{text-decoration:underline}}
.snip{{color:{p['muted']};font-size:12px;margin-top:4px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}
details[open] .snip{{display:none}}
details:not([open]) .meta{{display:none}}
.body{{padding:0 14px 12px 14px}}
iframe.paper{{width:100%;border:0;border-radius:6px;background:{p['paper']};display:block;min-height:60px}}
pre.plain{{white-space:pre-wrap;overflow-wrap:anywhere;font:inherit;margin:4px 0 0 0;color:{p['text']}}}
pre.plain .quote{{color:{p['muted']}}}
.atts{{display:flex;flex-wrap:wrap;gap:8px;margin-top:12px}}
a.att{{border:1px solid {p['border']};border-radius:6px;padding:4px 10px;color:{p['subtext']};font-size:12px}}
a.att span{{color:{p['muted']}}}
.thumbs{{display:flex;flex-wrap:wrap;gap:8px;margin-top:12px}}
a.thumb img{{display:block;max-height:140px;max-width:260px;border-radius:6px;border:1px solid {p['border']}}}
a.thumb:hover img{{border-color:{p['accent']}}}
a.att:hover{{border-color:{p['accent']};color:{p['accent']};text-decoration:none}}
.invite{{border:1px solid {p['accent']};border-radius:6px;padding:10px 14px;margin:4px 0 12px 0;
 background:{p['mantle']};}}
.inv-title{{font-weight:bold;color:{p['text']};}}
.inv-meta{{color:{p['subtext']};font-size:12px;margin-top:2px}}
.inv-dim{{color:{p['muted']};font-size:12px}}
.inv-acts{{display:flex;gap:8px;align-items:center;margin-top:10px}}
a.rsvp{{border:1px solid {p['border']};border-radius:999px;padding:2px 14px;color:{p['subtext']};font-size:12px}}
a.rsvp:hover{{text-decoration:none;border-color:{p['accent']};color:{p['accent']}}}
a.rsvp.yes.on{{border-color:{p['green']};color:{p['green']}}}
a.rsvp.maybe.on{{border-color:{p['yellow']};color:{p['yellow']}}}
a.rsvp.no.on{{border-color:{p['red']};color:{p['red']}}}
.acts{{display:flex;gap:16px;margin-top:12px;font-size:12px}}
.acts a{{color:{p['muted']}}} .acts a:hover{{color:{p['accent']}}}
</style></head><body>{''.join(parts)}
<script nonce="{nonce}">
function fit(f){{try{{var d=f.contentDocument;if(!d||!d.body)return;
 var h=Math.ceil(Math.max(d.documentElement.getBoundingClientRect().height,d.body.scrollHeight));
 if(h<40)h=40; var cur=parseInt(f.style.height)||0;
 if(Math.abs(h-cur)<=2)return;
 // runaway guard: content that grows with its frame grows by the same step again and again
 if(h>cur){{var dl=h-cur; if(f._d&&Math.abs(dl-f._d)<4){{if(++f._g>=2)return;}}else f._g=0; f._d=dl;}}
 f._n=(f._n||0)+1; if(f._n>60)return;
 f.style.height=h+'px';}}catch(e){{}}}}
document.querySelectorAll('iframe.paper').forEach(function(f){{
 var t=0,iv=setInterval(function(){{fit(f);if(++t>25)clearInterval(iv);}},200);  // fit before images finish
 f.addEventListener('load',function(){{fit(f);
  try{{f.contentDocument.addEventListener('load',function(){{fit(f)}},true)}}catch(e){{}}
  setTimeout(function(){{fit(f)}},600);setTimeout(function(){{fit(f)}},2000);}});
}});
document.querySelectorAll('.rcpt').forEach(function(r){{r.addEventListener('click',function(e){{
 e.preventDefault();e.stopPropagation();r.classList.toggle('open');}});}});
document.querySelectorAll('details').forEach(function(d){{d.addEventListener('toggle',function(){{
 d.querySelectorAll('iframe.paper').forEach(fit);}});}});
var o=document.querySelector('details[open]:last-of-type');
</script></body></html>"""
