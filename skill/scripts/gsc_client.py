#!/usr/bin/env python3
"""
gsc_client.py — talk to the Google Search Console API without any agent-specific
connector, and assemble a complete audit dataset in one command.

This exists so the audit is portable. If your agent has a Search Console MCP
connector (Composio and others), use it. If it doesn't — Codex, a CI job, a
cron, a plain terminal — this script gets the same data with nothing but Python.

    python3 gsc_client.py list-sites
    python3 gsc_client.py fetch --site sc-domain:example.com --out audit_data.json
    python3 gsc_client.py fetch --site sc-domain:example.com --period 28d
    python3 gsc_client.py fetch --site sc-domain:example.com \
        --start 2026-06-01 --end 2026-06-30
    python3 gsc_client.py inspect --site sc-domain:example.com --url https://example.com/

Authentication — first match wins:

  1. GSC_ACCESS_TOKEN            A bearer token you already have. No dependencies.
  2. --credentials sa.json       Service account key, or GOOGLE_APPLICATION_CREDENTIALS.
                                 Add the service account's email as a user in
                                 Search Console first, or every call returns 403.
  3. --oauth-client secrets.json Installed-app OAuth. Opens a browser once, then
                                 caches the token in ~/.config/seo-audit/token.json.

Options 2 and 3 need `google-auth` (and `google-auth-oauthlib` for 3):

    pip install google-auth google-auth-oauthlib

Option 1 needs nothing beyond the standard library.
"""

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, timedelta

WEBMASTERS = "https://www.googleapis.com/webmasters/v3"
INSPECTION = "https://searchconsole.googleapis.com/v1/urlInspection/index:inspect"
SCOPES = ["https://www.googleapis.com/auth/webmasters.readonly"]
TOKEN_CACHE = os.path.expanduser("~/.config/seo-audit/token.json")

# Search Console data lags a couple of days and the tail of any window is still
# settling. Ending a report on today's date produces a cliff that isn't real.
SETTLED_LAG_DAYS = 3


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------

def get_access_token(credentials=None, oauth_client=None):
    token = os.environ.get("GSC_ACCESS_TOKEN")
    if token:
        return token.strip()

    cred_path = credentials or os.environ.get("GOOGLE_APPLICATION_CREDENTIALS")
    if cred_path:
        try:
            from google.oauth2 import service_account
            from google.auth.transport.requests import Request
        except ImportError:
            sys.exit("Service account auth needs google-auth:\n"
                     "    pip install google-auth")
        creds = service_account.Credentials.from_service_account_file(
            cred_path, scopes=SCOPES)
        creds.refresh(Request())
        return creds.token

    if oauth_client:
        return _oauth_token(oauth_client)

    sys.exit(
        "No credentials found. Pick one:\n"
        "  export GSC_ACCESS_TOKEN=ya29....\n"
        "  --credentials service-account.json\n"
        "  --oauth-client client_secret.json\n"
        "See the README for how to obtain each.")


def _oauth_token(client_secrets):
    try:
        from google.oauth2.credentials import Credentials
        from google.auth.transport.requests import Request
        from google_auth_oauthlib.flow import InstalledAppFlow
    except ImportError:
        sys.exit("OAuth needs google-auth-oauthlib:\n"
                 "    pip install google-auth google-auth-oauthlib")

    creds = None
    if os.path.exists(TOKEN_CACHE):
        try:
            creds = Credentials.from_authorized_user_file(TOKEN_CACHE, SCOPES)
        except Exception:
            creds = None
    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
    if not creds or not creds.valid:
        flow = InstalledAppFlow.from_client_secrets_file(client_secrets, SCOPES)
        creds = flow.run_local_server(port=0)
        os.makedirs(os.path.dirname(TOKEN_CACHE), exist_ok=True)
        with open(TOKEN_CACHE, "w", encoding="utf-8") as fh:
            fh.write(creds.to_json())
        os.chmod(TOKEN_CACHE, 0o600)
    return creds.token


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------

def api(url, token, body=None, method=None, retries=4):
    """One API call with backoff on the errors that are actually transient."""
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        url, data=data, method=method or ("POST" if data else "GET"),
        headers={"Authorization": f"Bearer {token}",
                 "Content-Type": "application/json",
                 "Accept": "application/json"})
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(req, timeout=90) as resp:
                return json.loads(resp.read().decode() or "{}")
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode()[:400]
            # 429 and 5xx are worth retrying. 4xx otherwise is a real problem.
            if exc.code in (429, 500, 502, 503) and attempt < retries - 1:
                time.sleep(2 ** attempt)
                continue
            hint = ""
            if exc.code == 403:
                hint = ("\nHint: the authenticated account needs access to this "
                        "property in Search Console. For a service account, add its "
                        "email as a user under Settings \u2192 Users and permissions.")
            elif exc.code == 404:
                hint = "\nHint: the property string must match exactly. Run list-sites."
            raise SystemExit(f"HTTP {exc.code} on {url}\n{detail}{hint}")
        except urllib.error.URLError as exc:
            if attempt < retries - 1:
                time.sleep(2 ** attempt)
                continue
            raise SystemExit(f"Network error calling {url}: {exc}")
    return {}


