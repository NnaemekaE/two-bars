"""The shared public data from backcast, read at the asofkit tag.

`make import-core` copies backcast's `data/public` files exactly as they were committed at the
tag (through `git archive`, never from the working tree) into `data/core/`, checks each file
against the producer's MANIFEST.json, and writes a provenance stamp. CI reads the committed
copy and never needs the sibling repository.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import io
import json
import os
import subprocess
import tarfile
from functools import cache
from pathlib import Path

import pandas as pd

from twobars.config import BACKCAST_DEFAULT, BACKCAST_REPO_ENV, BACKCAST_TAG, CORE

CORE_FILES = (
    "MANIFEST.json",
    "universe.csv",
    "entities.parquet",
    "edgar_events.parquet",
    "xbrl_facts.parquet",
    "identity_facts.parquet",
    "filings.parquet",
)
PROVENANCE = "PROVENANCE.json"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def _git(repo: Path, *args: str) -> bytes:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, check=True).stdout


def import_core(repo: Path | None = None, dest: Path = CORE, tag: str = BACKCAST_TAG) -> dict:
    """Copy backcast's public data at `tag` into `dest` and stamp provenance."""
    repo = Path(repo or os.environ.get(BACKCAST_REPO_ENV) or BACKCAST_DEFAULT)
    try:
        sha = _git(repo, "rev-list", "-n1", tag).decode().strip()
    except (subprocess.CalledProcessError, FileNotFoundError) as exc:
        raise SystemExit(
            f"make import-core: no backcast checkout with tag {tag} at {repo.name or repo}. "
            f"Set {BACKCAST_REPO_ENV} to a backcast checkout (default: ../backcast)."
        ) from exc
    archive = _git(repo, "archive", tag, "data/public")
    files: dict[str, bytes] = {}
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        for member in tar.getmembers():
            name = Path(member.name).name
            if member.isfile() and name in CORE_FILES:
                f = tar.extractfile(member)
                assert f is not None
                files[name] = f.read()
    missing = sorted(set(CORE_FILES) - set(files))
    if missing:
        raise SystemExit(f"backcast {tag} lacks {missing}")
    manifest = json.loads(files["MANIFEST.json"])
    for name, meta in manifest["files"].items():
        got = sha256_bytes(files[name])
        if got != meta["sha256"]:
            raise SystemExit(f"{name}: sha256 {got} does not match the producer manifest")
    dest.mkdir(parents=True, exist_ok=True)
    for name, data in files.items():
        (dest / name).write_bytes(data)
    stamp = {
        "producer_repo": "backcast",
        "producer_tag": tag,
        "producer_git_sha": sha,
        "producer_path": "data/public",
        "files": {name: sha256_bytes(files[name]) for name in sorted(files)},
        "import_time_utc": dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "command": "make import-core",
        "note": "Files are byte-for-byte copies of the producer's committed files at the tag.",
    }
    (dest / PROVENANCE).write_text(json.dumps(stamp, indent=2) + "\n", "utf-8")
    return stamp


def verify_core(dest: Path = CORE) -> list[str]:
    """Problems with the committed core copy (empty when it matches its stamp and manifest)."""
    problems = []
    stamp = json.loads((dest / PROVENANCE).read_text("utf-8"))
    for name, digest in stamp["files"].items():
        if sha256_file(dest / name) != digest:
            problems.append(f"{name} differs from its provenance stamp")
    manifest = json.loads((dest / "MANIFEST.json").read_text("utf-8"))
    for name, meta in manifest["files"].items():
        if sha256_file(dest / name) != meta["sha256"]:
            problems.append(f"{name} differs from the producer manifest")
    return problems


@cache
def universe() -> pd.DataFrame:
    df = pd.read_csv(CORE / "universe.csv", dtype=str, keep_default_na=False)
    df["entity_id"] = "cik:" + df["cik"]
    return df


@cache
def events() -> pd.DataFrame:
    return pd.read_parquet(CORE / "edgar_events.parquet")


@cache
def facts() -> pd.DataFrame:
    return pd.read_parquet(CORE / "xbrl_facts.parquet")


@cache
def filings() -> pd.DataFrame:
    return pd.read_parquet(CORE / "filings.parquet")


@cache
def entities() -> pd.DataFrame:
    return pd.read_parquet(CORE / "entities.parquet")


def main() -> int:
    stamp = import_core()
    print(
        f"imported {len(stamp['files'])} files from backcast {stamp['producer_tag']} "
        f"({stamp['producer_git_sha'][:12]}) into {CORE}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
