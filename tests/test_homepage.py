"""The public homepage file: never leaks a members-only name, never invents a day."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_home as bh  # noqa: E402


def _board(day="2026-12-31", n=5):
    return {"funnel": {"latest_session": day, "liquid": 100, "scored": 40},
            "rows": [{"ticker": f"SECRET{i}", "name": f"HIDDEN {i} CORP", "score": 60 + i, "drift": 1.0}
                     for i in range(n)]}


def test_only_the_top_three_are_named():
    s = bh.session(_board())
    assert [r.get("t") for r in s["rows"]] == ["SECRET4", "SECRET3", "SECRET2", None, None]
    assert "SECRET1" not in json.dumps(s) and "Hidden 1" not in json.dumps(s)


def test_failed_days_are_left_out_and_reruns_replace():
    assert bh.session({"funnel": {"latest_session": "2026-12-31"}, "rows": []}) is None
    got = bh.merge([bh.session(_board(n=5))], bh.session(_board(n=2)))
    assert len(got) == 1 and len(got[0]["rows"]) == 2
    assert bh.merge(got, None) == got


def test_company_names_read_properly():
    assert bh.tidy("COMFORT SYSTEMS USA INC", "FIX") == "Comfort Systems USA Inc"
    assert bh.tidy("BW LPG LTD", "BWLP") == "BW LPG Ltd"
    assert bh.tidy("EQT CORP", "EQT") == "EQT Corp"
    assert bh.tidy("BANCFIRST CORP /OK/", "BANF") == "Bancfirst Corp"


def test_committed_homepage_data_hides_the_rest():
    d = json.loads((ROOT / "data" / "home.json").read_text())
    for s in d["sessions"]:
        assert sum("t" in r for r in s["rows"]) <= bh.NAMED


def test_members_pages_are_guarded():
    for page in ("screeners.html", "indicators.html"):
        assert '<script src="auth.js" data-members></script>' in (ROOT / page).read_text()
