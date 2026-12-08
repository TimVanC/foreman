"use client";

import { useState } from "react";
import { IconCheck, IconCopy } from "./icons";

/** Copies `text` to the clipboard and shows "Copied" for a moment. */
export function CopyButton({ text, label }: { text: string; label: string }) {
  const [copied, setCopied] = useState(false);

  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
    } catch {
      // Older browsers / non-secure contexts: fall back to a hidden textarea.
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      document.execCommand("copy");
      ta.remove();
    }
    setCopied(true);
    setTimeout(() => setCopied(false), 1600);
  }

  return (
    <button type="button" className={`btn secondary sm copy-btn${copied ? " copied" : ""}`} onClick={copy}
      aria-label={`Copy ${label}`}>
      {copied ? <IconCheck size={14} /> : <IconCopy size={14} />}
      <span className="copy-label">{copied ? "Copied" : `Copy ${label}`}</span>
    </button>
  );
}
