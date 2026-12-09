# Vendored copy of asofkit

| Field | Value |
|---|---|
| Source repository | backcast |
| Path in source | packages/asofkit |
| Tag | asofkit-v0.1.0 |
| Commit of the tag | ca9af030d4763afa618c1db8c850ea2cb0f08f73 |
| How it was extracted | `git -C ../backcast archive asofkit-v0.1.0 packages/asofkit \| tar -x -C <tmp>`, then copied here |
| Modifications | None. The code is unmodified. This file is the only addition. |
| License | MIT (see LICENSE in this directory) |

two-bars depends on it as a uv path dependency (`[tool.uv.sources] asofkit = { path = "vendor/asofkit" }`).
Do not edit files here. To change asofkit, change it in backcast, tag a new version, and vendor
that tag again. `tests/test_vendor.py` checks every file here against
`vendor/asofkit-v0.1.0.sha256` (sha256 of each file in `git archive` of the tag, outside this
directory) and, when a backcast checkout with the tag is present, against the tag itself.
