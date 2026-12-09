"""Repository-wide text rules: no em or en dashes in any text file or Parquet string."""

from __future__ import annotations

import pandas as pd

from repo_files import REPO, parquet_files, text_files

DASHES = ("\u2014", "\u2013")  # em dash, en dash (written as escapes)


def _parquet_strings() -> list[tuple[str, str]]:
    out = []
    for p in parquet_files():
        df = pd.read_parquet(p)
        for col in df.columns:
            if df[col].dtype == object or str(df[col].dtype) in ("str", "string"):
                for v in df[col].dropna().astype(str).unique():
                    out.append((f"{p.relative_to(REPO)}:{col}", v))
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
    bad = [where for where, v in _parquet_strings() if any(d in v for d in DASHES)]
    assert not bad, f"U+2014 or U+2013 found in: {sorted(set(bad))[:20]}"
