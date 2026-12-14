"""Build the outgoing MIME message from the composer's HTML.

Structure (what Gmail itself sends):

    multipart/mixed                      only when there are attachments
      multipart/alternative
        text/plain                       generated from the HTML
        multipart/related                only when there are inline images
          text/html
          image/*  (Content-ID)          every data: image, turned into cid:
      application/...                    file attachments

Gmail and most webmail clients refuse to show data: images, so embedded
images (pasted, inserted, or a signature logo) become proper inline parts.
"""
import base64
import re
from email.message import EmailMessage
from email.utils import formataddr, formatdate, getaddresses, make_msgid

from .textutil import html_to_text

DATA_IMG = re.compile(r'''src=(["'])data:(image/[a-zA-Z0-9.+-]+);base64,([A-Za-z0-9+/=\s]+)\1''')


def addrs(lst):
    return ", ".join(formataddr((n, a)) if n else a for n, a in lst)


def finalize_html(body):
    """Editor HTML -> the HTML we send (remote images restored, wrapped)."""
    body = body.replace("data-hb-src=", "src=")
    return f'<div dir="ltr">{body}</div>'


def build(sender, to, cc, bcc, subject, body_html, attachments=(), in_reply_to="", references="",
          domain=None):
    """to/cc/bcc are raw "a, b <c>" strings; attachments are (name, ctype, bytes)."""
    msg = EmailMessage()
    msg["From"] = sender
    rcpt = {}
    for key, raw in (("To", to), ("Cc", cc), ("Bcc", bcc)):
        lst = [(n, a) for n, a in getaddresses([raw or ""]) if a]
        rcpt[key] = lst
        if lst:
            msg[key] = addrs(lst)
    msg["Subject"] = subject
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain=domain)
    if in_reply_to:
        msg["In-Reply-To"] = in_reply_to
        msg["References"] = (references + " " + in_reply_to).strip()

    html = finalize_html(body_html)
    related = []

    def to_cid(m):
        ctype = m.group(2)
        try:
            data = base64.b64decode(re.sub(r"\s", "", m.group(3)))
        except ValueError:
            return m.group(0)
        cid = make_msgid(domain=domain)[1:-1]
        related.append((cid, ctype, data))
        return f'src="cid:{cid}"'
    html = DATA_IMG.sub(to_cid, html)

    text = html_to_text(html)
    msg.set_content(text or " ")
    msg.add_alternative(f"<html><body>{html}</body></html>", subtype="html")
    if related:
        html_part = msg.get_payload()[1]
        for i, (cid, ctype, data) in enumerate(related):
            maintype, _, subtype = ctype.partition("/")
            html_part.add_related(data, maintype=maintype, subtype=subtype, cid=f"<{cid}>",
                                  filename=f"image{i + 1}.{subtype.split('+')[0]}", disposition="inline")
    for name, ctype, data in attachments:
        maintype, _, subtype = (ctype or "application/octet-stream").partition("/")
        msg.add_attachment(data, maintype=maintype, subtype=subtype or "octet-stream", filename=name)
    recipients = [a for k in ("To", "Cc", "Bcc") for _n, a in rcpt[k]]
    return msg, recipients


def is_blank(html):
    """True when the editor holds nothing a person typed (ignores the signature)."""
    h = re.sub(r'<div class="gmail_signature".*', "", html or "", flags=re.S)
    return not html_to_text(h).strip() and "<img" not in h
