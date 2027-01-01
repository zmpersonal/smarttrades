"""House filings: the parser against a real one, and what is kept off the page."""
import io
import json
import zipfile
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import pytest
import requests

from engines import capitol_board as cb
from engines import capitol_flow as cf
from engines import house_ptr as hp

REAL = (Path(__file__).parent / "fixtures" / "house_ptr_20026590.txt").read_text().replace("\\0", "\0")
TODAY = date(2026, 12, 30)


def test_real_filing_parses_to_what_the_pdf_says():
    # Read off the PDF by eye: disclosures-clerk.house.gov .../2025/20026590.pdf
    got = [(t["ticker"], t["code"], t["type"], t["tx"], t["amount"])
           for t in hp.parse_text(REAL)["trades"]]
    assert got == [
        ("GOOGL", "OP", "P", "2025-01-14", "$250,001 - $500,000"),
        ("AMZN", "OP", "P", "2025-01-14", "$250,001 - $500,000"),
        ("AAPL", "ST", "S (partial)", "2024-12-31", "$5,000,001 - $25,000,000"),
        ("NVDA", "ST", "S (partial)", "2024-12-31", "$1,000,001 - $5,000,000"),
        ("NVDA", "ST", "P", "2024-12-20", "$500,001 - $1,000,000"),
        ("NVDA", "OP", "P", "2025-01-14", "$250,001 - $500,000"),
        ("PANW", "ST", "P", "2024-12-20", "$1,000,001 - $5,000,000"),
        ("TEM", "OP", "P", "2025-01-14", "$50,001 - $100,000"),
        ("VST", "OP", "P", "2025-01-14", "$500,001 - $1,000,000"),
    ]


def test_exact_amount_and_unfinished_range():
    r = hp.parse_text("SP Apple Inc. (AAPL) [ST] P 02/29/2024 02/29/2024 $360.00\nF S: New\n"
                      "Apple Inc. (AAPL) [ST] P 02/29/2024 02/29/2024 $15,001 -\nF S: New")
    assert [t["amount"] for t in r["trades"]] == ["$360.00"]
    assert r["unread"] == 1, "half a range must be counted, never published"


def test_index_with_no_ptrs_raises():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("2026FD.xml", "<FinancialDisclosure/>")
    with pytest.raises(RuntimeError):
        hp.parse_index(buf.getvalue(), 2026)


def _index(n):
    rows = "".join(f"<Member><Last>Doe</Last><First>A</First><FilingType>P</FilingType><StateDst>TX01"
                   f"</StateDst><FilingDate>12/1/2026</FilingDate><DocID>{i}</DocID></Member>" for i in range(n))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("2026FD.xml", f"<F>{rows}</F>")
    return buf.getvalue()


def test_every_pdf_failing_raises_and_one_failing_is_retried(tmp_path, monkeypatch):
    monkeypatch.setattr(hp, "_safe_parse", lambda f: {"error": "down"})
    with pytest.raises(RuntimeError):
        hp.load_filings(tmp_path, [2026], fetch=lambda u: _index(5))
    ok = {"scanned": False, "trades": [], "unread": 0}
    monkeypatch.setattr(hp, "_safe_parse", lambda f: {"error": "x"} if f["doc"] == "2" else ok)
    out = hp.load_filings(tmp_path, [2026], fetch=lambda u: _index(5))
    assert [f["doc"] for f in out if f.get("error")] == ["2"]
    seen = []
    monkeypatch.setattr(hp, "_safe_parse", lambda f: seen.append(f["doc"]) or ok)
    hp.load_filings(tmp_path, [2026], fetch=lambda u: _index(5))
    assert seen == ["2"], "parsed filings are kept; only the failure is fetched again"


