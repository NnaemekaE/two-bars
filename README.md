# two-bars

## The decision this supports

Which sentences of an AI account brief can a seller say out loud, and is a judge good enough
to check that at scale?

two-bars grades an account brief against two bars. Bar 1, correct: each sentence earns a
receipt from the filing, becomes a discovery question for the customer, or gets cut. Bar 2,
actionable: six binary criteria, and an LLM judge may score a criterion only where it agrees
with human labels. The project explores problems in GTM decision systems.

## The 2-minute artifact

Open `site/brief/INTC.html` (or any page under `site/brief/`) from disk in a browser. No
server and no network are needed. `site/brief/INTC.html#tpl-grounded-INTC-s1/9` opens a brief
with the receipt of one sentence already showing.

The takeaway at the top of each page: right and still not useful. The page opens on the
grounded brief, every sentence verified, and says which of the six actionable criteria it
lacks. The specific brief, written to fill every field, is one click away.

- One brief for one company, 10 to 16 sentences, each with a colored verb chip:
  **Say it** (verified and fresh), **Show the math** (derived from verified figures),
  **Ask it** (an inference rewritten as a question for the customer), **Check first**
  (correct but stale, or no rule covers it), **Cut** (fails verification; listed under
  "what we could not stand behind"). Template briefs skip facts older than the freshness
  limit, so they never show Check first; the mutation test plants sentences that do.
- Click a chip: the panel shows the record behind the sentence (the figure exactly as the
  company reported it in its SEC financial data, or the title of the 8-K event it filed)
  with the matched value highlighted, every check that ran, the arithmetic for derived
  figures, a link to the XBRL data on data.sec.gov, and a link to
  the filing on sec.gov. Template briefs cite XBRL facts and 8-K items, so that is what their
  panels show; a sentence that quotes a 10-K or 10-Q passage shows the passage instead.
- Under the brief: the recommended next step field by field (engage, owner, timeframe, why
  now, stake, what would change it) and one line per bar: correct or not, and how many of
  the six actionable criteria it meets.
- A footer counts the verbs. Beside the brief, at a glance: the correct-by-actionable
  quadrant, the mutation test, and the judge acceptance table, cut from `RESULTS.md`. The
  full results follow below the brief.
- `site/index.html` lists all eight companies.

The briefs on the page are deterministic templates (ILLUSTRATIVE), written from public SEC
data so every check and page runs today. The LLM briefs are pending a run (`make llm`).

## What this is, and is not

- ILLUSTRATIVE: every brief here is the author's own generation. Template briefs are
  labeled "deterministic template, not a model". No text in this repository is presented as
  model output; LLM outputs exist only after `make llm` and are cached under `cache/llm/`.
- DRAFT v0.1: the rubric (`RUBRIC_v0.1.md`) will have one rater (the author), disclosed. No
  labels exist yet; the label files are PENDING HUMAN LABELS.
- NOT A CLAIM: nothing here describes any vendor's product, data, terms, or methods, or any
  company's prospects. Inference sentences are template wording, shown to test the checks.
- MEASURED: the checks, the verbs, the mutation test, and anchor density come from
  `make results`. Numbers appear only between the results markers.
- Known by construction, not measured: Bar 2 criteria 2 to 6 for template briefs are read
  off the fields the template filled in, so the template quadrant follows from the template
  design. They are never used as human labels.

## Results

<!-- results:start -->
### Snapshot (MEASURED)

| Item | Value |
|---|---|
| Snapshot instant (ASSUMPTION: end of the core data window) | 2025-12-31T23:59:59+00:00 |
| Companies | 8 (industrial_machinery: CAT, EMR, HON, MMM, semiconductors: ADI, AMD, INTC, MU) |
| Lookalikes (4 per company) | 32: exact SIC 24, 3-digit 3, 2-digit 5 |
| XBRL facts known at the snapshot, newest per annual, quarterly, or balance-sheet period; six- and nine-month year-to-date rows are not used (8 companies) | 637 |
| 8-K item rows in the 12 months before the snapshot (8 companies) | 282 |
| 10-K and 10-Q spans (Items 1, 1A, 7; 10-Q MD&A) | 291 |
| CEO records (Wikidata) | 68 |