def enc(site_url):
    """Property strings contain : and / and must be fully percent-encoded."""
    return urllib.parse.quote(site_url, safe="")


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

def list_sites(token):
    return api(f"{WEBMASTERS}/sites", token).get("siteEntry", []) or []


def search_analytics(token, site, start, end, dimensions=None, row_limit=1000,
                     filters=None, search_type="web", paginate=True):
    """Query search analytics, following pagination to the end of the result set."""
    url = f"{WEBMASTERS}/sites/{enc(site)}/searchAnalytics/query"
    rows, start_row = [], 0
    while True:
        body = {
            "startDate": start,
            "endDate": end,
            "dimensions": dimensions or [],
            "rowLimit": row_limit,
            "startRow": start_row,
            "type": search_type,
            "dataState": "final",
        }
        if filters:
            body["dimensionFilterGroups"] = filters
        # A successful response can legitimately omit `rows` entirely.
        batch = api(url, token, body).get("rows") or []
        rows.extend(batch)
        if not paginate or len(batch) < row_limit or len(rows) >= 25000:
            break
        start_row += row_limit
    return rows


def list_sitemaps(token, site):
    return api(f"{WEBMASTERS}/sites/{enc(site)}/sitemaps", token).get("sitemap", []) or []


def inspect_url(token, site, url):
    res = api(INSPECTION, token, {"inspectionUrl": url, "siteUrl": site})
    idx = (res.get("inspectionResult") or {}).get("indexStatusResult") or {}
    return {
        "url": url,
        "verdict": idx.get("verdict", "UNKNOWN"),
        "coverageState": idx.get("coverageState", ""),
        "lastCrawlTime": idx.get("lastCrawlTime", ""),
        "robotsTxtState": idx.get("robotsTxtState", ""),
        "indexingState": idx.get("indexingState", ""),
        "googleCanonical": idx.get("googleCanonical", ""),
    }


# ---------------------------------------------------------------------------
# Date windows
# ---------------------------------------------------------------------------

def settled_end(today=None):
    return (today or date.today()) - timedelta(days=SETTLED_LAG_DAYS)


def resolve_window(start=None, end=None, period="7d", today=None):
    """Return (current, comparison) windows as ((start,end),(start,end)).

    The comparison window is always the same length, ending the day before the
    audited window opens. Equal lengths keep the weekday mix identical, which
    matters because most sites have a strong weekly rhythm.
    """
    if start and end:
        s, e = date.fromisoformat(start), date.fromisoformat(end)
    else:
        n = int(str(period).rstrip("dD") or 7)
        e = settled_end(today)
        s = e - timedelta(days=n - 1)
    if s > e:
        raise SystemExit(f"Start date {s} is after end date {e}.")

    length = (e - s).days + 1
    pe = s - timedelta(days=1)
    ps = pe - timedelta(days=length - 1)

    horizon = (today or date.today()) - timedelta(days=480)  # ~16 months
    if ps < horizon:
        print(f"Warning: {ps} is near or past the ~16-month retention limit; "
              f"the comparison window may come back empty.", file=sys.stderr)
    return (s.isoformat(), e.isoformat()), (ps.isoformat(), pe.isoformat())


def label_for(start, end):
    days = (date.fromisoformat(end) - date.fromisoformat(start)).days + 1
    return f"{days} days"


# ---------------------------------------------------------------------------
# The full pull
# ---------------------------------------------------------------------------

def fetch_audit(token, site, cur, prev, path_filter=None, inspect_urls=None,
                verbose=True):
    filters = None
    if path_filter:
        filters = [{"filters": [{"dimension": "page", "operator": "contains",
                                 "expression": path_filter}]}]

    def say(msg):
        if verbose:
            print(f"  {msg}", file=sys.stderr)

    def q(window, dims, limit=1000):
        return search_analytics(token, site, window[0], window[1],
                                dimensions=dims, row_limit=limit, filters=filters)

    say("daily trend")
    daily_cur, daily_prev = q(cur, ["date"], 500), q(prev, ["date"], 500)
    say("queries")
    q_cur, q_prev = q(cur, ["query"]), q(prev, ["query"])
    say("pages")
    p_cur, p_prev = q(cur, ["page"]), q(prev, ["page"])
    say("devices, countries")
    devices, countries = q(cur, ["device"], 20), q(cur, ["country"], 50)
    say("query x page")
    query_page = q(cur, ["query", "page"], 2000)
    say("sitemaps")
    try:
        sitemaps = list_sitemaps(token, site)
    except SystemExit as exc:
        say(f"sitemaps unavailable ({exc})")
        sitemaps = []

    inspections = []
    for url in (inspect_urls or []):
        say(f"inspecting {url}")
        try:
            inspections.append(inspect_url(token, site, url))
        except SystemExit as exc:
            say(f"inspection failed: {exc}")

    data = {
        "site": site,
        "period": {"label": label_for(*cur), "start": cur[0], "end": cur[1]},
        "comparison": {"label": f"Previous {label_for(*prev)}",
                       "start": prev[0], "end": prev[1]},
        "daily": {"current": daily_cur, "previous": daily_prev},
        "queries": {"current": q_cur, "previous": q_prev},
        "pages": {"current": p_cur, "previous": p_prev},
        "devices": {"current": devices},
        "countries": {"current": countries},
        "query_page": query_page,
        "sitemaps": sitemaps,
    }
    if inspections:
        data["inspections"] = inspections
    if path_filter:
        data.setdefault("narrative", {})["caveats"] = [
            f"Scoped to URLs containing '{path_filter}'. Totals are not site-wide."]
    return data


