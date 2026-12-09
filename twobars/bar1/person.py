"""Person claims ("<name> is chief executive officer"), checked against Wikidata records.

Verified when exactly the named person holds a CEO statement that started on or before the
snapshot and had not ended by it. A statement that ended on or before the snapshot fails
("departed"). No matching statement fails ("no record"). Wikidata statements carry no
publication time, so these records are not as-of safe; the page says so.
"""

from __future__ import annotations

import pandas as pd

from twobars.bar1.normalize import normalize
from twobars.bar1.result import Check, Evidence
from twobars.snapshot.load import CompanySnapshot


def _date(x: object) -> pd.Timestamp | None:
    if x is None or (isinstance(x, float) and pd.isna(x)) or x == "":
        return None
    return pd.Timestamp(str(x)[:10], tz="UTC")


def check_person(
    company: CompanySnapshot, name: str, at: pd.Timestamp
) -> tuple[list[Check], list[Evidence]]:
    o = company.officers
    if o.empty:
        return [Check("person", False, "no officer record for this company")], []
    rows = o[o["person"].map(normalize) == normalize(name)]
    if rows.empty:
        return [Check("person", False, f"no CEO record for {name}")], []
    evidence = []
    rows = rows.sort_values(
        ["start", "end", "person"], ascending=[False, False, True], na_position="last",
        kind="stable",
    )  # fmt: skip
    for _, r in rows.iterrows():
        start, end = _date(r["start"]), _date(r["end"])
        text = (
            f"{r['person']}: chief executive officer, start {r['start'] or 'not recorded'}, "
            f"end {r['end'] or 'none recorded'} (Wikidata, not as-of safe)"
        )
        evidence.append(Evidence("Wikidata", text, r["person"], r["source_url"], None))
        if end is not None and end <= at:
            return [Check("person", False, f"departed: record ends {r['end']}")], evidence
        if start is not None and start <= at:
            return [Check("person", True, f"current at the snapshot (since {r['start']})")], (
                evidence
            )
    return [Check("person", False, "no dated record current at the snapshot")], evidence
