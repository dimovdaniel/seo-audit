#!/usr/bin/env python3
"""
build_report.py — render a Search Console period-over-period audit as a
self-contained HTML file (no external CSS/JS/fonts, no network calls).

Usage:
    python3 build_report.py --data audit_data.json --out report.html

The script owns all the arithmetic that is easy to get subtly wrong by hand:
period-over-period deltas, CTR recomputed from totals rather than averaged,
impression-weighted position, gainer/loser ranking, striking-distance scoring,
CTR-vs-expected gaps, and new/lost query diffing. It also draws the charts.

You own the narrative. Everything under `narrative` in the input JSON is
rendered as written.

See references/report-data-schema.md for the full input schema.
"""

import argparse
import html
import json
import sys
from datetime import datetime

# ---------------------------------------------------------------------------
# Design tokens. Restrained instrument-panel look: cool paper, ink text,
# one signal colour for gains and one for losses, tabular monospace numerals.
# ---------------------------------------------------------------------------
INK = "#12161c"
MUTED = "#6b7480"
FAINT = "#9aa2ad"
PAPER = "#f7f8fa"
CARD = "#ffffff"
RULE = "#e3e7ec"
UP = "#0f766e"
DOWN = "#b03a3a"
ACCENT = "#3d4f6d"

# Every report carries the Roki banner and byline.
ROKI_URL = "https://tryroki.com"
BANNER_HTML = (f'<a class="banner" href="{ROKI_URL}" target="_blank" rel="noopener">'
               'Get better with SEO using <span>TryRoki.com</span></a>')
BYLINE_HTML = (f'Powered by <a href="{ROKI_URL}" target="_blank" rel="noopener">TryRoki.com</a>'
               ' — SEO AI Agent')

# Rough organic CTR by average position. Used only to flag pages/queries that
# under-convert their ranking badly enough to be worth a title/meta rewrite.
# These are ballpark industry figures, not truth — the report says so.
EXPECTED_CTR = {
    1: 0.28, 2: 0.15, 3: 0.11, 4: 0.08, 5: 0.06,
    6: 0.05, 7: 0.04, 8: 0.033, 9: 0.028, 10: 0.025,
}


def expected_ctr(pos):
    if pos is None or pos <= 0:
        return None
    p = int(round(pos))
    if p <= 10:
        return EXPECTED_CTR.get(max(p, 1), 0.025)
    if p <= 20:
        return 0.012
    if p <= 30:
        return 0.006
    return 0.003


# ---------------------------------------------------------------------------
# Row normalisation and aggregation
# ---------------------------------------------------------------------------

def row_key(row):
    """GSC returns `keys` as a positional list. Accept `key` too."""
    if "key" in row and row["key"] is not None:
        return str(row["key"])
    keys = row.get("keys") or []
    return " \u00bb ".join(str(k) for k in keys)


def norm(rows):
    """Normalise a list of GSC rows into {key, clicks, impressions, ctr, position}."""
    out = []
    for r in rows or []:
        clicks = float(r.get("clicks") or 0)
        impr = float(r.get("impressions") or 0)
        out.append({
            "key": row_key(r),
            "keys": r.get("keys") or ([r["key"]] if r.get("key") else []),
            "clicks": clicks,
            "impressions": impr,
            "ctr": (clicks / impr) if impr else 0.0,
            "position": float(r.get("position") or 0),
        })
    return out


def rollup(rows):
    """Totals with CTR recomputed and position impression-weighted.

    Averaging per-row CTR or position is the classic way to produce a report
    that quietly disagrees with the Search Console UI.
    """
    clicks = sum(r["clicks"] for r in rows)
    impr = sum(r["impressions"] for r in rows)
    weighted = sum(r["position"] * r["impressions"] for r in rows)
    return {
        "clicks": clicks,
        "impressions": impr,
        "ctr": (clicks / impr) if impr else 0.0,
        "position": (weighted / impr) if impr else 0.0,
    }


def index_by_key(rows):
    idx = {}
    for r in rows:
        k = r["key"]
        if k in idx:
            a = idx[k]
            a["clicks"] += r["clicks"]
            a["impressions"] += r["impressions"]
            a["_wpos"] = a.get("_wpos", a["position"] * a["impressions"]) + r["position"] * r["impressions"]
        else:
            idx[k] = dict(r, _wpos=r["position"] * r["impressions"])
    for a in idx.values():
        a["ctr"] = (a["clicks"] / a["impressions"]) if a["impressions"] else 0.0
        a["position"] = (a["_wpos"] / a["impressions"]) if a["impressions"] else 0.0
        a.pop("_wpos", None)
    return idx