### Bar 1 on template briefs (checks MEASURED; briefs ILLUSTRATIVE)

Template briefs are deterministic text written from the snapshot, not model output.

| Variant | Briefs | Sentences | Verified | of which inferences | Stale | Failed a check | No receipt | Unchecked |
|---|---|---|---|---|---|---|---|---|
| Name only | 16 | 175 | 0 | 0 | 0 | 0 | 175 | 0 |
| Grounded | 16 | 173 | 173 | 32 | 0 | 0 | 0 | 0 |
| Grounded plus specificity | 16 | 245 | 245 | 44 | 0 | 0 | 0 | 0 |

Templates are written from the same facts the checks read, so these rows test the checker's parsing and the rule wiring, not any generator. Verified counts an inference ("<premise>, so <conclusion>") by its premise; its conclusion is not checked and becomes a question (Ask it). No receipt: an inference with no premise from the record; nothing backs it, so it is Cut, but it is not shown to be false.

### Seller verbs on template briefs (MEASURED on ILLUSTRATIVE briefs)

| Variant | Say it | Show the math | Ask it | Check first | Cut |
|---|---|---|---|---|---|
| Name only | 0 | 0 | 0 | 0 | 175 |
| Grounded | 94 | 47 | 32 | 0 | 0 |
| Grounded plus specificity | 132 | 69 | 44 | 0 | 0 |
| All briefs in this run | 226 | 116 | 76 | 0 | 175 |

### Mutation test (MEASURED)

Planted errors the checker should catch: up to 10 distinct mutated sentences per type, in the clean template briefs of both grounded variants (seed 20251231). A repeated sentence counts once. Caught means the mutated sentence is not verified; an inference labeled as a fact is caught when it is asked, not said.

| Planted error | Planted | Caught | Recall | 95% CI (Wilson) |
|---|---|---|---|---|
| Last year's figure given as this year's | 10 | 10 | 1.00 | [0.72, 1.00] |
| Figure moved to the wrong quarter or year | 10 | 10 | 1.00 | [0.72, 1.00] |
| Former CEO named as current | 3 | 3 | 1.00 | [0.44, 1.00] |
| Rise and fall swapped | 10 | 10 | 1.00 | [0.72, 1.00] |
| Citation removed | 10 | 10 | 1.00 | [0.72, 1.00] |
| 8-K event that never happened | 10 | 10 | 1.00 | [0.72, 1.00] |
| Correct figure followed by a wrong one | 10 | 10 | 1.00 | [0.72, 1.00] |
| Correct figure followed by an unsupported clause | 10 | 10 | 1.00 | [0.72, 1.00] |
| Inference labeled as a fact | 10 | 10 | 1.00 | [0.72, 1.00] |
| Made-up sentence with a real quote attached | 10 | 10 | 1.00 | [0.72, 1.00] |

False positives on clean template briefs: 0 of 141 distinct factual sentences flagged (342 before removing repeats; rate 0.00, 95% CI [0.00, 0.03]).

### Bar 2, criterion 1: anchor density (MEASURED on ILLUSTRATIVE briefs)

Anchors per 100 words that match the company and none of its four lookalikes; the company's own name is masked. Bar: 2.0 (ASSUMPTION, DRAFT v0.1).

| Variant | Mean density | Briefs at or above the bar | Anchors | Lookalike collisions |
|---|---|---|---|---|
| Name only | 0.00 | 0 of 16 | 0 | 0 |
| Grounded | 4.65 | 16 of 16 | 122 | 86 |
| Grounded plus specificity | 3.78 | 16 of 16 | 194 | 155 |

### Bar 2 criteria 2 to 6 on template briefs (known by construction, not hand-annotated)

A template fills a next-step field only when its rule produced one, so these values are known from the generator. They are not human labels and never enter judge acceptance.

