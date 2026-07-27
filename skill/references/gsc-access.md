# Google Search Console access

Everything needed to get from "no connection" to "rows in hand", by either route.

**Contents**
- [Choosing a route](#choosing-a-route)
- [Route B — the bundled API client](#route-b--the-bundled-api-client)
- [Route A — MCP connector](#route-a--mcp-connector)
- [The API surface](#the-api-surface)
- [Call recipes](#call-recipes)
- [Failure signatures](#failure-signatures)

---

## Choosing a route

| What you have | Route |
|---|---|
| Search Console tools already loaded in the session | Use them |
| Shell access and Python | **B** — `scripts/gsc_client.py`. Most portable, one command |
| A connector platform (Composio and similar) but no shell | **A** — connector tools |
| Neither | Ask the person to set up one of the two. Don't proceed |

Route B is the default when you have a shell. It works identically under Claude, Codex,
Cursor, a CI job or a cron, needs no connector, and pulls the entire dataset in a single
command. Route A is there for chat-only environments.

Whichever route, the same rules about property strings, date windows and quiet failures
apply — see [Failure signatures](#failure-signatures).

## Route B — the bundled API client

```bash
python3 scripts/gsc_client.py list-sites
python3 scripts/gsc_client.py fetch --site example.com --period 28d --out audit_data.json
```

Authentication, first match wins:

### 1. An access token you already have

```bash
export GSC_ACCESS_TOKEN="ya29...."
```

Zero dependencies — standard library only. Tokens expire in about an hour, so this suits
a one-off run or an environment that mints tokens for you.

### 2. Service account

Best for anything recurring or unattended, and the only sane option in CI.

1. In Google Cloud Console, create a project and enable the **Google Search Console API**.
2. Create a service account and download a JSON key.
3. **In Search Console** — this is the step everyone misses — open Settings → Users and
   permissions and add the service account's email address
   (`...@....iam.gserviceaccount.com`) as a user on the property. Full or Restricted both
   work for reading.

```bash
python3 scripts/gsc_client.py --credentials sa.json list-sites
# or
export GOOGLE_APPLICATION_CREDENTIALS=/path/to/sa.json
```

Needs `pip install google-auth`. Skipping step 3 produces a 403 on every call while
looking perfectly configured from the Google Cloud side.

### 3. OAuth (interactive)

For a human running this on their own laptop against their own properties.

1. In Google Cloud Console, create an **OAuth client ID** of type *Desktop app*.
2. Download the client secrets JSON.

```bash
python3 scripts/gsc_client.py --oauth-client client_secret.json list-sites
```

Opens a browser once, then caches the token at `~/.config/seo-audit/token.json` (mode
0600) and refreshes it silently after that. Needs
`pip install google-auth google-auth-oauthlib`.

The scope used throughout is `https://www.googleapis.com/auth/webmasters.readonly`. The
client never requests write scope, so it cannot submit sitemaps or add properties even if
asked to.

## Route A — MCP connector

Connector platforms expose the same API as tools. Composio is the common one; the pattern
generalises.

Work out which situation you're in before doing anything else:

| What you see | Means | Do |
|---|---|---|
| `GOOGLE_SEARCH_CONSOLE_*` tools loaded | You have access | Go straight to `LIST_SITES` |
| Composio tools present | Installed; connection status unknown | `COMPOSIO_SEARCH_TOOLS`, read `toolkit_connection_statuses` |
| Neither | No connector | Give setup instructions and stop |

A single `COMPOSIO_SEARCH_TOOLS` call answers the second and third rows at once — it
returns tool schemas *and* connection status, including which accounts are connected and
which properties each can see. Use it as the probe rather than making a speculative data
call and interpreting the error. Pass `session: {generate_id: true}` on the first call and
reuse the returned `session_id` for the rest of the audit.

**Setting up Composio from scratch.** The person has to do this themselves; give the steps
and stop rather than working against an absent connection:

1. Go to **https://composio.dev/claude** and follow the setup for the Claude connector.
2. Add Composio as a connector (Settings → Connectors).
3. Inside Composio, connect **Google Search Console** and authorise the Google account
   that owns the property.
4. Re-run `/seoaudit`.

The authorised account must already have the property verified in Search Console. No
connector can grant access to a property the Google account can't see.

**Connecting the toolkit:**

```
COMPOSIO_MANAGE_CONNECTIONS
  toolkits: [{ name: "google_search_console", action: "add" }]
```

Present the returned `redirect_url` as a markdown link — it's a browser OAuth flow — then
poll `COMPOSIO_WAIT_FOR_CONNECTIONS` until the status reads `ACTIVE`.

**Multiple Google accounts.** `toolkit_connection_statuses[].accounts` lists each connected
account with an `id`, `alias`, `is_default`, and a `user_info.siteEntry` preview of the
properties it can see. When more than one is connected, `account_selection` comes back as
`required` and every execution needs `connected_account_id` set explicitly. Two useful
consequences: the `siteEntry` preview often tells you which account owns the domain without
a further call, and a property "missing" from the default account is frequently just in
another one. Check all of them before reporting a site unavailable.

Tool slugs: `GOOGLE_SEARCH_CONSOLE_LIST_SITES`, `_SEARCH_ANALYTICS_QUERY`,
`_LIST_SITEMAPS`, `_GET_SITEMAP`, `_INSPECT_URL`, `_GET_SITE`, `_SUBMIT_SITEMAP`,
`_ADD_SITE`. Execute through `COMPOSIO_MULTI_EXECUTE_TOOL` with `tool_slug` and an
`arguments` object.

## The API surface

Same endpoints underneath both routes. Connector argument names are snake_case
(`site_url`, `start_date`); the REST API uses camelCase (`siteUrl`, `startDate`).

### List sites
`GET /webmasters/v3/sites` → `siteEntry[]` of `{siteUrl, permissionLevel}`.

Iterate the whole array. `permissionLevel` varies per property — `siteOwner`,
`siteFullUser`, `siteRestrictedUser` — and restricted access limits what later calls
return, which is worth surfacing if a report comes back thinner than expected. An empty
`siteEntry` means either no verified properties or missing OAuth scopes; the two look
identical from here, so name both.

### Search analytics
`POST /webmasters/v3/sites/{siteUrl}/searchAnalytics/query` — the workhorse. The
`{siteUrl}` path segment must be **fully percent-encoded**, colons and slashes included.

| Field | Required | Notes |
|---|---|---|
| `startDate` / `endDate` | yes | `YYYY-MM-DD`, inclusive |
| `dimensions` | no | `query`, `page`, `country`, `device`, `date`, `searchAppearance`, `hour`. `[]` gives window totals |
| `rowLimit` | no | Default 1000, max 25000 |
| `startRow` | no | Pagination offset |
| `type` | no | `web` (default), `image`, `video`, `news`, `discover`, `googleNews` |
| `dataState` | no | `final` (default) or `all`. `final` is correct — `all` includes unsettled data |
| `aggregationType` | no | Leave on `auto` unless you have a specific reason |
| `dimensionFilterGroups` | no | `[{filters:[{dimension, operator, expression}]}]`. Operators: `equals`, `notEquals`, `contains`, `notContains`, `includingRegex`, `excludingRegex` |

Rows: `{keys: [...], clicks, impressions, ctr, position}`. Sorted by clicks descending,
except grouped by `date` which sorts ascending by date.

### Sitemaps
`GET /webmasters/v3/sites/{siteUrl}/sitemaps` → `sitemap[]` with `path`, `isPending`,
`isSitemapsIndex`, `lastSubmitted`, `lastDownloaded`, `errors`, `warnings`, and
`contents[]` carrying `submitted` and `indexed`.

The numeric fields frequently arrive as **strings**. Cast before comparing or summing —
`"12" > 9` is not a comparison you want to be making. `contents` may be absent entirely.

### URL inspection
`POST https://searchconsole.googleapis.com/v1/urlInspection/index:inspect` with
`inspectionUrl` and `siteUrl`. The URL must sit inside the property. Returns crawl and
index verdicts, canonical selection, last crawl time. Fields can be missing or `UNKNOWN`
for legitimate reasons — that's a state, not an error. Rate limited more tightly than
analytics, so use it on a handful of URLs rather than across a site.

### Write operations
`SUBMIT_SITEMAP` and `ADD_SITE` modify someone's live Search Console account. An audit
surfaces a missing or stale sitemap as a recommendation and offers — it doesn't submit
unprompted. People are entitled to decide what gets pushed to Google under their own
property. (`gsc_client.py` requests read-only scope, so it can't do this at all.)

## Call recipes

Window totals, as a first sanity check:

```json
{"startDate": "2026-07-17", "endDate": "2026-07-23", "dimensions": [], "dataState": "final"}
```

Daily trend for the charts:

```json
{"startDate": "2026-07-17", "endDate": "2026-07-23", "dimensions": ["date"], "rowLimit": 100}
```

Query × page, for finding several URLs competing on one term:

```json
{"startDate": "2026-07-17", "endDate": "2026-07-23",
 "dimensions": ["query", "page"], "rowLimit": 2000}
```

Scoping to one section of a site, when asked:

```json
{"dimensionFilterGroups": [{"filters": [
  {"dimension": "page", "operator": "contains", "expression": "/blog/"}]}]}
```

## Failure signatures

| Symptom | Almost always means |
|---|---|
| Zero rows, no error | Property string doesn't match exactly, or the range is outside the ~16-month retention window |
| `403` on every call | Service account not added as a user in Search Console, or wrong OAuth scopes |
| `403 ACCESS_TOKEN_SCOPE_INSUFFICIENT` | Connection needs reauthorising with the right scope |
| `404` on get-site | Property not verified for this account. Permanent, not transient |
| `400 INVALID_ARGUMENT` | Malformed `dimensionFilterGroups`, or an unsupported dimension/operator pair |
| Rows returned == `rowLimit` | You're being truncated — paginate with `startRow` |
| Filters return nothing, no error | Invalid dimension names and mismatched expressions fail silently. Verify the filter before believing the emptiness |
| Response omits `rows` | Valid "no data for this window". Not a failure |
| `401` mid-run | Access token expired (they last about an hour). Use a service account for anything long |

The recurring theme: this API fails quietly. An empty result is far more often a malformed
request than a site with no traffic. When something comes back empty, re-verify the
property string and the date range before writing "traffic has collapsed" in a report.
