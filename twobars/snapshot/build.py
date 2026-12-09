"""`make snapshot`: fill the pending parts of two-bars' public data (network, cached, polite).

Two modes:
- Pinned (default, `make snapshot`): the committed targets, lookalikes, and peer data stay as
  they are. The run fetches only what is pending: the latest 10-K and 10-Q text for each
  target (documents.csv, spans.parquet) when SEC_USER_AGENT is set, and Wikidata CEO records
  (officers.parquet, company_qids.csv) when WIKIDATA_USER_AGENT is set and none are committed.
  This is the documented path: `SEC_USER_AGENT='Your Name you@example.org' make snapshot`
  then `make results`.
- Rebuild (`make snapshot REBUILD=1`): also re-derives targets and lookalikes from the SEC
  frames API and companyfacts. The frames screen reflects SEC data on the day it runs, so a
  rebuild can choose different lookalikes than the committed build.

Files:
- targets.csv: the eight snapshot companies and the rule that chose them.
- lookalikes.csv, lookalike_walk.csv: four lookalikes per target; every same-sector candidate
  screened (same 2-digit SIC) with why it was skipped, and a count of the candidates in the
  revenue band from other sectors, which are not named.
- peer_facts.parquet, peer_events.parquet, peer_entities.parquet, peer_filings.parquet: SEC
  data for lookalikes outside the core universe (data.sec.gov only; same asofkit parsers;
  rows known after the snapshot are dropped).
- officers.parquet, company_qids.csv: Wikidata CEO records (CC0). Wikimedia refuses a
  User-Agent without a contact; without WIKIDATA_USER_AGENT no request is sent.
- documents.csv, spans.parquet: the latest 10-K and 10-Q as of the snapshot, located by Item
  headings and kept as short spans. Filing documents live on www.sec.gov, which refuses a
  User-Agent without a contact (HTTP 403). Without SEC_USER_AGENT no request is sent and every
  document row says "pending" and why.
- MANIFEST.json: sha256 and row counts.

Requests: SEC at most 2 per second (asofkit's limiter), every response cached under cache/.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
from pathlib import Path

import pandas as pd

from asofkit import CompanyRecord, EdgarClient, SecAccessError, fetch_company
from asofkit.edgar import OfflineCacheMiss, SecHttpError
from asofkit.schemas import to_arrow
from asofkit.store import write_parquet
from twobars import core
from twobars.config import APP_NAME, CACHE, PUBLIC, SNAPSHOT_AT
from twobars.core import sha256_file
from twobars.snapshot import lookalikes as lk
from twobars.snapshot import officers as off
from twobars.snapshot.sections import span_id, spans_from_html
from twobars.snapshot.universe import is_excluded, select_targets, window_start

FILES = {
    "targets": "targets.csv",
    "lookalikes": "lookalikes.csv",
    "walk": "lookalike_walk.csv",
    "peer_facts": "peer_facts.parquet",
    "peer_events": "peer_events.parquet",
    "peer_entities": "peer_entities.parquet",
    "peer_filings": "peer_filings.parquet",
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
    "pending: SEC_USER_AGENT is not set. www.sec.gov serves filing documents only to a "
    "User-Agent that names a person and a contact (HTTP 403 otherwise). Run "
    "SEC_USER_AGENT='Your Name you@example.org' make snapshot && make results."
)
REFUSED = (
    "pending: www.sec.gov refused the User-Agent (HTTP {status}). SEC_USER_AGENT must name a "
    "person and a contact, for example 'Your Name you@example.org'."
)
# Form types kept for peer filings: the forms the core filings table carries.
PEER_FORMS = ("10-K", "10-K/A", "10-Q", "10-Q/A", "8-K", "8-K/A")
PEER_FILINGS_SINCE = dt.date(2022, 1, 1)  # the core filings table starts in January 2022
PINNED = ("targets", "lookalikes", "walk", "peer_facts", "peer_events", "peer_entities",
          "peer_filings")  # fmt: skip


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
                    refused = REFUSED.format(status=exc.status)
                except SecHttpError as exc:
                    rec["note"] = f"pending: HTTP {exc.status} for this document"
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


def walk_rows(target: str, target_sic: str, walked: list) -> list[dict]:
    """Every same-sector candidate (same 2-digit SIC) by name, with why it was skipped; the
    candidates from other sectors are counted in one row and not named."""
    rows, other = [], 0
    for c in walked:
        level = lk.sic_level(c.sic, target_sic)
        if level < 2:
            other += 1
            continue
        rows.append(
            {
                "target_ticker": target,
                "cik": c.cik,
                "name": c.name,
                "sic": c.sic,
                "frame_revenue_cy2024": c.revenue,
                "frame_revenue_ratio": round(c.ratio, 4),
                "sic_match_level": level,
                "asof_annual_revenue": c.asof_revenue,
                "eligible": c.eligible,
                "reason": c.reason,
            }
        )
    rows.append(
        {
            "target_ticker": target,
            "cik": "",
            "name": "",
            "sic": "",
            "frame_revenue_cy2024": None,
            "frame_revenue_ratio": None,
            "sic_match_level": 0,
            "asof_annual_revenue": None,
            "eligible": False,
            "reason": f"{other} candidates in the revenue band with a different 2-digit SIC "
            "(other sectors; not named)",
        }
    )
    return rows


def peer_filings_frame(rec: CompanyRecord) -> pd.DataFrame:
    f = rec.filings
    keep = (
        f["form"].isin(PEER_FORMS)
        & (f["known_at"] <= SNAPSHOT_AT)
        & (pd.to_datetime(f["filing_date"]).dt.date >= PEER_FILINGS_SINCE)
    )
    return f[keep]


def rebuild_lookalikes(client: EdgarClient, targets: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """Targets' lookalikes from the frames screen, and SEC data for those outside the core."""
    core_facts, core_ent = core.facts(), core.entities()
    core_ciks = set(core.universe()["cik"])
    frame = lk.frame_revenue(client)
    sic = lk.SicLookup(client, core_ent)
    records: dict[str, CompanyRecord] = {}

    def asof_revenue(cik: str) -> float | None:
        if cik in core_ciks:
            return lk.latest_annual_revenue(core_facts, f"cik:{cik}")
        if cik not in records:
            records[cik] = fetch_company(client, cik)
        return lk.latest_annual_revenue(records[cik].facts, f"cik:{cik}")

    rows, walk = [], []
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
        walk += walk_rows(t.ticker, str(t.sic), walked)
    looks = pd.DataFrame(rows)
    bad = [n for n in looks["lookalike_name"] if is_excluded(n)]
    if bad:
        raise SystemExit(f"excluded companies chosen as lookalikes: {len(bad)}")

    fetched = sorted(set(looks.loc[looks["source"] == "fetched", "lookalike_cik"]))
    pf, pe, pn, pfl = [], [], [], []
    for cik in fetched:
        rec = records[cik] if cik in records else fetch_company(client, cik)
        pf.append(rec.facts[rec.facts["known_at"] <= SNAPSHOT_AT])
        ev = rec.events
        pe.append(ev[(ev["known_at"] > window_start()) & (ev["known_at"] <= SNAPSHOT_AT)])
        pn.append(pd.DataFrame([rec.entity]))
        pfl.append(peer_filings_frame(rec))
    filings_cols = list(core.filings().columns)
    return {
        "lookalikes": looks,
        "walk": pd.DataFrame(walk),
        "peer_facts": pd.concat(pf, ignore_index=True) if pf else pd.DataFrame(),
        "peer_events": pd.concat(pe, ignore_index=True) if pe else pd.DataFrame(),
        "peer_entities": pd.concat(pn, ignore_index=True) if pn else pd.DataFrame(),
        "peer_filings": (
            pd.concat(pfl, ignore_index=True)[filings_cols]
            if pfl
            else pd.DataFrame(columns=filings_cols)
        ).sort_values(["entity_id", "known_at", "accession"], kind="stable"),
        "_submissions_for_sic": pd.DataFrame({"n": [len(sic.fetched)]}),
    }


