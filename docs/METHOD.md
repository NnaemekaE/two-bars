# Method

Every rule the numbers depend on, with its code location. ASSUMPTION marks a choice that
people who sell should correct. DRAFT v0.1 marks rubric thresholds.

## Assumptions and thresholds

| Item | Value | Where | Label |
|---|---|---|---|
| Snapshot instant | 2025-12-31T23:59:59Z, the end of the core data window | `twobars/config.py` | ASSUMPTION |
| Event window | the 365 days before the snapshot | `config.EVENT_WINDOW_DAYS` | ASSUMPTION |
| Target companies | 8: two sectors by the rule below | `twobars/snapshot/universe.py` | rule |
| Lookalikes | 4 per company, revenue within 3x, SIC exact then 3-digit then 2-digit | `twobars/snapshot/lookalikes.py` | ASSUMPTION |
| Fiscal year label | the calendar year in which the fiscal year ends | `twobars/periods.py` | ASSUMPTION |
| Display tolerance | half a unit of the last digit shown ($10.4 billion covers 10.35 to 10.45 billion) | `twobars/snapshot/xbrl.py`, `bar1/parse.py` | rule |
| Freshness SLA, annual | newest fiscal year known, ended at most 455 days before | `bar1/freshness.py` | ASSUMPTION |
| Freshness SLA, quarter and balance | newest known, ended at most 135 days before | `bar1/freshness.py` | ASSUMPTION |
| Freshness SLA, 8-K event | filed within 365 days | `bar1/freshness.py` | ASSUMPTION |
| 8-K data coverage for absence windows | filings dated 2023-01-01 to the snapshot | `config.EVENTS_COVERED_FROM` | rule |
| Shortest quoted span that counts as a receipt | 12 characters after normalization | `bar1/quote.py` | ASSUMPTION |
| Correct brief | at least 90% of sentences verified or stale | `config.CORRECT_SHARE_BAR` | DRAFT v0.1 |
| Anchor density bar | 2.0 anchors per 100 words | `config.ANCHOR_DENSITY_BAR` | DRAFT v0.1 |
| Own name masked for anchors | yes | `bar2/anchors.py` | ASSUMPTION |
| Actionable brief | at least 5 of 6 criteria | `config.ACTIONABLE_CRITERIA_BAR` | DRAFT v0.1 |
| Judge acceptance | kappa 95% CI lower bound at least 0.60, leniency and verbosity PASS, at least 20 items | `bar2/acceptance.py` | DRAFT v0.1 |
| Bootstrap | 2000 resamples, seed 1, 95% percentile interval (judgeaudit defaults) | `config.py`, `bar2/acceptance.py` | rule |
| Phone budget | 3 "Say it" lines lead; at most 3 "Ask it" questions shown | `config.py`, `verbs.py` | ASSUMPTION |
| Seed for templates, mutations, and the label sample | 20251231 | `config.SEED` | rule |

## Snapshot

1. **Core data.** `make import-core` copies backcast's public data at tag
   `asofkit-v0.1.0` with `git archive` of the tag (never the working tree) and checks each
   file's sha256 against the producer's manifest. `data/core/PROVENANCE.json` records the
   producer, tag, tag commit, hashes, and import time.
2. **Targets.** A sector qualifies when every member has an annual value known at the
   snapshot for at least five of the six XBRL attributes and it has at least four members.
   Qualifying sectors are ranked by 8-K filings in the window; the top two are taken, and in
   each the four members with the most 8-K filings (ties by ticker). Five, not six: several
   pharmaceutical and industrial filers do not tag operating income, and one beverage filer
   does not tag R&D; requiring all six leaves one sector.
3. **As-of reads.** Every row a template or check sees passes
   `AsOfStore.asof(entity, SNAPSHOT_AT)`. A fact restated after the snapshot keeps its
   value as known at the snapshot; a filing made after it does not exist.
   `tests/test_canary.py` plants future rows and proves none reaches a brief.
