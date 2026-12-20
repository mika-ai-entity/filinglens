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
KEYS = ["nvda", "jpm", "tsla", "meta", "googl", "aapl", "msft", "amzn", "stress"]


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
    for marker in ["Chart Scale Audit", 'id="inspCanvas"', 'id="inspLF"', 'id="inspVerdict"']:
        assert marker in index, marker
    assert 'id="aPx"' not in index
    data = json.loads(re.search(r'<script id="deck-data" type="application/json">(.*?)</script>', index, re.S).group(1))
    assert [d["key"] for d in data] == ["NVDA", "JPM", "TSLA", "META", "GOOGL", "AAPL", "MSFT", "AMZN", "STRESS"]


def test_scorecard_totals(site: Path) -> None:
    card = (site / "scorecard.html").read_text(encoding="utf-8")
    for text in ["113", "97", "16", "Alphabet", "Apple", "Microsoft", "Amazon"]:
        assert text in card
    totals = json.loads((site / "reports" / "benchmark_scorecard.json").read_text(encoding="utf-8"))["totals"]
    assert totals["decks"] == 8
    assert totals["claims"] == 113 and totals["gaap_verified"] == 97
    assert totals["non_gaap_reconciled"] == 16 and totals["discrepancies"] == 0
    assert totals["real_charts_audited"] == 16 and totals["real_charts_truncated_axis"] == 3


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


def test_canvas_screenshot_inspector(site: Path) -> None:
    index = (site / "index.html").read_text(encoding="utf-8")
    for marker in [
        'id="inspCanvas"', 'id="inspFile"', 'id="inspDrop"', 'id="inspReset"',
        'id="inspAVal"', 'id="inspBVal"', 'id="inspLF"', 'id="inspVerdict"',
        'accept="image/png,image/jpeg"', "Upload &amp; Measure Any Chart Screenshot",
        'data-insp-preset="googl_cloud"', 'data-insp-preset="googl_capex"',
        'data-insp-preset="nvda"', 'data-insp-preset="stress"',
        "FileReader", "pointerdown", "getImageData" if False else "drawImage",
    ]:
        assert marker in index, marker
    assert "XMLHttpRequest" not in index
    for img in ["charts/googl_q3_2026_slide09.png", "charts/googl_q3_2026_slide11.png",
                "charts/nvda_ndr_slide06.png", "charts/stress_truncated_axis.png"]:
        assert (site / img).is_file(), img
        assert img in index
    assert "8-filer benchmark scorecard" in index


def test_new_reports_have_sources_and_digests(site: Path) -> None:
    for k in ["aapl", "msft", "amzn"]:
        rep = json.loads((site / "reports" / f"{k}_audit_report.json").read_text(encoding="utf-8"))
        assert rep["document"]["source"]["source_url"].startswith("https://")
        assert rep["summary"]["discrepancies"] == 0
        html = (site / "reports" / f"{k}_audit_report.html").read_text(encoding="utf-8")
        assert rep["evidence_sha256"] in html
