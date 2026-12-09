# All targets run through uv with the locked environment (Python 3.12).
UV_RUN := uv run --frozen

.PHONY: sync lint format format-check test import-core snapshot briefs results site llm \
	labels sample-claims judgeaudit-crosscheck ci

sync:
	uv sync --locked

lint:
	$(UV_RUN) ruff check .

format:
	$(UV_RUN) ruff format .

format-check:
	$(UV_RUN) ruff format --check .

# Tests never touch the network: ASOFKIT_OFFLINE makes any uncached SEC request fail, and no
# test calls a model (a FakeProvider stands in).
test:
	ASOFKIT_OFFLINE=1 $(UV_RUN) pytest

# Copy backcast's public data at the asofkit tag (git archive of the tag, never the working
# tree). Set BACKCAST_REPO if backcast is not a sibling directory.
import-core:
	$(UV_RUN) python -m twobars.core

# Network: targets, lookalikes, peer facts, officer records, filing spans (SEC at most 2
# requests per second, every response cached under cache/). Set SEC_USER_AGENT and
# WIKIDATA_USER_AGENT to your own name and contact to fetch filing text and CEO records.
snapshot:
	$(UV_RUN) python -m twobars.snapshot.build $(if $(REFRESH),--refresh,) $(if $(REBUILD),--rebuild,)

# Deterministic template briefs (ILLUSTRATIVE, not model output).
briefs:
	ASOFKIT_OFFLINE=1 $(UV_RUN) python -m twobars.generate.templates

# Refresh every generated file from committed inputs: template briefs, RESULTS.md, the README
# block, exports/accepted_judges.json, and the site. CI fails when any of them is stale.
results:
	ASOFKIT_OFFLINE=1 $(UV_RUN) python -m twobars.generate.templates
	ASOFKIT_OFFLINE=1 $(UV_RUN) python -m twobars.results
	ASOFKIT_OFFLINE=1 $(UV_RUN) python -m twobars.report.site

site:
	ASOFKIT_OFFLINE=1 $(UV_RUN) python -m twobars.report.site

# Calls a model (costs money): 48 briefs, the contamination probe, Bar 2 judges, and the
# entailment judge. Needs ANTHROPIC_API_KEY (or TWOBARS_PROVIDER=openai_compatible with
# TWOBARS_OPENAI_BASE_URL and TWOBARS_OPENAI_MODEL). Outputs are cached under cache/llm/.
llm:
	$(UV_RUN) python -m twobars.pipeline llm

# Empty label templates (labels/briefs_48.csv). Refuses to overwrite a file that holds human
# labels; FORCE=1 writes a timestamped backup first.
labels:
	$(UV_RUN) python -m twobars.labels templates $(if $(FORCE),--force,)

# After `make llm`: the seeded 50-claim sample for the entailment judge (labels/claims_50.csv).
sample-claims:
	$(UV_RUN) python -m twobars.labels sample-claims $(if $(FORCE),--force,)

# Optional: compare the Python stats port with the judgeaudit binary (on PATH or
# JUDGEAUDIT_BIN). Fails, rather than skips, when the binary is missing.
judgeaudit-crosscheck:
	JUDGEAUDIT_REQUIRED=1 $(UV_RUN) pytest tests/test_stats_judgeaudit.py -q

ci: lint format-check test