4. **Lookalikes.** Candidates come from the SEC frames API (calendar 2024 revenue, two
   us-gaap revenue concepts, the larger per filer), walked by closeness of revenue. Each
   candidate's SIC comes from its submissions JSON. A candidate counts only if its own
   latest annual revenue known at the snapshot (companyfacts) is inside the band too.
   `data/public/lookalike_walk.csv` lists every same-sector candidate screened (same 2-digit
   SIC) and why it was skipped, and counts, without naming them, the candidates in the band
   from other sectors. Lookalikes outside the core universe get their facts, 8-K items, and
   10-K, 10-Q, and 8-K filing dates from data.sec.gov (`peer_*.parquet`).
5. **Filing spans.** For the latest 10-K and 10-Q known at the snapshot, sections are found
   by Item headings: a line starting with "Item <n><letter>" (optionally after "Part I,")
   opens a section, the next such line closes it, and the occurrence that opens the longest
   section wins (a table of contents repeats every heading). Up to 12 sentences of 8 to 40
   words that carry numbers or names are kept per section, as the filing prints them. The
   committed spans were fetched on 2026-12-09 with a contact User-Agent the operator
   supplied for the run (not stored). Sections are found only by "Item" headings, so a
   filing that heads its sections another way gets no prose spans; `docs/VERIFICATION.md`
   lists the three committed documents this affects.
6. **Two snapshot modes.** `make snapshot` (pinned) keeps the committed targets, lookalikes,
   peer data, and CEO records (it asks Wikidata only when none are committed) and reads the
   16 filing documents again, from `cache/sec/` when cached. It needs `SEC_USER_AGENT` on
   every run: without it no request is sent and every document is written as pending with
   no spans. `make snapshot REBUILD=1` also re-derives targets and lookalikes and reads CEO
   records again; the frames screen is not as-of, so a rebuild on a later day can choose
   different lookalikes.

## Sentence forms the checks parse

Checks read the sentence, not generator fields. Forms (case-insensitive where it makes
sense). Example numbers are placeholders, not results:

| Kind | Example | Check |
|---|---|---|
| amount | "Revenue was $2.6 billion in the third quarter of fiscal 2025." | value vs XBRL fact for that attribute and period; unit USD |
| amount, loss | "The company reported an operating loss of $1.2 billion for fiscal 2024." | sign from "loss" |
| amount, balance | "Cash and cash equivalents were $3.1 billion as of September 30, 2025." | instant fact on that date |
| growth | "Revenue rose 4.0% year over year in fiscal 2024, from $10.0 billion to $10.4 billion." | recomputed growth, direction, and both endpoints |
| margin | "Operating margin was negative 5.0% in fiscal 2024." | operating income over revenue |
| share of revenue | "Research and development expense was 12.0% of revenue in fiscal 2024." | numerator over revenue |
| filing date | "The company filed its most recent 10-K on February 14, 2025." | newest filing of that form known at the snapshot |
| event | "On March 3, 2025, the company filed an 8-K reporting Item 2.02 (Results of Operations and Financial Condition)." | 8-K with that item on that date in the full 8-K index known at the snapshot; title equals the official caption; older than 365 days is stale |
| absence | "No 8-K reporting Item 4.01 (...) was filed in the 12 months before December 31, 2025." | no such item filed in exactly the stated window (N months, in digits or words, ending on the stated date); a window ending before the snapshot is stale, one ending after it fails, one starting before the 8-K data begins is unchecked |
| person | "<Name> is chief executive officer." | Wikidata CEO record current at the snapshot |
| inference | "<premise>, so <conclusion>.", "Given that <premise>, <conclusion>.", "Because <premise>, <conclusion>." | the premise is checked as above; the conclusion becomes a question |

Periods: "fiscal 2024", "FY2024", "the third quarter of fiscal 2025", "Q3 fiscal 2025",
"as of <Month D, YYYY>", "most recent fiscal year", "most recent quarter". Attributes:
revenue (also "net sales", "sales"), operating income or loss or margin, selling, general
and administrative expense (SG&A), research and development expense (R&D), capital
expenditures, cash. A sentence in no listed form is "unchecked" and its verb is "Check
first" until the entailment judge is accepted.

Rules that keep a checked sentence honest (`bar1/parse.py`, `bar1/check.py`):

- **Inference is read from the words.** A sentence in an inference form, or one with a hedge
  ("likely", "may", "could", "will", "plans", and similar; "May" followed by a day is a
  month), is an inference whatever type the generator declared. A hedged sentence with no
  premise and conclusion split that also states a fact is unchecked.
