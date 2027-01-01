"""
Capitol Flow's wiring: House filings in, the tab's rows and leaderboard out.

Scoring lives in capitol_flow.py and is called, not changed. What this module
decides is which trades are fit to hand to it, and what the page says about
the ones that are not.

Three things the filings do not contain, and how each is treated:

  * Committees and party: joined from the public congress-legislators roster.
    It lists TODAY's committees, not those held on the trade date.
  * The member's portfolio: not in a PTR. "Position size" is therefore scored
    at a neutral 50 and shown as n/a, the same rule Dark Pool Radar uses for a
    component it could not measure.
  * A track record for a member with too few finished trades: same treatment.
"""

from __future__ import annotations

import html
import json
import re
import time
import unicodedata
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from engines import capitol_flow as cf
from engines import house_ptr

ROSTER_URL = ("https://raw.githubusercontent.com/unitedstates/congress-legislators/"
              "gh-pages/{}.json")

RECENT_DAYS = 30          # how far back the table looks, by FILING date
MAX_LISTED_LAG = 180      # older than this at filing: counted, not listed
MAX_ROWS = 100
CLUSTER_DAYS = 14
LEADERS = 15
DEAD_RETRY_DAYS = 14
STALE_BAR_DAYS = 10       # a price this old is not the price on that date

# score_disclosure takes numbers, not None. These are the inputs that make the
# component come out at exactly 50; the row then shows it as n/a.
NEUTRAL_ALPHA = 7.5
NEUTRAL_PORTFOLIO_PCT = 7.5

COMP_ORDER = ["member_record", "freshness", "committee_overlap",
              "position_size", "cluster", "availability"]

# SIC to the sector names SECTOR_JURISDICTION uses. First match wins. SIC has
# no "technology" or "health care" division, so those are carved out by code.
# Inferred from the SEC's SIC list, not a published crosswalk.
_SIC = [
    ((100, 999), "Consumer Staples"), ((1311, 1389), "Energy"), ((2900, 2999), "Energy"),
    ((1000, 1499), "Materials"), ((1500, 1799), "Industrials"),
    ((2000, 2199), "Consumer Staples"), ((2830, 2836), "Health Care"),
    ((2840, 2844), "Consumer Staples"), ((2600, 2699), "Materials"),
    ((2800, 2899), "Materials"), ((3570, 3579), "Technology"),
    ((3660, 3679), "Technology"), ((3720, 3729), "Aerospace & Defense"),
    ((3760, 3769), "Aerospace & Defense"), ((3812, 3812), "Aerospace & Defense"),
    ((3795, 3795), "Aerospace & Defense"), ((3840, 3851), "Health Care"),
    ((3300, 3399), "Materials"), ((3400, 3699), "Industrials"),
    ((4000, 4799), "Industrials"), ((4900, 4999), "Utilities"),
    ((5122, 5122), "Health Care"), ((5047, 5047), "Health Care"),
    ((5400, 5499), "Consumer Staples"), ((5912, 5912), "Health Care"),
    ((6324, 6324), "Health Care"), ((6500, 6599), "Real Estate"),
    ((6798, 6798), "Real Estate"), ((6000, 6799), "Financials"),
    ((7370, 7379), "Technology"), ((8000, 8099), "Health Care"),
]


def sector_of(sic: int) -> str:
    """Empty only when the SEC gives no code. "Other" is a known business that no
    House committee in SECTOR_JURISDICTION is mapped to."""
    return next((lab for (lo, hi), lab in _SIC if lo <= sic <= hi), "Other" if sic else "")


def sec_sic(sym: str) -> int | None:
    """SIC code, 0 when the SEC has none (most funds), None when it did not answer."""
    from engines import free_sources as free

    if free.ticker_cik_map().get(sym.upper()) is None:
        return 0
    time.sleep(0.2)
    got = free.company_submissions(sym)
    return int(got.get("sic") or 0) if got else None


# ----------------------------------------------------------------- roster

def _plain(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z ]", " ", s.replace("-", " ")).strip()


def _committee(name: str) -> str:
    name = re.sub(r"^House (?:Permanent Select |Select )?Committee on (?:the )?", "", name)
    return name.replace(" and ", " & ")


