"""Paths and fixed parameters. Every ASSUMPTION here is listed in docs/METHOD.md."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pandas as pd

REPO = Path(__file__).resolve().parents[1]
DATA = REPO / "data"
CORE = DATA / "core"  # unmodified copy of backcast's public data at the asofkit tag
PUBLIC = DATA / "public"  # two-bars' own derived public data
BRIEFS = DATA / "briefs"
LABELS = REPO / "labels"
EXPORTS = REPO / "exports"
SITE = REPO / "site"
CACHE = REPO / "cache"
LLM_CACHE = CACHE / "llm"

APP_NAME = "two-bars"

# ASSUMPTION: the brief is written as of the end of the core data window (backcast's 8-K
# events cover filings dated 2023-01-01 to 2025-12-31). Nothing known after this instant may
# enter a brief or a check.
SNAPSHOT_AT = pd.Timestamp("2025-12-31T23:59:59Z")
SNAPSHOT_LABEL = "December 31, 2025"
EVENT_WINDOW_DAYS = 365  # "12 months of 8-K index"
# The core 8-K index covers filings dated from this day to the snapshot; an absence claim whose
# window starts earlier cannot be checked.
EVENTS_COVERED_FROM = dt.date(2023, 1, 1)

# One seed for the project's own random steps: template sentence choices, the mutation test,
# and the 50-claim label sample.
SEED = 20251231
# The judge bootstrap uses judgeaudit's default seed, so the judgeaudit binary reproduces every
# interval. RESULTS.md records both seeds.
BOOTSTRAP_SEED = 1

# Core data source (read at a tag, never from the producer's working tree).
BACKCAST_TAG = "asofkit-v0.1.0"
BACKCAST_REPO_ENV = "BACKCAST_REPO"
BACKCAST_DEFAULT = REPO.parent / "backcast"

# Company names that must never appear in a demo universe or a lookalike set are read from a
# local, untracked file named by this variable (one name per line). Without it nothing is
# excluded by name; the lookalike walk still names only same-sector candidates.
EXCLUDE_FILE_ENV = "TWOBARS_EXCLUDE_FILE"
# The one documented way to fetch the pending 10-K and 10-Q passages (README, pages, errors).
SNAPSHOT_COMMAND = "SEC_USER_AGENT='Your Name you@example.org' make snapshot && make results"

TARGETS_PER_SECTOR = 4
SECTORS_IN_SNAPSHOT = 2
LOOKALIKES_PER_TARGET = 4
LOOKALIKE_MAX_REVENUE_RATIO = 3.0  # ASSUMPTION: revenue band is within 3x either way

# Bar 2, criterion 1. ASSUMPTION (DRAFT v0.1): at least one company-specific anchor every
# 50 words.
ANCHOR_DENSITY_BAR = 2.0

# Judge acceptance. ASSUMPTION (DRAFT v0.1): the lower bound of the 95% bootstrap interval of
# Cohen's kappa must reach 0.60 (judgeaudit's default point threshold, applied to the bound).
KAPPA_LOWER_BAR = 0.60
LENIENCY_TOLERANCE = 0.05  # fraction of the scale range (judgeaudit default)
VERBOSITY_TOLERANCE = 0.05  # fraction of the scale range per SD of length (judgeaudit default)
BOOTSTRAP_RESAMPLES = 2000
CONFIDENCE_LEVEL = 0.95

# Brief-level thresholds for the quadrant. ASSUMPTION (DRAFT v0.1).
# A brief is correct when this share of all its sentences (inferences included) is verified
# or stale.
CORRECT_SHARE_BAR = 0.90
ACTIONABLE_CRITERIA_BAR = 5  # of 6 Bar 2 criteria

# Rendering budget for a seller reading on a phone.
SAY_IT_LEAD = 3
ASK_IT_MAX = 3
