"""Static GitHub Pages build: clean output, working relative links, no backend calls."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlparse

import pytest

ROOT = Path(__file__).resolve().parent.parent
KEYS = ["nvda", "jpm", "tsla", "meta", "googl", "stress"]


class _Refs(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.refs: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        for name, value in attrs:
            if name in {"href", "src", "action"} and value:
                self.refs.append(value)


def _refs(path: Path) -> list[str]:
    text = path.read_text(encoding="utf-8")
    text = re.sub(r"data:image/[a-z+]+;base64,[A-Za-z0-9+/=]+", "", text)
    p = _Refs()
    p.feed(text)
    return p.refs


@pytest.fixture(scope="module")
def site(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("pages") / "site"
    res = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "build_pages.py"), "--out", str(out)],
        cwd=ROOT, capture_output=True, text=True,
    )
    assert res.returncode == 0, res.stderr
    return out


def test_expected_files_exist(site: Path) -> None:
    for rel in ["index.html", "scorecard.html", ".nojekyll", "reports/benchmark_scorecard.json"]:
        assert (site / rel).is_file(), rel
    for k in KEYS:
        assert (site / "reports" / f"{k}_audit_report.html").is_file()
        assert (site / "reports" / f"{k}_audit_report.json").is_file()
        json.loads((site / "reports" / f"{k}_audit_report.json").read_text(encoding="utf-8"))


def test_no_broken_internal_links(site: Path) -> None:
    problems = []
    for page in sorted(site.rglob("*.html")):
        for ref in _refs(page):
            if ref.startswith(("#", "data:", "mailto:")):
                continue
            parsed = urlparse(ref)
            if parsed.scheme in {"http", "https"}:
                continue
            if ref.startswith("/"):
                problems.append(f"{page.name}: root-absolute link {ref} breaks under a project sub-path")
                continue
            target = (page.parent / unquote(parsed.path)).resolve()
            if not target.exists():
                problems.append(f"{page.relative_to(site)}: missing {ref}")
    assert not problems, problems


def test_dashboard_is_client_side_only(site: Path) -> None:
    index = (site / "index.html").read_text(encoding="utf-8")
    assert "fetch(" not in index
    assert "/api/" not in index
    assert 'href="scorecard.html"' in index
    assert "https://github.com/mika-ai-entity/filinglens" in index
    for k in KEYS:
        assert f"reports/{k}_audit_report.html" in index
    for marker in ["Lie Factor calculator", 'id="aPx"', 'id="aVal"', 'id="bPx"', 'id="bVal"', 'id="lfValue"']:
        assert marker in index, marker
    data = json.loads(re.search(r'<script id="deck-data" type="application/json">(.*?)</script>', index, re.S).group(1))
    assert [d["key"] for d in data] == ["NVDA", "JPM", "TSLA", "META", "GOOGL", "STRESS"]


def test_scorecard_totals(site: Path) -> None:
    card = (site / "scorecard.html").read_text(encoding="utf-8")
    for text in ["64", "52", "11", "Alphabet"]:
        assert text in card
    totals = json.loads((site / "reports" / "benchmark_scorecard.json").read_text(encoding="utf-8"))["totals"]
    assert totals["claims"] == 64 and totals["gaap_verified"] == 52
    assert totals["non_gaap_reconciled"] == 11 and totals["discrepancies"] == 0
    assert totals["real_charts_audited"] == 10 and totals["real_charts_truncated_axis"] == 3


def test_no_internal_notes_on_public_pages(site: Path) -> None:
    leak = re.compile(r"\bmika\b(?!-ai-entity)|grok\s*bot|CASE-\d{3}|/workspace/|\bscheduler\b|\bchallenger\b|\bnellai\b", re.I)
    for page in sorted(site.rglob("*")):
        if page.suffix not in {".html", ".json"}:
            continue
        text = page.read_text(encoding="utf-8")
        text = re.sub(r"data:image/[a-z+]+;base64,[A-Za-z0-9+/=]+", "", text)
        assert not leak.search(text), f"internal note in {page.relative_to(site)}: {leak.search(text).group(0)}"


def test_every_page_declares_inline_favicon(site: Path) -> None:
    for page in sorted(site.rglob("*.html")):
        assert 'rel="icon"' in page.read_text(encoding="utf-8"), f"{page.name} would request /favicon.ico (404)"
