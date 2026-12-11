"""Zoho Mail for the worker: send from a mailbox someone connected in the dashboard.

The dashboard (dashboard/lib/zoho.ts) does the OAuth handshake and stores the client secret
and refresh token encrypted. This module reads them with the same key, so the worker needs
the dashboard's MAIL_SECRET (or its SESSION_SECRET, when MAIL_SECRET isn't set there).
"""

from __future__ import annotations

import base64
import hashlib
from typing import Any

import httpx
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

# data center -> (accounts host, mail host). Keep in step with dashboard/lib/zoho.ts.
DATA_CENTERS: dict[str, tuple[str, str]] = {
    "com": ("https://accounts.zoho.com", "https://mail.zoho.com"),
    "eu": ("https://accounts.zoho.eu", "https://mail.zoho.eu"),
    "in": ("https://accounts.zoho.in", "https://mail.zoho.in"),
    "com.au": ("https://accounts.zoho.com.au", "https://mail.zoho.com.au"),
    "jp": ("https://accounts.zoho.jp", "https://mail.zoho.jp"),
    "ca": ("https://accounts.zohocloud.ca", "https://mail.zohocloud.ca"),
}


def from_header(sender: dict[str, Any]) -> str:
    """The From line: the sender's name with the address when a name is set, so the
    recipient sees a person. Matches fromHeader in the dashboard."""
    name = " ".join(str(sender.get("display_name") or "").replace('"', "").replace("<", "")
                    .replace(">", "").split())
    return f'"{name}" <{sender["from_address"]}>' if name else sender["from_address"]


class MailError(RuntimeError):
    """Nothing was sent (credentials, network, Zoho unavailable)."""


class MailRejected(MailError):
    """Zoho refused this particular message. Nothing was sent."""


class MailUnknown(MailError):
    """The request reached Zoho but no clear answer came back: it may or may not have sent."""


def open_sealed(sealed: str, secret: str) -> str:
    """Decrypt a value sealed by the dashboard: 'v1.<iv b64>.<AES-256-GCM ciphertext b64>'."""
    if len(secret) < 32:
        raise MailError("MAIL_SECRET must be the dashboard's secret (32+ characters)")
    parts = sealed.split(".")
    if len(parts) != 3 or parts[0] != "v1":
        raise MailError("Stored Zoho credentials are unreadable; reconnect Zoho Mail.")
    key = hashlib.sha256(f"foreman-mail:{secret}".encode()).digest()
    try:
        plain = AESGCM(key).decrypt(base64.b64decode(parts[1]), base64.b64decode(parts[2]), None)
    except (InvalidTag, ValueError) as exc:
        raise MailError(
            "Stored Zoho credentials can't be decrypted: the worker's MAIL_SECRET doesn't "
            "match the dashboard's.") from exc
    return plain.decode()


class ZohoMail:
    def __init__(self, secret: str, client: httpx.Client | None = None):
        self.secret = secret
        self.client = client or httpx.Client(timeout=30)
        self._tokens: dict[str, str] = {}  # one access token per mailbox per run

    def _access_token(self, sender: dict[str, Any]) -> str:
        cached = self._tokens.get(sender["username"])
        if cached:
            return cached
        center = DATA_CENTERS.get(sender["data_center"])
        if center is None:
            raise MailError(f"Unknown Zoho data center {sender['data_center']!r}.")
        try:
            resp = self.client.post(f"{center[0]}/oauth/v2/token", data={
                "grant_type": "refresh_token",
                "client_id": sender["client_id"],
                "client_secret": open_sealed(sender["client_secret_enc"], self.secret),
                "refresh_token": open_sealed(sender["refresh_token_enc"], self.secret),
            })
            data = resp.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise MailError(f"Couldn't reach Zoho to renew access ({type(exc).__name__}).") from exc
        token = data.get("access_token") if isinstance(data, dict) else None
        if not token:
            why = (data.get("error") if isinstance(data, dict) else None) \
                or f"HTTP {resp.status_code}"
            raise MailError(
                f"Zoho wouldn't renew access ({why}). Reconnect Zoho Mail in Settings.")
        self._tokens[sender["username"]] = token
        return token

    def send(self, sender: dict[str, Any], to: str, subject: str, text: str,
             html: str | None = None) -> str | None:
        """Send an email from the sender's mailbox: plain text, or HTML when `html` is given.
        Returns Zoho's message id."""
        token = self._access_token(sender)
        mail_host = DATA_CENTERS[sender["data_center"]][1]
        url = f"{mail_host}/api/accounts/{sender['account_id']}/messages"
        try:
            resp = self.client.post(
                url,
                headers={"Authorization": f"Zoho-oauthtoken {token}", "Accept": "application/json"},
                json={"fromAddress": from_header(sender), "toAddress": to, "subject": subject,
                      "content": html or text,
                      "mailFormat": "html" if html else "plaintext"},
            )
        except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
            raise MailError(f"Couldn't reach Zoho Mail ({type(exc).__name__}).") from exc
        except httpx.HTTPError as exc:
            raise MailUnknown(f"Zoho Mail didn't answer ({type(exc).__name__}).") from exc
        try:
            body = resp.json()
        except ValueError:
            body = {}
        if not isinstance(body, dict):
            body = {}
        status = body.get("status") if isinstance(body.get("status"), dict) else {}
        data = body.get("data") if isinstance(body.get("data"), dict) else {}
        code = status.get("code") or resp.status_code
        if resp.status_code < 300 and int(code) < 300:
            mid = data.get("messageId")
            return str(mid) if mid is not None else None
        why = (data.get("moreInfo") or data.get("errorCode") or status.get("description")
               or f"HTTP {resp.status_code}")
        if resp.status_code >= 500:
            raise MailUnknown(f"Zoho Mail had an error: {why}")
        if resp.status_code in (401, 429):
            raise MailError(f"Zoho didn't send the email: {why}")
        raise MailRejected(f"Zoho didn't send the email: {why}")