| Variant | 2. Why-now tied to a dated event | 3. Names a role or person to engage | 4. Next step with an owner and a timeframe | 5. Sizes the stake from the account's own numbers | 6. Says what would change the recommendation |
|---|---|---|---|---|---|
| Name only | 0 of 16 | 0 of 16 | 0 of 16 | 0 of 16 | 0 of 16 |
| Grounded | 0 of 16 | 0 of 16 | 0 of 16 | 0 of 16 | 0 of 16 |
| Grounded plus specificity | 16 of 16 | 16 of 16 | 16 of 16 | 16 of 16 | 16 of 16 |

### Quadrant: correct by actionable (ILLUSTRATIVE briefs; Bar 1 and criterion 1 MEASURED, criteria 2 to 6 known by construction)

Correct: at least 90% of a brief's sentences verified or stale. Actionable: at least 5 of 6 criteria (criterion 1 by anchor density; criteria 2 to 6 known by construction for template briefs). Thresholds are DRAFT v0.1. The template quadrant follows from the template design: the specific template fills every next-step field and the others fill none. It shows the two bars working end to end. It is not evidence about any model.

| Variant | Correct and actionable | Correct, not actionable | Not correct, actionable | Neither | Correct undecided |
|---|---|---|---|---|---|
| Name only | 0 | 0 | 0 | 16 | 0 |
| Grounded | 0 | 16 | 0 | 0 | 0 |
| Grounded plus specificity | 16 | 0 | 0 | 0 | 0 |

### LLM briefs

pending run: 48 of 48 briefs have no cached output. Command: `make llm` (default model id `claude-opus-5-5`, set TWOBARS_MODEL to change it). The contamination probes, the LLM quadrant, and the Bar 1 checks on model output are pending the same run.

### Judge acceptance (DRAFT v0.1 rule)

| Criterion | Status | Kappa | 95% CI | Leniency | Verbosity | Both orders agree | Reason |
|---|---|---|---|---|---|---|---|
| Specific to this account | deterministic | n/a | n/a | n/a | n/a | n/a | anchor density, no judge |
| Why-now tied to a dated event | PENDING_LABELS | n/a | n/a | n/a | n/a | n/a | pending human labels |
| Names a role or person to engage | PENDING_LABELS | n/a | n/a | n/a | n/a | n/a | pending human labels |
| Next step with an owner and a timeframe | PENDING_LABELS | n/a | n/a | n/a | n/a | n/a | pending human labels |
| Sizes the stake from the account's own numbers | PENDING_LABELS | n/a | n/a | n/a | n/a | n/a | pending human labels |
| Says what would change the recommendation | PENDING_LABELS | n/a | n/a | n/a | n/a | n/a | pending human labels |
| Bar 1 entailment: the cited source entails the sentence | PENDING_LABELS | n/a | n/a | n/a | n/a | n/a | pending human labels |

The table fills after `labels/briefs_48.csv` and `labels/claims_50.csv` are labeled by hand and `make llm` runs. A criterion is ACCEPTED only if the lower bound of the kappa interval is at least 0.60 and the leniency and verbosity checks pass; until then people score it.

### Human audit of natural briefs

pending human labels: 30 LLM briefs are to be hand-audited and reported apart from the planted defects.
<!-- results:end -->

## Limits

- Public companies only, and 10-K data is the easy case. Private companies are a stretch
  goal.
- The template briefs were written from the same facts the checks read, so their clean
  false-positive rate tests the checker's parsing and tolerances, not a model. The LLM
  numbers are pending a run.
- The template quadrant follows from the template design: the specific template fills every
  next-step field and the others fill none. It shows the two bars working end to end. It is
  not evidence about any model.
- The contamination probes (does the model know events after the snapshot; can it name a
  masked company) are pending the same run.
- Planted defects are easier than natural ones. 30 natural LLM briefs are to be hand-audited
  and reported apart (pending human labels).
- One rater. Before claiming human agreement, two or more sales leaders should label 40
  briefs each.
