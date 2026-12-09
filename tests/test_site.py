"""The static site: rebuilt from the run equals the committed pages; opens from disk; counts and
honesty labels are on every page.
"""

from __future__ import annotations

import json
import re

from bs4 import BeautifulSoup

from twobars import verbs
from twobars.report import site

from repo_files import REPO

SITE = REPO / "site"


def test_fresh_build_equals_committed_site(pipeline_run, tmp_path) -> None:
    written = site.build(pipeline_run, out=tmp_path, repo=REPO)
    assert len(written) == 9
    for p in written:
        rel = p.relative_to(tmp_path)
        assert p.read_bytes() == (SITE / rel).read_bytes(), f"site/{rel} is stale: `make site`"


def test_pages_open_from_disk() -> None:
    js = (SITE / "assets" / "app.js").read_text("utf-8")
    assert len(js.splitlines()) <= 160
    for page in [SITE / "index.html", *sorted((SITE / "brief").glob("*.html"))]:
        html = page.read_text("utf-8")
        assert not re.search(r'(?:src|href)="(?:https?:)?//', html), page.name
        assert "fetch(" not in html
        for ref in re.findall(r'(?:src|href)="([^"#]+)"', html):
            if not ref.startswith(("mailto:", "data:")):
                assert (page.parent / ref).resolve().exists(), (page.name, ref)
    assert "fetch(" not in js and "XMLHttpRequest" not in js


def test_brief_pages_carry_labels_counts_and_data(pipeline_run) -> None:
    for c in pipeline_run.snap.target_snapshots():
        s = BeautifulSoup((SITE / "brief" / f"{c.ticker}.html").read_text("utf-8"), "html.parser")
        data = json.loads(s.find(id="briefs-data").string)
        sections = s.select("section.brief")
        assert len(sections) == len(data["briefs"]) == 6
        assert data["default_brief"].startswith("tpl-grounded_specific-")
        text = s.get_text(" ")
        assert "ILLUSTRATIVE" in text and "pending run" in text
        for sec, d in zip(sections, data["briefs"], strict=True):
            chips = sec.select("button.chip")
            assert len(chips) == len(d["claims"])
            counts = dict.fromkeys(verbs.VERBS, 0)
            for claim in d["claims"]:
                counts[claim["verb"]] += 1
            assert sec.select_one("p.counts").get_text() == (
                "This brief: " + site.footer_text(counts)
            )
            assert "Bar 2:" in sec.select_one("p.bars").get_text()


def test_footer_counts_cover_every_sentence(pipeline_run) -> None:
    s = BeautifulSoup((SITE / "index.html").read_text("utf-8"), "html.parser")
    footer = s.select_one("footer").get_text(" ")
    total = sum(len(br.results) for br in pipeline_run.template + pipeline_run.llm)
    nums = [
        int(n) for n in re.findall(r"(\d+) (?:say it|show the math|ask it|check first|cut)", footer)
    ]
    assert len(nums) == 5 and sum(nums) == total
    # The same totals are a row of the verb table in RESULTS.md, so the page adds no number.
    row = "| All briefs in this run | " + " | ".join(str(n) for n in nums) + " |"
    assert row in (REPO / "RESULTS.md").read_text("utf-8")


def test_banner_states_what_is_measured_and_what_is_not() -> None:
    for page in [SITE / "index.html", *sorted((SITE / "brief").glob("*.html"))]:
        s = BeautifulSoup(page.read_text("utf-8"), "html.parser")
        banner = s.select_one(".banner").get_text(" ")
        banner = " ".join(banner.split())
        assert "known by construction are not measured" in banner, page.name
        assert "test the checker, not any generator" in banner, page.name
        assert "any vendor's product, data, terms, or methods" in banner, page.name
        assert "10-K and 10-Q quotes:" in banner, page.name


def test_site_records_the_results_sha() -> None:
    sha = site.results_sha((REPO / "RESULTS.md").read_text("utf-8"))
    assert re.fullmatch(r"[0-9a-f]{40}(-dirty)?|unknown", sha)
    assert sha in (SITE / "index.html").read_text("utf-8")