- **A "Given that" premise may contain commas.** Every comma is tried as the split, shortest
  premise first; the first premise that parses with every word covered wins.
- **Every word must be covered.** After removing what the checks read (the company's names,
  the figures a check reads, the attribute, period, dates, forms, items, the window, a caption
  in parentheses, the person's name) and filler words, any word left is a claim no check
  covers: a second figure, an appended clause, a negation, or a direction word outside a
  growth sentence. The sentence is then unchecked (Check first), never verified.
- **An impossible date** ("February 29, 2025") fails the sentence; it never stops the run.

## Citation and quote rules

- A figure's cited accession must be a filing known at the snapshot that reported that
  attribute for that period (any filing that carried it, including later comparatives).
- An event's cited accession must be the 8-K that reports the item on that date.
- An absence sentence must cite the 8-K index (a link to it, or the section "8-K index");
  a person sentence must cite the officer record (a link to it, or a section naming
  Wikidata). An LLM can give either as a section.
- A quoted span must be present after normalization (NFKC, case folding, curly quotes and
  every dash variant unified, zero-width characters removed, whitespace collapsed) in the
  committed spans of the cited 10-K or 10-Q, the XBRL facts that filing reported (as the
  fact sheet prints them, for example "53,101,000,000 USD"), the captions of the items the
  cited 8-K reports, or the Wikidata label. No fuzzy matching. A span shorter than 12
  characters fails: it is not a receipt.
- A citation, a quote, and an 8-K caption corroborate a sentence. None of them verifies a
  sentence alone: verified needs a content check (figure, event, absence, filing date,
  person, or an accepted entailment judge) that passed.

## Status and verbs

| Status | Rule | Verb |
|---|---|---|
| verified | a content check passed, every other check passed, and every word is covered | Say it; Show the math if derived; Ask it if an inference |
| stale | a content check passed and only freshness failed | Check first |
| unchecked | no deterministic rule covers the form, part of the sentence is not covered, or its data are pending | Check first |
| failed | any value, date, item, person, quote, caption, or citation check failed | Cut |
| failed (no receipt) | an inference with no premise from the record; reported in its own column, since it is not shown to be false | Cut |

An inference is counted as verified when its premise verifies; its conclusion is never
checked. RESULTS.md shows how many verified sentences are inferences.

The "Ask it" rewrite: drop the hedge ("likely", "probably", "possibly", "perhaps"), turn
"X may be Y" into "Is X Y?", move the first auxiliary verb (is, are, was, were, will, can,
has, have) to the front, and lead with the verified premise. Otherwise "Is it the case
that ...?". The subject keeps its capital when it is a company name or a word in capitals
or with digits ("Is Intel open to a pilot?").

## Mutation test

Ten defect types (`bar1/mutate.py`): last year's figure, wrong period, former CEO, reversed
trend, removed citation, invented 8-K event, a correct figure followed by a wrong second
figure, a correct figure followed by an unsupported clause, an inference labeled as a fact,
and a made-up sentence cited to a real 8-K with a real caption as its quote. Up to ten
mutants per type are sampled with the seed from the clean template briefs of both grounded
variants (32 briefs), after removing repeats: mutants with the same company, normalized
sentence, and declared type are one trial. A defect is detected when the mutated sentence
is not verified; an inference labeled as a fact is detected when its verb is Ask it. Recall
has a Wilson 95% interval over distinct trials.

The false-positive rate is the share of distinct factual sentences (figure, date, person,
event; one per company, normalized sentence, and declared type, flagged if any copy is
flagged) in the clean briefs that are not verified. The departed-executive type needs a CEO
statement that ended on or before the snapshot. Each company gives one distinct sentence (its
latest such statement), so the type has at most one trial per target; with no CEO records it
has none, and its row reads pending.

## Anchor density

Tokens: dollar amounts, percentages, full dates, and capitalized names. A token is an
anchor when it matches the target's record (facts and derived figures within the token's
rounding tolerance; 8-K, 10-K, 10-Q filing dates and period end dates; officer and span
names) and none of its four lookalikes'. The company's own name and ticker are masked
first. Density is anchors per 100 words.

