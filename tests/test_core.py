"""The committed core data is backcast's public data at the asofkit tag, byte for byte."""

from __future__ import annotations

import json

from twobars import core
from twobars.config import BACKCAST_TAG

from repo_files import REPO


def test_core_matches_its_provenance_stamp_and_manifest() -> None:
    assert core.verify_core() == []


def test_provenance_names_the_tag_and_commit() -> None:
    stamp = json.loads((REPO / "data" / "core" / "PROVENANCE.json").read_text("utf-8"))
    assert stamp["producer_repo"] == "backcast"
    assert stamp["producer_tag"] == BACKCAST_TAG
    assert stamp["producer_git_sha"] == "ca9af030d4763afa618c1db8c850ea2cb0f08f73"
    assert set(stamp["files"]) == {p for p in core.CORE_FILES}


def test_public_manifest_lists_every_public_file() -> None:
    manifest = json.loads((REPO / "data" / "public" / "MANIFEST.json").read_text("utf-8"))
    on_disk = {p.name for p in (REPO / "data" / "public").iterdir() if p.name != "MANIFEST.json"}
    assert set(manifest["files"]) == on_disk
    for name, meta in manifest["files"].items():
        assert core.sha256_file(REPO / "data" / "public" / name) == meta["sha256"], name
