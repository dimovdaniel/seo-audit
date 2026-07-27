"""
Tests for the parts that would be wrong silently.

The renderer's job is to be trustworthy about arithmetic, so that's what's
tested here: weighting, ratio recomputation, delta direction, and graceful
behaviour when a section of the dataset simply isn't there.
"""

import json
import sys
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "skill" / "scripts"))

import build_report as br  # noqa: E402
import gsc_client as gc  # noqa: E402


def row(key, clicks, impressions, position=10.0):
    return {"keys": [key], "clicks": clicks, "impressions": impressions,
            "ctr": clicks / impressions if impressions else 0, "position": position}


# ---------------------------------------------------------------------------
# Aggregation
# ---------------------------------------------------------------------------

def test_ctr_is_recomputed_not_averaged():
    """Averaging row CTRs is the classic way to disagree with the GSC UI."""
    rows = br.norm([row("a", 50, 100), row("b", 1, 900)])   # 50% and ~0.1%
    total = br.rollup(rows)
    assert total["clicks"] == 51
    assert total["impressions"] == 1000
    assert total["ctr"] == pytest.approx(0.051)
    naive_average = (0.5 + 1 / 900) / 2
    assert total["ctr"] != pytest.approx(naive_average)


def test_position_is_impression_weighted():
    """A tiny row at position 1 must not drag a huge row at 20."""
    rows = br.norm([row("a", 1, 10, position=1.0), row("b", 10, 990, position=20.0)])
    total = br.rollup(rows)
    assert total["position"] == pytest.approx((1 * 10 + 20 * 990) / 1000)
    assert total["position"] > 19


def test_rollup_handles_zero_impressions():
    total = br.rollup(br.norm([row("a", 0, 0)]))
    assert total["ctr"] == 0 and total["position"] == 0


def test_duplicate_keys_are_merged():
    idx = br.index_by_key(br.norm([row("x", 5, 100, 4.0), row("x", 5, 100, 8.0)]))
    assert len(idx) == 1
    assert idx["x"]["clicks"] == 10
    assert idx["x"]["position"] == pytest.approx(6.0)


# ---------------------------------------------------------------------------
# Period comparison
# ---------------------------------------------------------------------------

def test_compare_flags_new_and_lost():
    joined = {r["key"]: r for r in br.compare(
        br.norm([row("kept", 10, 100), row("new", 5, 50)]),
        br.norm([row("kept", 8, 90), row("gone", 3, 40)]))}
    assert joined["new"]["is_new"] and not joined["new"]["is_lost"]
    assert joined["gone"]["is_lost"] and joined["gone"]["clicks"] == 0
    assert joined["kept"]["d_clicks"] == 2
    assert not joined["kept"]["is_new"] and not joined["kept"]["is_lost"]


def test_position_delta_direction():
    """Rank 12 -> 4 is an improvement, so the delta must be positive."""
    j = br.compare(br.norm([row("q", 10, 100, 4.0)]),
                   br.norm([row("q", 10, 100, 12.0)]))[0]
    assert j["d_position"] == pytest.approx(8.0)


def test_position_pill_colours_improvement_green():
    improved = br.delta_pill(4.0, 12.0, lower_is_better=True, absolute=True)
    worsened = br.delta_pill(12.0, 4.0, lower_is_better=True, absolute=True)
    assert 'class="pill up"' in improved
    assert 'class="pill down"' in worsened


def test_clicks_pill_colours_growth_green():
    assert 'class="pill up"' in br.delta_pill(120, 100)
    assert 'class="pill down"' in br.delta_pill(80, 100)
    assert 'class="pill flat"' in br.delta_pill(100, 100)


def test_pct_change_from_zero_is_not_a_division_error():
    assert br.pct_change(10, 0) == float("inf")
    assert br.pct_change(0, 0) is None


# ---------------------------------------------------------------------------
# Opportunity scoring
# ---------------------------------------------------------------------------

def test_striking_distance_window():
    rows = br.norm([row("top", 100, 1000, 1.5),      # already winning
                    row("mid", 10, 1000, 7.0),       # the target
                    row("deep", 1, 1000, 45.0)])     # too far away
    keys = {r["key"] for r in br.striking_distance(rows)}
    assert keys == {"mid"}


def test_striking_distance_ranks_by_unlockable_clicks_not_volume():
    """A closer query with less volume can still be the better bet."""
    rows = br.norm([row("close", 30, 600, 6.0), row("far", 5, 1500, 19.0)])
    ranked = br.striking_distance(rows)
    assert ranked[0]["key"] == "close"


def test_striking_distance_respects_volume_floor():
    assert br.striking_distance(br.norm([row("tiny", 0, 3, 7.0)])) == []


def test_ctr_gaps_flags_underperformance_only():
    rows = br.norm([row("bad", 5, 1000, 3.0),     # 0.5% at position 3
                    row("fine", 110, 1000, 3.0)])  # 11% at position 3
    flagged = {r["key"] for r in br.ctr_gaps(rows)}
    assert flagged == {"bad"}