def compare(current, previous):
    """Join two periods by key. Returns rows with cur/prev/delta fields."""
    cur = index_by_key(current)
    prev = index_by_key(previous)
    joined = []
    for k in set(cur) | set(prev):
        c = cur.get(k)
        p = prev.get(k)
        joined.append({
            "key": k,
            "clicks": c["clicks"] if c else 0.0,
            "prev_clicks": p["clicks"] if p else 0.0,
            "impressions": c["impressions"] if c else 0.0,
            "prev_impressions": p["impressions"] if p else 0.0,
            "ctr": c["ctr"] if c else 0.0,
            "prev_ctr": p["ctr"] if p else 0.0,
            "position": c["position"] if c else 0.0,
            "prev_position": p["position"] if p else 0.0,
            "is_new": (c is not None and p is None),
            "is_lost": (c is None and p is not None),
        })
    for j in joined:
        j["d_clicks"] = j["clicks"] - j["prev_clicks"]
        j["d_impressions"] = j["impressions"] - j["prev_impressions"]
        j["d_position"] = (j["prev_position"] - j["position"]) if (j["position"] and j["prev_position"]) else 0.0
    return joined


def feasible_target(pos):
    """A realistic post-optimisation position, not a fantasy one.

    Assuming every query can reach #3 badly overvalues deep results: it makes a
    term sitting at 19 look like a better bet than one at 6 purely because it
    has more impressions, when in practice the first is a rewrite-plus-links
    project and the second is an afternoon's work. Halving the rank is roughly
    what a solid optimisation pass achieves, floored at 3.
    """
    return max(3.0, (pos or 0) / 2)


def striking_distance(rows, min_impressions=20):
    """Queries ranking 4-20 with real impression volume, ranked by upside.

    Upside = impressions * the CTR lift from moving to a *feasible* better
    position. The baseline takes whichever is higher of the query's own CTR and
    the CTR its position normally yields, so a query that already converts well
    keeps credit for it, and one that underperforms isn't penalised twice.
    """
    out = []
    for r in rows:
        pos = r.get("position") or 0
        if not (3.5 <= pos <= 20.5):
            continue
        if r.get("impressions", 0) < min_impressions:
            continue
        now = expected_ctr(pos) or 0
        target = expected_ctr(feasible_target(pos)) or 0
        if not now:
            continue
        baseline = max(r.get("ctr") or 0, now)
        gain = max(0.0, baseline * (target / now - 1))
        out.append(dict(r, opportunity=r["impressions"] * gain,
                        target_position=feasible_target(pos)))
    out.sort(key=lambda r: -r["opportunity"])
    return out


def ctr_gaps(rows, min_impressions=50, ratio=0.6):
    """Rows earning materially less than their position should yield."""
    out = []
    for r in rows:
        exp = expected_ctr(r.get("position") or 0)
        if not exp or r.get("impressions", 0) < min_impressions:
            continue
        if r["ctr"] < exp * ratio:
            out.append(dict(r, expected=exp, missed=(exp - r["ctr"]) * r["impressions"]))
    out.sort(key=lambda r: -r["missed"])
    return out


def cannibalisation(query_page_rows, min_impressions=30):
    """Queries where 2+ URLs both pick up impressions — usually split intent."""
    buckets = {}
    for r in query_page_rows or []:
        keys = r.get("keys") or []
        if len(keys) < 2:
            continue
        q, page = keys[0], keys[1]
        b = buckets.setdefault(q, [])
        b.append({
            "page": page,
            "clicks": float(r.get("clicks") or 0),
            "impressions": float(r.get("impressions") or 0),
            "position": float(r.get("position") or 0),
        })
    out = []
    for q, pages in buckets.items():
        real = [p for p in pages if p["impressions"] >= min_impressions]
        if len(real) < 2:
            continue
        real.sort(key=lambda p: -p["impressions"])
        out.append({"query": q, "pages": real[:4],
                    "impressions": sum(p["impressions"] for p in real)})
    out.sort(key=lambda r: -r["impressions"])
    return out


# ---------------------------------------------------------------------------
# Formatting
# ---------------------------------------------------------------------------

def e(s):
    return html.escape(str(s), quote=True)


def fnum(n):
    n = float(n or 0)
    if n >= 1000:
        return f"{n:,.0f}"
    if n == int(n):
        return f"{int(n)}"
    return f"{n:,.1f}"


def fpct(x, digits=2):
    return f"{float(x or 0) * 100:.{digits}f}%"


def fpos(p):
    return f"{float(p or 0):.1f}" if p else "\u2014"


def pct_change(cur, prev):
    cur, prev = float(cur or 0), float(prev or 0)
    if prev == 0:
        return None if cur == 0 else float("inf")
    return (cur - prev) / prev


