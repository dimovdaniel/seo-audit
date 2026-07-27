# Analysis playbook

How to turn four metrics into a read someone can act on.

**Contents**
- [The four-metric grid](#the-four-metric-grid)
- [Diagnostic patterns](#diagnostic-patterns)
- [Where the opportunity usually is](#where-the-opportunity-usually-is)
- [Traps](#traps)
- [Writing the narrative](#writing-the-narrative)

---

## The four-metric grid

Clicks, impressions, CTR and position aren't four independent findings. Clicks are
downstream of the other three, and which of them moved tells you where the problem lives.

| Impressions | CTR | Reading |
|---|---|---|
| up | flat | Healthy growth. More visibility converting at the same rate |
| up | down | **Most common pattern.** Usually new impressions arriving at worse positions, dragging the average. Sometimes a snippet problem. Segment before concluding |
| flat | up | Snippets are working harder, or a SERP feature stopped stealing clicks. Find what changed and do more of it |
| down | up | Losing weak visibility, keeping strong. Often *fine* — a pruned or deindexed thin-content section looks like this |
| down | down | The one that needs attention. Rankings lost outright, or something technical |

The critical move is always the same: **segment before concluding**. Site-wide averages
hide the mechanism. Split by page, by query, by device, by country. A 12% site-wide click
drop that turns out to be one page losing 60% is an entirely different problem — and a far
more fixable one — than a uniform 12% decline across everything.

## Diagnostic patterns

**Impressions up, clicks flat.** More people seeing the site, the same number clicking.
Two very different causes. Check whether average position *worsened*: if it did, the new
impressions are arriving at page two and three, which is normal for a growing site and not
a problem. If position held and CTR still fell, the snippets are underperforming — look at
titles, descriptions, and whether an AI overview or featured snippet started appearing on
those queries.

**Position improved, clicks didn't follow.** Suspect the top of the SERP. Moving 8 → 5 is
worth little if the visible results now start below an AI overview, a shopping carousel,
or four ads. Also check whether the improvement was on low-intent queries — rank gains on
terms nobody clicks are technically progress and practically nothing.

**One page moves everything.** Before writing anything site-wide, check whether a single
URL accounts for most of the change. Homepages and one viral post routinely distort a
whole property's numbers. If one page drove it, the story is about that page.

**Brand vs. non-brand.** Queries containing the brand name behave completely differently
from the rest: they're driven by offline activity, launches, PR, ad spend. A brand-query
spike is not SEO progress. Split them out mentally whenever the brand appears in the top
queries — otherwise a funding announcement reads as a content strategy win.

**Seasonality.** Compare against the same period last year where the data exists (Search
Console keeps ~16 months, so this works). December for retail, August for B2B, exam season
for education — comparing against last month is misleading in every one of those cases.
Week-over-week comparisons in particular pick up holidays and single events easily.

**Sudden cliffs.** A discontinuity on a specific date points at a specific cause: an
algorithm update, a deployment, a redirect that broke, a robots.txt change, a manual
action. Find the date in the daily data, then ask what happened that day. Gradual decay
across the window is a different animal entirely — usually competitive, and usually slower
to fix.

**Device split.** Mobile and desktop often diverge, and a mobile-only drop points at page
experience, layout shift, or intrusive interstitials rather than content.

## Where the opportunity usually is

Ranked roughly by effort-to-return. The report surfaces the first two automatically; the
rest need your judgement.

1. **Striking distance (positions 4–20).** The cheapest wins on any site. The CTR curve is
   steep at the top — moving 7 → 3 can triple clicks on the same impressions.

   Rank these by *upside net of difficulty*, not by raw impressions. A term at 19 with
   2,000 impressions looks tempting and is usually a rewrite-plus-backlinks project; one
   at 6 with 600 impressions is an afternoon. The report's opportunity score already
   accounts for this — it assumes a good optimisation pass roughly halves the rank rather
   than teleporting everything to #3 — so trust its ordering over the impression column.

2. **High impressions, low CTR.** Ranking is fine, the snippet isn't earning the click.
   Title and meta description rewrites, structured data for rich results, matching the
   title to what the query actually asks. Fast to ship, fast to measure.

3. **Several URLs on one query.** When two or three pages both pick up impressions for the
   same term, they're usually splitting authority and neither ranks as well as one merged
   page would. Consolidate, or differentiate the intent clearly and pick one canonical
   target.

4. **Pages with impressions but near-zero clicks.** Often ranking for the wrong intent
   entirely — a product page surfacing for an informational query, say. Either retarget the
   page or build the page the query actually wants.

5. **Queries that disappeared.** A term with real volume last period and none this period
   fell off the visible results, which is a sharper signal than a gradual decline. Worth
   inspecting the page that used to rank.

6. **Sitemap gaps.** Submitted greatly exceeding indexed suggests quality or crawl-budget
   problems. Treat the number as directional — Search Console reports it inconsistently —
   but a large persistent gap is worth investigating.

## Traps

**Position is an impression-weighted average, not a rank.** A site can "lose" half a
position purely by starting to appear for new long-tail terms at position 40. That's growth
showing up as a red number. Always check whether impressions grew alongside a position
decline before calling it a loss.

**CTR is a ratio, per row.** Averaging row CTRs to get a total gives an answer that
disagrees with Search Console. Recompute from totals. (The renderer does this — hand it raw
rows and don't pre-aggregate.)

**Small numbers lie.** A query going from 2 clicks to 6 is "+200%" and means nothing.
Apply a volume floor before letting anything into the narrative; percentage changes on
double-digit bases are noise dressed as signal.

**Absent ≠ not indexed.** The API only returns URLs with at least one impression. A page
missing from the data may be indexed and simply never shown. Use `INSPECT_URL` if it
matters.

**Correlation with an update date isn't causation.** Sites move during algorithm updates
for reasons unrelated to the update. Note the timing, don't overclaim it.

**Last-days droop.** If the window runs closer than three days to today, the tail will
look like a collapse. Check the dates before diagnosing a crash.

## Writing the narrative

Four sections go into `narrative` in the report data. What makes each land:

**`headline`** — one or two sentences naming the single most important thing that happened
and the mechanism behind it. Not "clicks fell 12%" (that's on the metric card) but
"impressions grew 18% while clicks stayed flat — the site is being shown more and clicked
less, which points at snippets rather than rankings."

**`what_worked`** — specific, attributed, with the number that supports it. "The tools
pages carried the growth: the SERP simulator gained a full position and contributed a third
of the period's new impressions on its own." If genuinely nothing worked, say that. An
empty win section is honest; an invented one is corrosive.

**`what_didnt`** — the same standard, without hedging into meaninglessness. This is the
section people skip to, and the one that earns the report its credibility. Name the page,
give the number, offer the likely mechanism.

**`focus`** — three to five items, each with `title`, `why`, and `action`. The action has
to be something a person can start on this week. Compare:

> "Improve content quality on underperforming pages."

against:

> "Rewrite the title tag on /pricing — it's at position 6 with 1,400 impressions and a
> 1.1% CTR, roughly a fifth of what that position normally earns. Lead with 'pricing' and
> add the year."

The second one gets done.

**`caveats`** — where the data is thin, where the window is short, what you couldn't rule
out. This is not throat-clearing. Someone is going to spend a week's work on the basis of
this report, and they deserve to know which parts are solid.

One more thing: keep observation and inference visibly separate. "Homepage CTR halved
while position held" is a fact. "The title rewrite on the 14th probably backfired" is a
hypothesis, and should read like one — ideally with the check that would settle it.
Reports that blur the two get either over-trusted or discarded entirely, and both are bad
outcomes.