def _officers(out: Path, targets: pd.DataFrame, looks: pd.DataFrame, rebuild: bool):
    """(qids, officers, body): committed records are kept unless rebuilding or empty."""
    have = out / FILES["officers"]
    if not rebuild and have.exists() and len(pd.read_parquet(have)) > 0:
        return None, None, None
    all_ciks = sorted(set(targets["cik"]) | set(looks["lookalike_cik"]))
    body = off.fetch(off.build_query(all_ciks))
    qids, officers = off.officers_frame(body)
    return qids, officers, body


def build(
    refresh: bool = False,
    out: Path = PUBLIC,
    rebuild: bool = False,
    client: EdgarClient | None = None,
) -> dict:
    """Fill the pending parts of the snapshot (pinned), or rebuild it (rebuild=True)."""
    out.mkdir(parents=True, exist_ok=True)
    client = client or EdgarClient(app_name=APP_NAME, cache_dir=CACHE / "sec", refresh=refresh)
    old_manifest_path = out / "MANIFEST.json"
    old = json.loads(old_manifest_path.read_text("utf-8")) if old_manifest_path.exists() else {}
    if rebuild:
        targets = select_targets()
        derived = rebuild_lookalikes(client, targets)
        looks = derived["lookalikes"]
        targets.to_csv(out / FILES["targets"], index=False)
        looks.to_csv(out / FILES["lookalikes"], index=False)
        derived["walk"].to_csv(out / FILES["walk"], index=False)
        for name in ("peer_facts", "peer_events", "peer_entities"):
            write_parquet(to_arrow(name.removeprefix("peer_"), derived[name]), out / FILES[name])
        derived["peer_filings"].to_parquet(
            out / FILES["peer_filings"], index=False, compression="zstd"
        )
    else:
        missing = [FILES[k] for k in PINNED if not (out / FILES[k]).exists()]
        if missing:
            raise SystemExit(
                f"no committed snapshot to fill ({', '.join(missing)} missing); run "
                "`make snapshot REBUILD=1` to build one"
            )
        targets = pd.read_csv(out / FILES["targets"], dtype=str, keep_default_na=False)
        looks = pd.read_csv(out / FILES["lookalikes"], dtype=str, keep_default_na=False)

    qids, officers, body = _officers(out, targets, looks, rebuild)
    if officers is not None:
        officers.to_parquet(out / FILES["officers"], index=False, compression="zstd")
        qids.to_csv(out / FILES["qids"], index=False)

    # Filing spans (needs SEC_USER_AGENT for www.sec.gov).
    documents, spans = build_documents(client, targets, core.filings())
    documents.to_csv(out / FILES["documents"], index=False)
    spans.to_parquet(out / FILES["spans"], index=False, compression="zstd")

    now = dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    manifest = dict(old)
    manifest.update(
        {
            "generated_by": "make snapshot (python -m twobars.snapshot.build)",
            "snapshot_at": SNAPSHOT_AT.isoformat(),
            "event_window": [window_start().isoformat(), SNAPSHOT_AT.isoformat()],
            "last_run": "rebuild" if rebuild else "pinned",
            "last_run_utc": now,
            "sec_requests_last_run": client.network_requests,
            "documents_status": sorted(set(documents["status"])),
            "documents_note": sorted(set(documents["note"].fillna(""))),
            "sources": {
                "frames": [lk.frames_url(c) for c in lk.FRAME_CONCEPTS],
                "submissions": "https://data.sec.gov/submissions/CIK##########.json",
                "companyfacts": "https://data.sec.gov/api/xbrl/companyfacts/CIK##########.json",
                "documents": "https://www.sec.gov/Archives/edgar/data/<cik>/<accession>/<document>",
                "wikidata": off.ENDPOINT,
            },
            "files": {},
        }
    )
    manifest.pop("sec_requests_this_run", None)
    if rebuild:
        manifest["built_utc"] = now
        manifest["submissions_fetched_for_sic"] = int(derived["_submissions_for_sic"]["n"][0])
    if officers is not None:
        manifest["officers_status"] = "fetched" if body is not None else "pending"
        manifest["officers_note"] = "" if body is not None else off.PENDING_UA
        manifest["wikidata_retrieved_at"] = body.get("_retrieved_at") if body else None
    for name in FILES.values():
        p = out / name
        n = len(pd.read_parquet(p)) if name.endswith(".parquet") else len(pd.read_csv(p))
        manifest["files"][name] = {"rows": n, "sha256": sha256_file(p)}
    (out / "MANIFEST.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    return manifest


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--refresh", action="store_true", help="refetch instead of using the cache")
    ap.add_argument("--rebuild", action="store_true", help="also re-derive targets and lookalikes")
    args = ap.parse_args()
    try:
        m = build(refresh=args.refresh, rebuild=args.rebuild)
    except OfflineCacheMiss as exc:
        print(
            f"make snapshot: {exc}. This step needs network access: unset ASOFKIT_OFFLINE "
            "(the raw SEC cache under cache/sec is not committed).",
            file=sys.stderr,
        )
        return 2
    keys = ("last_run", "sec_requests_last_run", "documents_status", "documents_note")
    print(json.dumps({k: m.get(k) for k in keys}, indent=2))
    for name, meta in m["files"].items():
        print(f"{name}: {meta['rows']} rows")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
