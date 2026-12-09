"""The README results block equals RESULTS.md, and both equal a fresh offline recompute."""

from __future__ import annotations

import json
import re

import jsonschema

from twobars import results
from twobars.bar2 import acceptance
from twobars.pipeline import run

from repo_files import REPO


def _committed() -> tuple[str, str]:
    return (REPO / "README.md").read_text("utf-8"), (REPO / "RESULTS.md").read_text("utf-8")


def test_readme_block_is_byte_identical_to_results() -> None:
    readme, res = _committed()
    a, b = results.extract(readme), results.extract(res)
    assert a is not None and b is not None, "results markers missing"
    assert a == b


def test_results_header_records_provenance() -> None:
    _, res = _committed()
    head = res.split(results.START)[0]
    assert re.search(r"git SHA .*`[0-9a-f]{40}(-dirty)?`", head)
    assert results.recorded_digest(head) is not None
    assert "- seed: 20251231 " in head and "bootstrap seed: 1 " in head
    assert re.search(r"generated \(UTC\): \d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", head)
    assert "make results" in head
    assert "python 3.12" in head and "asofkit 0.1.0" in head
    assert "model ids:" in head


def test_inputs_digest_matches_the_committed_results() -> None:
    """Any change to code, data, labels, or the lock needs a fresh `make results`."""
    _, res = _committed()
    assert results.recorded_digest(res) == results.inputs_digest(REPO), (
        "inputs changed since RESULTS.md was written: run `make results`"
    )


def test_inputs_cover_code_data_and_lock_but_not_outputs() -> None:
    names = results.input_files(REPO)
    assert "uv.lock" in names and "twobars/results.py" in names
    assert any(n.startswith("data/core/") for n in names)
    assert any(n.startswith("vendor/asofkit/src/") for n in names)
    for out in ("RESULTS.md", "README.md", "site/index.html", "exports/accepted_judges.json"):
        assert out not in names
    assert not any(n.endswith(".pyc") or "__pycache__" in n for n in names)


def test_digest_changes_when_an_input_changes(tmp_path) -> None:
    (tmp_path / "twobars").mkdir()
    (tmp_path / "twobars" / "a.py").write_text("x = 1\n")
    (tmp_path / "README.md").write_text("output\n")
    a = results.inputs_digest(tmp_path)
    (tmp_path / "README.md").write_text("another output\n")
    assert results.inputs_digest(tmp_path) == a
    (tmp_path / "twobars" / "a.py").write_text("x = 2\n")
    assert results.inputs_digest(tmp_path) != a


def test_block_recomputes_from_committed_data() -> None:
    r = run()
    _, res = _committed()
    assert results.results_block(r) == results.extract(res)
    # The export is part of the same run.
    committed = json.loads((REPO / "exports" / acceptance.EXPORT_FILE).read_text("utf-8"))
    assert committed == {"criteria": [a.export() for a in r.acceptance]}


def test_export_matches_schema() -> None:
    schema = json.loads((REPO / "schemas" / "accepted_judges.schema.json").read_text("utf-8"))
    data = json.loads((REPO / "exports" / acceptance.EXPORT_FILE).read_text("utf-8"))
    jsonschema.validate(data, schema)


def test_no_numbers_outside_the_block_in_readme() -> None:
    readme, _ = _committed()
    outside = re.sub(
        re.escape(results.START) + r".*?" + re.escape(results.END), "", readme, flags=re.S
    )
    # Measured percentages and recall figures appear only inside the block.
    assert not re.search(r"\b\d+\.\d+%|\brecall of\b|\bkappa (?:was|is|of) \d", outside)
