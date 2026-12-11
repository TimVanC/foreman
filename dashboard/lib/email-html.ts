// The HTML version of an email, with the VanHaus logo above the signature.
// Keep in step with src/foreman/email_html.py: the worker builds the same markup.

export const LOGO = {
  src: "https://vanhaus.dev/email/vanhaus-wordmark.png",
  alt: "vanhaus",
  width: 124,
  height: 23,
};

const MUTED = "#5c544c";
const RULE = "#93ad85";

function esc(s: string): string {
  return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}

function blocks(text: string): string[] {
  return text
    .replace(/\r\n/g, "\n")
    .trim()
    .split(/\n\s*\n/)
    .filter((b) => b.trim());
}

function lines(block: string): string {
  return block.split("\n").map((l) => esc(l.trimEnd())).join("<br>");
}

/**
 * The email as HTML: the body as paragraphs, then the logo, a rule and the signature.
 * The signature's first block is the sender (first line bold); later blocks, such as the
 * unsubscribe line, are small print. Null when there is no separate signature to dress up
 * (a hand-edited draft carries its own), so the caller sends plain text instead.
 */
export function logoEmail(body: string, signature: string | null): string | null {
  const sig = blocks(signature ?? "");
  if (sig.length === 0) return null;
  const [name, ...rest] = sig[0].split("\n");
  const paragraphs = blocks(body)
    .map((b) => `<p style="margin:0 0 14px 0;">${lines(b)}</p>`)
    .join("");
  const identity =
    `<strong style="font-size:15px;">${esc(name.trim())}</strong>` +
    rest.map((l) => `<br><span style="color:${MUTED};">${esc(l.trim())}</span>`).join("");
  const small = sig
    .slice(1)
    .map((b) => `<p style="margin:14px 0 0 0;font-size:12px;line-height:18px;color:${MUTED};">${lines(b)}</p>`)
    .join("");
  return (
    `<div style="font-family:Arial,Helvetica,sans-serif;font-size:14px;line-height:21px;">` +
    paragraphs +
    `<table cellpadding="0" cellspacing="0" border="0" style="font-family:Arial,Helvetica,sans-serif;margin-top:6px;">` +
    `<tr><td style="padding:0 0 10px 0;">` +
    `<img src="${LOGO.src}" alt="${LOGO.alt}" width="${LOGO.width}" height="${LOGO.height}" style="display:block;border:0;">` +
    `</td></tr>` +
    `<tr><td style="border-top:2px solid ${RULE};padding:10px 0 0 0;font-size:14px;line-height:20px;">${identity}</td></tr>` +
    `</table>` +
    small +
    `</div>`
  );
}
