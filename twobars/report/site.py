"""Build the static site (`make site`): site/index.html and site/brief/<TICKER>.html.

Pages open from disk: relative links, no network calls, the data embedded as JSON. The
tables beside each brief are rendered from RESULTS.md's block, so the page and the README
show the same numbers.
"""

from __future__ import annotations

import html
import json
import re
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from twobars import verbs
from twobars.config import REPO, SITE, SNAPSHOT_LABEL
from twobars.generate.schema import VARIANT_TITLES
from twobars.names import short_name
from twobars.pipeline import BriefRun, Run, run
from twobars.results import extract

TEMPLATES = Path(__file__).parent / "templates"
GROUPS = (
    ("lead", "Say it (leads the brief)"),
    ("math", "Show the math"),
    ("ask", "Ask it (questions for the customer)"),
    ("more_facts", "More facts"),
    ("more_questions", "More questions (over the three-question phone budget)"),
    ("check", "Check first"),
    ("cut", "What we could not stand behind (cut)"),
)
DEFAULT_VARIANT = "grounded_specific"


def slug(verb: str) -> str:
    return verb.lower().replace(" ", "-")


def footer_text(counts: dict[str, int]) -> str:
    return ", ".join(f"{counts[v]} {v.lower()}" for v in verbs.VERBS) + "."


def bar2_text(br: BriefRun) -> str:
    a = br.anchors
    c1 = (
        f"criterion 1 {'met' if a.passed else 'not met'} ({a.count} anchors in {a.words} words, "
        f"density {a.density:.2f})"
    )
    if br.bar2 is None:
        return f"{c1}; criteria 2 to 6 pending human labels."
    met = [c.split("_", 1)[0][1:] for c, v in br.bar2.items() if v]
    rest = ", ".join(met) if met else "none"
    verdict = "actionable" if br.actionable else "not actionable"
    return (
        f"{c1}; criteria 2 to 6 met: {rest} ({br.bar2_source}). {br.criteria_met} of 6: {verdict}."
    )


def brief_view(br: BriefRun) -> tuple[dict, dict]:
    b = br.brief
    idx = {id(r): i for i, r in enumerate(br.results)}
    order = verbs.render_order(br.results)
    groups = []
    for key, title in GROUPS:
        rows = order[key]
        if rows:
            groups.append(
                {
                    "title": title,
                    "claims": [
                        {
                            "index": idx[id(r)],
                            "verb": r.verb,
                            "verb_slug": slug(r.verb or "Cut"),
                            "text": r.text,
                            "question": r.question,
                        }
                        for r in rows
                    ],
                }
            )
    gen = "template" if b.generator == "template" else f"LLM {b.model_id}"
    title = f"{VARIANT_TITLES[b.variant]}, sample {b.sample} ({gen})"
    counts = verbs.counts(br.results)
    view = {
        "id": b.brief_id,
        "title": title,
        "label": b.label,
        "n": len(br.results),
        "groups": groups,
        "next_step": b.next_step.parts(),
        "bar1": {True: "correct", False: "not correct"}.get(
            br.correct, f"undecided ({br.unchecked} sentences unchecked)"
        ),
        "bar2": bar2_text(br),
        "footer": footer_text(counts),
    }
    data = {
        "id": b.brief_id,
        "claims": [
            {
                "text": r.text,
                "verb": r.verb,
                "verb_slug": slug(r.verb or "Cut"),
                "status": r.status,
                "reason": r.reason,
                "question": r.question,
                "math": r.math,
                "checks": [c.__dict__ for c in r.checks],
                "evidence": [e.__dict__ for e in r.evidence],
            }
            for r in br.results
        ],
    }
    return view, data


