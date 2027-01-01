"""
House Periodic Transaction Reports: the Clerk's PDFs, parsed.

The Clerk publishes an index per year (a ZIP holding an XML file) that names
every filing and its date but none of the trades. The trades are only in one
PDF per filing. Two kinds of PDF exist and they are told apart by content, not
by guessing from the document number:

  * filed electronically: real text, parsed here;
  * filed on paper: a scanned image with no text layer. Not parsed. COUNTED,
    by member, because a member who files on paper is otherwise invisible and
    the tab would read as "no trades" when the truth is "could not read them".

Written against 1,504 real filings (2024-2026), not from documentation. What
those showed:

  * A row carries a type (P, S, "S (partial)", E), two dates and an amount
    range on its first line. The asset name and the upper bound of the range
    both wrap onto the lines below.
  * The field labels under each row are small-caps glyphs that extract as NULs,
    so "Filing Status: New" reads "F\\x00... S\\x00...: New" -> "F S: New".
  * That status can be Amended or Deleted. A deleted row is a trade that was
    withdrawn, and an amended row repeats one already filed.
  * Asset types are bracketed codes. [ST] is stock and [OP] is options. Private
    funds are also written with bracketed names, so a ticker is only believed
    beside a listed-security code.
"""

from __future__ import annotations

import io
import json
import re
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path
from xml.etree import ElementTree as ET

import requests

INDEX_URL = "https://disclosures-clerk.house.gov/public_disc/financial-pdfs/{year}FD.zip"
PDF_URL = "https://disclosures-clerk.house.gov/public_disc/ptr-pdfs/{year}/{doc}.pdf"

# Bump when parse_text changes what it returns: cached parses are then redone.
PARSER_VERSION = 1

_DATE = r"\d{1,2}/\d{1,2}/\d{4}"
_ROW = re.compile(
    rf"^(?P<asset>.*?)\s*\b(?P<type>P|S \(partial\)|S|E)\s+(?P<tx>{_DATE})\s+"
    rf"(?P<note>{_DATE})\s*(?P<amt>.*)$")
_TWO_DATES = re.compile(rf"{_DATE}\s+{_DATE}")
_STATUS = re.compile(r"^F\s+S\s*:\s*(\w+)")
_LABEL = re.compile(r"^(?:F S|S O|D|L|C)\s*:")
_TICKER = re.compile(r"\(([A-Z][A-Z0-9]{0,5}(?:[./-][A-Z]{1,2})?)\)")
_CODE = re.compile(r"\[([A-Z0-9]{2})\]")
_TAIL_AMT = re.compile(r"\s*(\$[\d,]+)$")
_PAGE_HEAD = ("ID Owner Asset Transaction", "Type Date Gains", "$200?")
_END = ("* For the complete list", "I CERTIFY", "Digitally Signed")

SIDES = {"P": "Buy", "S": "Sell", "S (partial)": "Sell", "E": "Exchange"}


def parse_index(content: bytes, year: int) -> list[dict]:
    """The PTRs in one year's index. Raises if the file is not what we expect."""
    with zipfile.ZipFile(io.BytesIO(content)) as z:
        root = ET.fromstring(z.read(next(n for n in z.namelist()
                                         if n.lower().endswith(".xml"))))
    out = []
    for m in root.findall("Member"):
        g = lambda k: (m.findtext(k) or "").strip()          # noqa: E731
        if g("FilingType") != "P":
            continue
        out.append({"doc": g("DocID"), "year": year,
                    "last": g("Last"), "first": g("First"), "suffix": g("Suffix"),
                    "district": g("StateDst"),
                    "filed": datetime.strptime(g("FilingDate"), "%m/%d/%Y").date().isoformat()})
    if not out:
        raise NoFilingsYet(f"House index {year} parsed but holds no PTRs; "
                           "the file layout has changed")
    return out


def pdf_text(content: bytes) -> str:
    import pdfplumber

    with pdfplumber.open(io.BytesIO(content)) as pdf:
        return "\n".join(p.extract_text() or "" for p in pdf.pages)


def parse_text(text: str) -> dict:
    """
    {"trades": [...], "unread": n}

    `unread` counts rows that clearly are transactions (two dates side by side)
    but did not come out whole. It exists so that a layout change shows up as a
    number on the page and not as quietly fewer trades.
    """
    lines = [re.sub(r"\s+", " ", ln.replace("\x00", "")).strip()
             for ln in text.split("\n")]
    trades, unread, cur, in_asset = [], 0, None, False

    def close():
        nonlocal cur, unread
        if cur is None:
            return
        asset = re.sub(r"\s+", " ", " ".join(cur.pop("_asset"))).strip()
        own = re.match(r"^(?:\d{6,}\s+)?(SP|DC|JT)\s+", asset)
        cur["owner"] = own.group(1) if own else ""
        asset = re.sub(r"^(?:\d{6,}\s+)?(?:(?:SP|DC|JT)\s+)?", "", asset)
        codes = _CODE.findall(asset)
        cur["code"] = codes[-1] if codes else ""
        ticks = _TICKER.findall(asset)
        cur["ticker"] = ticks[-1] if ticks else ""
        cur["asset"] = asset
        cur["amount"] = _amount(cur.pop("_amt"))
        if not cur["amount"]:
            unread += 1
        else:
            trades.append(cur)
        cur = None

    for ln in lines:
        if not ln or ln.startswith(_PAGE_HEAD):
            continue
        if ln.startswith(_END):
            close()
            in_asset = False
            continue
        m = _ROW.match(ln)
        if m and _TWO_DATES.search(ln):
            close()
            try:
                tx = datetime.strptime(m["tx"], "%m/%d/%Y").date()
            except ValueError:
                unread += 1
                in_asset = False
                continue
            cur = {"type": m["type"], "tx": tx.isoformat(), "status": "New",
                   "_asset": [m["asset"]], "_amt": [m["amt"]]}
            in_asset = True
            continue
        if _TWO_DATES.search(ln) and not _LABEL.match(ln):
            unread += 1
            continue
        if cur is None:
            continue
        s = _STATUS.match(ln)
        if s:
            cur["status"] = s.group(1).title()
            in_asset = False
            continue
        if _LABEL.match(ln):
            in_asset = False
            continue
        if in_asset:
            t = _TAIL_AMT.search(ln)
            if t and not _amount(cur["_amt"]):
                cur["_amt"].append(t.group(1))
                ln = ln[:t.start()]
            cur["_asset"].append(ln)
    close()
    return {"trades": trades, "unread": unread}


