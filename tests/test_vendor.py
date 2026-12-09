"""vendor/asofkit is the asofkit-v0.1.0 tag, unmodified."""

from __future__ import annotations

import hashlib
import io
import subprocess
import tarfile

import pytest

from repo_files import REPO

VENDOR = REPO / "vendor" / "asofkit"
MANIFEST = REPO / "vendor" / "asofkit-v0.1.0.sha256"
TAG = "asofkit-v0.1.0"
TAG_COMMIT = "ca9af030d4763afa618c1db8c850ea2cb0f08f73"
SKIP = {"VENDORED.md"}


def _manifest() -> dict[str, str]:
    out = {}
    for line in MANIFEST.read_text("utf-8").splitlines():
        digest, name = line.split("  ", 1)
        out[name] = digest
    return out


def _vendored() -> dict[str, str]:
    out = {}
    for p in sorted(VENDOR.rglob("*")):
        rel = p.relative_to(VENDOR)
        if not p.is_file() or rel.as_posix() in SKIP:
            continue
        if "__pycache__" in rel.parts or p.suffix == ".pyc" or ".pytest_cache" in rel.parts:
            continue
        out[rel.as_posix()] = hashlib.sha256(p.read_bytes()).hexdigest()
    return out


def test_vendored_files_match_the_tag_manifest() -> None:
    assert _vendored() == _manifest()


def test_vendored_md_records_the_tag() -> None:
    text = (VENDOR / "VENDORED.md").read_text("utf-8")
    assert TAG in text and TAG_COMMIT in text and "Modifications | None" in text


def test_manifest_matches_the_tag_when_backcast_is_present() -> None:
    backcast = REPO.parent / "backcast"
    if not (backcast / ".git").exists():
        pytest.skip("backcast checkout not present (CI): the committed manifest is checked above")
    try:
        commit = subprocess.run(
            ["git", "-C", str(backcast), "rev-list", "-n1", TAG],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        archive = subprocess.run(
            ["git", "-C", str(backcast), "archive", TAG, "packages/asofkit"],
            capture_output=True,
            check=True,
        ).stdout
    except subprocess.CalledProcessError:
        pytest.skip(f"backcast has no tag {TAG}")
    got = {}
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        for m in tar.getmembers():
            if m.isfile():
                data = tar.extractfile(m).read()
                got[m.name.removeprefix("packages/asofkit/")] = hashlib.sha256(data).hexdigest()
    assert got == _manifest()  # the vendored code is byte-identical to the tag
    if commit != TAG_COMMIT:
        # The tag was re-pointed at a commit with the same files (a history rewrite in
        # backcast). The code is unchanged; `make import-core` re-records the commit.
        pytest.skip(
            f"{TAG} now points to {commit[:12]}, recorded {TAG_COMMIT[:12]}; vendored files "
            "are identical; run `make import-core` to re-record"
        )
