"use client";

import { useRouter } from "next/navigation";

const PICK = 'input[type=checkbox][form="bulk-send"]';

/**
 * A table row that opens `href` when clicked anywhere (links inside it still work). In select
 * mode (bulk send on Leads) a click anywhere on the row ticks its checkbox instead.
 */
export function RowLink({ href, children }: { href: string; children: React.ReactNode }) {
  const router = useRouter();
  return (
    <tr
      className="row-link"
      onClickCapture={(e) => {
        if (document.documentElement.dataset.bulk !== "on") return;
        const target = e.target as HTMLElement;
        const box = e.currentTarget.querySelector<HTMLInputElement>(PICK);
        if (box && target === box) return; // the checkbox ticks itself
        // Keep links in the row from opening anything while selecting.
        e.preventDefault();
        e.stopPropagation();
        if (box) {
          box.checked = !box.checked;
          box.dispatchEvent(new Event("change", { bubbles: true }));
        }
      }}
      onClick={(e) => {
        if (document.documentElement.dataset.bulk === "on") return;
        if ((e.target as HTMLElement).closest("a, button, form, input, label")) return;
        if (e.metaKey || e.ctrlKey) window.open(href, "_blank");
        else router.push(href);
      }}
    >
      {children}
    </tr>
  );
}