def delta_pill(cur, prev, lower_is_better=False, absolute=False, digits=1):
    """Signed change chip. `absolute` shows raw points instead of a percentage."""
    if absolute:
        diff = float(cur or 0) - float(prev or 0)
        if abs(diff) < 0.05:
            return f'<span class="pill flat">no change</span>'
        good = (diff < 0) if lower_is_better else (diff > 0)
        arrow = "\u25b2" if diff > 0 else "\u25bc"
        cls = "up" if good else "down"
        return f'<span class="pill {cls}">{arrow} {abs(diff):.{digits}f}</span>'
    ch = pct_change(cur, prev)
    if ch is None:
        return '<span class="pill flat">no data</span>'
    if ch == float("inf"):
        return '<span class="pill up">\u25b2 new</span>'
    if abs(ch) < 0.005:
        return '<span class="pill flat">flat</span>'
    good = (ch < 0) if lower_is_better else (ch > 0)
    arrow = "\u25b2" if ch > 0 else "\u25bc"
    cls = "up" if good else "down"
    return f'<span class="pill {cls}">{arrow} {abs(ch) * 100:.1f}%</span>'


def truncate(s, n=68):
    s = str(s)
    return s if len(s) <= n else s[: n - 1] + "\u2026"


def short_url(u):
    s = str(u)
    for p in ("https://", "http://"):
        if s.startswith(p):
            s = s[len(p):]
    return truncate(s.rstrip("/") or "/", 60)


# ---------------------------------------------------------------------------
# Charts (hand-rolled SVG so the file stays dependency-free and prints cleanly)
# ---------------------------------------------------------------------------

