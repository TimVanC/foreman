import { EMAIL_STATUS, MATCH_LABEL, type MatchLevel } from "@/lib/db";

export function Badge({ tone, children, title }: { tone: string; children: React.ReactNode; title?: string }) {
  return (
    <span className={`badge ${tone}`} title={title}>
      {children}
    </span>
  );
}

export function EmailBadge({ status }: { status: string | null }) {
  const s = EMAIL_STATUS[status ?? "unknown"] ?? EMAIL_STATUS.unknown;
  return (
    <Badge tone={s.tone} title={s.help}>
      <span className="dot" />
      {s.label}
    </Badge>
  );
}

const MATCH_HELP: Record<MatchLevel, string> = {
  high: "Clearly named as the owner or president, often on more than one page.",
  medium: "Named with a senior role, but less certain they make the buying decisions.",
  low: "Named on the site, but their role is unclear or junior.",
  none: "The website doesn't say who runs the company.",
};

export function Match({ level }: { level: MatchLevel }) {
  return (
    <span className={`match ${level}`} title={MATCH_HELP[level]}>
      <span className="bars">
        <i />
        <i />
        <i />
      </span>
      <span className={level === "none" ? "muted" : ""}>{MATCH_LABEL[level]}</span>
    </span>
  );
}
