"""Members' files: sent, checked private, and never in the published site."""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_site  # noqa: E402
import private_store as ps  # noqa: E402


class R:
    def __init__(self, code): self.status_code, self.ok, self.text = code, code < 400, ""


class Fake:
    def __init__(self, posts=200, gets=400): self.posts, self.gets, self.sent = posts, gets, []

    def post(self, url, data, headers, timeout):
        self.sent.append((url, headers))
        return R(self.posts.pop(0) if isinstance(self.posts, list) else self.posts)

    def get(self, url, headers, timeout):
        assert "secret" not in str(headers), "the check must look like a stranger"
        return R(self.gets)


@pytest.fixture
def site(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "pine").mkdir()
    for b in ("status", "darkpool", "home"):
        (tmp_path / f"data/{b}.json").write_text("{}")
    (tmp_path / "indicators.json").write_text("[]")
    (tmp_path / "pine/a.pine").write_text("x")
    (tmp_path / "config.js").write_text('supabaseUrl: "https://p.test", supabaseKey: "sb_publishable_1",')
    return tmp_path


def test_sends_everything_and_status_last(site):
    f = Fake()
    assert ps.main(f, site, "sb_secret_1") == 0
    sent = [u.split("/members/")[1] for u, _ in f.sent]
    assert sent == ["indicators.json", "pine/a.pine", "data/darkpool.json", "data/status.json"]


def test_a_readable_private_file_fails_the_run(site, capsys):
    assert ps.main(Fake(gets=200), site, "sb_secret_1") == 1
    assert "READABLE WITHOUT A LOGIN" in capsys.readouterr().out


def test_not_being_able_to_check_is_not_a_pass(site):
    with pytest.raises(RuntimeError, match="could not check"):
        ps.main(Fake(gets=503), site, "sb_secret_1")


def test_retries_a_hiccup_but_not_a_refusal():
    f = Fake(posts=[503, 200])
    ps.send(f, "https://p.test", "s", "a.json", b"", wait=0)
    assert len(f.sent) == 2
    f = Fake(posts=403)
    with pytest.raises(RuntimeError, match="403"):
        ps.send(f, "https://p.test", "s", "a.json", b"", wait=0)
    assert len(f.sent) == 1


def test_refuses_without_setup_or_with_a_secret_in_public(site, monkeypatch):
    monkeypatch.delenv("SUPABASE_SECRET_KEY", raising=False)
    assert ps.main(Fake(), site, None) == 1
    (site / "config.js").write_text('supabaseUrl: "https://p.test", supabaseKey: "sb_secret_1",')
    f = Fake()
    assert ps.main(f, site, "sb_secret_1") == 1 and not f.sent


def test_published_site_holds_no_members_file(tmp_path):
    out = build_site.build(ROOT, tmp_path / "s")
    got = {str(p.relative_to(out)) for p in out.rglob("*") if p.is_file()}
    assert got == set(build_site.PUBLIC)
    assert not got & set(ps.files())
    assert "sb_secret_" not in (ROOT / "config.js").read_text()
    names = {r["ticker"] for r in json.loads((ROOT / "data/darkpool.json").read_text())["rows"][3:]}
    home = json.loads((ROOT / "data/home.json").read_text())["sessions"][-1]
    assert not names & {r.get("t") for r in home["rows"]}