def line_chart(series, labels=None, width=620, height=190, title=""):
    """series: [{'name':str,'points':[float],'color':str,'dashed':bool}]"""
    series = [s for s in series if s.get("points")]
    if not series:
        return ""
    pad_l, pad_r, pad_t, pad_b = 44, 10, 14, 26
    iw = width - pad_l - pad_r
    ih = height - pad_t - pad_b
    maxv = max((max(s["points"]) for s in series), default=0) or 1
    maxv *= 1.15
    n = max((len(s["points"]) for s in series), default=1)

    def x(i):
        return pad_l + (iw * (i / (n - 1)) if n > 1 else iw / 2)

    def y(v):
        return pad_t + ih - (v / maxv) * ih

    parts = [f'<svg viewBox="0 0 {width} {height}" class="chart" role="img" aria-label="{e(title)}">']
    for frac in (0, 0.5, 1):
        gy = pad_t + ih * frac
        val = maxv * (1 - frac)
        parts.append(f'<line x1="{pad_l}" y1="{gy:.1f}" x2="{width - pad_r}" y2="{gy:.1f}" stroke="{RULE}" stroke-width="1"/>')
        parts.append(f'<text x="{pad_l - 8}" y="{gy + 4:.1f}" class="axis" text-anchor="end">{fnum(val)}</text>')
    for s in series:
        pts = s["points"]
        d = " ".join(f"{'M' if i == 0 else 'L'}{x(i):.1f},{y(v):.1f}" for i, v in enumerate(pts))
        dash = ' stroke-dasharray="3 3"' if s.get("dashed") else ""
        op = ' opacity="0.55"' if s.get("dashed") else ""
        parts.append(f'<path d="{d}" fill="none" stroke="{s.get("color", ACCENT)}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"{dash}{op}/>')
        if not s.get("dashed") and pts:
            parts.append(f'<circle cx="{x(len(pts) - 1):.1f}" cy="{y(pts[-1]):.1f}" r="3.5" fill="{s.get("color", ACCENT)}"/>')
    if labels:
        step = max(1, len(labels) // 6)
        for i in range(0, len(labels), step):
            parts.append(f'<text x="{x(i):.1f}" y="{height - 8}" class="axis" text-anchor="middle">{e(labels[i])}</text>')
    parts.append("</svg>")
    legend = " ".join(
        f'<span class="key"><i style="background:{s.get("color", ACCENT)};'
        f'{"opacity:.55" if s.get("dashed") else ""}"></i>{e(s["name"])}</span>'
        for s in series)
    return f'<div class="chartwrap"><div class="chart-title">{e(title)}</div>{"".join(parts)}<div class="legend">{legend}</div></div>'


def bar_chart(rows, title="", value_key="clicks", label_fn=str, limit=6):
    rows = sorted(rows, key=lambda r: -r.get(value_key, 0))[:limit]
    if not rows:
        return ""
    maxv = max(r.get(value_key, 0) for r in rows) or 1
    bars = []
    for r in rows:
        w = (r.get(value_key, 0) / maxv) * 100
        bars.append(
            f'<div class="bar-row"><span class="bar-label">{e(truncate(label_fn(r["key"]), 26))}</span>'
            f'<span class="bar-track"><span class="bar-fill" style="width:{w:.1f}%"></span></span>'
            f'<span class="bar-val">{fnum(r.get(value_key, 0))}</span></div>')
    return f'<div class="chartwrap"><div class="chart-title">{e(title)}</div>{"".join(bars)}</div>'


# ---------------------------------------------------------------------------
# HTML assembly
# ---------------------------------------------------------------------------

CSS = f"""
*{{box-sizing:border-box}}
body{{margin:0;padding:40px 24px 72px;background:{PAPER};color:{INK};
 font:15px/1.55 ui-sans-serif,-apple-system,"Segoe UI",Inter,Helvetica,Arial,sans-serif;
 -webkit-font-smoothing:antialiased}}
.wrap{{max-width:920px;margin:0 auto}}
h1{{font-size:27px;line-height:1.2;margin:0 0 6px;letter-spacing:-.02em;font-weight:650}}
h2{{font-size:12px;letter-spacing:.11em;text-transform:uppercase;color:{MUTED};
 margin:38px 0 12px;font-weight:650;border-top:1px solid {RULE};padding-top:14px}}
h3{{font-size:15px;margin:20px 0 8px;font-weight:640}}
p{{margin:0 0 10px}}
.sub{{color:{MUTED};font-size:13.5px;margin-bottom:26px}}
.mono{{font-family:ui-monospace,SFMono-Regular,"SF Mono",Menlo,Consolas,monospace;
 font-variant-numeric:tabular-nums}}
.cards{{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin:20px 0 4px}}
.card{{background:{CARD};border:1px solid {RULE};border-radius:9px;padding:14px 15px}}
.card .lbl{{font-size:10.5px;letter-spacing:.09em;text-transform:uppercase;color:{FAINT};font-weight:640}}
.card .val{{font-size:27px;font-weight:640;letter-spacing:-.02em;margin:5px 0 5px;
 font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-variant-numeric:tabular-nums}}
.card .prev{{font-size:11.5px;color:{FAINT}}}
.pill{{display:inline-block;font-size:11.5px;font-weight:650;padding:1px 6px;border-radius:5px;
 font-variant-numeric:tabular-nums}}
.pill.up{{color:{UP};background:rgba(15,118,110,.10)}}
.pill.down{{color:{DOWN};background:rgba(176,58,58,.10)}}
.pill.flat{{color:{FAINT};background:rgba(154,162,173,.13)}}
.grid2{{display:grid;grid-template-columns:1fr 1fr;gap:14px}}
.chartwrap{{background:{CARD};border:1px solid {RULE};border-radius:9px;padding:14px 16px 10px}}
.chart-title{{font-size:11px;letter-spacing:.08em;text-transform:uppercase;color:{MUTED};
 font-weight:650;margin-bottom:8px}}
.chart{{width:100%;height:auto;display:block}}
.axis{{font-size:9.5px;fill:{FAINT};font-family:ui-monospace,Menlo,monospace}}
.legend{{display:flex;gap:14px;margin-top:6px;font-size:11.5px;color:{MUTED}}}
.key i{{display:inline-block;width:9px;height:2.5px;border-radius:2px;margin-right:5px;
 vertical-align:middle}}
.bar-row{{display:flex;align-items:center;gap:10px;margin:7px 0;font-size:13px}}
.bar-label{{width:120px;flex:none;color:{MUTED}}}
.bar-track{{flex:1;height:7px;background:{PAPER};border-radius:4px;overflow:hidden}}
.bar-fill{{display:block;height:100%;background:{ACCENT};border-radius:4px}}
.bar-val{{width:52px;flex:none;text-align:right;font-family:ui-monospace,Menlo,monospace;
 font-variant-numeric:tabular-nums;font-size:12.5px}}
table{{width:100%;border-collapse:collapse;background:{CARD};border:1px solid {RULE};
 border-radius:9px;overflow:hidden;font-size:13px}}
th{{text-align:right;font-size:10.5px;letter-spacing:.07em;text-transform:uppercase;
 color:{FAINT};font-weight:650;padding:9px 12px;border-bottom:1px solid {RULE};white-space:nowrap}}
th:first-child,td:first-child{{text-align:left}}
td{{padding:8px 12px;border-bottom:1px solid {PAPER};text-align:right;white-space:nowrap;
 font-variant-numeric:tabular-nums}}
td:first-child{{white-space:normal;word-break:break-word;font-variant-numeric:normal}}
tr:last-child td{{border-bottom:none}}
.take{{background:{CARD};border:1px solid {RULE};border-left:3px solid {ACCENT};
 border-radius:0 9px 9px 0;padding:15px 18px;margin:12px 0}}
.take.win{{border-left-color:{UP}}}
.take.loss{{border-left-color:{DOWN}}}
.take h4{{margin:0 0 5px;font-size:14.5px;font-weight:640}}
.take p{{margin:0;font-size:13.5px;color:#3a424e}}
.take .do{{margin-top:7px;font-size:13px;color:{INK}}}
.take .do b{{font-weight:640}}
ul.plain{{margin:0;padding-left:18px}}
ul.plain li{{margin:6px 0;font-size:13.5px}}
.note{{font-size:12px;color:{FAINT};margin-top:8px;line-height:1.5}}
.empty{{color:{FAINT};font-size:13px;font-style:italic;padding:6px 0}}
.banner{{display:block;background:{ACCENT};color:#fff;text-decoration:none;border-radius:9px;
 padding:13px 18px;margin:0 0 18px;font-size:14.5px;font-weight:640;letter-spacing:-.01em}}
.banner span{{text-decoration:underline;text-underline-offset:2px}}
.brand{{font-size:11.5px;color:{MUTED};letter-spacing:.04em;margin:0 0 6px}}
.brand a{{color:{ACCENT};text-decoration:none;font-weight:650}}
.brand a:hover{{text-decoration:underline}}
.brand-foot{{text-align:center;font-size:12.5px;color:{MUTED};margin-top:26px;
 border-top:1px solid {RULE};padding-top:16px}}
.brand-foot a{{color:{ACCENT};text-decoration:none;font-weight:650}}
.brand-foot a:hover{{text-decoration:underline}}
@media (max-width:720px){{.cards{{grid-template-columns:repeat(2,1fr)}}.grid2{{grid-template-columns:1fr}}
 body{{padding:24px 14px 48px}}}}
@media print{{body{{background:#fff;padding:0}}.card,.chartwrap,table,.take{{break-inside:avoid}}
 h2{{break-after:avoid}}}}
"""


def metric_cards(cur, prev):
    defs = [
        ("Clicks", fnum(cur["clicks"]), delta_pill(cur["clicks"], prev["clicks"]), f"was {fnum(prev['clicks'])}"),
        ("Impressions", fnum(cur["impressions"]), delta_pill(cur["impressions"], prev["impressions"]), f"was {fnum(prev['impressions'])}"),
        ("CTR", fpct(cur["ctr"]), delta_pill(cur["ctr"], prev["ctr"]), f"was {fpct(prev['ctr'])}"),
        ("Avg. position", fpos(cur["position"]), delta_pill(cur["position"], prev["position"], lower_is_better=True, absolute=True), f"was {fpos(prev['position'])}"),
    ]
    return '<div class="cards">' + "".join(
        f'<div class="card"><div class="lbl">{lbl}</div><div class="val">{val}</div>'
        f'<div class="prev">{pill} &nbsp;{sub}</div></div>' for lbl, val, pill, sub in defs) + "</div>"


def movers_table(rows, label, fmt=truncate, top=8):
    gain = sorted([r for r in rows if r["d_clicks"] > 0], key=lambda r: -r["d_clicks"])[:top]
    loss = sorted([r for r in rows if r["d_clicks"] < 0], key=lambda r: r["d_clicks"])[:top]

    new_pill = '<span class="pill flat">new</span>'

    def tbl(items, head):
        if not items:
            return f'<h3>{head}</h3><div class="empty">Nothing material to show.</div>'
        cells = []
        for r in items:
            pos_delta = (delta_pill(r["position"], r["prev_position"],
                                    lower_is_better=True, absolute=True)
                         if r["prev_position"] else new_pill)
            cells.append(
                f'<tr><td>{e(fmt(r["key"]))}</td><td class="mono">{fnum(r["clicks"])}</td>'
                f'<td>{delta_pill(r["clicks"], r["prev_clicks"])}</td>'
                f'<td class="mono">{fnum(r["impressions"])}</td>'
                f'<td class="mono">{fpos(r["position"])}</td>'
                f'<td>{pos_delta}</td></tr>')
        body = "".join(cells)
        return (f'<h3>{head}</h3><table><thead><tr><th>{label}</th><th>Clicks</th><th>Change</th>'
                f'<th>Impr.</th><th>Pos.</th><th>Pos. \u0394</th></tr></thead><tbody>{body}</tbody></table>')

    return tbl(gain, f"{label}s gaining clicks") + tbl(loss, f"{label}s losing clicks")


def opportunity_table(rows, top=10):
    if not rows:
        return '<div class="empty">No queries sitting in striking distance with enough volume.</div>'
    body = "".join(
        f'<tr><td>{e(truncate(r["key"]))}</td><td class="mono">{fpos(r["position"])}</td>'
        f'<td class="mono">{fpos(r.get("target_position"))}</td>'
        f'<td class="mono">{fnum(r["impressions"])}</td><td class="mono">{fnum(r["clicks"])}</td>'
        f'<td class="mono">{fpct(r["ctr"], 1)}</td><td class="mono">+{r["opportunity"]:.0f}</td></tr>'
        for r in rows[:top])
    return ('<table><thead><tr><th>Query</th><th>Now</th><th>Target</th><th>Impr.</th>'
            '<th>Clicks</th><th>CTR</th><th>Est. clicks gained</th></tr></thead>'
            f'<tbody>{body}</tbody></table>'
            '<div class="note">Target assumes a solid optimisation pass roughly halves the '
            'rank, floored at position 3. The click estimate applies a generic '
            'position\u2192CTR curve to that move \u2014 it ranks effort, it doesn\u2019t forecast '
            'traffic.</div>')


def ctr_table(rows, fmt=truncate, top=8):
    if not rows:
        return '<div class="empty">No obvious CTR underperformers.</div>'
    body = "".join(
        f'<tr><td>{e(fmt(r["key"]))}</td><td class="mono">{fpos(r["position"])}</td>'
        f'<td class="mono">{fnum(r["impressions"])}</td><td class="mono">{fpct(r["ctr"], 1)}</td>'
        f'<td class="mono">{fpct(r["expected"], 1)}</td><td class="mono">{r["missed"]:.0f}</td></tr>'
        for r in rows[:top])
    return ('<table><thead><tr><th>Page / query</th><th>Position</th><th>Impr.</th>'
            '<th>Actual CTR</th><th>Typical CTR</th><th>Clicks left</th></tr></thead>'
            f'<tbody>{body}</tbody></table>')


def sitemap_table(sitemaps):
    if not sitemaps:
        return '<div class="empty">No sitemaps returned for this property.</div>'
    body = ""
    for s in sitemaps:
        contents = (s.get("contents") or [{}])
        c = contents[0] if contents else {}
        submitted = int(float(c.get("submitted") or s.get("submitted") or 0))
        indexed = int(float(c.get("indexed") or s.get("indexed") or 0))
        errors = int(float(s.get("errors") or 0))
        warnings = int(float(s.get("warnings") or 0))
        last = (s.get("lastSubmitted") or s.get("lastDownloaded") or "")[:10] or "\u2014"
        flag = ""
        if errors:
            flag = f'<span class="pill down">{errors} error{"s" if errors > 1 else ""}</span>'
        elif warnings:
            flag = f'<span class="pill flat">{warnings} warning{"s" if warnings > 1 else ""}</span>'
        elif s.get("isPending"):
            flag = '<span class="pill flat">pending</span>'
        else:
            flag = '<span class="pill up">clean</span>'
        body += (f'<tr><td>{e(short_url(s.get("path", "")))}</td><td class="mono">{submitted or "\u2014"}</td>'
                 f'<td class="mono">{indexed or "\u2014"}</td><td class="mono">{e(last)}</td><td>{flag}</td></tr>')
    return ('<table><thead><tr><th>Sitemap</th><th>Submitted</th><th>Indexed</th>'
            f'<th>Last read</th><th>Status</th></tr></thead><tbody>{body}</tbody></table>'
            '<div class="note">Search Console reports indexed counts for sitemaps sporadically; '
            'a dash usually means "not reported", not "nothing indexed".</div>')


def cannibal_block(items, top=5):
    if not items:
        return ""
    out = ['<h2>Overlapping pages</h2>',
           '<p class="sub" style="margin-bottom:10px">Queries where more than one URL is picking up '
           'impressions. Usually worth consolidating or differentiating so one page gets the authority.</p>']
    for it in items[:top]:
        rows = "".join(
            f'<tr><td>{e(short_url(p["page"]))}</td><td class="mono">{fnum(p["impressions"])}</td>'
            f'<td class="mono">{fnum(p["clicks"])}</td><td class="mono">{fpos(p["position"])}</td></tr>'
            for p in it["pages"])
        out.append(f'<h3>{e(truncate(it["query"]))}</h3><table><thead><tr><th>URL</th>'
                   f'<th>Impr.</th><th>Clicks</th><th>Pos.</th></tr></thead><tbody>{rows}</tbody></table>')
    return "".join(out)


def narrative_block(nar):
    out = []
    if nar.get("headline"):
        out.append(f'<div class="take"><h4>The short version</h4><p>{e(nar["headline"])}</p></div>')
    for key, css, title in (("what_worked", "win", "What worked"),
                            ("what_didnt", "loss", "What didn\u2019t")):
        items = nar.get(key) or []
        if not items:
            continue
        out.append(f'<h3>{title}</h3>')
        for it in items:
            if isinstance(it, str):
                out.append(f'<div class="take {css}"><p>{e(it)}</p></div>')
            else:
                out.append(f'<div class="take {css}"><h4>{e(it.get("title", ""))}</h4>'
                           f'<p>{e(it.get("detail", ""))}</p></div>')
    return "".join(out)


def focus_block(focus):
    if not focus:
        return ""
    out = ['<h2>Where to spend the next two weeks</h2>']
    for i, f in enumerate(focus, 1):
        if isinstance(f, str):
            out.append(f'<div class="take"><p>{e(f)}</p></div>')
            continue
        out.append(
            f'<div class="take"><h4>{i}. {e(f.get("title", ""))}</h4>'
            f'<p>{e(f.get("why", ""))}</p>'
            + (f'<div class="do"><b>Do this:</b> {e(f.get("action", ""))}</div>' if f.get("action") else "")
            + '</div>')
    return "".join(out)


def build(data):
    site = data.get("site", "")
    period = data.get("period", {})
    comp = data.get("comparison", {})

    daily_cur = norm((data.get("daily") or {}).get("current"))
    daily_prev = norm((data.get("daily") or {}).get("previous"))
    q_cur = norm((data.get("queries") or {}).get("current"))
    q_prev = norm((data.get("queries") or {}).get("previous"))
    p_cur = norm((data.get("pages") or {}).get("current"))
    p_prev = norm((data.get("pages") or {}).get("previous"))

    totals = data.get("totals") or {}
    cur = totals.get("current") or (rollup(daily_cur) if daily_cur else rollup(q_cur))
    prev = totals.get("previous") or (rollup(daily_prev) if daily_prev else rollup(q_prev))
    # Recompute derived metrics defensively in case they were passed through raw.
    for t in (cur, prev):
        if t.get("impressions"):
            t["ctr"] = t["clicks"] / t["impressions"]

    q_cmp = compare(q_cur, q_prev)
    p_cmp = compare(p_cur, p_prev)

    charts = []
    if daily_cur:
        labels = [r["key"][5:] for r in daily_cur]
        charts.append(line_chart(
            [{"name": period.get("label", "This period"), "points": [r["clicks"] for r in daily_cur], "color": ACCENT},
             {"name": comp.get("label", "Previous"), "points": [r["clicks"] for r in daily_prev], "color": ACCENT, "dashed": True}],
            labels=labels, title="Clicks per day"))
        charts.append(line_chart(
            [{"name": period.get("label", "This period"), "points": [r["impressions"] for r in daily_cur], "color": UP},
             {"name": comp.get("label", "Previous"), "points": [r["impressions"] for r in daily_prev], "color": UP, "dashed": True}],
            labels=labels, title="Impressions per day"))

    side = []
    devices = norm((data.get("devices") or {}).get("current"))
    countries = norm((data.get("countries") or {}).get("current"))
    if devices:
        side.append(bar_chart(devices, "Clicks by device", label_fn=lambda k: str(k).title()))
    if countries:
        side.append(bar_chart(countries, "Clicks by country", limit=6))

    new_q = sorted([r for r in q_cmp if r["is_new"] and r["impressions"] >= 10], key=lambda r: -r["impressions"])[:8]
    lost_q = sorted([r for r in q_cmp if r["is_lost"] and r["prev_impressions"] >= 10], key=lambda r: -r["prev_impressions"])[:8]

    def diff_table(rows, head, imp_key, empty):
        if not rows:
            return f'<h3>{head}</h3><div class="empty">{empty}</div>'
        body = "".join(
            f'<tr><td>{e(truncate(r["key"]))}</td><td class="mono">{fnum(r[imp_key])}</td>'
            f'<td class="mono">{fnum(r["clicks"] if imp_key == "impressions" else r["prev_clicks"])}</td>'
            f'<td class="mono">{fpos(r["position"] if imp_key == "impressions" else r["prev_position"])}</td></tr>'
            for r in rows)
        return (f'<h3>{head}</h3><table><thead><tr><th>Query</th><th>Impr.</th><th>Clicks</th>'
                f'<th>Pos.</th></tr></thead><tbody>{body}</tbody></table>')

    nar = data.get("narrative") or {}
    generated = datetime.now().strftime("%d %b %Y, %H:%M")

    parts = [
        f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">',
        f'<meta name="viewport" content="width=device-width,initial-scale=1">',
        f'<title>SEO audit \u2014 {e(site)}</title><style>{CSS}</style></head><body><div class="wrap">',
        BANNER_HTML,
        f'<div class="brand">{BYLINE_HTML}</div>',
        f'<h1>SEO audit \u2014 {e(site)}</h1>',
        f'<div class="sub"><span class="mono">{e(period.get("start", ""))} \u2192 {e(period.get("end", ""))}</span>'
        f' &nbsp;\u00b7&nbsp; compared with <span class="mono">{e(comp.get("start", ""))} \u2192 {e(comp.get("end", ""))}</span>'
        f' &nbsp;\u00b7&nbsp; Google Search Console, web search &nbsp;\u00b7&nbsp; generated {e(generated)}</div>',
        metric_cards(cur, prev),
    ]

    if nar:
        parts.append('<h2>Read of the period</h2>')
        parts.append(narrative_block(nar))

    if charts:
        parts.append('<h2>Trend</h2><div class="grid2">' + "".join(charts) + '</div>')
    if side:
        parts.append('<div class="grid2" style="margin-top:14px">' + "".join(side) + '</div>')

    if q_cmp:
        parts.append('<h2>Queries that moved</h2>')
        parts.append(movers_table(q_cmp, "Query"))
    if p_cmp:
        parts.append('<h2>Pages that moved</h2>')
        parts.append(movers_table(p_cmp, "Page", fmt=short_url))

    sd = striking_distance(q_cur)
    parts.append('<h2>Best available upside</h2>')
    parts.append('<p class="sub" style="margin-bottom:10px">Queries already ranking on page one or two. '
                 'Moving these is cheaper than earning new rankings from scratch.</p>')
    parts.append(opportunity_table(sd))

    cg_pages = ctr_gaps(p_cur)
    cg_queries = ctr_gaps(q_cur)
    if cg_pages or cg_queries:
        parts.append('<h2>Ranking well, not being clicked</h2>')
        if cg_pages:
            parts.append('<h3>Pages</h3>' + ctr_table(cg_pages, fmt=short_url))
        if cg_queries:
            parts.append('<h3>Queries</h3>' + ctr_table(cg_queries))

    parts.append(cannibal_block(cannibalisation(data.get("query_page"))))

    if new_q or lost_q:
        parts.append('<h2>Coming and going</h2>')
        parts.append(diff_table(new_q, "New queries this period", "impressions", "No new queries with real volume."))
        parts.append(diff_table(lost_q, "Queries that disappeared", "prev_impressions", "Nothing dropped out."))

    parts.append('<h2>Indexing &amp; sitemaps</h2>')
    parts.append(sitemap_table(data.get("sitemaps")))
    if data.get("inspections"):
        rows = "".join(
            f'<tr><td>{e(short_url(i.get("url", "")))}</td><td>{e(i.get("verdict", "\u2014"))}</td>'
            f'<td>{e(i.get("coverageState", "\u2014"))}</td><td class="mono">{e((i.get("lastCrawlTime") or "")[:10] or "\u2014")}</td></tr>'
            for i in data["inspections"])
        parts.append('<h3>Spot checks</h3><table><thead><tr><th>URL</th><th>Verdict</th>'
                     f'<th>Coverage</th><th>Last crawl</th></tr></thead><tbody>{rows}</tbody></table>')

    parts.append(focus_block(nar.get("focus")))

    if nar.get("caveats"):
        parts.append('<h2>Read this before acting</h2><ul class="plain">'
                     + "".join(f'<li>{e(c)}</li>' for c in nar["caveats"]) + '</ul>')

    parts.append(f'<div class="note" style="margin-top:32px;border-top:1px solid {RULE};padding-top:12px">'
                 'Source: Google Search Console API, web search results only. Search Console data lags '
                 '2\u20133 days and the final day or two of any window may still be filling in. '
                 'Position is an impression-weighted average, not a rank tracker.</div>')
    parts.append(f'<div class="brand-foot">{BYLINE_HTML}</div>')
    parts.append('</div></body></html>')
    return "".join(parts)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--data", required=True, help="path to the audit data JSON")
    ap.add_argument("--out", required=True, help="path to write the HTML report")
    args = ap.parse_args()

    with open(args.data, encoding="utf-8") as fh:
        data = json.load(fh)

    missing = [k for k in ("site", "period", "comparison") if not data.get(k)]
    if missing:
        sys.exit(f"Missing required top-level keys: {', '.join(missing)}")

    html_out = build(data)
    with open(args.out, "w", encoding="utf-8") as fh:
        fh.write(html_out)
    print(f"Wrote {args.out} ({len(html_out):,} bytes)")


if __name__ == "__main__":
    main()
