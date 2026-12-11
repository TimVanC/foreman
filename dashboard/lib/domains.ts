// The three VanHaus domains and what each is for. Shown under Settings → Domains.
// Change these if you buy different domains.

export const DOMAINS = [
  {
    domain: "vanhaus.dev",
    role: "Main",
    tone: "info",
    summary: "The business itself: the website and everyone's everyday email.",
    uses: [
      "The VanHaus website. The other two domains redirect here.",
      "Day-to-day email with clients, suppliers, quotes and invoices.",
      "Prospects who become real conversations: meetings, proposals and contracts can move here.",
    ],
    never: "Never sends cold email, so a spam flag on outreach can't reach it.",
  },
  {
    domain: "getvanhaus.com",
    role: "Sending",
    tone: "ok",
    summary: "Cold outreach. Foreman's first emails to new leads go out from here.",
    uses: [
      "The mailbox connected above sends drafts, by hand or automatically.",
      "Joe replies to prospects from this address, so the whole thread stays on one address.",
      "Replies arrive in this mailbox; add it as a second account in the Zoho Mail app.",
    ],
    never: "Never used for clients or invoices. If it gets flagged, the main domain is untouched.",
  },
  {
    domain: "vanhaushq.com",
    role: "Backup",
    tone: "gray",
    summary: "Set up the same way and left to age, ready if the sending domain runs into trouble.",
    uses: [
      "Takes over if getvanhaus.com is flagged as spam.",
      "Becomes a second sending mailbox when volume goes past about 50 a day.",
      "Its mailbox exists but isn't connected to Foreman until it's needed.",
    ],
    never: "Sends nothing until it's needed, apart from a few ordinary emails to build history.",
  },
] as const;

export const DOMAIN_RULES = [
  "Every domain has its own SPF, DKIM and DMARC records, set up in Zoho. Without them, email lands in spam.",
  "Spam filters judge each domain on its own history, which is why outreach is kept off the main domain.",
  "New domains start slowly: a few ordinary emails a day for a week or two, then about 30 a day, raised gradually.",
  "About 30 to 50 cold emails a day per mailbox is the safe range. More volume means more mailboxes, not more per mailbox.",
];
