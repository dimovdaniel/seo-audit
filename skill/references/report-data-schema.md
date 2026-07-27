# Report data schema

The shape of the JSON you hand to `scripts/build_report.py`.

The design principle: **pass Search Console rows through untouched**. The renderer
normalises `keys`/`key`, recomputes CTR from totals, weights position by impressions, and
does all the joins and rankings. Pre-aggregating by hand is where the numbers go wrong.

Only `site`, `period` and `comparison` are required. Every section is optional — the
renderer omits what it isn't given rather than printing empty scaffolding, so a partial
audit produces a shorter report rather than a broken one.

```jsonc
{
  "site": "sc-domain:example.com",          // the exact property string used

  "period":     { "label": "Last 7 days",     "start": "2026-07-17", "end": "2026-07-23" },
  "comparison": { "label": "Previous 7 days", "start": "2026-07-10", "end": "2026-07-16" },

  // Optional. Derived from `daily` if omitted — usually simpler to omit.
  "totals": {
    "current":  { "clicks": 312, "impressions": 11840, "ctr": 0.026, "position": 14.2 },
    "previous": { "clicks": 287, "impressions": 10020, "ctr": 0.029, "position": 15.1 }
  },

  // dimensions: ["date"]. Drives the trend charts.
  "daily": {
    "current":  [ { "keys": ["2026-07-17"], "clicks": 44, "impressions": 1680,
                    "ctr": 0.0262, "position": 14.1 } ],
    "previous": [ /* same shape */ ]
  },

  // dimensions: ["query"]
  "queries":  { "current": [ /* rows */ ], "previous": [ /* rows */ ] },

  // dimensions: ["page"]
  "pages":    { "current": [ /* rows */ ], "previous": [ /* rows */ ] },

  // dimensions: ["device"] / ["country"] — current window only
  "devices":   { "current": [ /* rows */ ] },
  "countries": { "current": [ /* rows */ ] },

  // dimensions: ["query","page"] — flat array, not split by period.
  // keys[0] is the query, keys[1] the URL. Used to find competing pages.
  "query_page": [ { "keys": ["ai blog generator", "https://example.com/"],
                    "clicks": 40, "impressions": 600, "ctr": 0.067, "position": 6.1 } ],

  // LIST_SITEMAPS response, straight through. String-typed counters are fine.
  "sitemaps": [
    { "path": "https://example.com/sitemap.xml",
      "contents": [ { "submitted": "148", "indexed": "96" } ],
      "errors": "0", "warnings": "2",
      "lastSubmitted": "2026-07-02T10:11:00Z", "isPending": false }
  ],

  // Optional INSPECT_URL spot checks, flattened to the fields worth showing.
  "inspections": [
    { "url": "https://example.com/blog/post",
      "verdict": "PASS",
      "coverageState": "Submitted and indexed",
      "lastCrawlTime": "2026-07-21T04:00:00Z" }
  ],

  // Yours to write. See references/analysis-playbook.md.
  "narrative": {
    "headline": "One or two sentences: what happened and why.",

    "what_worked": [
      { "title": "Short claim", "detail": "The evidence and the mechanism." }
    ],
    "what_didnt": [
      { "title": "Short claim", "detail": "The evidence and the mechanism." }
    ],

    "focus": [
      { "title": "Rewrite the /pricing title tag",
        "why": "Position 6 with 1,400 impressions and 1.1% CTR — about a fifth of what that position normally earns.",
        "action": "Lead with 'pricing', add the year, and keep it under 60 characters." }
    ],

    "caveats": [
      "The last two days of the window may still be settling.",
      "Brand queries aren't split out, so the launch on the 19th inflates the totals."
    ]
  }
}
```

## Notes

**Row shape.** `{keys: [...], clicks, impressions, ctr, position}` — exactly what the API
returns. A `key` string is accepted in place of `keys` if you have one. `ctr` and
`position` are optional on any row; the renderer recomputes what it needs.

**`what_worked` / `what_didnt`** also accept plain strings instead of objects, if a claim
doesn't need a title.

**`focus`** likewise accepts plain strings, though items with `why` and `action` render
considerably better and are more likely to be acted on.

**What the renderer derives on its own** — don't compute these yourself:

- period-over-period deltas on every metric, with correct direction for position
- gainers and losers by query and page
- striking-distance opportunities and their modelled upside
- CTR-versus-expected gaps for pages and queries
- new and disappeared queries
- overlapping-page detection from `query_page`
- all charts

## Running it

```bash
python3 scripts/build_report.py --data audit_data.json --out seo-audit-example-2026-07-23.html
```

Pure standard library, no dependencies, no network calls. Output is one self-contained
HTML file that prints cleanly and works offline.
