"""Repository-wide text rules: no em or en dashes in any text file or Parquet string, except
in a column that holds verbatim source text."""

from __future__ import annotations

import pandas as pd

from repo_files import REPO, parquet_files, text_files

DASHES = ("\u2014", "\u2013")  # em dash, en dash (written as escapes)
# The one exemption. A filing span is a verbatim quote of an SEC 10-K or 10-Q and must stay
# byte for byte as the filer wrote it: the quote check matches model quotes against it, and a
# reader compares it with the document on sec.gov. Its dashes are the filer's, not ours, so
# only this column may hold them. Every other string column (in spans.parquet too: section
# labels, ids, links) and every text file keeps the rule. No other committed column holds
# verbatim passages; names from SEC and Wikidata stay under the rule.
VERBATIM_COLUMNS = {"data/public/spans.parquet:text"}


def _parquet_strings() -> list[tuple[str, str]]:
    out = []
    for p in parquet_files():
        df = pd.read_parquet(p)
        for col in df.columns:
            if df[col].dtype == object or str(df[col].dtype) in ("str", "string"):
                for v in df[col].dropna().astype(str).unique():
                    out.append((f"{p.relative_to(REPO).as_posix()}:{col}", v))
    return out


def test_files_are_listed() -> None:
    names = {p.relative_to(REPO).as_posix() for p, _ in text_files()}
    assert "README.md" in names and "pyproject.toml" in names


def test_no_em_or_en_dashes() -> None:
    bad = []
    for path, text in text_files():
        for lineno, line in enumerate(text.splitlines(), 1):
            if any(d in line for d in DASHES):
                bad.append(f"{path.relative_to(REPO)}:{lineno}")
    assert not bad, f"U+2014 or U+2013 found in: {bad[:20]}"


def test_no_dashes_in_committed_parquet_strings() -> None:
    bad = [
        where
        for where, v in _parquet_strings()
        if where not in VERBATIM_COLUMNS and any(d in v for d in DASHES)
    ]
    assert not bad, f"U+2014 or U+2013 found in: {sorted(set(bad))[:20]}"


def test_the_verbatim_exemption_names_a_real_column() -> None:
    """The exemption cannot drift: it names an existing column of a tracked Parquet file."""
    tracked = {p.relative_to(REPO).as_posix(): p for p in parquet_files()}
    for entry in VERBATIM_COLUMNS:
        path, col = entry.split(":")
        assert path in tracked, entry
        assert col in pd.read_parquet(tracked[path]).columns, entry
