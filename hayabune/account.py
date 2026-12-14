"""Google sign-in through GNOME Online Accounts.

GOA does the same browser OAuth flow Outlook or Thunderbird use ("Sign in
with Google"), under GNOME's own registered client, and hands any app on the
session short-lived access tokens over D-Bus. No API keys, no client secret
of ours, no token storage of ours: the refresh token stays in GNOME Keyring.
"""
import os
import shutil
import subprocess

import gi

gi.require_version("Goa", "1.0")
from gi.repository import Goa  # noqa: E402


class NoAccount(Exception):
    pass


class GoogleAccount:
    def __init__(self, obj):
        self._obj = obj
        acc = obj.get_account()
        mail = obj.get_mail()
        self.id = acc.props.id
        self.email = (mail.props.email_address if mail else None) or acc.props.presentation_identity
        self.name = (mail.props.name if mail else "") or ""
        self.imap_user = (mail.props.imap_user_name if mail else None) or self.email
        self.mail_enabled = mail is not None
        self.calendar_enabled = obj.get_calendar() is not None

    def token(self):
        """A valid access token; GOA refreshes it when needed."""
        try:
            self._obj.get_account().call_ensure_credentials_sync(None)
        except Exception:
            pass  # still try: a cached token may be fine
        tok, _expires = self._obj.get_oauth2_based().call_get_access_token_sync(None)
        return tok

    def xoauth2(self):
        return "user=%s\x01auth=Bearer %s\x01\x01" % (self.imap_user, self.token())


def client():
    return Goa.Client.new_sync(None)


def google_accounts(c=None):
    c = c or client()
    out = []
    for obj in c.get_accounts():
        acc = obj.get_account()
        if acc.props.provider_type == "google" and obj.get_oauth2_based() and obj.get_mail():
            out.append(GoogleAccount(obj))
    return out


def first(c=None, prefer=None):
    accs = google_accounts(c)
    if not accs:
        raise NoAccount()
    for a in accs:
        if prefer and a.email == prefer:
            return a
    return accs[0]


def open_online_accounts():
    """Open GNOME's Online Accounts panel (the 'connect Google' screen)."""
    cmd = shutil.which("gnome-control-center")
    if not cmd:
        return False
    env = dict(os.environ)
    # The panel only runs when it believes it's in GNOME; harmless elsewhere.
    env["XDG_CURRENT_DESKTOP"] = "GNOME"
    subprocess.Popen([cmd, "online-accounts"], env=env, start_new_session=True,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return True