def build_roster(legislators: list, membership: dict, committees: list) -> list[dict]:
    names = {c["thomas_id"]: _committee(c["name"]) for c in committees
             if c.get("type") == "house"}
    held = defaultdict(list)
    for code, members in membership.items():
        if code in names:                         # full committees only
            for m in members:
                held[m["bioguide"]].append(names[code])
    out = []
    for p in legislators:
        t = p["terms"][-1]
        if t["type"] != "rep":
            continue
        n = p["name"]
        out.append({"id": p["id"]["bioguide"],
                    "name": n.get("official_full") or f"{n['first']} {n['last']}",
                    "last": _plain(n["last"]), "state": t["state"],
                    "district": f"{t['state']}{int(t['district']):02d}",
                    "party": t["party"][:1], "committees": sorted(held[p["id"]["bioguide"]])})
    return out


def load_roster(fetch_json) -> list[dict]:
    return build_roster(*(fetch_json(ROSTER_URL.format(k)) for k in
                          ("legislators-current", "committee-membership-current",
                           "committees-current")))


def identify(f: dict, roster: list[dict]) -> dict:
    """
    The current member who made filing `f`, or a record that says unknown.

    Matched on seat first, then on state for a member whose district was
    renumbered, and always on surname: seats change hands, so a district alone
    would credit a new member with a predecessor's trades.
    """
    last = _plain(re.sub(r",.*", "", f["last"]))
    hit = lambda m: (set(last.split()) & set(m["last"].split())    # noqa: E731
                     and (last in m["last"] or m["last"] in last))
    here = [m for m in roster if m["district"] == f["district"] and hit(m)]
    if not here:
        here = [m for m in roster if m["state"] == f["district"][:2] and m["last"] == last]
    if len(here) == 1:
        return here[0]
    first = re.sub(r"\b(Mrs?|Ms|Dr|MD|Facs)\b\.?,?", "", f["first"], flags=re.I)
    first = re.sub(r"\s+", " ", first).strip(" ,")
    name = f"{first} {re.sub(r',.*', '', f['last'])}".strip()
    return {"id": f"{f['district']}:{last}", "name": name, "party": "", "committees": None,
            "district": f["district"]}


# ----------------------------------------------------------------- trades

def yahoo(sym: str) -> str:
    return sym.replace(".", "-").replace("/", "-")


def to_trades(filings: list[dict], roster: list[dict], listed: set[str],
              norm=lambda s: s) -> tuple[list[dict], dict]:
    """
    Filings to one record per usable trade, plus a count of everything set
    aside. Every parsed row lands in exactly one bucket.
    """
    skip, scanned = Counter(), defaultdict(int)
    recs = []
    for f in sorted(filings, key=lambda x: (x["filed"], x["doc"])):
        who = identify(f, roster)
        if f.get("scanned"):
            scanned[who["name"]] += 1
            continue
        filed = date.fromisoformat(f["filed"])
        for t in f["trades"]:
            tx = date.fromisoformat(t["tx"])
            side = house_ptr.SIDES[t["type"]]
            key = (who["id"], t["ticker"] or t["asset"], t["tx"], side)
            if t["status"] in ("Amended", "Deleted"):
                # Corrects a row in an earlier filing. The public has known of
                # the trade since THAT date, so its filing date is kept.
                old = next((r for r in reversed(recs) if r["key"] == key and r["doc"] != f["doc"]), None)
                if old is not None:
                    recs.remove(old)
                if t["status"] == "Deleted":
                    skip["withdrawn"] += 1
                    continue
                if old is None:
                    # Its own filing date would make it look months later than
                    # the member actually reported it.
                    skip["amended_unmatched"] += 1
                    continue
                when, doc, yr = old["filed"], old["doc"], old["year"]
            else:
                when, doc, yr = filed, f["doc"], f["year"]
            recs.append({"key": key, "who": who, "side": side, "tx": tx, "filed": when,
                         "doc": doc, "year": yr, "partial": "partial" in t["type"], **{
                             k: t[k] for k in ("ticker", "code", "asset", "amount", "owner")}})
    out = []
    for r in recs:
        if r["code"] == "OP":
            skip["options"] += 1
        elif not r["ticker"] or not (r["code"] == "ST" or (
                r["code"] in ("OT", "AB", "RS", "ET") and norm(r["ticker"]) in listed)):
            skip["not_a_listed_stock"] += 1
        elif r["side"] == "Exchange":
            skip["exchanges"] += 1
        elif r["tx"] > r["filed"]:
            skip["impossible_dates"] += 1
        else:
            r["ticker"] = r["ticker"].replace("/", ".")
            out.append(r)
    return out, {"skipped": dict(skip), "scanned_by": dict(scanned)}