def test_cannibalisation_needs_two_real_pages():
    one = [{"keys": ["q", "https://a.com/1"], "clicks": 5, "impressions": 500}]
    two = one + [{"keys": ["q", "https://a.com/2"], "clicks": 2, "impressions": 300}]
    noise = one + [{"keys": ["q", "https://a.com/3"], "clicks": 0, "impressions": 2}]
    assert br.cannibalisation(one) == []
    assert br.cannibalisation(noise) == []
    assert len(br.cannibalisation(two)) == 1


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------

def test_renders_full_example():
    data = json.loads((ROOT / "examples" / "sample_data.json").read_text())
    out = br.build(data)
    assert out.startswith("<!DOCTYPE html>") and out.rstrip().endswith("</html>")
    assert "sc-domain:tryroki.com" in out
    assert "<svg" in out


def test_renders_with_only_required_keys():
    """A partial audit should produce a shorter report, not a crash."""
    out = br.build({"site": "sc-domain:x.com",
                    "period": {"label": "a", "start": "2026-07-01", "end": "2026-07-07"},
                    "comparison": {"label": "b", "start": "2026-06-24", "end": "2026-06-30"}})
    assert "</html>" in out


def test_user_content_is_escaped():
    """Query strings come from the open internet and land in HTML."""
    out = br.build({
        "site": "x.com",
        "period": {"label": "a", "start": "2026-07-01", "end": "2026-07-07"},
        "comparison": {"label": "b", "start": "2026-06-24", "end": "2026-06-30"},
        "queries": {"current": [row("<script>alert(1)</script>", 5, 100, 7.0)],
                    "previous": []},
    })
    assert "<script>alert(1)</script>" not in out
    assert "&lt;script&gt;" in out


# ---------------------------------------------------------------------------
# Date windows
# ---------------------------------------------------------------------------

def test_window_ends_before_unsettled_data():
    """Including the last 2-3 days puts a fake cliff at the end of every chart."""
    cur, _ = gc.resolve_window(period="7d", today=date(2026, 7, 26))
    assert cur[1] == "2026-07-23"
    assert cur[0] == "2026-07-17"


def test_comparison_window_is_equal_length_and_adjacent():
    cur, prev = gc.resolve_window(period="28d", today=date(2026, 7, 26))
    span = lambda w: (date.fromisoformat(w[1]) - date.fromisoformat(w[0])).days
    assert span(cur) == span(prev) == 27
    assert (date.fromisoformat(cur[0]) - date.fromisoformat(prev[1])).days == 1


def test_explicit_dates_are_honoured():
    cur, prev = gc.resolve_window(start="2026-06-01", end="2026-06-30")
    assert cur == ("2026-06-01", "2026-06-30")
    assert prev == ("2026-05-02", "2026-05-31")


def test_inverted_range_is_rejected():
    with pytest.raises(SystemExit):
        gc.resolve_window(start="2026-06-30", end="2026-06-01")


# ---------------------------------------------------------------------------
# Property resolution
# ---------------------------------------------------------------------------

@pytest.fixture
def sites(monkeypatch):
    entries = [{"siteUrl": "sc-domain:example.com", "permissionLevel": "siteOwner"},
               {"siteUrl": "https://example.com/", "permissionLevel": "siteOwner"},
               {"siteUrl": "https://blog.other.com/", "permissionLevel": "siteFullUser"}]
    monkeypatch.setattr(gc, "list_sites", lambda token: entries)


def test_domain_property_wins_over_url_prefix(sites):
    """Domain properties aggregate subdomains, which is what people mean."""
    assert gc.resolve_site("t", "example.com") == "sc-domain:example.com"


def test_bare_domain_matches_regardless_of_www_or_scheme(sites):
    for given in ("example.com", "www.example.com", "https://example.com",
                  "https://www.example.com/", "sc-domain:example.com"):
        assert gc.resolve_site("t", given) == "sc-domain:example.com"


def test_exact_property_string_is_passed_through(sites):
    assert gc.resolve_site("t", "https://example.com/") == "https://example.com/"


def test_unknown_domain_exits_with_the_available_list(sites):
    with pytest.raises(SystemExit) as exc:
        gc.resolve_site("t", "nowhere.test")
    assert "sc-domain:example.com" in str(exc.value)


def test_property_string_is_fully_encoded():
    """Colons and slashes in the path segment break the request if left raw."""
    assert gc.enc("sc-domain:example.com") == "sc-domain%3Aexample.com"
    assert "/" not in gc.enc("https://example.com/")


# ---------------------------------------------------------------------------
# Generated files
# ---------------------------------------------------------------------------

def test_generated_entry_points_are_in_sync():
    sys.path.insert(0, str(ROOT / "tools"))
    import build as builder
    assert builder.build(check=True) == 0, "run: python3 tools/build.py"
