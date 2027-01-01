"""
data/home.json: the only data the public homepage reads.

It holds what the page shows and nothing more. Names beyond the top three go
out as a score and a move with no ticker, so "members only" is true of this
file. The full boards go to the private store (private_store.py) instead.
"""
import json
import re
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "data"
KEEP = 20          # sessions on the homepage chart
NAMED = 3          # tickers shown without an account
UPPER = {"USA", "LLC", "LP", "PLC", "NV", "SA", "AG", "SE", "II", "III", "IV", "REIT", "ETF", "US"}
LISTS = ["darkpool", "dividend", "recovery", "value", "financial", "reit", "politicians"]


def tidy(name: str, ticker: str = "") -> str:
    def word(w):
        bare = w.upper().strip(".,")
        acronym = bare == ticker or (len(bare) <= 3 and bare != "LTD" and not set(bare) & set("AEIOUY"))
        if bare in UPPER or acronym:
            return w.upper()
        return w.capitalize() if w.isupper() or w.islower() else w
    name = re.sub(r"\s*/[A-Z]{2,3}/?\s*$", "", name.strip())
    return " ".join(map(word, name.split()))


def session(board: dict) -> dict | None:
    """One homepage session, or None when that run's data cannot be shown."""
    f = board.get("funnel") or {}
    if not (f.get("latest_session") and f.get("liquid") and f.get("scored") and board.get("rows")):
        return None
    rows = sorted(board["rows"], key=lambda r: -r["score"])
    return {"date": f["latest_session"], "checked": f["liquid"], "rising": f["scored"],
            "rows": [{"s": r["score"], "d": r["drift"],
                      **({"t": r["ticker"], "n": tidy(r["name"], r["ticker"])} if i < NAMED else {})}
                     for i, r in enumerate(rows)]}


def merge(old: list[dict], new: dict | None) -> list[dict]:
    by = {s["date"]: s for s in old}
    if new:
        by[new["date"]] = new
    return [by[d] for d in sorted(by)][-KEEP:]


def build(data: Path = DATA) -> dict:
    out = data / "home.json"
    old = json.loads(out.read_text())["sessions"] if out.exists() else []
    read = lambda k: json.loads((data / f"{k}.json").read_text())      # noqa: E731
    screens = {}
    for k in LISTS:
        if (data / f"{k}.json").exists():
            b = read(k)
            screens[k] = {"n": len(b["rows"]), "at": b.get("generated_at"),
                          "scores": sorted((r["score"] for r in b["rows"]), reverse=True)}
    for k in ("bitcoin", "recession"):
        if (data / f"{k}.json").exists():
            screens[k] = {"at": read(k).get("generated_at")}
    d = {"sessions": merge(old, session(read("darkpool"))), "screens": screens}
    out.write_text(json.dumps(d, separators=(",", ":")) + "\n")
    return d


if __name__ == "__main__":
    d = build()
    print(f"home.json: {len(d['sessions'])} sessions, {len(d['screens'])} screens")