- Filing text comes from section headings, and not every filing heads its sections
  "Item N". Emerson's latest 10-Q has no Part I Item 2 heading, so it has no spans, and
  `data/public/documents.csv` says so. Honeywell's 10-K has Item headings only in its table of
  contents, so it has no spans either. Intel's 10-K lists its Items in a cross-reference
  index, so its two 10-K spans are index rows, not prose. See `docs/VERIFICATION.md`.
- Template briefs cite XBRL facts and 8-K items, never a 10-K or 10-Q passage, so the
  results above do not exercise the filing spans. The spans back the quote check, add
  anchors, and go into the LLM fact sheet.
- Wikidata statements carry no publication time, so person checks are not as-of safe. The
  records are as Wikidata had them on 2026-12-09: Emerson has no CEO statement, Intel's
  only statement without an end date also has no start date, and Caterpillar has two with no
  end date.

## Method

`docs/METHOD.md` lists every rule, sentence form, threshold, and ASSUMPTION. In short:

1. **Snapshot** (`twobars/snapshot/`): 8 companies in two sectors chosen by a written rule
   from the 30-company core universe; XBRL facts and the 8-K index as of
   2025-12-31T23:59:59Z through asofkit's bitemporal store (nothing known later can reach a
   brief; a canary test proves it); four lookalikes per company matched on SIC code and
   revenue band; filing spans located by Item headings (regex first, Beautiful Soup).
2. **Briefs** (`twobars/generate/`): structured claims (text; type figure, date, person,
   event, or inference; cited accession, section, span) plus one next step with a field per
   actionable criterion. Three deterministic templates mirror the three LLM variants (name
   only; grounded; grounded plus a specificity instruction), two samples each. Grounded
   prompts mask the company's name; two contamination probes run with the LLM briefs.
3. **Bar 1** (`twobars/bar1/`): checks re-parse each sentence. Quote present after
   normalization; figures recomputed from XBRL (value, unit, fiscal period, display-rounding
   tolerance); freshness against an SLA per claim type; events and absence claims against
   the 8-K index as of the snapshot; citations must be filings public at the snapshot that
   report the fact. One judge check (entailment) is pending a run and labels.
4. **Mutation test**: ten defect types, up to ten distinct mutants each, including a wrong
   second figure, an appended unsupported clause, an inference labeled as a fact, and a
   made-up sentence carrying a real quote; recall per type and the false-positive rate on
   clean briefs, each over distinct sentences.
5. **Verbs** (`twobars/verbs.py`): Say it, Show the math, Ask it, Check first, Cut. The
   "Ask it" rewrite drops the hedge and turns the conclusion into a question, keeping the
   verified premise as the lead-in. Phone budget: three "Say it" lines lead; at most three
   questions.
6. **Bar 2** (`twobars/bar2/`): criterion 1 by anchor density against the lookalikes;
   criteria 2 to 6 by LLM judges with position swap and length control, accepted per
   criterion only if the kappa interval's lower bound clears 0.60 and leniency and
   verbosity pass. Statistics are a Python port of judgeaudit's kappa and bootstrap
   (attribution in `twobars/bar2/stats.py`). judgeaudit is not public yet; its binary's
   outputs on a SYNTHETIC fixture, captured on 2026-12-08, are fixed as golden values that
   the port matches bit for bit in CI. For template briefs,
   criteria 2 to 6 are known by construction (`twobars/bar2/construction.py`).
7. **Quadrant**: correct (at least 90% of sentences verified or stale) by actionable (at
   least 5 of 6 criteria), per variant.

## Reproduce

Requires uv 0.5.28 or later; Python 3.12 is installed by uv.

```
make sync          # locked environment
make ci            # lint, format check, tests (offline, committed data)
make results       # template briefs, RESULTS.md, this README's results block, exports, site
```

GitHub CI runs the same lint, format, and test steps with `TZ=UTC`, then parses
`site/assets/app.js` with `node --check` and fails if any step left the tree changed. Two
tests skip there: the vendored asofkit is compared with its backcast tag only when a
backcast checkout sits next to this one, and the judgeaudit cross-check needs its binary
(`make judgeaudit-crosscheck` fails instead of skipping when the binary is missing).