def as_trade(r: dict, sector: str = "") -> cf.Trade:
    cs = list(r["who"]["committees"] or [])
    # The leaderboard prints the first one, so lead with the most relevant.
    cs.sort(key=lambda c: cf.committee_relevance([c], sector) if sector else 0, reverse=True)
    return cf.Trade(member=r["who"]["name"], chamber="House", party=r["who"]["party"],
                    committees=cs, ticker=r["ticker"], side=r["side"],
                    amount_range=r["amount"], transaction_date=r["tx"], filing_date=r["filed"])


# ----------------------------------------------------------------- prices

def yahoo_closes(symbols: list[str], start: date) -> pd.DataFrame:
    """Split-adjusted closes, one column per symbol as the filing spells it."""
    import yfinance as yf

    frames = []
    for i in range(0, len(symbols), 100):
        part = symbols[i:i + 100]
        df = yf.download([yahoo(s) for s in part], start=start.isoformat(),
                         auto_adjust=False, actions=False, threads=4, progress=False)
        if df is None or df.empty:
            continue
        close = df["Close"]
        cols = {yahoo(s): s for s in part}
        frames.append(close.rename(columns=cols).dropna(axis=1, how="all"))
    if symbols and not any(f.shape[1] for f in frames):
        raise RuntimeError(f"no price for any of {len(symbols)} symbols; source is down")
    out = pd.concat(frames, axis=1) if frames else pd.DataFrame()
    out.index = pd.to_datetime(out.index).tz_localize(None)
    return out.sort_index()


def close_on(s: pd.Series, d: date, ended_ok: bool = False) -> float | None:
    """
    The last close at or before `d`, or None if that is not really its price
    then. `ended_ok` is for an exit: a company bought out mid-hold keeps its
    final price.
    """
    s = s.loc[:pd.Timestamp(d)].dropna()
    if s.empty or (not ended_ok and (pd.Timestamp(d) - s.index[-1]).days > STALE_BAR_DAYS):
        return None
    v = float(s.iloc[-1])
    return v if v > 0 else None


class PriceStore:
    """
    The closes the leaderboard needs, and nothing else.

    A finished trade's four prices never change except by a later split, so
    they are kept rather than re-downloaded nightly for ~1,500 symbols. When a
    symbol needs a date it does not have, ALL its dates are replaced from one
    download, so entry and exit can never sit on opposite sides of a split.
    """

    def __init__(self, path: Path):
        self.path = path
        self.data = json.loads(path.read_text()) if path.exists() else {}

    def missing(self, need: dict[str, set[date]], today: date) -> list[str]:
        out = []
        for sym, days in need.items():
            e = self.data.get(sym, {})
            if sym != "SPY" and e.get("dead") and (today - date.fromisoformat(e["dead"])).days < DEAD_RETRY_DAYS:
                continue
            if any(d.isoformat() not in e.get("px", {}) for d in days):
                out.append(sym)
        return sorted(out)

    def put(self, sym: str, series: pd.Series | None, days: dict[date, bool], today: date):
        if series is None or series.dropna().empty:
            # A failed download says nothing about prices already stored. On
            # 31 Dec 2026 one wiped SPY, and every ranking with it, for weeks.
            # Only a symbol that has never had a price is left alone as dead.
            if not any(p is not None for p in self.data.get(sym, {}).get("px", {}).values()):
                self.data[sym] = {"dead": today.isoformat(), "px": {}}
            return
        self.data[sym] = {"px": {d.isoformat(): close_on(series, d, ended)
                                 for d, ended in sorted(days.items())}}

    def get(self, sym: str, d: date) -> float | None:
        return self.data.get(sym, {}).get("px", {}).get(d.isoformat())

    def save(self):
        body = ",\n".join(f"{json.dumps(k)}:{json.dumps(v, separators=(',', ':'))}"
                          for k, v in sorted(self.data.items()))
        self.path.write_text("{\n" + body + "\n}\n")

    def frame(self) -> pd.DataFrame:
        cols = {k: {d: p for d, p in v["px"].items() if p is not None}
                for k, v in self.data.items() if v.get("px")}
        df = pd.DataFrame(cols, dtype=float)
        df.index = pd.to_datetime(df.index)
        return df.sort_index()


