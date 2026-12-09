# Labels: PENDING HUMAN LABELS

No label in this directory is filled in. No script or model writes a label.

| File | Rows | What a rater fills in | Status |
|---|---|---|---|
| `briefs_48.csv` | 48 LLM briefs (3 variants x 2 samples x 8 companies) | yes or no for criteria 2 to 6 of `RUBRIC_v0.1.md`, each with a one-line rationale; `rater`; `labeled_at` | PENDING HUMAN LABELS |
| `claims_50.csv` | header only until `make llm`; then `python -m twobars.labels sample-claims` writes 50 claims (seeded) with their cited source text | `entailed` yes or no, a one-line rationale, `rater`, `labeled_at` | PENDING HUMAN LABELS |

Order of work:
1. `make llm` (needs a model key) caches the 48 LLM briefs and the judge calls.
2. `python -m twobars.labels sample-claims` writes the 50-claim sample.
3. A person labels both files using `RUBRIC_v0.1.md` and sets `status` to `LABELED`.
4. `make results` computes kappa with intervals, leniency, and verbosity per criterion and
   writes `exports/accepted_judges.json`.

Labels known by construction (the planted defects of the mutation test) are not hand
labels: each planted sentence is a defect because the code that planted it says so. They
are documented in `twobars/bar1/mutate.py` and reported as such. Bar 2 criteria 2 to 6 for the
deterministic template briefs are likewise known by construction from the fields the
template filled in (`twobars/bar2/construction.py`); they are not hand labels, and they
never enter judge acceptance. The 48 rows of `briefs_48.csv` are LLM briefs only.

One rater, disclosed. Before claiming human agreement, two or more sales leaders should
label 40 briefs each.
