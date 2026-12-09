# Verification log

Facts the build depends on, checked against reality, and every place where the build spec
and reality disagreed. Where they disagreed, the build follows reality and says so here.

## Access

| Fact | Finding | Source | Effect |
|---|---|---|---|
| data.sec.gov accepts a declared tool User-Agent with no personal contact | Observed 2026-12-08: submissions, companyfacts, and frames requests returned 200 with `two-bars/0.1 (open-source research prototype)` | https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data | Snapshot facts, events, SIC codes, and the lookalike screen are built |
| www.sec.gov Archives (filing documents) refuses that User-Agent | Observed 2026-12-08: one request returned HTTP 403. The SEC's guidance asks for a User-Agent that includes a company name and contact details | same page | No filing text is fetched unless the operator sets `SEC_USER_AGENT` to their own name and contact. The build never retries with another User-Agent |
| www.sec.gov Archives serves a User-Agent with a name and contact | Observed 2026-12-09: all 16 target documents returned 200 to the User-Agent the operator supplied in the environment for that run | same page | `data/public/documents.csv` lists the 16 documents with status `fetched`; `spans.parquet` holds 291 spans of at most 40 words from 14 of them (see Data behavior for the other two). The User-Agent is not written to the committed data, the manifest, or the response cache |
| Wikidata's SPARQL endpoint refuses a User-Agent without contact information | Observed 2026-12-08: HTTP 403 with a pointer to the robot policy. Observed 2026-12-09: the endpoint answered the officer query for the operator's User-Agent with a contact, supplied the same way and not stored | https://w.wiki/4wJS (Wikimedia User-Agent policy: https://foundation.wikimedia.org/wiki/Policy:Wikimedia_Foundation_User-Agent_Policy) | No request is sent unless `WIKIDATA_USER_AGENT` is set. `officers.parquet` holds 68 CEO statements for 19 of the 30 companies matched by CIK (`company_qids.csv`), 7 of the 8 targets. Template briefs write no person sentences; the person check runs on the departed-executive mutation, now measured, and on LLM briefs |
| Wikidata property ids | P5531 is "Central Index Key"; P169 is "chief executive officer"; P580 and P582 are start and end time | https://www.wikidata.org/wiki/Property:P5531, https://www.wikidata.org/wiki/Property:P169 | Used in the officer query |

## Data behavior

| Fact | Finding | Source | Effect |
|---|---|---|---|
| The XBRL frames API is not as-of | Frames return, per filer, the most recently filed fact that fits the calendar period, so a later restatement can appear | https://www.sec.gov/search-filings/edgar-application-programming-interfaces | Frames are used only to screen lookalike candidates. Every value a check or anchor compares against comes from companyfacts as of the snapshot |
| Fetched lookalikes need their own filing dates | Lookalikes outside the 30-company core had no filings rows, so a target's 10-K or 10-Q filing-date anchor could never collide with one of theirs | `data/public/peer_filings.parquet` | The rebuild writes each fetched lookalike's 10-K, 10-Q, and 8-K filings known at the snapshot (from January 2022, as the core table); anchor profiles use them |
| A frames value can carry a filer's tagging error | One small filer's CY2024 frames revenue was 54,014,000,000 USD while its companyfacts annual revenue known at the snapshot was 54,014,000 USD (1,000 times smaller) | `data/public/lookalike_walk.csv` (rows with `eligible = False`) | A lookalike now counts only if its own as-of revenue is inside the band. This also drops filers with no us-gaap revenue known at the snapshot (an IFRS filer, a registrant that filed later) |
| Facts filed after the snapshot exist in the core data | The core data includes filings through 2026 (for example a 10-K for fiscal 2025 filed in January 2026) | `data/core/xbrl_facts.parquet` | The as-of store hides them; the canary test plants more and proves none reaches a brief |
| Discrete fourth quarters are not tagged | 10-Q filings tag quarters 1 to 3; the fourth quarter appears only inside the annual figure | companyfacts | A company whose fiscal year just ended has its newest discrete quarter older than the 135-day SLA; templates skip it, and the checks would mark it stale |
| Not every filing heads its sections "Item N" | Emerson's 10-Q (0000032604-25-000076) heads its MD&A without "Item 2"; its only Item 2 heading is Part II's. Honeywell's 10-K (0000773840-25-000010) has Item headings only in its table of contents. Intel's 10-K (0000050863-25-000009) maps its Items in a cross-reference index | the documents on www.sec.gov; `data/public/documents.csv` | Emerson's 10-Q has no spans, and `documents.csv` notes "10-Q Part I Item 2 heading not found". Honeywell's 10-K has no spans: its table-of-contents sections hold no sentence of 8 to 40 words. Intel's 10-K has 2 spans, both index rows (section names and page numbers), and none for Item 1A. The spans stay as extracted; none is edited |
| Wikidata CEO records are incomplete | As retrieved on 2026-12-09, among the eight targets: Emerson has no CEO statement; eight of Intel's nine statements ended before the snapshot and the ninth has no start or end date; Caterpillar has two statements with no end date (start 2017 and 2025, year precision) | `data/public/officers.parquet` | Person checks follow the record as fetched: no Intel name verifies as current, and both Caterpillar names do. The departed-executive mutation uses the statements that ended by the snapshot (Honeywell, Intel, 3M) |
| Filing spans keep the filer's own characters | Five spans carry an em or en dash as the filing prints it | `data/public/spans.parquet` | The spans stay byte for byte as extracted. The dash rule in `tests/test_text_hygiene.py` exempts only that text column; quote matching unifies dash variants, so a quote typed with a hyphen still matches |

## Model API (checked against the installed SDK, anthropic 2.18.0)