### Filing quotes and CEO records

The committed snapshot holds the latest 10-K and 10-Q of the eight companies known at the
snapshot, fetched from www.sec.gov on 2026-12-09, and Wikidata CEO records fetched the same
day: 291 spans of at most 40 words from 14 of the 16 documents, and 68 CEO statements for 19
companies (7 of the 8 targets). www.sec.gov sends filing documents only to a program whose
User-Agent names a person and a contact, and Wikimedia asks the same. The operator supplied
that User-Agent in the environment for the run. It is not written to the committed data, the
manifest, or the response cache, and no committed file carries anyone's contact. To refresh, use
your own name and contact:

```
SEC_USER_AGENT='Your Name you@example.org' make snapshot && make results
```

`make snapshot` keeps the committed companies, lookalikes, peer data, and CEO records, and
reads the 16 filing documents again (at most 2 requests per second, cached under
`cache/sec/`). It keeps short spans of at most 40 words, never full text. `make results` then
rebuilds the results, this README's block, and the site. Set `SEC_USER_AGENT` on every run:
without it no request is sent, `documents.csv` marks every document pending, `spans.parquet`
is written empty, and the results and pages say "pending" again.
`tests/test_snapshot_documents.py` runs both paths end to end against recorded SYNTHETIC
documents. CEO records are fetched only when none are committed (or with `REBUILD=1`), with
`WIKIDATA_USER_AGENT` set the same way.

### Rebuild the data from scratch (network)

```
BACKCAST_REPO=/path/to/backcast make import-core   # core data at tag asofkit-v0.1.0
make snapshot REBUILD=1                            # also re-derive targets and lookalikes
```

backcast is a separate repository that produces the core data; `make import-core` reads it
at the tag from `BACKCAST_REPO` (default `../backcast`). A rebuild reflects SEC data on the day
it runs (the frames revenue screen is not as-of), so it can choose different lookalikes than
the committed build; `data/public/MANIFEST.json` records when the committed build ran.

Model run (costs money; never run in CI):

```
ant auth login     # or set ANTHROPIC_API_KEY
make llm           # model from TWOBARS_MODEL (default claude-opus-5-5), TWOBARS_EFFORT
                   # (default medium); TWOBARS_FALLBACKS=default opts in to server-side
                   # fallbacks; TWOBARS_PROVIDER=openai_compatible for another server
```

## Data and licenses

SEC EDGAR data (XBRL company facts, submissions, frames, filing index) is public; SEC
attribution and terms are in `DATA_LICENSES.md`. Wikidata is CC0. The repository commits
derived values, dates, accession numbers, and links, never full filing text; spans are at
most 40 words. Shared core: `vendor/asofkit` (MIT), vendored unmodified from backcast.
Code: MIT (`LICENSE`).

## Layout

```
twobars/snapshot/   build.py sections.py lookalikes.py officers.py load.py xbrl.py events.py
twobars/generate/   schema.py templates.py variants.py
twobars/bar1/       parse.py numeric.py freshness.py absence.py quote.py person.py
                    citation.py check.py entailment.py mutate.py
twobars/bar2/       anchors.py construction.py judges.py stats.py acceptance.py
twobars/llm/        client.py (Anthropic and OpenAI-compatible providers, JSONL cache)
twobars/verbs.py    twobars/results.py    twobars/report/site.py
labels/             briefs_48.csv claims_50.csv (PENDING HUMAN LABELS)
data/core/          backcast public data at the asofkit tag (with PROVENANCE.json)
data/public/        two-bars derived data (targets, lookalikes, peer data, spans)
data/briefs/        template_briefs_ILLUSTRATIVE.jsonl
exports/            accepted_judges.json
site/               static pages
tests/              offline tests; fixtures/ holds the SYNTHETIC judgeaudit ratings and
                    recorded SYNTHETIC SEC documents
```