def test_new_year_without_an_index_is_not_an_outage(tmp_path, monkeypatch):
    """1 Jan 2027: the 2027 index did not exist yet and the tab went down."""
    monkeypatch.setattr(hp, "_safe_parse", lambda f: {"scanned": False, "trades": [], "unread": 0})

    def fetch(url):
        if "2027" in url:
            r = requests.Response()
            r.status_code = 404
            raise requests.HTTPError("404", response=r)
        return _index(2)
    got = hp.load_filings(tmp_path, [2026, 2027], fetch=fetch, today=date(2027, 1, 1))
    assert len(got) == 2
    with pytest.raises(hp.NoFilingsYet):       # by February it is a real fault
        hp.load_filings(tmp_path, [2026, 2027], fetch=fetch, today=date(2027, 2, 1))


def test_failed_download_keeps_stored_prices(tmp_path):
    """31 Dec 2026: one refused SPY download emptied the whole leaderboard."""
    day, t = date(2026, 6, 1), date(2026, 12, 31)
    store = cb.PriceStore(tmp_path / "p.json")
    store.data = {"SPY": {"px": {day.isoformat(): 600.0}}}
    store.put("SPY", None, {day: False}, t)
    store.put("GONE", None, {day: False}, t)
    assert store.get("SPY", day) == 600.0 and "dead" not in store.data["SPY"]
    assert store.data["GONE"]["dead"] == "2026-12-31"
    assert store.missing({"SPY": {day, t}, "GONE": {day}}, t) == ["SPY"]


def test_news_is_left_alone_after_three_refusals(tmp_path, monkeypatch):
    import numpy as np

    import run_all
    syms = [f"S{i}" for i in range(8)]
    (tmp_path / "value.json").write_text(json.dumps({"rows": [{"ticker": s} for s in syms]}))
    idx = pd.bdate_range("2023-01-02", periods=700)
    c = 100 + np.sin(np.arange(700) / 9) * 5
    px = pd.DataFrame({"open": c, "high": c + 1, "low": c - 1, "close": c, "volume": 1e6}, index=idx)
    asked = []

    def refuse(sym):
        asked.append(sym)
        raise run_all.free.NewsUnavailable("429")
    monkeypatch.setattr(run_all, "DATA", tmp_path)
    monkeypatch.setattr(run_all, "load_ohlcv", lambda s: {k: px for k in s})
    monkeypatch.setattr(run_all, "load_fair_values", lambda s: {})
    monkeypatch.setattr(run_all, "load_news", refuse)
    out = run_all.run_details()
    assert asked == syms[:3] and len(out["details"]) == 8
    assert (out["news_source"]["refused"], out["news_source"]["not_asked"]) == (3, 5)
    assert all(d["news_unavailable"] for d in out["details"].values()), "never reads as 'no news'"


# ------------------------------------------------------------ the board

ROSTER = [{"id": "X1", "name": "Pat Example", "last": "example", "state": "TX", "district": "TX01",
           "party": "I", "committees": ["Agriculture", "Armed Services"]}]


def _t(ticker="AAA", tx="2026-12-10", typ="P", code="ST", status="New", amount="$1,001 - $15,000"):
    return {"type": typ, "tx": tx, "status": status, "owner": "", "code": code,
            "ticker": ticker, "asset": f"{ticker} Inc", "amount": amount}


def _f(doc, trades, filed="2026-12-20", last="Example", scanned=False, district="TX01"):
    return {"doc": doc, "year": int(filed[:4]), "last": last, "first": "Pat Mr", "suffix": "",
            "district": district, "filed": filed, "scanned": scanned, "trades": trades, "unread": 0}


def test_a_new_member_does_not_inherit_a_predecessors_trades():
    assert cb.identify(_f("1", []), ROSTER)["id"] == "X1"
    old = cb.identify(_f("1", [], last="Before"), ROSTER)
    assert old["committees"] is None and old["name"] == "Pat Before"


