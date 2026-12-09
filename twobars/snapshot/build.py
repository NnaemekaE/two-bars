"""`make snapshot`: build two-bars' derived public data (network, cached, polite).

Reads the committed core data (backcast at the asofkit tag) and adds:
- targets.csv: the eight snapshot companies and the rule that chose them.
- lookalikes.csv, lookalike_walk.csv: four lookalikes per target and every candidate screened.
- peer_facts.parquet, peer_events.parquet, peer_entities.parquet: SEC data for lookalikes
  outside the core universe (data.sec.gov only; same asofkit parsers; rows known after the
  snapshot are dropped).
- officers.parquet, company_qids.csv: Wikidata CEO records (CC0). Wikimedia refuses a
  User-Agent without a contact; set WIKIDATA_USER_AGENT to fetch them. Without it, no request
  is sent and both tables are empty.
- documents.csv, spans.parquet: the latest 10-K and 10-Q as of the snapshot, located by Item
  headings and kept as short spans. Filing documents live on www.sec.gov, which refuses a
  User-Agent without a contact; set SEC_USER_AGENT to your own name and contact to fetch them.
  Without it, no request is sent and every document row says "pending".
- MANIFEST.json: sha256 and row counts.

Requests: SEC at most 2 per second (asofkit's limiter), every response cached under cache/.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
from pathlib import Path

import pandas as pd

from asofkit import CompanyRecord, EdgarClient, SecAccessError, fetch_company
from asofkit.schemas import to_arrow
from asofkit.store import write_parquet
from twobars import core
from twobars.config import APP_NAME, CACHE, PUBLIC, SNAPSHOT_AT
from twobars.core import sha256_file
from twobars.snapshot import lookalikes as lk
from twobars.snapshot import officers as off
from twobars.snapshot.sections import span_id, spans_from_html
from twobars.snapshot.universe import select_targets, window_start

FILES = {
    "targets": "targets.csv",
    "lookalikes": "lookalikes.csv",
    "walk": "lookalike_walk.csv",
    "peer_facts": "peer_facts.parquet",
    "peer_events": "peer_events.parquet",
    "peer_entities": "peer_entities.parquet",
    "officers": "officers.parquet",
    "qids": "company_qids.csv",
    "documents": "documents.csv",
    "spans": "spans.parquet",
}
SPAN_COLUMNS = [
    "span_id",
    "entity_id",
    "accession",
    "form",
    "section",
    "sentence_index",
    "text",
    "words",
    "known_at",
    "retrieved_at",
    "source_url",
    "filing_index_url",
    "is_synthetic",
]
PENDING_UA = (
    "pending: SEC_USER_AGENT is not set. www.sec.gov refuses a User-Agent without a contact "
    "(HTTP 403); set SEC_USER_AGENT to your own name and contact and run `make snapshot`."
)


def doc_url(cik: str, accession: str, primary_document: str) -> str:
    return (
        f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/"
        f"{accession.replace('-', '')}/{primary_document}"
    )


def latest_filings(filings: pd.DataFrame, entity_id: str) -> list[pd.Series]:
    f = filings[(filings["entity_id"] == entity_id) & (filings["known_at"] <= SNAPSHOT_AT)]
    out = []
    for form in ("10-K", "10-Q"):
        g = f[f["form"] == form].sort_values(["known_at", "accession"], kind="stable")
        if not g.empty:
            out.append(g.iloc[-1])
    return out


def build_documents(
    client: EdgarClient, targets: pd.DataFrame, filings: pd.DataFrame
) -> tuple[pd.DataFrame, pd.DataFrame]:
    can_fetch = bool(os.environ.get("SEC_USER_AGENT", "").strip())
    docs, spans = [], []
    refused = ""
    for t in targets.itertuples():
        for row in latest_filings(filings, t.entity_id):
            url = doc_url(t.cik, row["accession"], row["primary_document"])
            rec = {
                "entity_id": t.entity_id,
                "ticker": t.ticker,
                "form": row["form"],
                "accession": row["accession"],
                "filing_date": row["filing_date"],
                "known_at": row["known_at"],
                "doc_url": url,
                "filing_index_url": row["source_url"],
                "status": "pending",
                "note": PENDING_UA,
                "sections_found": "",
                "spans": 0,
            }
            if can_fetch and not refused:
                try:
                    res = client.get(url)
                except SecAccessError as exc:
                    refused = f"www.sec.gov refused the User-Agent (HTTP {exc.status})"
                else:
                    found, notes = spans_from_html(res.body.decode("utf-8", "replace"), row["form"])
                    for section, items in found.items():
                        for idx, text in items:
                            spans.append(
                                {
                                    "span_id": span_id(row["accession"], section, text),
                                    "entity_id": t.entity_id,
                                    "accession": row["accession"],
                                    "form": row["form"],
                                    "section": section,
                                    "sentence_index": idx,
                                    "text": text,
                                    "words": len(text.split()),
                                    "known_at": row["known_at"],
                                    "retrieved_at": res.retrieved_at,
                                    "source_url": url,
                                    "filing_index_url": row["source_url"],
                                    "is_synthetic": False,
                                }
                            )
                    rec["status"] = "fetched"
                    rec["note"] = "; ".join(notes)
                    rec["sections_found"] = ", ".join(sorted(found))
                    rec["spans"] = sum(len(v) for v in found.values())
            if refused:
                rec["status"], rec["note"] = "pending", refused
            docs.append(rec)
    span_df = pd.DataFrame(spans, columns=SPAN_COLUMNS)
    span_df = span_df.astype({"sentence_index": "int64", "words": "int64", "is_synthetic": bool})
    for col in ("known_at", "retrieved_at"):
        span_df[col] = pd.to_datetime(span_df[col], utc=True).astype("datetime64[us, UTC]")
    return pd.DataFrame(docs), span_df


def build(refresh: bool = False, out: Path = PUBLIC) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    client = EdgarClient(app_name=APP_NAME, cache_dir=CACHE / "sec", refresh=refresh)
    targets = select_targets()
    core_facts, core_ent = core.facts(), core.entities()
    core_ciks = set(core.universe()["cik"])

    # Lookalikes.
    frame = lk.frame_revenue(client)
    sic = lk.SicLookup(client, core_ent)
    records: dict[str, CompanyRecord] = {}

    def asof_revenue(cik: str) -> float | None:
        if cik in core_ciks:
            return lk.latest_annual_revenue(core_facts, f"cik:{cik}")
        if cik not in records:
            records[cik] = fetch_company(client, cik)
        rec = records[cik]
        return lk.latest_annual_revenue(rec.facts, f"cik:{cik}")

    rows, walk_rows = [], []
    for t in targets.itertuples():
        rev = lk.latest_annual_revenue(core_facts, t.entity_id)
        assert rev is not None, t.ticker
        chosen, walked = lk.choose_lookalikes(
            t.cik, str(t.sic), rev, frame, sic, core_ciks, asof_revenue
        )
        if len(chosen) < 4:
            raise SystemExit(f"{t.ticker}: only {len(chosen)} lookalikes in the revenue band")
        for rank, (c, level) in enumerate(chosen, 1):
            rows.append(
                {
                    "target_entity_id": t.entity_id,
                    "target_ticker": t.ticker,
                    "target_sic": str(t.sic),
                    "target_revenue_asof": rev,
                    "rank": rank,
                    "lookalike_entity_id": f"cik:{c.cik}",
                    "lookalike_cik": c.cik,
                    "lookalike_name": c.name,
                    "lookalike_sic": c.sic,
                    "sic_match_level": level,
                    "frame_revenue_cy2024": c.revenue,
                    "frame_revenue_ratio": round(c.ratio, 4),
                    "asof_annual_revenue": c.asof_revenue,
                    "asof_revenue_ratio": round(c.asof_ratio or 0.0, 4),
                    "source": c.source,
                }
            )
        for c in walked:
            walk_rows.append(
                {
                    "target_ticker": t.ticker,
                    "cik": c.cik,
                    "name": c.name,
                    "sic": c.sic,
                    "frame_revenue_cy2024": c.revenue,
                    "frame_revenue_ratio": round(c.ratio, 4),
                    "sic_match_level": lk.sic_level(c.sic, str(t.sic)),
                    "asof_annual_revenue": c.asof_revenue,
                    "eligible": c.eligible,
                    "reason": c.reason,
                }
            )
    looks = pd.DataFrame(rows)
    walk = pd.DataFrame(walk_rows)

    # SEC data for lookalikes outside the core universe.
    fetched = sorted(set(looks.loc[looks["source"] == "fetched", "lookalike_cik"]))
    pf, pe, pn = [], [], []
    for cik in fetched:
        rec = records[cik] if cik in records else fetch_company(client, cik)
        pf.append(rec.facts[rec.facts["known_at"] <= SNAPSHOT_AT])
        ev = rec.events
        pe.append(ev[(ev["known_at"] > window_start()) & (ev["known_at"] <= SNAPSHOT_AT)])
        pn.append(pd.DataFrame([rec.entity]))
    peer_facts = pd.concat(pf, ignore_index=True) if pf else pd.DataFrame()
    peer_events = pd.concat(pe, ignore_index=True) if pe else pd.DataFrame()
    peer_entities = pd.concat(pn, ignore_index=True) if pn else pd.DataFrame()

    # Wikidata CEO records for targets and every lookalike.
    all_ciks = sorted(set(targets["cik"]) | set(looks["lookalike_cik"]))
    body = off.fetch(off.build_query(all_ciks))
    qids, officers = off.officers_frame(body)

    # Filing spans (needs SEC_USER_AGENT for www.sec.gov).
    documents, spans = build_documents(client, targets, core.filings())

    targets.to_csv(out / FILES["targets"], index=False)
    looks.to_csv(out / FILES["lookalikes"], index=False)
    walk.to_csv(out / FILES["walk"], index=False)
    write_parquet(to_arrow("facts", peer_facts), out / FILES["peer_facts"])
    write_parquet(to_arrow("events", peer_events), out / FILES["peer_events"])
    write_parquet(to_arrow("entities", peer_entities), out / FILES["peer_entities"])
    officers.to_parquet(out / FILES["officers"], index=False, compression="zstd")
    qids.to_csv(out / FILES["qids"], index=False)
    documents.to_csv(out / FILES["documents"], index=False)
    spans.to_parquet(out / FILES["spans"], index=False, compression="zstd")

    manifest = {
        "generated_by": "make snapshot (python -m twobars.snapshot.build)",
        "snapshot_at": SNAPSHOT_AT.isoformat(),
        "event_window": [window_start().isoformat(), SNAPSHOT_AT.isoformat()],
        "sec_requests_this_run": client.network_requests,
        "submissions_fetched_for_sic": len(sic.fetched),
        "documents_status": sorted(set(documents["status"])),
        "documents_note": sorted(set(documents["note"].fillna(""))),
        "sources": {
            "frames": [lk.frames_url(c) for c in lk.FRAME_CONCEPTS],
            "submissions": "https://data.sec.gov/submissions/CIK##########.json",
            "companyfacts": "https://data.sec.gov/api/xbrl/companyfacts/CIK##########.json",
            "documents": "https://www.sec.gov/Archives/edgar/data/<cik>/<accession>/<document>",
            "wikidata": off.ENDPOINT,
        },
        "officers_status": "fetched" if body is not None else "pending",
        "officers_note": "" if body is not None else off.PENDING_UA,
        "wikidata_retrieved_at": body.get("_retrieved_at") if body else None,
        "files": {},
    }
    for name in FILES.values():
        p = out / name
        n = len(pd.read_parquet(p)) if name.endswith(".parquet") else len(pd.read_csv(p))
        manifest["files"][name] = {"rows": n, "sha256": sha256_file(p)}
    manifest["built_utc"] = dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    (out / "MANIFEST.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    return manifest


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--refresh", action="store_true", help="refetch instead of using the cache")
    args = ap.parse_args()
    m = build(refresh=args.refresh)
    keys = ("sec_requests_this_run", "documents_status", "officers_status")
    print(json.dumps({k: m[k] for k in keys}, indent=2))
    for name, meta in m["files"].items():
        print(f"{name}: {meta['rows']} rows")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