def resolve_site(token, requested):
    """Match a loose domain against real property strings.

    The exact string matters: every later call silently returns zero rows if it
    doesn't match character for character. Never construct one — always pick a
    real entry back out of the list.
    """
    sites = list_sites(token)
    if not sites:
        sys.exit("No verified properties on this account. Check that you "
                 "authorised the right Google account.")
    urls = [s["siteUrl"] for s in sites]
    if requested in urls:
        return requested

    needle = (requested or "").lower()
    for prefix in ("sc-domain:", "https://", "http://"):
        if needle.startswith(prefix):
            needle = needle[len(prefix):]
    needle = needle.rstrip("/").removeprefix("www.")

    def bare(u):
        return (u.lower().replace("sc-domain:", "").replace("https://", "")
                .replace("http://", "").rstrip("/").removeprefix("www."))

    matches = [u for u in urls if bare(u) == needle]
    if not matches:
        matches = [u for u in urls if needle and needle in bare(u)]
    if not matches:
        listing = "\n".join(f"  {s['siteUrl']}  ({s.get('permissionLevel','?')})"
                            for s in sites)
        sys.exit(f"No property matching '{requested}'. Available:\n{listing}")

    # A domain property aggregates every subdomain and protocol, which is almost
    # always what someone means by "how is my site doing".
    matches.sort(key=lambda u: (not u.startswith("sc-domain:"), len(u)))
    if len(matches) > 1:
        print(f"Matched '{requested}' to {matches[0]} "
              f"(also available: {', '.join(matches[1:])})", file=sys.stderr)
    return matches[0]


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--credentials", help="service account JSON key")
    ap.add_argument("--oauth-client", help="OAuth installed-app client secrets JSON")
    sub = ap.add_subparsers(dest="command", required=True)

    sub.add_parser("list-sites", help="list verified properties")

    f = sub.add_parser("fetch", help="pull a full audit dataset")
    f.add_argument("--site", required=True, help="property string or bare domain")
    f.add_argument("--start", help="YYYY-MM-DD")
    f.add_argument("--end", help="YYYY-MM-DD")
    f.add_argument("--period", default="7d", help="rolling window, e.g. 7d, 28d, 90d")
    f.add_argument("--path-filter", help="restrict to URLs containing this string")
    f.add_argument("--inspect", nargs="*", default=[], help="URLs to spot-check")
    f.add_argument("--out", default="audit_data.json")
    f.add_argument("--quiet", action="store_true")

    i = sub.add_parser("inspect", help="inspect a single URL")
    i.add_argument("--site", required=True)
    i.add_argument("--url", required=True)

    args = ap.parse_args()
    token = get_access_token(args.credentials, args.oauth_client)

    if args.command == "list-sites":
        for s in list_sites(token):
            print(f"{s['siteUrl']}\t{s.get('permissionLevel', '?')}")
        return

    site = resolve_site(token, args.site)

    if args.command == "inspect":
        print(json.dumps(inspect_url(token, site, args.url), indent=2))
        return

    cur, prev = resolve_window(args.start, args.end, args.period)
    if not args.quiet:
        print(f"Auditing {site}\n  {cur[0]} \u2192 {cur[1]}  "
              f"against  {prev[0]} \u2192 {prev[1]}", file=sys.stderr)

    data = fetch_audit(token, site, cur, prev, args.path_filter,
                       args.inspect, verbose=not args.quiet)
    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2)

    totals = sum(r.get("clicks", 0) for r in data["daily"]["current"])
    print(f"Wrote {args.out} \u2014 {len(data['queries']['current'])} queries, "
          f"{len(data['pages']['current'])} pages, {totals:.0f} clicks in window")
    if not data["daily"]["current"]:
        print("No rows returned. Check the property string and that the date "
              "range is inside the ~16-month retention window.", file=sys.stderr)


if __name__ == "__main__":
    main()
