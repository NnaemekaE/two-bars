"""Chief executive officer records from Wikidata (CC0), for person claims.

One SPARQL query covers every snapshot company and lookalike. It matches items by the SEC
Central Index Key property (P5531) and reads "chief executive officer" (P169) statements with
their start (P580) and end (P582) qualifiers and the precision of each date.

Access: Wikimedia's robot policy (https://w.wiki/4wJS) refuses a User-Agent without contact
information (HTTP 403, observed 2026-12-08). The build sends no Wikidata request unless
WIKIDATA_USER_AGENT is set to a value with the operator's own contact. Without it the officer
table is empty, person claims are not generated, and the departed-executive mutation is
reported as pending.

Limits, stated wherever these records are used:
- Wikidata statements carry no publication time, so a record is not as-of safe
  (`as_of_safe = false`). An edit made after the snapshot can change what a check sees.
- Coverage is uneven: a company can lack its current CEO or carry an interim CEO without
  dates. The person check reports "no record" rather than guess.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path

import httpx
import pandas as pd

from twobars.config import APP_NAME, CACHE

ENDPOINT = "https://query.wikidata.org/sparql"
CIK_PROPERTY = "P5531"
CEO_PROPERTY = "P169"
PRECISION = {9: "year", 10: "month", 11: "day"}

QUERY = """
SELECT ?item ?itemLabel ?cik ?ceo ?ceoLabel ?rank ?start ?startPrecision ?end ?endPrecision WHERE {
  VALUES ?cik { %s }
  ?item wdt:P5531 ?cik .
  OPTIONAL {
    ?item p:P169 ?st . ?st ps:P169 ?ceo ; wikibase:rank ?rank .
    OPTIONAL { ?st pqv:P580 ?sv . ?sv wikibase:timeValue ?start ;
                                     wikibase:timePrecision ?startPrecision . }
    OPTIONAL { ?st pqv:P582 ?ev . ?ev wikibase:timeValue ?end ;
                                     wikibase:timePrecision ?endPrecision . }
  }
  SERVICE wikibase:label { bd:serviceParam wikibase:language "en". }
}
"""


PENDING_UA = (
    "pending: WIKIDATA_USER_AGENT is not set. Wikimedia's robot policy refuses a User-Agent "
    "without contact information (HTTP 403); set WIKIDATA_USER_AGENT to "
    f"'{APP_NAME}/0.1 (<your contact>)' and run `make snapshot`."
)
COLUMNS = [
    "entity_id",
    "company_qid",
    "role",
    "person_qid",
    "person",
    "start",
    "start_precision",
    "end",
    "end_precision",
    "source_url",
    "retrieved_at",
    "as_of_safe",
]


def user_agent() -> str | None:
    """The operator's declared User-Agent, or None (no request is sent without one)."""
    return os.environ.get("WIKIDATA_USER_AGENT", "").strip() or None


def build_query(ciks: list[str]) -> str:
    values = " ".join(f'"{c.zfill(10)}"' for c in sorted(set(ciks)))
    return QUERY % values


def fetch(query: str, cache_dir: Path = CACHE / "wikidata", offline: bool = False) -> dict | None:
    """SPARQL JSON (cached), or None when no User-Agent is declared."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha256(query.encode("utf-8")).hexdigest()[:24]
    path = cache_dir / f"sparql_{key}.json"
    if path.exists():
        return json.loads(path.read_text("utf-8"))
    if offline:
        raise RuntimeError(f"offline and not cached: Wikidata query {key}")
    ua = user_agent()
    if ua is None:
        return None
    resp = httpx.get(
        ENDPOINT,
        params={"query": query},
        headers={"User-Agent": ua, "Accept": "application/sparql-results+json"},
        timeout=60.0,
    )
    resp.raise_for_status()
    body = resp.json()
    body["_retrieved_at"] = pd.Timestamp.now(tz="UTC").isoformat()
    path.write_text(json.dumps(body), "utf-8")
    time.sleep(1.0)
    return body


def _qid(uri: str) -> str:
    return uri.rsplit("/", 1)[-1]


def officers_frame(body: dict | None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(company QIDs, CEO statements) from a SPARQL JSON result; empty tables for None."""
    if body is None:
        return (
            pd.DataFrame(columns=["entity_id", "qid", "label"]),
            pd.DataFrame(columns=COLUMNS),
        )
    retrieved = pd.Timestamp(body.get("_retrieved_at"))
    companies, ceos = {}, []
    for b in body["results"]["bindings"]:
        v = {k: x["value"] for k, x in b.items()}
        cik = v["cik"].zfill(10)
        companies[(cik, _qid(v["item"]))] = v.get("itemLabel", "")
        if "ceo" not in v or v.get("rank", "").endswith("DeprecatedRank"):
            continue
        ceos.append(
            {
                "entity_id": f"cik:{cik}",
                "company_qid": _qid(v["item"]),
                "role": "chief executive officer",
                "person_qid": _qid(v["ceo"]),
                "person": v.get("ceoLabel", ""),
                "start": v.get("start", "")[:10] or None,
                "start_precision": PRECISION.get(int(v["startPrecision"]))
                if "startPrecision" in v
                else None,
                "end": v.get("end", "")[:10] or None,
                "end_precision": PRECISION.get(int(v["endPrecision"]))
                if "endPrecision" in v
                else None,
                "source_url": f"https://www.wikidata.org/wiki/{_qid(v['item'])}#{CEO_PROPERTY}",
                "retrieved_at": retrieved,
                "as_of_safe": False,
            }
        )
    comp = pd.DataFrame(
        [{"entity_id": f"cik:{c}", "qid": q, "label": lab} for (c, q), lab in companies.items()]
    )
    officers = pd.DataFrame(ceos, columns=COLUMNS)
    if not officers.empty:
        officers = officers.drop_duplicates(
            ["entity_id", "person_qid", "start", "end"]
        ).sort_values(["entity_id", "start", "person"], na_position="first")
        officers = officers.reset_index(drop=True)
    if not comp.empty:
        comp = comp.sort_values(["entity_id", "qid"]).reset_index(drop=True)
    return comp, officers