def finished(recs: list[dict], today: date, cfg: cf.Config) -> list[dict]:
    """
    Trades whose full holding period has passed since FILING, filed within the
    alpha window. score_member_alpha reads a price 90 days after entry; for a
    younger trade that date is in the future, and it would silently return
    today's price and call a one-week move a 90-day result.
    """
    hold = timedelta(days=cfg.holding_period_days)
    since = today - timedelta(days=365 * cfg.alpha_window_years)
    return [r for r in recs if r["filed"] >= since and r["filed"] + hold < today]


# ----------------------------------------------------------------- output

def _esc(s: str) -> str:
    # Quotes are left alone so a search for O'Example still finds the row.
    return html.escape(s, quote=False)


def _size(label: str) -> str:
    def short(m):
        n = int(m[1].replace(",", ""))
        return (f"${n / 1e6:.0f}M" if n >= 1e6 else f"${n / 1e3:.0f}k" if n >= 1000 else f"${n}")
    if re.fullmatch(r"\$[\d,]+\.\d\d", label):
        return label
    return re.sub(r"\$([\d,]+)", short, label).replace(" - ", "\u2013")


def _signed(v: float, nd: int = 1) -> str:
    return f"{v:+.{nd}f}%"


def _days(n: int) -> str:
    return f"{n} day{'' if n == 1 else 's'}"