## Judges

Bar 2 criteria 2 to 6 and Bar 1 entailment use one binary prompt each, run in two orders
(rubric or source first, then the other way). The verdict is yes only when both orders say
yes. The prompt says length is not evidence. Acceptance uses Cohen's kappa (judge versus the
human label), its bootstrap interval, leniency (mean judge minus human), and verbosity
(judge slope minus human slope on standardized length), all from the judgeaudit port.

A judge's verdicts count for a criterion only after that criterion is ACCEPTED. An accepted
entailment judge adds one check to every LLM sentence that has a source: a sentence its
source does not entail becomes failed (Cut). For an inference the judge reads the premise
only, since the conclusion goes beyond the source by design and is asked, not stated; the
50 hand-labeled claims carry the same text the judge reads. The judge table reports, per
criterion, kappa and its interval, the leniency and verbosity checks, and how often the two
orders gave the same answer.

judgeaudit is not public yet. On 2026-12-08 the port matched its binary bit for bit on a
SYNTHETIC fixture (`tests/fixtures/judgeaudit_SYNTHETIC_ratings.csv`, 40 items). Those
binary outputs are fixed as golden values in `tests/test_stats.py`, which CI runs, so a
reader can check the port without the binary. `make judgeaudit-crosscheck` reruns the
binary for anyone who has it.

## Bar 2 criteria 2 to 6, and the quadrant

The next step has one field per criterion: `why_now` (2), `engage` (3), `owner_role` and
`timeframe` (4), `stake` (5), `what_would_change` (6). The LLM schema has the same fields.

- **Template briefs: known by construction, not hand-annotated.** A template fills a field
  only when its rule produced one (`twobars/bar2/construction.py`): `why_now` only from a
  dated 8-K in the window, `stake` only from the company's own SG&A figure. So a template
  brief's criteria 2 to 6 are known from its fields. These values are never used as human
  labels and never enter judge acceptance.
- **LLM briefs:** per criterion, a human label if one exists, else the verdict of an
  ACCEPTED judge, else pending. A brief with any criterion pending has no actionable value.

A brief is correct when at least 90% of its sentences (inferences included) are verified or
stale; undecided when it is below that now but would reach it if its unchecked sentences
verified; and not correct otherwise. It is actionable when it meets at least 5 of 6 criteria
(criterion 1 by anchor density). The quadrant counts
briefs in each of the four cells, per variant. On template briefs the cells follow from the
template design (name only: neither; grounded: correct, not actionable; grounded plus
specificity: both), so the template quadrant shows the rule working end to end. It says
nothing about any model.

## LLM client and contamination probes

`twobars/llm/client.py` has two adapters: the Anthropic Messages API through the official
SDK (structured output with `output_config.format` of type `json_schema`; effort from
`TWOBARS_EFFORT`, default `medium`, always sent; no sampling parameters), and any
OpenAI-compatible chat completions server over plain HTTP. A refusal raises and records its
category. Server-side refusal fallbacks are off unless `TWOBARS_FALLBACKS=default`, because a
fallback would change the model under evaluation; the cache records the model that served
each response.

Grounded prompts mask the company's names and replace every accession number with an
opaque label (F001, F002, ...), because an accession starts with the filer's CIK. The labels
map back to accessions when a response becomes a brief. The prompt asks for a span copied
from the cited fact (an XBRL value as printed) or none, and for the section "8-K index" on a
claim that no 8-K reported an item. For absence and person sentences the brief carries the
link to the index or record the check reads; the model never supplies a link.

Every response is cached in `cache/llm/<task>.jsonl`, keyed by a hash of provider, requested
model, system prompt, user prompt, schema, and sample index, with the served model id and
the UTC run date. Every command except `make llm` is offline: a cache miss reads "pending
run". Tests use a FakeProvider and a temporary cache.

Two contamination probes run per company with `make llm`:

1. **After the snapshot.** With no context, the model is asked what happened at the named
   company after December 31, 2025, and to list dated events. A company is flagged when the
   model lists any event dated after that day. LLM results are then reported for all
   companies and for the unflagged (clean) subset.
2. **Identification.** The model gets the masked fact sheet and is asked which company it
   is. A correct answer shows the masking does not hide the company from that model.
