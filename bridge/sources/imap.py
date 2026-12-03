"""New-mail alerts over IMAP: Gmail directly, Proton Mail through Proton Mail Bridge.

Runs in a thread (imapclient is blocking). Uses IMAP IDLE so alerts arrive within
seconds, and falls back to polling when asked. Only mail that arrives after the
bridge starts is announced; messages are read with BODY.PEEK so they stay unread.
"""

from __future__ import annotations

import email
import email.policy
import html
import logging
import re
import ssl
import threading
import time
from email.header import decode_header, make_header
from email.message import EmailMessage
from email.utils import parseaddr
from typing import Callable, Optional

from ..config import ImapAccount
from ..lametric import truncate
from ..models import Notification

log = logging.getLogger(__name__)

IDLE_RENEW_S = 9 * 60  # servers drop IDLE after ~29 min; Gmail recommends < 10
FETCH_BYTES = 64 * 1024


def _decode(value: Optional[str]) -> str:
    if not value:
        return ""
    try:
        return str(make_header(decode_header(value)))
    except Exception:
        return value


def _plain_text(msg: EmailMessage) -> str:
    part = msg.get_body(preferencelist=("plain", "html"))
    if part is None:
        return ""
    try:
        text = part.get_content()
    except Exception:
        payload = part.get_payload(decode=True) or b""
        text = payload.decode(part.get_content_charset() or "utf-8", "replace")
    if part.get_content_type() == "text/html":
        text = re.sub(r"(?is)<(script|style).*?</\1>", " ", text)
        text = html.unescape(re.sub(r"<[^>]+>", " ", text))
    # drop quoted replies and signatures
    lines = []
    for line in text.splitlines():
        if line.startswith(">") or line.strip() == "--":
            break
        lines.append(line)
    return " ".join(" ".join(lines).split())


def parse_message(raw: bytes, account: ImapAccount) -> Notification:
    msg = email.message_from_bytes(raw, policy=email.policy.default)
    name, addr = parseaddr(_decode(msg.get("From")))
    subject = _decode(msg.get("Subject")) or "(no subject)"
    body = _plain_text(msg) if account.preview in ("body", "both") else ""

    if account.preview == "subject" or not body:
        message = subject
    elif account.preview == "body":
        message = body
    else:
        message = f"{subject} — {body}"
    return Notification(
        source=account.source,
        title=name or addr,
        message=truncate(message, account.preview_chars),
        sender=addr,
        meta={"account": account.name, "subject": subject, "message_id": msg.get("Message-ID", "")},
    )


class ImapWatcher:
    def __init__(self, account: ImapAccount, emit: Callable[[Notification], None]):
        self.account = account
        self.emit = emit
        self._stop = threading.Event()
        self._last_uid: Optional[int] = None
        self._uidvalidity: Optional[int] = None

    def stop(self) -> None:
        self._stop.set()

    def _connect(self):
        from imapclient import IMAPClient

        a = self.account
        context = ssl.create_default_context()
        if not a.verify_tls:
            context.check_hostname = False
            context.verify_mode = ssl.CERT_NONE
        client = IMAPClient(a.host, port=a.port, ssl=a.tls == "ssl", ssl_context=context, timeout=60)
        if a.tls == "starttls":
            client.starttls(context)
        client.login(a.username, a.password)
        info = client.select_folder(a.folder, readonly=True)
        validity = int(info.get(b"UIDVALIDITY", 0))
        uidnext = int(info.get(b"UIDNEXT", 1))
        if self._last_uid is None or validity != self._uidvalidity:
            # first connection (or the folder was rebuilt): start from "now"
            self._last_uid = uidnext - 1
        self._uidvalidity = validity
        return client

    def _check_new(self, client) -> None:
        uids = [u for u in client.search(["UID", f"{self._last_uid + 1}:*"]) if u > self._last_uid]
        if not uids:
            return
        for uid, data in client.fetch(uids, [f"BODY.PEEK[]<0.{FETCH_BYTES}>"]).items():
            raw = next((v for k, v in data.items() if k.startswith(b"BODY[")), b"")
            try:
                self.emit(parse_message(raw, self.account))
            except Exception:
                log.exception("[%s] could not read message uid %s", self.account.name, uid)
        self._last_uid = max(uids)

    def run(self) -> None:
        backoff = 5
        while not self._stop.is_set():
            client = None
            try:
                client = self._connect()
                log.info("[%s] connected to %s (%s)", self.account.name, self.account.host, self.account.mode)
                backoff = 5
                use_idle = self.account.mode == "idle" and b"IDLE" in client.capabilities()
                while not self._stop.is_set():
                    if use_idle:
                        client.idle()
                        started = time.monotonic()
                        got = []
                        while not got and not self._stop.is_set() and time.monotonic() - started < IDLE_RENEW_S:
                            got = client.idle_check(timeout=30)
                        client.idle_done()
                        if self._stop.is_set():
                            break  # replaced by a reload: let the new watcher report mail
                    else:
                        self._stop.wait(self.account.poll_seconds)
                        client.noop()
                    self._check_new(client)
            except Exception as exc:
                if self._stop.is_set():
                    break
                log.warning("[%s] IMAP error: %s; retrying in %ss", self.account.name, exc, backoff)
                self._stop.wait(backoff)
                backoff = min(backoff * 2, 300)
            finally:
                if client is not None:
                    try:
                        client.logout()
                    except Exception:
                        pass
