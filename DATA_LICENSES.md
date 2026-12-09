# Data sources, terms, and attribution

## Code

All code in this repository is under the MIT License (`LICENSE`).

- `vendor/asofkit/` is vendored unmodified from backcast at tag `asofkit-v0.1.0` (MIT).
  Provenance: `vendor/asofkit/VENDORED.md`.
- `twobars/bar2/stats.py` is a Python port of judgeaudit's agreement, bootstrap, and bias
  statistics (judgeaudit is the author's own tool, dual-licensed MIT OR Apache-2.0, and not
  public yet; used under MIT). The file
  header names the source files and the commit.

## U.S. Securities and Exchange Commission, EDGAR

- **Used for.** Company identity (name, SIC code), the filing index, Form 8-K item codes and
  dates, six XBRL financial concepts, a calendar-2024 revenue screen for lookalikes, and
  (when a contact User-Agent is set) short spans of 10-K and 10-Q text.
- **Endpoints.**
  - `https://data.sec.gov/submissions/CIK##########.json` and the paged files it lists;
  - `https://data.sec.gov/api/xbrl/companyfacts/CIK##########.json`;
  - `https://data.sec.gov/api/xbrl/frames/us-gaap/<concept>/USD/CY2024.json` (lookalike
    screen only);
  - `https://www.sec.gov/Archives/edgar/data/<cik>/<accession>/<document>` (filing text;
    requested only when `SEC_USER_AGENT` is set).
- **Terms.** The SEC privacy and security policy (https://www.sec.gov/about/privacy-information)
  says information presented on sec.gov is public information that may be copied or further
  distributed, and asks users to consider citing the SEC as the source. It asks that the SEC
  seal, logos, and artwork not be used; "SEC" and EDGAR are registered trademarks of the SEC.
  This project uses no SEC seal, logo, or artwork.
- **Fair access.** The SEC asks automated tools to declare a User-Agent and states a maximum
  of 10 requests per second
  (https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data). This
  project declares `two-bars/0.1 (open-source research prototype)` by default (no personal
  contact), or `SEC_USER_AGENT` when the operator sets one, stays at or below 2 requests per
  second, caches every raw response under the gitignored `cache/sec/`, and never crawls. The
  operator's User-Agent is read from the environment for the run and is not written to the
  committed data, the manifest, or the cache.
- **What is committed.** Derived values only: dates, accession numbers, form types, item
  codes, XBRL numeric values, SIC codes, revenue screen values, and links to sec.gov. Filing
  text is committed only as sentences of at most 40 words, quoted as the filing prints them,
  with accession, section, known_at, retrieved_at, and a link
  (`data/public/spans.parquet`: 291 spans from the latest 10-K and 10-Q of the eight
  companies, retrieved 2026-12-09 with an operator-supplied contact User-Agent; see
  `docs/VERIFICATION.md`).
- **Core data.** `data/core/` is backcast's public data at tag `asofkit-v0.1.0`, itself
  derived from the endpoints above; `data/core/PROVENANCE.json` records the tag commit and
  file hashes.
- **Attribution.** Source: U.S. Securities and Exchange Commission, EDGAR,
  https://www.sec.gov/edgar. Retrieved December 2026 (filing documents on 2026-12-09).

## Wikidata

- **Used for.** Chief executive officer statements (P169, with start P580 and end P582) for
  items matched by SEC Central Index Key (P5531).
- **Terms.** Wikidata's structured data is available under CC0 1.0
  (https://www.wikidata.org/wiki/Wikidata:Licensing).
- **Access.** Wikimedia's robot policy (https://w.wiki/4wJS) requires a User-Agent with
  contact information. Requests are sent only when the operator sets `WIKIDATA_USER_AGENT`.
  The operator's value is read from the environment for the run and is not stored.
- **What is committed.** 68 CEO statements (person, start, end, and their precision, each
  linked to its Wikidata item) in `data/public/officers.parquet`, and the 30 company items
  matched by CIK in `data/public/company_qids.csv`, retrieved 2026-12-09. Wikidata statements
  carry no publication time, so these records are not as-of safe.

## Not used

GLEIF and GDELT are not used in this version. No user CSV is read.

## SYNTHETIC and FIXTURE test data

- `tests/fixtures/judgeaudit_SYNTHETIC_ratings.csv`: 40 items of generated ratings (one
  synthetic human column, one synthetic judge column) with an `is_synthetic` column, used
  only to compare the statistics port with judgeaudit. They are not human labels.
- Tests build other small fixtures in memory, labeled SYNTHETIC or FIXTURE (invented officer
  names and filing spans). None enters committed data.

## Own generations

- Template briefs (`data/briefs/template_briefs_ILLUSTRATIVE.jsonl`) are deterministic text
  written by this repository's code from the public data above. They are ILLUSTRATIVE and
  are never presented as model output.
- LLM outputs, when a person runs `make llm`, are cached in `cache/llm/` (tracked by git
  through a `.gitignore` exception, so a run can be committed and replayed offline). None
  exist in this version.
- Labels in `labels/` are the rater's own, with rationales. None are filled in this version.
- Bar 2 values for template briefs are known by construction from the template's own
  fields (`twobars/bar2/construction.py`), not hand-annotated.

## Third-party software (not redistributed)

Runtime dependencies are permissively licensed: anthropic (Apache-2.0), beautifulsoup4
(MIT), soupsieve (MIT), httpx (BSD-3-Clause), httpcore (BSD-3-Clause), httpx2 and httpcore2
(BSD-3-Clause, pulled in by anthropic), h11 (MIT), anyio (MIT), idna (BSD-3-Clause), jinja2
(BSD-3-Clause), markupsafe (BSD-3-Clause), numpy (BSD-3-Clause and permissive bundled
licenses), pandas (BSD-3-Clause), pyarrow (Apache-2.0), pydantic and pydantic-core (MIT),
annotated-types and typing-inspection (MIT, pulled in by pydantic), sniffio (MIT OR
Apache-2.0, pulled in by anthropic), jiter (MIT), docstring-parser (MIT),
opentelemetry-api (Apache-2.0), truststore (MIT),
duckdb (MIT, via asofkit), python-dateutil (BSD-3-Clause), tzdata (Apache-2.0),
typing-extensions (PSF-2.0). certifi (MPL-2.0, weak copyleft) is used unmodified as a
transitive dependency of httpx. HTML parsing uses Beautiful Soup with Python's built-in
`html.parser` backend (no lxml). httpx2-jsfetch is required by anthropic only on
Emscripten and is never installed here. `tests/test_licenses.py` checks this list against
the runtime closure in `uv.lock`.

Development-only tools: pytest (MIT), ruff (MIT), jsonschema (MIT), and Hypothesis (MPL-2.0,
used unmodified for property tests and never shipped).