def _amount(parts: list[str]) -> str:
    """The range as the form prints it, or '' while it is still incomplete."""
    s = re.sub(r"\s+", " ", " ".join(parts)).strip()
    m = re.search(r"(\$[\d,]+)\s*-\s*(\$[\d,]+)", s)
    if m:
        return f"{m[1]} - {m[2]}"
    m = re.search(r"Over \$[\d,]+", s)
    if m:
        return m[0]
    # Below the $1,001 reporting floor some filers give the exact figure. Only
    # the cents distinguish it from a range whose upper bound has not arrived.
    m = re.fullmatch(r"\$[\d,]+\.\d{2}", s)
    return m[0] if m else ""


def parse_pdf(content: bytes) -> dict:
    """One filing. {"scanned": True} when the PDF has no text layer."""
    text = pdf_text(content)
    if not text.strip():
        return {"scanned": True, "trades": [], "unread": 0}
    return {"scanned": False, **parse_text(text)}


# ------------------------------------------------------------- fetch + cache

def _fetch(url: str) -> bytes:
    from engines.free_sources import _get
    return _get(url).content


def _safe_parse(filing: dict) -> dict:
    try:
        return parse_pdf(_fetch(PDF_URL.format(year=filing["year"], doc=filing["doc"])))
    except Exception as e:                       # noqa: BLE001 - counted by caller
        return {"error": f"{type(e).__name__}: {e}"[:160]}


class NoFilingsYet(RuntimeError):
    """An index that is missing or holds no PTRs. Normal only in early January."""


def _index(year: int, fetch) -> list[dict]:
    try:
        content = fetch(INDEX_URL.format(year=year))
    except requests.HTTPError as e:
        if e.response is not None and e.response.status_code == 404:
            raise NoFilingsYet(f"the House has no {year} index (404)") from e
        raise
    return parse_index(content, year)


def load_filings(cache_dir: Path, years: list[int], fetch=None, workers: int = 4,
                 today: date | None = None) -> list[dict]:
    """
    Every PTR indexed for `years`, each with its parsed trades.

    A filed PTR never changes (a correction is a new filing), so each PDF is
    downloaded and parsed once and kept in cache_dir/filings-<year>.json. A PDF
    that failed is NOT cached and is retried next run; if every new one fails,
    or any year's index does, this raises. Fewer trades than there were must
    never look like a quiet week.

    One exception: the Clerk does not post a year's index until there is
    something in it, and on 1 January 2027 that 404 took the tab down. Until
    the end of January the new year may be absent; late filings for the old
    year keep arriving in the old year's index.
    """
    fetch = fetch or _fetch
    today = today or date.today()
    cache_dir.mkdir(parents=True, exist_ok=True)
    out = []
    for year in years:
        try:
            index = _index(year, fetch)
        except NoFilingsYet as e:
            if year == today.year and today.month == 1 and len(years) > 1:
                print(f"  house {year}: {e}; expected this early in the year")
                continue
            raise
        path = cache_dir / f"filings-{year}.json"
        blob = json.loads(path.read_text()) if path.exists() else {}
        cache = blob.get("filings", {}) if blob.get("parser") == PARSER_VERSION else {}
        todo = [f for f in index if f["doc"] not in cache]
        failed = {}
        with ThreadPoolExecutor(workers) as ex:
            for f, res in zip(todo, ex.map(_safe_parse, todo)):
                if "error" in res:
                    failed[f["doc"]] = res["error"]
                else:
                    cache[f["doc"]] = res
        if failed and len(failed) == len(todo) and len(todo) > 3:
            raise RuntimeError(f"all {len(todo)} new House filings for {year} failed; "
                               f"first: {next(iter(failed.values()))}")
        if failed:
            print(f"  [warn] House {year}: {len(failed)} of {len(todo)} new filings "
                  f"could not be read, e.g. {next(iter(failed.items()))}")
        if len(todo) > len(failed) or not path.exists():
            # One filing per line, so a nightly addition is a one-line diff.
            body = ",\n".join(f"{json.dumps(k)}:{json.dumps(v, separators=(',', ':'))}"
                              for k, v in sorted(cache.items()))
            path.write_text(f'{{"parser":{PARSER_VERSION},"filings":{{\n{body}\n}}}}\n')
        for f in index:
            res = cache.get(f["doc"]) or {"scanned": False, "trades": [], "unread": 0,
                                          "error": failed.get(f["doc"], "unknown")}
            out.append({**f, **res})
        print(f"  house {year}: {len(index)} filings, {len(todo)} new")
    return out