def tables_html(block: str) -> str:
    """Render the markdown tables of the results block as HTML (headings, tables, text)."""
    out, rows = [], []

    def flush() -> None:
        if not rows:
            return
        head, body = rows[0], rows[2:]
        t = ["<table>", "<tr>" + "".join(f"<th>{inline(c)}</th>" for c in head) + "</tr>"]
        t += ["<tr>" + "".join(f"<td>{inline(c)}</td>" for c in r) + "</tr>" for r in body]
        t.append("</table>")
        out.append("\n".join(t))
        rows.clear()

    for line in block.splitlines():
        if line.startswith("|"):
            rows.append([c.strip() for c in line.strip("|").split("|")])
            continue
        flush()
        if line.startswith("### "):
            out.append(f"<h3>{inline(line[4:])}</h3>")
        elif line.strip():
            out.append(f"<p>{inline(line)}</p>")
    flush()
    return '<div class="tables-flow">\n' + "\n".join(out) + "\n</div>"


def inline(text: str) -> str:
    return re.sub(r"`([^`]+)`", r"<code>\1</code>", html.escape(text))


def results_sha(text: str) -> str:
    m = re.search(r"git SHA[^`]*`([^`]+)`", text)
    return m.group(1) if m else "unknown"


def build(r: Run | None = None, out: Path = SITE, repo: Path = REPO) -> list[Path]:
    """Render from the run and from RESULTS.md (its tables and the SHA it records)."""
    r = r or run()
    results_text = (repo / "RESULTS.md").read_text("utf-8")
    tables = tables_html(extract(results_text) or "")
    env = Environment(
        loader=FileSystemLoader(TEMPLATES), autoescape=select_autoescape(["j2", "html"])
    )
    sha = results_sha(results_text)
    llm_note = (
        f"{len(r.llm)} cached."
        if r.llm
        else "pending run (`make llm`); none is shown or summarized here."
    )
    total = verbs.counts([x for br in r.template + r.llm for x in br.results])
    spans = sum(len(r.snap.companies[e].spans) for e in r.snap.targets)
    spans_note = (
        f"{spans} short spans (at most 40 words each) from the latest 10-K and 10-Q."
        if spans
        else "pending. www.sec.gov sends filing documents only to a program whose User-Agent "
        "names a person and a contact, and this repository ships no one's contact. Receipts show "
        "the XBRL fact or the 8-K item instead. To fetch them: SEC_USER_AGENT='Your Name "
        "you@example.org' make snapshot && make results."
    )
    common = {
        "sha": sha,
        "as_of": SNAPSHOT_LABEL,
        "llm_note": llm_note,
        "spans_note": spans_note,
        "tables": tables,
        "footer": "All briefs in this run: " + footer_text(total),
    }
    written = []
    (out / "brief").mkdir(parents=True, exist_ok=True)
    companies = []
    for eid in r.snap.targets:
        c = r.snap.companies[eid]
        runs = [br for br in r.template + r.llm if br.brief.entity_id == eid]
        runs.sort(key=lambda br: (br.brief.variant != DEFAULT_VARIANT, br.brief.brief_id))
        views, datas = zip(*(brief_view(br) for br in runs), strict=True)
        payload = {"default_brief": views[0]["id"], "briefs": list(datas)}
        page = env.get_template("brief.html.j2").render(
            title=f"two-bars: {short_name(c.name)} ({c.ticker})",
            heading=f"{short_name(c.name)} ({c.ticker})",
            subheading=f"Account brief as of {SNAPSHOT_LABEL}. Each sentence has a verb chip; "
            "click it to see the receipt.",
            root="../",
            briefs=views,
            data_json=json.dumps(payload, ensure_ascii=False).replace("</", "<\\/"),
            **common,
        )
        p = out / "brief" / f"{c.ticker}.html"
        p.write_text(page, "utf-8")
        written.append(p)
        companies.append(
            {
                "ticker": c.ticker,
                "name": short_name(c.name),
                "sector": c.sector.replace("_", " "),
                "default_title": views[0]["title"],
                "footer": views[0]["footer"],
            }
        )
    index = env.get_template("index.html.j2").render(
        title="two-bars: correct, and worth acting on",
        heading="two-bars",
        subheading="An account-brief grader that separates technically correct from worth "
        "acting on.",
        root="",
        companies=companies,
        **common,
    )
    (out / "index.html").write_text(index, "utf-8")
    written.append(out / "index.html")
    return written


def main() -> int:
    paths = build()
    print(f"wrote {len(paths)} pages under site/")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
