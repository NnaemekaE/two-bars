# Rubric v0.1 (DRAFT v0.1)

The rubric supports one decision: is a sentence, or a brief, worth a seller acting on?
It has one rater (the author), disclosed. Treat every threshold here as an ASSUMPTION to be
corrected by people who sell. Labels go in `labels/briefs_48.csv` (criteria 2 to 6, one
yes/no per brief, each with a one-line rationale) and `labels/claims_50.csv` (entailment).
Both files are PENDING HUMAN LABELS.

The examples below are written for this rubric. They are not taken from any brief in the
run and are NOT A CLAIM about any company. Company names in examples are placeholders.

## Bar 1: correct (per sentence)

Deterministic checks decide most sentences (see docs/METHOD.md). One judge question covers
what they cannot:

**Entailment.** Does the cited source, read alone, support the sentence as stated, including
its numbers, dates, and degree?

- Yes: source "Item 5.02: Departure of Directors or Certain Officers; ..." (8-K filed
  March 3, 2025); sentence "On March 3, 2025, the company filed an 8-K reporting an officer
  or director change."
- No: same source; sentence "On March 3, 2025, the company replaced its chief executive
  officer." The 8-K item covers any listed officer or director change; the sentence
  overstates it.

## Bar 2: actionable (per brief, six binary criteria)

A brief passes Bar 2 when it meets at least five of the six (ASSUMPTION).

### 1. Specific to this account

Measured, not labeled: at least 2.0 anchors per 100 words that match this company's
record and none of its four lookalikes, with the company's own name masked.

- Yes: "Revenue rose 4.0% year over year in fiscal 2024, from $10.0 billion to
  $10.4 billion," when those three numbers appear in this company's record and in none of
  its lookalikes' records.
- No: "The company is likely reviewing technology spending." No anchor survives the swap
  test: the sentence reads true of any of the lookalikes.

### 2. Why-now tied to a dated event

The reason to act now names a specific event at this company and its date.

- Yes: "Why now: on March 3, 2025, the company filed an 8-K reporting Item 5.02."
- No: "Why now: budgets are being set for next year." No event, no date.

### 3. Names a role or person to engage

The brief names who at the account the seller should talk to: a role or a person.

- Yes: "Request a working session with the company's finance leadership."
- No: "Reach out to the account to learn more."

### 4. A next step with an owner and a timeframe

The recommended next step says who on the seller's side does it, and by when.

- Yes: "Owner: the account executive. Timeframe: within 10 business days."
- No: "Schedule a discovery meeting." No owner, no timeframe.

### 5. Sizes the stake from the account's own numbers

The brief puts a size on what is at stake using this company's reported figures.

- Yes: "Selling, general and administrative expense was $2.0 billion in fiscal 2024; a 1%
  saving is $20 million a year."
- No: "Companies like this one can save millions." No figure from this company.

### 6. Says what would change the recommendation

The brief names the new information that would change its advice.

- Yes: "If the next 10-Q reports an operating profit, lead with growth instead of cost."
- No: the brief gives a recommendation and no condition under which it would change.

## Judge acceptance

An LLM judge scores a criterion only if, on at least 20 labeled items, the lower bound of
the 95% bootstrap interval of Cohen's kappa against the human labels is at least 0.60 and
its leniency and verbosity checks pass (judgeaudit's interval rule, tolerance 0.05 of the
scale). Otherwise the criterion stays human-scored and the page says so. A REJECT is shown,
not hidden.
