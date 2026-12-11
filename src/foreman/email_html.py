"""The HTML version of an email, with the VanHaus logo above the signature.

Keep in step with dashboard/lib/email-html.ts: the dashboard builds the same markup.
"""

from __future__ import annotations

import re
from html import escape

LOGO_SRC = "https://vanhaus.dev/email/vanhaus-wordmark.png"
LOGO_ALT = "vanhaus"
LOGO_WIDTH, LOGO_HEIGHT = 124, 23
MUTED = "#5c544c"
RULE = "#93ad85"


def _blocks(text: str) -> list[str]:
    parts = re.split(r"\n\s*\n", text.replace("\r\n", "\n").strip())
    return [b for b in parts if b.strip()]


def _lines(block: str) -> str:
    return "<br>".join(escape(line.rstrip(), quote=True) for line in block.split("\n"))


def logo_email(body: str, signature: str | None) -> str | None:
    """The email as HTML: the body as paragraphs, then the logo, a rule and the signature.

    The signature's first block is the sender (first line bold); later blocks, such as the
    unsubscribe line, are small print. None when there is no separate signature to dress up
    (a hand-edited draft carries its own), so the caller sends plain text instead.
    """
    sig = _blocks(signature or "")
    if not sig:
        return None
    name, *rest = sig[0].split("\n")
    paragraphs = "".join(f'<p style="margin:0 0 14px 0;">{_lines(b)}</p>' for b in _blocks(body))
    bold = f'<strong style="font-size:15px;">{escape(name.strip(), quote=True)}</strong>'
    identity = bold + "".join(
        f'<br><span style="color:{MUTED};">{escape(line.strip(), quote=True)}</span>'
        for line in rest)
    small = "".join(
        f'<p style="margin:14px 0 0 0;font-size:12px;line-height:18px;color:{MUTED};">'
        f"{_lines(b)}</p>" for b in sig[1:])
    return (
        '<div style="font-family:Arial,Helvetica,sans-serif;font-size:14px;line-height:21px;">'
        + paragraphs
        + '<table cellpadding="0" cellspacing="0" border="0"'
          ' style="font-family:Arial,Helvetica,sans-serif;margin-top:6px;">'
        + '<tr><td style="padding:0 0 10px 0;">'
        + f'<img src="{LOGO_SRC}" alt="{LOGO_ALT}" width="{LOGO_WIDTH}" height="{LOGO_HEIGHT}"'
          ' style="display:block;border:0;">'
        + "</td></tr>"
        + f'<tr><td style="border-top:2px solid {RULE};padding:10px 0 0 0;font-size:14px;'
          f'line-height:20px;">{identity}</td></tr>'
        + "</table>"
        + small
        + "</div>"
    )