def build_rows(recs: list[dict], all_recs: list[dict], closes: pd.DataFrame, alpha: pd.DataFrame,
               sectors: dict[str, str], today: date, cfg: cf.Config) -> tuple[list[dict], int]:
    """One row per member, ticker, side and filing. Returns (rows, unpriced)."""
    lots = defaultdict(list)
    for r in recs:
        lots[(r["who"]["id"], r["ticker"], r["side"], r["doc"])].append(r)
    same = defaultdict(list)
    for r in all_recs:
        same[(r["ticker"], r["side"])].append((r["tx"], r["who"]["id"]))

    rows, unpriced = [], 0
    for (_, sym, side, doc), group in lots.items():
        r = max(group, key=lambda x: x["tx"])      # the most recent lot leads
        s = closes[sym] if sym in closes else pd.Series(dtype=float)
        then, now = close_on(s, r["tx"]), close_on(s, today)
        if then is None or now is None:
            unpriced += 1
            continue
        move = (now / then - 1) * 100
        who, sector = r["who"], sectors.get(sym, "")
        n = len({m for d, m in same[(sym, side)] if abs((d - r["tx"]).days) <= CLUSTER_DAYS})
        ma = float(alpha.loc[who["name"], "alpha_disc"]) * 100 if who["name"] in alpha.index else None
        t = as_trade(r, sector)
        res = cf.score_disclosure(
            t, member_alpha=NEUTRAL_ALPHA if ma is None else ma, sector=sector,
            pct_of_portfolio=NEUTRAL_PORTFOLIO_PCT, cluster_count=n,
            move_since_trade=move, days_since_filing=(today - r["filed"]).days, cfg=cfg)
        comp = dict(res["components"], position_size=None)
        if ma is None:
            comp["member_record"] = None
        known = who["committees"] is not None and bool(sector)
        direct = known and res["components"]["committee_overlap"] == 100
        if not known:
            comp["committee_overlap"] = None
        pdf = house_ptr.PDF_URL.format(year=r["year"], doc=doc)
        verb = "bought" if side == "Buy" else ("sold part of a position in" if r["partial"] else "sold")
        owner = {"SP": "Held by a spouse.", "DC": "Held by a dependent child.",
                 "JT": "Held jointly."}.get(r["owner"], "")
        e = _esc
        note = (f"<p>{e(who['name'])} reported having {verb} {e(sym)} on {r['tx']}. The filing is "
                f"dated {r['filed']}, {_days(t.lag_days)} later. {owner} The stock has moved "
                f"{_signed(move)} since the trade date.</p>")
        if len(group) > 1:
            each = "; ".join(f"{x['tx']} {e(_size(x['amount']))}"
                             for x in sorted(group, key=lambda x: x["tx"], reverse=True)[:8])
            more = f"; and {len(group) - 8} more" if len(group) > 8 else ""
            note += f"<p><b>{len(group)} trades in this filing.</b> The latest is scored. {each}{more}.</p>"
        if direct:
            c = t.committees[0]
            note += (f"<p><b>Committee link.</b> Currently sits on {e(c)}, which this screen "
                     f"maps to {e(sector)}.</p>")
        off = [lab for lab, k in (("the member's track record (fewer than "
                                   f"{cfg.min_trades_for_ranking} finished trades)", "member_record"),
                                  ("position size (filings do not disclose the portfolio)",
                                   "position_size")) if comp[k] is None]
        note += f"<p><b>Scored at a neutral 50, not measured:</b> {'; '.join(off)}.</p>"
        if comp["committee_overlap"] is None:
            note += ("<p>Committee relevance could not be established for this row and earns "
                     "minimal credit.</p>")
        row = {"ticker": sym, "id": f"{doc}:{sym}:{side}",
               "name": e(f"Rep. {who['name']}" + (f" ({who['party']}-{who['district'][:2]})"
                                                  if who["party"] else "")),
               "score": int(res["score"]), "action": side, "size": _size(r["amount"]),
               "traded": r["tx"].isoformat(), "filed": r["filed"].isoformat(), "lag": t.lag_days,
               "since": round(move, 1), "cmte": "Direct" if direct else "None" if known else "Unknown",
               "comp": [None if comp[k] is None else int(comp[k]) for k in COMP_ORDER],
               "note": note, "actionable": bool(res["actionable"]),
               "facts": [["Member alpha", "n/a" if ma is None else _signed(ma)],
                         ["Filing lag", _days(t.lag_days)],
                         ["Members same way", f"{n} within {CLUSTER_DAYS}d"],
                         ["Filing", f'<a href="{pdf}" target="_blank" rel="noopener" style="color:inherit">Official PDF</a>']]}
        if t.lag_days >= cfg.max_useful_lag:
            row["flag"] = "Stale"
        rows.append(row)
    rows.sort(key=lambda x: (-x["score"], x["lag"], x["ticker"], x["id"]))
    return rows, unpriced


def leaderboard_rows(alpha: pd.DataFrame) -> list[list[str]]:
    out = []
    for i, (m, r) in enumerate(alpha.head(LEADERS).iterrows(), 1):
        out.append([str(i), _esc(f"Rep. {m}"), _esc(r["committee"] or "Unknown"),
                    _signed(r["alpha_disc"] * 100), _signed(r["alpha_trade"] * 100),
                    str(int(r["trades"])), f"{r['win_rate'] * 100:.0f}%", f"{r['median_lag']:.0f}d"])
    return out


