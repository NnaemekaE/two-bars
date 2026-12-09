"""Section extraction by Item headings, on a FIXTURE document written for this test.

The FIXTURE is not a real filing. It imitates the layout problems real 10-K and 10-Q HTML has:
a table of contents that repeats every heading, hidden inline-XBRL headers, non-breaking
spaces, a zero-width space, and headings split across lines.
"""

from __future__ import annotations

from twobars.snapshot import sections

FIXTURE_10K = """<html><head><title>FIXTURE</title></head><body>
<div style="display:none"><ix:header>Item 7. hidden header text</ix:header></div>
<p>FIXTURE COMPANY INC (a FIXTURE, not a real filing)</p>
<table>
<tr><td>Item 1.</td><td>Business</td><td>3</td></tr>
<tr><td>Item 1A.</td><td>Risk Factors</td><td>9</td></tr>
<tr><td>Item 7.</td><td>Management's Discussion and Analysis</td><td>40</td></tr>
</table>
<p>Item 1.&nbsp;Business</p>
<p>Fixture Company designs sensors for Acme Rail and sold 1,200 units in fiscal 2024.
The Ohio plant shipped its first order to Northwind Freight in March 2024 under a three-year
contract. Our business is described in this report.</p>
<p>ITEM 1A. RISK FACTORS</p>
<p>A loss of the Northwind Freight contract would reduce revenue by about 18% in fiscal 2025.
Supply of gallium from Example Metals is limited to two qualified vendors in Europe today.</p>
<p>Item 7.</p>
<p>Management&#8217;s Discussion and Analysis</p>
<p>Revenue rose 12% to $410.2 million in fiscal 2024 as Acme Rail orders doubled at the
Ohio&#8203; plant. Gross margin fell to 31.5% because of gallium costs from Example Metals.</p>
<p>Item 8. Financial Statements</p>
<p>See the statements.</p>
</body></html>"""

FIXTURE_10Q = """<html><body>
<p>PART I. FINANCIAL INFORMATION</p>
<p>Item 2. Management's Discussion and Analysis of Financial Condition</p>
<p>Revenue was $98.4 million in the third quarter of fiscal 2025, up 7% from Acme Rail orders.
Northwind Freight renewed its contract on August 4, 2025 for three more years of service.</p>
<p>Item 3. Quantitative and Qualitative Disclosures About Market Risk</p>
<p>Not material.</p>
<p>PART II. OTHER INFORMATION</p>
<p>Item 2. Unregistered Sales of Equity Securities</p>
<p>None.</p>
</body></html>"""


def test_html_to_lines_drops_hidden_and_normalizes_spaces() -> None:
    lines = sections.html_to_lines(FIXTURE_10K)
    assert not any("hidden header" in ln for ln in lines)
    assert "Item 1. Business" in lines
    assert not any("\xa0" in ln or "\u200b" in ln for ln in lines)


def test_longest_occurrence_wins_over_table_of_contents() -> None:
    secs = sections.find_sections(sections.html_to_lines(FIXTURE_10K))
    assert set(secs) >= {"1", "1A", "7", "8"}
    assert secs["1"].text.startswith("Fixture Company designs sensors")
    assert "Northwind Freight contract" in secs["1A"].text
    assert secs["7"].title.startswith("Management")
    assert secs["7"].text.startswith("Revenue rose 12%")


def test_spans_from_10k_are_short_sentences_with_numbers_or_names() -> None:
    spans, notes = sections.spans_from_html(FIXTURE_10K, "10-K")
    assert notes == []
    assert set(spans) == {"10-K Item 1", "10-K Item 1A", "10-K Item 7"}
    for label, rows in spans.items():
        assert rows, label
        for _, s in rows:
            assert sections.MIN_SPAN_WORDS <= len(s.split()) <= sections.MAX_SPAN_WORDS
    item7 = [s for _, s in spans["10-K Item 7"]]
    assert any("$410.2 million" in s for s in item7)
    assert all("\u200b" not in s for s in item7)


def test_10q_mda_is_part_one_item_two() -> None:
    spans, notes = sections.spans_from_html(FIXTURE_10Q, "10-Q")
    assert notes == []
    rows = spans[sections.TEN_Q_MDA]
    assert any("$98.4 million" in s for _, s in rows)
    assert not any("Unregistered" in s for _, s in rows)


def test_missing_sections_are_reported() -> None:
    spans, notes = sections.spans_from_html("<p>FIXTURE without headings.</p>", "10-K")
    assert spans == {}
    assert len(notes) == 3


def test_span_id_is_stable() -> None:
    a = sections.span_id("0000000000-25-000001", "10-K Item 7", "text")
    assert a == sections.span_id("0000000000-25-000001", "10-K Item 7", "text")
    assert a.startswith("sp_") and len(a) == 19
