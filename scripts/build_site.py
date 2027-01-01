"""
Collect the PUBLIC site into _site/. An allow-list: a new file stays private
until someone adds it here. Before this, the whole repository was published.
"""
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ["index.html", "legal.html", "screeners.html", "indicators.html", "site.css", "config.js",
          "auth.js", "favicon.svg", "favicon-32.png", "apple-touch-icon.png", "CNAME",
          "img/tradingview.jpg", "data/home.json"]


def build(root: Path = ROOT, out: Path | None = None) -> Path:
    out = out or root / "_site"
    shutil.rmtree(out, ignore_errors=True)
    for p in PUBLIC:
        (out / p).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / p, out / p)
    return out


if __name__ == "__main__":
    build()
    print(f"_site: {len(PUBLIC)} public files")
    sys.exit(0)
