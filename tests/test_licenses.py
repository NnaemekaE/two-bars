"""DATA_LICENSES.md names every runtime dependency in uv.lock."""

from __future__ import annotations

import tomllib

from repo_files import REPO


def runtime_closure() -> set[str]:
    """Every package two-bars can pull in at run time, on any platform (markers ignored)."""
    lock = tomllib.loads((REPO / "uv.lock").read_text("utf-8"))
    deps = {p["name"]: p.get("dependencies", []) for p in lock["package"]}
    seen: set[str] = set()
    stack = ["two-bars"]
    while stack:
        name = stack.pop()
        if name not in seen:
            seen.add(name)
            stack += [d["name"] for d in deps[name]]
    return seen - {"two-bars", "asofkit"}


def test_every_runtime_dependency_is_listed() -> None:
    text = (REPO / "DATA_LICENSES.md").read_text("utf-8").lower()
    closure = runtime_closure()
    assert len(closure) > 20
    missing = sorted(n for n in closure if n not in text)
    assert missing == [], f"add to DATA_LICENSES.md with its license: {missing}"
