---
name: seoaudit
description: >-
  Runs a full Google Search Console audit for a site over a chosen period, compares it
  against the equivalent previous period, and produces a designed HTML report with charts
  plus a written read of what worked, what didn't, and what to work on next. Use this
  whenever someone asks for an SEO audit, an SEO or search performance report, a Search
  Console review, a look at organic traffic or rankings, "how is my site doing in Google",
  or week-over-week / month-over-month organic numbers — and whenever they invoke
  /seoaudit, including bare forms like "/seoaudit example.com last 30 days". Also use it
  when someone wants to know why organic clicks, impressions, CTR or positions moved, or
  which keywords and pages to prioritise next. It can reach Search Console either through
  an MCP connector or through a bundled API client that needs nothing but Python, so reach
  for it even if you don't currently see Search Console tools.
license: MIT
---

# Full SEO Audit

Turn Google Search Console data into a report a site owner can act on the same afternoon.

The output is deliberately two things at once: a numbers layer that has to be right, and a
reading layer that has to be honest. Most automated SEO reports fail at the second one —
they restate the dashboard and call it analysis. The value here is in saying *why* clicks
moved and *what to do about it*, and being willing to say "this went badly" when it did.

## What you're producing

A single self-contained HTML file: headline metrics with period-over-period deltas, daily
trend charts, gainers and losers by query and page, striking-distance opportunities, CTR
underperformers, sitemap and indexing health, and a written verdict with a prioritised
short list of next actions.

Two bundled scripts do the mechanical work. Use them rather than writing your own:

| Script | Does |
|---|---|
| `scripts/gsc_client.py` | Talks to the Search Console API directly. Resolves the property, works out the date windows, runs every query, writes `audit_data.json` |
| `scripts/build_report.py` | Renders that JSON into the HTML report, including all charts and derived metrics |

`build_report.py` already handles the arithmetic that's easy to get quietly wrong — CTR
recomputed from totals rather than averaged, impression-weighted position, gainer ranking,
opportunity scoring — and the styling. Your job is data collection and the narrative.

---

## Step 1 — Read the invocation

The command usually carries its own arguments: `/seoaudit tryroki.com last 30 days`.