| Fact | Finding | Source | Effect |
|---|---|---|---|
| Structured output parameter | `messages.create` takes `output_config` with `format` (type `json_schema`) and `effort` (`low` to `max`) | package source `anthropic/types/output_config_param.py`; https://platform.claude.com/docs/en/build-with-claude/structured-outputs | The Anthropic adapter sends both; tests check the request body |
| Refusals | A declined request ends with `stop_reason` `refusal` and `stop_details.category` | package source `anthropic/types/refusal_stop_details.py` | The adapter raises with the category; nothing is cached for it |
| Server-side fallback | `fallbacks="default"` on the beta messages endpoint with the `server-side-fallback-2026-07-01` beta retries on a substitute model when the requested one declines | package source `anthropic/resources/beta/messages/messages.py`; https://platform.claude.com/docs/en/build-with-claude/refusals-and-fallback#server-side-fallback | Off by default (it would change the model under test); `TWOBARS_FALLBACKS=default` turns it on, and the cache records the served model |
| HTTP client | SDK 2.x runs on `httpx2` (BSD-3-Clause) and rejects an `httpx` client | package source `anthropic/_base_client.py` | Tests inject an `httpx2.MockTransport`; the OpenAI-compatible adapter uses `httpx` |
| Default model | `claude-opus-5-5`: thinking cannot be disabled; effort defaults to `medium` | https://platform.claude.com/docs/en/about-claude/models/overview | The default model id is configurable with `TWOBARS_MODEL` |

## judgeaudit port

| Fact | Finding | Source | Effect |
|---|---|---|---|
| The Python port reproduces judgeaudit | On the 40-item SYNTHETIC fixture, kappa (0.75), leniency, and verbosity, with their 2000-resample intervals, equal the binary's JSON output to the last bit | `judgeaudit agreement` and `judgeaudit bias` at commit 2af819bde909, run 2026-12-08 | judgeaudit is not public yet. Golden values live in `tests/test_stats.py` and run in CI; `tests/test_stats_judgeaudit.py` reruns the binary when present (skipped in CI) |
| judgeaudit reads extra CSV columns | Adding `is_synthetic` to the ratings file leaves every output unchanged | same run | The committed fixture carries the SYNTHETIC column |

## Spec versus build

| Spec says | Build does | Why |
|---|---|---|
| Snapshot includes the latest 10-K Items 1, 1A, 7 and 10-Q MD&A | Fetched 2026-12-09: 291 spans of at most 40 words from 14 of the 16 documents; Emerson's 10-Q and Honeywell's 10-K gave none, and Intel's 10-K gave index rows (Data behavior). Template briefs do not quote them; they back the quote check, anchors, and the LLM fact sheet. `tests/test_snapshot_documents.py` runs `make snapshot` then the results step end to end against recorded SYNTHETIC documents, with a transport that refuses a User-Agent without a contact as www.sec.gov does, and checks that the pending path still reads "pending" | www.sec.gov requires a contact User-Agent (above), which the operator supplies for the run and the build never stores. The one documented path is `SEC_USER_AGENT='Your Name you@example.org' make snapshot && make results` |
| Wikidata officeholder records (optional) | Fetched 2026-12-09: 68 CEO statements. The person check and the departed-executive mutation run on them; FIXTURE records still test the cases the data lacks | Wikimedia requires a contact User-Agent (above) |
| A brief of 12 to 15 sentences | Template briefs have 10 to 16 | A template writes one sentence per fact it has for the company, so the count varies with the record; padding or dropping facts to hit a range would change what the checks test |
| 8 public companies in two sectors | Semiconductors (ADI, AMD, INTC, MU) and industrial machinery (CAT, EMR, HON, MMM), by the written rule in `twobars/snapshot/universe.py` | The rule requires five of six attributes per member, not six: with six, only one sector qualifies |
| Lookalikes from SIC (submissions JSON) and revenue (companyfacts) | SIC from submissions; candidates screened by the frames API and accepted only on companyfacts revenue as of the snapshot | Fetching companyfacts for every filer in a revenue band is thousands of requests; the frames screen is one request per concept |
| EDGAR at most 10 requests per second | At most 2 per second | Project rule; politer than the SEC's ceiling |
| rapidfuzz in the stack | Not used | The quote check is an exact substring match after normalization. Fuzzy matching would let a paraphrase pass as a quote |
| judgeaudit computes agreement and bias | A Python port of its kappa, bootstrap, leniency, verbosity, and interval rule, with attribution; an optional test compares it with the judgeaudit binary when it is on PATH | judgeaudit is a separate repository; the port keeps two-bars self-contained. The spec allows vendoring with attribution |
| Generate and cache 48 briefs with an LLM | The client, prompts, schema, masking, both contamination probes (after-the-snapshot and identification), and cache exist; three deterministic templates mirror the three variants (ILLUSTRATIVE) | No model credit in this build; LLM results read "pending run" |
| The quadrant uses Bar 2 labels or accepted judges | The quadrant is drawn on template briefs, with criteria 2 to 6 known by construction from the template's own fields and criterion 1 measured; LLM briefs stay pending | No labels and no judge run yet. Construction values are labeled as such and never enter judge acceptance |
| Label 48 briefs and 50 claims | Empty templates, PENDING HUMAN LABELS | Labels need a person, and the LLM briefs they label need a run |
| A judge acceptance table with kappa | Every judged criterion is PENDING_LABELS in `exports/accepted_judges.json` | No labels and no judge run yet |
| GitHub Pages and a 90-second recording | Static pages under `site/` that open from disk | Out of scope for this build |

## HTML parser license

Beautiful Soup 4 (package `beautifulsoup4` 4.15.0) declares the MIT License in its package
metadata, and its selector dependency soupsieve declares MIT. The parser backend is Python's
built-in `html.parser`. No lxml.
