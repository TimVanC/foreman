import "server-only";
import { sql } from "@/lib/db";
import { hourLabel, TIMEZONES } from "@/lib/sending-hours";

// Automatic sending (migration 007). The worker does the sending; the dashboard holds the
// switch and shows what the worker is doing. The rules for which drafts qualify live in the
// auto_send_queue view, shared with the worker.

export type AutoSend = {
  enabled: boolean;
  username: string | null;
  since: string | null;
  daily_cap: number;
  gap_seconds: number;
  timezone: string;
  start_hour: number;
  end_hour: number;
  weekdays_only: boolean;
  paused_reason: string | null;
  last_run_at: string | null;
  from_address: string | null;
  /** Emails sent from that mailbox today, by hand or automatically. */
  sent_today: number;
  /** Drafts that will go out automatically. */
  waiting: number;
  /** Drafts that qualify but were written before the switch was turned on. */
  older: number;
  /** The worker has looked in the last half hour. */
  worker_seen: boolean;
  /** Every draft that qualifies right now, whenever it was written. */
  eligible: number;
  /** Drafts written before the switch was turned on are sent too. */
  include_existing: boolean;
  recheck_requested_at: string | null;
  recheck_done_at: string | null;
  recheck_summary: string | null;
  /** A re-check was asked for and the worker hasn't finished it. */
  recheck_pending: boolean;
};

/** `since` for "also send what was already waiting": a date before any draft existed. */
export const EXISTING_SINCE = "2000-01-01T00:00:00Z";

/** The switch and today's numbers, or null while the database doesn't have migration 007 yet. */
export async function autoSend(): Promise<AutoSend | null> {
  try {
    const [row] = (await sql`
      SELECT a.enabled, a.username, a.since, a.daily_cap, a.gap_seconds, a.timezone, a.start_hour,
             a.end_hour, a.weekdays_only, a.paused_reason, a.last_run_at, s.from_address,
             (SELECT count(*) FROM drafts d
               WHERE lower(d.sent_from) = lower(s.from_address)
                 AND d.sent_at >= date_trunc('day', now() AT TIME ZONE a.timezone) AT TIME ZONE a.timezone
             )::int AS sent_today,
             (SELECT count(*) FROM auto_send_queue q WHERE q.created_at >= a.since)::int AS waiting,
             (SELECT count(*) FROM auto_send_queue q WHERE q.created_at < a.since)::int AS older,
             coalesce(a.last_run_at > now() - interval '30 minutes', false) AS worker_seen,
             (SELECT count(*) FROM auto_send_queue)::int AS eligible,
             coalesce(a.since < '2001-01-01', false) AS include_existing,
             a.recheck_requested_at, a.recheck_done_at, a.recheck_summary,
             (a.recheck_requested_at IS NOT NULL AND (a.recheck_done_at IS NULL
                OR a.recheck_done_at < a.recheck_requested_at)) AS recheck_pending
        FROM auto_send a LEFT JOIN mail_senders s ON s.username = a.username`) as AutoSend[];
    return row ?? null;
  } catch {
    return null;
  }
}

export function isActive(a: AutoSend | null): a is AutoSend {
  return !!a && a.enabled && !a.paused_reason && !!a.from_address;
}

/** For one draft: was it sent automatically, and is it waiting to be? */
export async function draftAuto(draftId: number): Promise<{ sent_auto: boolean; queued: boolean }> {
  try {
    const [row] = (await sql`
      SELECT d.sent_auto,
             EXISTS (SELECT 1 FROM auto_send_queue q, auto_send a
                      WHERE q.draft_id = d.id AND a.enabled AND a.paused_reason IS NULL
                        AND a.username IS NOT NULL AND q.created_at >= a.since) AS queued
        FROM drafts d WHERE d.id = ${draftId}`) as { sent_auto: boolean; queued: boolean }[];
    return row ?? { sent_auto: false, queued: false };
  } catch {
    return { sent_auto: false, queued: false };
  }
}

/** "9 am to 5 pm Eastern, Monday to Friday" */
export function sendingHours(a: AutoSend): string {
  const zone = TIMEZONES.find((z) => z.value === a.timezone)?.label ?? a.timezone;
  return `${hourLabel(a.start_hour)} to ${hourLabel(a.end_hour)} ${zone}, ${a.weekdays_only ? "Monday to Friday" : "every day"}`;
}
