"""
Send the members-only files to the private Supabase bucket, then prove that a
visitor who is not logged in cannot read them.

Needs SUPABASE_SECRET_KEY (a GitHub Actions secret). The project URL and the
publishable key come from config.js, which is public by design.
"""
import os
import re
import sys
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
BUCKET = "members"
BOARDS = ["status", "darkpool", "dividend", "recovery", "value", "financial", "reit",
          "politicians", "bitcoin", "recession", "details"]
# status.json goes LAST: it is what tells the page a board is current.
ORDER = BOARDS[1:] + BOARDS[:1]


def config(text: str) -> dict:
    return {k: v for k, v in re.findall(r'(\w+):\s*"([^"]*)"', text)}


def files(root: Path = ROOT) -> list[str]:
    got = [f"data/{b}.json" for b in ORDER if (root / "data" / f"{b}.json").exists()]
    return ["indicators.json", *sorted(str(p.relative_to(root)) for p in (root / "pine").glob("*.pine")), *got]


def send(http, base: str, secret: str, path: str, body: bytes, tries: int = 4, wait: float = 5):
    kind = "application/json" if path.endswith(".json") else "text/plain; charset=utf-8"
    for i in range(tries):
        try:
            r = http.post(f"{base}/storage/v1/object/{BUCKET}/{path}", data=body, timeout=60, headers={
                "apikey": secret, "content-type": kind, "x-upsert": "true", "cache-control": "max-age=0"})
        except requests.RequestException as e:
            why, again = type(e).__name__, True
        else:
            if r.ok:
                return
            why, again = f"HTTP {r.status_code} {r.text[:200]}", r.status_code in (408, 429) or r.status_code >= 500
        if not again or i == tries - 1:
            raise RuntimeError(f"{path} was not stored: {why}")
        time.sleep(wait * (i + 1))


def readable_by_strangers(http, base: str, key: str, paths: list[str]) -> list[str]:
    out = []
    for p in paths:
        for kind in ("public", "authenticated"):
            r = http.get(f"{base}/storage/v1/object/{kind}/{BUCKET}/{p}", headers={"apikey": key}, timeout=30)
            if r.ok:
                out.append(f"{kind}/{p}")
            elif r.status_code >= 500 or r.status_code == 429:
                raise RuntimeError(f"could not check that {p} is private: HTTP {r.status_code}")
    return out


def main(http=requests, root: Path = ROOT, secret: str | None = None) -> int:
    c = config((root / "config.js").read_text())
    base, key = c.get("supabaseUrl", "").rstrip("/"), c.get("supabaseKey", "")
    secret = secret or os.environ.get("SUPABASE_SECRET_KEY", "")
    if not (base and key and secret):
        print("private store is not set up: config.js needs supabaseUrl and supabaseKey, and the "
              "repository needs a SUPABASE_SECRET_KEY secret")
        return 1
    if key.startswith("sb_secret_"):
        print("config.js holds the SECRET key. It is public: replace it and rotate that key now.")
        return 1
    paths = files(root)
    for p in paths:
        send(http, base, secret, p, (root / p).read_bytes())
    leaks = readable_by_strangers(http, base, key, paths)
    if leaks:
        print("PRIVATE FILES ARE READABLE WITHOUT A LOGIN: " + ", ".join(leaks))
        return 1
    print(f"private store: {len(paths)} files sent, none readable without a login")
    return 0


if __name__ == "__main__":
    sys.exit(main())
