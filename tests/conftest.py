"""Shared fixtures. Everything runs offline on committed data; no test calls a model."""

from __future__ import annotations

import pytest

from twobars.generate import templates
from twobars.pipeline import Run, run
from twobars.snapshot.load import Snapshot, snapshot


@pytest.fixture(scope="session")
def snap() -> Snapshot:
    return snapshot()


@pytest.fixture(scope="session")
def template_briefs() -> list:
    return templates.load()


@pytest.fixture(scope="session")
def pipeline_run() -> Run:
    return run()
