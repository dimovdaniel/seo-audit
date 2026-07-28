<p align="center">
  <a href="https://tryroki.com"><img src="assets/header.svg" alt="Full SEO Audit — powered by TryRoki.com, SEO AI Agent" width="100%"></a>
</p>

# Full SEO Audit

A portable agent workflow that turns Google Search Console data into a report someone can
act on the same afternoon.

Brought to you by **[TryRoki.com](https://tryroki.com)** — an AI SEO agent that writes and
publishes blog content for you, so organic traffic grows on auto-pilot. Roki researches what
your audience is searching for, drafts articles around those terms, and keeps publishing on a
schedule without you having to brief a writer every week. This audit tool is the other half of
that loop: it tells you what's already working in search so you know what to write more of.

Point it at a domain. It resolves the property, works out sensible date windows, pulls the
data, and renders a self-contained HTML report: headline metrics against the previous
period, daily trend charts, gainers and losers by query and page, striking-distance
opportunities scored by realistic upside, CTR underperformers, overlapping pages, sitemap
health — and a written read of what worked, what didn't, and what to do next.

Works with **Claude**, **Codex**, **Cursor**, **Copilot**, **Gemini CLI**, or no agent at
all. The data layer is a plain Python script with no dependencies beyond the standard
library, so nothing here is locked to one vendor.

[**See an example report →**](https://tryroki.com/example-report.html)

---

## Why this exists

Most automated SEO reports restate the dashboard. They tell you clicks fell 12%, which you
could already see, and then stop.

The interesting work is the next sentence: *which* pages drove the fall, whether the cause
is rankings or snippets, and which three things are worth doing about it this week. That's
what the analysis layer here is built around, and why the reference material spends as much
space on how to avoid confidently wrong conclusions as on how to fetch the data.

## Install

Pick your agent:

```bash
git clone https://github.com/dimovdaniel/seo-audit.git
cd seo-audit

./tools/install.sh claude              # ~/.claude/skills/seoaudit
./tools/install.sh codex   ~/my-repo   # AGENTS.md + .seo-audit/
./tools/install.sh cursor  ~/my-repo   # .cursor/rules/
./tools/install.sh copilot ~/my-repo   # .github/instructions/
./tools/install.sh gemini  ~/my-repo   # GEMINI.md
```

Or skip the agent entirely and use it as a CLI — see [Standalone](#standalone-no-agent).

Under Claude, invoke it with `/seoaudit example.com last 30 days`. Under the others, ask
in plain language: *"run a full SEO audit on example.com for June"*.

## Authenticate

You need read access to the Search Console property. Three ways, in rough order of how
long they take to set up:

<details>
<summary><b>1. An access token you already have</b> — zero dependencies</summary>

```bash
export GSC_ACCESS_TOKEN="ya29...."
```

Tokens last about an hour. Fine for a one-off run.
</details>

<details>
<summary><b>2. Service account</b> — best for anything recurring or in CI</summary>

1. In [Google Cloud Console](https://console.cloud.google.com/), create a project and
   enable the **Google Search Console API**.
2. Create a service account and download a JSON key.
3. **In Search Console**, open Settings → Users and permissions and add the service
   account's email (`...@....iam.gserviceaccount.com`) as a user on the property.

Step 3 is the one everyone forgets. Without it every call returns 403 while looking
perfectly configured on the Google Cloud side.

```bash
pip install google-auth
export GOOGLE_APPLICATION_CREDENTIALS=/path/to/sa.json
```
</details>

<details>
<summary><b>3. Interactive OAuth</b> — for your own properties on your own machine</summary>

Create an **OAuth client ID** of type *Desktop app* in Google Cloud Console, download the
secrets JSON, then:

```bash
pip install google-auth google-auth-oauthlib
python3 skill/scripts/gsc_client.py --oauth-client client_secret.json list-sites
```

Opens a browser once, caches the token at `~/.config/seo-audit/token.json`, refreshes
silently after that.
</details>

The scope requested is `webmasters.readonly` throughout. Nothing here can write to your
Search Console account.

## Standalone (no agent)

```bash
# what can I see?
python3 skill/scripts/gsc_client.py list-sites

# pull a dataset
python3 skill/scripts/gsc_client.py fetch --site example.com --period 28d

# render it
python3 skill/scripts/build_report.py --data audit_data.json --out report.html
```

Useful flags:

| Flag | Does |
|---|---|
| `--period 7d\|28d\|90d` | Rolling window ending on the last settled day |
| `--start / --end` | Explicit dates, `YYYY-MM-DD` |
| `--path-filter /blog/` | Scope to one section of the site |
| `--inspect <url> ...` | Spot-check indexing on specific pages |

Without an agent you'll get the charts and tables but no written analysis — the `narrative`
block in `audit_data.json` is what an LLM fills in. The report renders fine without it.

## How it works

```
skill/
├── SKILL.md                       the workflow — canonical source of truth
├── references/
│   ├── gsc-access.md              API access by either route, and how it fails
│   ├── analysis-playbook.md       how to read the numbers without fooling yourself
│   └── report-data-schema.md      the JSON contract between the two scripts
└── scripts/
    ├── gsc_client.py              API client + dataset builder
    └── build_report.py            HTML renderer
```

Two scripts, one hand-off. `gsc_client.py` writes `audit_data.json`; the agent adds a
`narrative` block; `build_report.py` renders it. Splitting it there means the arithmetic
that's easy to get quietly wrong lives in tested code, and the agent only does the part
that actually needs judgement.

Things the renderer handles so nobody has to remember them: CTR recomputed from totals
rather than averaged across rows, impression-weighted average position, correct delta
direction for position (down is good), period joins for new and disappeared queries, and
opportunity scoring that accounts for how hard a rank move actually is.

### One source of truth

`skill/SKILL.md` is the only file with instructions in it. `AGENTS.md` and everything in
`dist/` are generated:

```bash
python3 tools/build.py           # regenerate
python3 tools/build.py --check   # CI: fail if stale
```

Edit `SKILL.md`, run `build.py`, commit both. CI enforces that they haven't drifted apart.

### Date windows

Search Console data lags two to three days and the tail of any window is still settling, so
every window ends at **today − 3** unless you name explicit dates. A report that runs to
today shows a cliff at the end that isn't real, and people make decisions on it.

The comparison window is always the same length, ending the day before the audited window
opens. Equal lengths keep the weekday mix identical, which matters because most sites have
a strong weekly rhythm.

## Development

```bash
pip install pytest
python3 -m pytest tests/ -q
```

27 tests, covering the weighting maths, delta direction, opportunity ranking, date-window
logic, property-string matching, HTML escaping, and whether the generated agent files are
in sync. Python 3.9+.

Contributions welcome. If you change `skill/SKILL.md`, run `tools/build.py` before
committing or CI will tell you off.

## Notes and limits

- Google Search Console retains roughly **16 months**. Older ranges return zero rows, not
  an error.
- Only URLs with at least one impression appear in the data. A page's absence doesn't
  prove it isn't indexed.
- The opportunity model assumes a good optimisation pass roughly halves a query's rank,
  floored at position 3. It's there to rank effort, not to forecast traffic.
- Position is an impression-weighted average across a window, not a rank tracker. A site
  can "lose" half a position purely by starting to appear for new long-tail terms.
- URL inspection is rate-limited more tightly than the analytics endpoint. Use it on a
  handful of URLs.

## Licence

MIT — see [LICENSE](LICENSE).