Pull out whatever is there — a domain, a date range, a focus ("just the blog", "mobile
only") — and carry it forward. Don't ask for something the person already typed.

If nothing was specified, don't open with a wall of questions. Get the property list
first (Step 3), because once you can see which sites exist, the question becomes a short
one you can often answer yourself.

## Step 2 — Get to Search Console

There are three routes. Check them in this order and take the first that works.

**A. Search Console tools already loaded.** A native or MCP-provided `list sites` /
`search analytics` tool. Use it and move on.

**B. The bundled API client.** `scripts/gsc_client.py` needs only Python and a credential.
This is the most portable route and the right default when you have shell access — it
does the whole pull in one command and doesn't depend on any connector:

```bash
python3 scripts/gsc_client.py list-sites
```

If that prints properties, you're in. If it reports missing credentials, the person needs
to supply one — see the auth section of the script's `--help`, or the README. Don't guess
at credentials or invent a token.

**C. A connector that isn't connected yet.** With Composio, connect the
`google_search_console` toolkit, hand the person the returned authorisation URL as a
clickable link, and wait for the connection to go active before pulling anything. If no
connector is installed at all, point them at https://composio.dev/claude, or at route B,
whichever fits their setup better.

`references/gsc-access.md` has the full detail for both routes: tool slugs and argument
schemas for the MCP path, credential setup for the direct path, multi-account handling,
and the failure signatures worth recognising. Read it before the first call.

**If several Google accounts are connected**, the property you want may live under any of
them, and connectors generally require you to name the account explicitly. List sites
across the connected accounts before deciding — a domain missing from the default account
is very often present in another.

## Step 3 — Lock the property

List the properties and match against what the person asked for. (`gsc_client.py` does
this matching for you and prints what it chose; if you're going through a connector, do
it yourself.)

The exact property string matters enormously downstream. `tryroki.com` might exist as
`sc-domain:tryroki.com`, `https://tryroki.com/`, or `https://www.tryroki.com/`, and every
later call silently returns zero rows if the string doesn't match character for character,
trailing slash included. So: never construct a property string, always copy one back from
the list response.

When a domain property (`sc-domain:`) and URL-prefix properties both exist for the same
site, prefer the domain property. It aggregates every subdomain and protocol, which is
almost always what someone means by "how is my site doing".

If the requested site genuinely isn't in the list, say so plainly and show what *is*
available, along with the permission level for each. Don't audit a different site than the
one you were asked about because the names looked similar — confirm first. A missing
property usually means either the wrong Google account is connected or the site was never
verified; both are worth naming as possibilities.

## Step 4 — Lock the dates

Search Console data lags two to three days, and the final day or two of any window is
still filling in. A report that includes today's date will show a cliff at the end that
isn't real, and someone will make a decision based on it.

So anchor to the last settled day: **end date = today − 3 days**, unless the person asked
for something specific.

- **Default (no period given):** the 7 days ending on the last settled day, compared with
  the 7 days immediately before that.
- **Explicit period:** honour it, and set the comparison window to the same number of days
  ending the day before the audited window starts.
- **Calendar periods** ("June", "Q2", "last month"): use the true calendar boundaries and
  compare against the previous calendar period of the same kind.

Keep both windows the same length. Comparing 30 days to 7, or a 5-day stub to a full week,
produces deltas that look dramatic and mean nothing. Equal-length rolling windows also
keep the weekday mix identical, which matters because most sites have a strong weekly
rhythm — a Tuesday-to-Monday window has a different shape than a Saturday-to-Friday one.

Search Console retains roughly 16 months. Anything older returns zero rows rather than an
error, so if a requested range is out of retention, say so before running the audit rather
than presenting an empty report.

State the resolved windows before pulling data: *"Auditing 17–23 July against 10–16 July."*
That's one short line, and it gives the person a chance to correct you cheaply.

## Step 5 — Pull the data

**Via the bundled client**, this is one command:

```bash
python3 scripts/gsc_client.py fetch --site example.com --period 28d --out audit_data.json
# or an explicit window
python3 scripts/gsc_client.py fetch --site example.com --start 2026-06-01 --end 2026-06-30
```

It resolves the property, derives both windows, paginates every query, and writes the
dataset in the shape `build_report.py` expects. Add `--path-filter /blog/` to scope to a
section, or `--inspect <url> <url>` to spot-check indexing on specific pages.

**Via a connector**, run the same set by hand against the same property string. Batch them
if the execution tool runs calls in parallel — there are no ordering dependencies.

For both the current window and the comparison window:

| Purpose | Dimensions | Notes |
|---|---|---|
| Daily trend | `["date"]` | Drives the charts |
| Query breakdown | `["query"]` | `row_limit` 1000 |
| Page breakdown | `["page"]` | `row_limit` 1000 |

Current window only:

| Purpose | Dimensions | Notes |
|---|---|---|
| Devices | `["device"]` | |
| Countries | `["country"]` | |
| Query × page | `["query","page"]` | `row_limit` 2000 — finds overlapping pages |

Plus a sitemap listing for indexing health, and optionally a URL inspection on two or
three pages that lost the most clicks. Inspection is worth doing when a page's drop is
steep enough to suggest a technical cause rather than a ranking shift. Skip it when the
losses look like ordinary ranking movement; it's one call per URL and adds nothing then.

A few things that reliably corrupt the numbers if you're not watching for them:

- **CTR comes back as a 0–1 ratio, per row.** Never average row CTRs to get a total.
  Recompute as total clicks ÷ total impressions. The renderer does this for you as long
  as you hand it raw rows.
- **A successful response can omit `rows` entirely.** That's valid "no data", not a
  failure. Null-check before iterating.
- **`rows[].keys` is positional** and matches the order of dimensions you requested.
- **Only URLs with at least one impression appear.** A page's absence doesn't prove it
  isn't indexed.
- **Paginate** with `start_row` when a response returns as many rows as you asked for.

Pass the rows through to the report data file more or less as they arrive — the renderer
normalises them. See `references/report-data-schema.md` for the exact shape.

## Step 6 — Do the reading

This is the part that makes the report worth having. Read
`references/analysis-playbook.md` before writing anything: it covers the diagnostic
patterns worth checking (the impressions-up-clicks-flat signature, position gains that
don't convert, seasonality vs. real decline, single-page distortions, algorithm-update
timing) and the traps that make confident-sounding SEO analysis wrong.

Three things to hold onto while you write:

**Explain, don't restate.** "Clicks fell 12%" is already visible in the metric card. The
sentence worth writing is the one that says which pages or queries drove the fall and what
that implies about the cause.

**Say when something went badly.** A period where nothing worked is a real and useful
finding. Reports that spin every window as progress train people to ignore them.

**Separate what the data shows from what you think it means.** "Homepage CTR halved while
position held" is observation. "The title rewrite on the 14th probably backfired" is
inference, and should be flagged as one — along with what would confirm or kill it.

Keep the action list to three to five items, each specific enough to start on. "Improve
content quality" is not an action. "Rewrite the title tag on /pricing to lead with the
primary keyword" is.

## Step 7 — Render and deliver

Add your `narrative` block to `audit_data.json`, then render:

```bash
python3 scripts/build_report.py --data audit_data.json --out seo-audit-example-2026-07-23.html
```

Write the HTML somewhere the person can reach it — the environment's output directory if
it has one, otherwise the working directory — and tell them where it is or present it with
whatever file tool is available.

In chat, give the short version only: the headline finding, the two or three things that
matter most, and a pointer to the report for the detail. The report is the deliverable —
re-narrating it in the conversation wastes the person's time and buries the one sentence
they actually needed to read.

---

## Ways this goes wrong

**Auditing the wrong property.** Different property strings for the same domain return
genuinely different numbers. Always echo back which property you used.

**Treating the tail of the window as real.** The last two days will look like a collapse.
The end-date rule in Step 4 exists for this reason; don't work around it.

**Averaging averages.** Position and CTR both need weighting. The renderer handles it if
you pass raw rows and let it compute totals — resist doing the arithmetic yourself.

**Attributing everything to one cause.** Traffic moves for many reasons at once:
seasonality, an algorithm update, a competitor's launch, a redirect that broke, a SERP
feature eating clicks. Offer the most likely explanation, name the alternatives you can't
rule out, and say what evidence would separate them.

**Fabricating what isn't there.** If sitemap data is missing or a dimension came back
empty, the report should say so. An honest gap is worth more than a plausible number, and
plausible numbers in an SEO report get acted on.

**Writing to the property.** Submitting sitemaps or adding properties are write operations
against someone's live Search Console account. An audit surfaces them as recommendations;
it doesn't perform them unprompted.