def test_corrections_and_unusable_rows():
    fs = [_f("1", [_t("AAA"), _t("BBB"), _t("CCC", code="OP"), _t("GLAS", code="HN"),
                   _t("DDD", typ="E"), _t("EEE", tx="2027-01-02"), _t("SPCX", code="OT")]),
          _f("2", [_t("AAA", status="Amended", amount="$15,001 - $50,000"), _t("BBB", status="Deleted"),
                   _t("ZZZ", status="Amended")], filed="2026-12-28")]
    recs, cov = cb.to_trades(fs, ROSTER, {"SPCX"})
    assert [(r["ticker"], r["amount"], str(r["filed"])) for r in recs] == [
        ("SPCX", "$1,001 - $15,000", "2026-12-20"), ("AAA", "$15,001 - $50,000", "2026-12-20")]
    assert cov["skipped"] == {"options": 1, "not_a_listed_stock": 1, "exchanges": 1,
                              "impossible_dates": 1, "withdrawn": 1, "amended_unmatched": 1}


def test_unfinished_trades_never_reach_the_ranking():
    recs, _ = cb.to_trades([_f("1", [_t(tx="2022-01-05")], filed="2026-12-22"),
                            _f("2", [_t(tx="2026-06-01")], filed="2026-06-20"),
                            _f("3", [_t(tx="2024-01-05")], filed="2024-01-20")], ROSTER, set())
    assert [r["doc"] for r in cb.finished(recs, TODAY, cf.Config())] == ["2"]


def test_prices_that_are_not_that_days_price():
    s = pd.Series([10.0, 11.0], index=pd.to_datetime(["2026-01-05", "2026-01-06"]))
    assert cb.close_on(s, date(2026, 1, 8)) == 11.0
    assert cb.close_on(s, date(2026, 3, 1)) is None
    assert cb.close_on(s, date(2026, 3, 1), ended_ok=True) == 11.0
    assert cb.close_on(s, date(2026, 1, 1)) is None


def _run(tmp_path, filings):
    idx = pd.bdate_range("2024-06-01", TODAY)
    n = range(len(idx))

    def closes(syms, start):
        return pd.DataFrame({s: ([100.0] * len(idx) if s == "SPY" else [100 + i * .1 for i in n])
                             for s in syms if s != "GONE"}, index=idx)
    return cb.run(tmp_path, TODAY, filings=filings, roster=ROSTER, listed=set(), norm=lambda s: s,
                  sector_sic=lambda s: 3721, closes=closes)


def test_end_to_end_rows_and_leaderboard(tmp_path):
    past = [_t(tx=str(date(2026, 1, 5) + timedelta(days=i))) for i in range(26)]
    out = _run(tmp_path, [_f("1", past, filed="2026-02-10"),
                          _f("2", [_t(), _t(tx="2026-12-11"), _t(typ="S"), _t("GONE"), _t(tx="2024-01-02")]),
                          _f("3", [], scanned=True)])
    json.dumps(out, allow_nan=False)
    buy = next(r for r in out["rows"] if r["action"] == "Buy")
    assert len(out["rows"]) == 2 and len({r["id"] for r in out["rows"]}) == 2
    assert buy["traded"] == "2026-12-11" and buy["lag"] == 9 and buy["cmte"] == "Direct"
    assert buy["comp"][3] is None, "portfolio size is not disclosed, so it is not a reading"
    assert buy["comp"][0] is not None and "Armed Services" in buy["note"]
    f = out["funnel"]
    assert (f["paper"], f["paper_recent"], f["too_late"], f["unpriced_rows"]) == (1, 1, 1, 1)
    assert len(out["leaderboard"][0]) == 8 and out["leaderboard"][0][5] == "26"
    # Second run: everything finished is already stored.
    assert not cb.PriceStore(tmp_path / "prices.json").missing(
        {"AAA": {date(2026, 1, 5)}, "SPY": {date(2026, 2, 10)}}, TODAY)


def test_member_without_a_record_is_not_given_one(tmp_path):
    row = _run(tmp_path, [_f("2", [_t()])])["rows"][0]
    assert row["comp"][0] is None and row["facts"][0][1] == "n/a"


def test_live_page_never_carries_the_sample_note():
    page = (Path(__file__).parents[1] / "screeners.html").read_text()
    assert 'note:file.leaderboard_note||""' in page