def run(cache_dir: Path, today: date | None = None, *, filings=None, roster=None, listed=None,
        norm=None, sector_sic=None, closes=yahoo_closes) -> dict:
    from engines import free_sources as free

    today = today or date.today()
    cfg = cf.Config()
    if filings is None:
        years = range((today - timedelta(days=365 * cfg.alpha_window_years)).year, today.year + 1)
        filings = house_ptr.load_filings(cache_dir, list(years), today=today)
    roster = roster if roster is not None else load_roster(lambda u: free._get(u).json())
    listed = listed if listed is not None else set(free.ticker_titles())
    norm = norm or free.norm_symbol
    sector_sic = sector_sic or sec_sic
    recs, cov = to_trades(filings, roster, listed, norm)

    # --- leaderboard: finished trades only, from stored prices
    hold = timedelta(days=cfg.holding_period_days)
    done = finished(recs, today, cfg)
    need = defaultdict(dict)
    for r in done:
        for entry in (r["tx"], r["filed"]):
            for sym in (r["ticker"], "SPY"):
                need[sym].setdefault(entry, False)
                # As an exit it may legitimately post-date a delisting.
                need[sym][entry + hold] = True
    store = PriceStore(cache_dir / "prices.json")
    want = store.missing({k: set(v) for k, v in need.items()}, today)

    recent = [r for r in recs if (today - r["filed"]).days <= RECENT_DAYS]
    fresh = [r for r in recent if (r["filed"] - r["tx"]).days <= MAX_LISTED_LAG]
    live = sorted({r["ticker"] for r in fresh})
    start = min([d for v in need.values() for d in v] + [today - timedelta(days=MAX_LISTED_LAG + 60)])
    px = closes(sorted(set(want) | set(live) | {"SPY"}), start - timedelta(days=15))
    for sym in want:
        store.put(sym, px[sym] if sym in px else None, need[sym], today)
    if done and not store.data.get("SPY", {}).get("px"):
        # Nothing can be measured without the benchmark. Fail, and keep the
        # last good board, rather than publish "0 members ranked".
        raise RuntimeError("no SPY prices, so no member can be ranked")
    store.save()

    have = lambda r: all(store.get(s, d) is not None                # noqa: E731
                         for s in (r["ticker"], "SPY") for e in (r["tx"], r["filed"])
                         for d in (e, e + hold))
    scored = [r for r in done if have(r)]
    alpha = (cf.score_member_alpha([as_trade(r) for r in scored], store.frame(), cfg)
             if scored else pd.DataFrame())

    # --- table
    sec_path = cache_dir / "sectors.json"
    sic = json.loads(sec_path.read_text()) if sec_path.exists() else {}
    refused = 0
    for s in live:
        if s in sic:
            continue
        code = sector_sic(yahoo(s))
        if code is not None:
            refused = 0
            if code:                                # no code yet: ask again next run
                sic[s] = int(code)
        elif (refused := refused + 1) >= 3:
            print("  [warn] SEC is refusing company lookups; the rest keep an "
                  "unknown sector until the next run")
            break
    sec_path.write_text(json.dumps(sic, indent=0, sort_keys=True) + "\n")
    rows, unpriced = build_rows(fresh, recs, px, alpha, {k: sector_of(v) for k, v in sic.items()},
                                today, cfg)

    window = [f for f in filings if (today - date.fromisoformat(f["filed"])).days
              <= 365 * cfg.alpha_window_years]
    scan30 = [f for f in filings if f.get("scanned")
              and (today - date.fromisoformat(f["filed"])).days <= RECENT_DAYS]
    who_paper = Counter(identify(f, roster)["name"] for f in window if f.get("scanned"))
    funnel = {
        "filings": len(window), "paper": sum(who_paper.values()), "paper_recent": len(scan30),
        "paper_members": [[_esc(k), v] for k, v in who_paper.most_common(5)],
        "failed": sum(1 for f in window if f.get("error")),
        "unread_rows": sum(f.get("unread", 0) for f in window),
        "recent_trades": len(recent), "too_late": len(recent) - len(fresh),
        "unpriced_rows": unpriced, "matched": len(rows), "shown": min(len(rows), MAX_ROWS),
        "finished": len(done), "finished_priced": len(scored), "members_ranked": len(alpha),
        "recent_days": RECENT_DAYS, "max_lag": MAX_LISTED_LAG, **cov["skipped"]}
    print(f"  politicians: {funnel}")
    note = (f"{len(alpha)} House members have at least {cfg.min_trades_for_ranking} stock trades filed "
            f"in the last {cfg.alpha_window_years} years whose {cfg.holding_period_days} days are up; "
            f"the top {min(LEADERS, len(alpha))} are shown. <b>Alpha (disc.)</b> is the average "
            f"return against SPY over {cfg.holding_period_days} days for someone acting on the filing date. "
            "<b>Alpha (trade)</b> is the same from the trade date. A sale counts as right when the stock "
            "then lagged SPY. Every trade counts equally whatever its size, dividends are ignored, and "
            f"{len(done) - len(scored)} of {len(done)} trades are left out for want of a price, mostly "
            "companies since delisted or renamed. Past results, not a forecast.")
    return {"engine": "politicians", "chamber": "House", "rows": rows[:MAX_ROWS],
            "leaderboard": leaderboard_rows(alpha), "leaderboard_note": note, "funnel": funnel}
