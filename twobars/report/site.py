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
from markupsafe import Markup

from twobars import verbs
from twobars.config import REPO, SITE, SNAPSHOT_COMMAND, SNAPSHOT_LABEL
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
# The page opens on the grounded brief: correct and still not actionable, the case the two
# bars exist to separate. The specific brief, built to fill every field, is one click away.
DEFAULT_VARIANT = "grounded"
COMPARE_VARIANT = "grounded_specific"
MISSING = {
    "c2_why_now": "a dated reason to act now",
    "c3_role": "a role to engage",
    "c4_next_step": "a next step with an owner and a timeframe",
    "c5_stake": "a stake sized from the company's own numbers",
    "c6_would_change": "a statement of what would change the recommendation",
}
# Results tables shown at a glance beside the brief: (heading prefix, columns kept).
GLANCE = (
    ("Quadrant: correct by actionable", None),
    ("Mutation test", ("Planted error", "Planted", "Caught")),
    ("Judge acceptance", ("Criterion", "Status")),
)


def slug(verb: str) -> str:
    return verb.lower().replace(" ", "-")


def footer_text(counts: dict[str, int]) -> str:
    return ", ".join(f"{counts[v]} {v.lower()}" for v in verbs.VERBS) + "."


def bar2_text(br: BriefRun) -> str:
    a = br.anchors
    c1 = (
        f"specific to {br.brief.company}: {'yes' if a.passed else 'no'} (criterion 1; "
        f"{a.count} anchors in {a.words} words, density {a.density:.2f})"
    )
    if br.bar2 is None:
        return f"{c1}; criteria 2 to 6 pending human labels."
    missing = [MISSING[c] for c, v in br.bar2.items() if not v]
    gap = f"; it lacks {_join(missing)}" if missing else "; it meets criteria 2 to 6"
    verdict = "actionable" if br.actionable else "not actionable"
    return f"{br.criteria_met} of 6 criteria, {verdict} ({br.bar2_source}){gap}. {_cap(c1)}."


def _join(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + ", and " + items[-1]


def _cap(s: str) -> str:
    return s[:1].upper() + s[1:]


def takeaway(runs: list[BriefRun]) -> str | None:
    """The one-line lesson for a company, from its sample-1 grounded and specific briefs."""
    by = {br.brief.variant: br for br in runs if br.brief.sample == 1}
    g, s = by.get(DEFAULT_VARIANT), by.get(COMPARE_VARIANT)
    if g is None or s is None or g.bar2 is None or s.bar2 is None:
        return None
    verified = sum(r.status == "verified" for r in g.results)
    missing = [MISSING[c] for c, v in g.bar2.items() if not v]
    return (
        f"Right and still not useful. The grounded brief has {verified} of {len(g.results)} "
        f"sentences verified, yet it meets {g.criteria_met} of 6 actionable criteria: it lacks "
        f"{_join(missing)}. The specific brief, written to fill every field, meets "
        f"{s.criteria_met} of 6. Both are templates, so this shows the two bars separating, "
        "not how a model writes."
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
    bar1 = {True: "correct", False: "not correct"}.get(
        br.correct, f"undecided ({br.unchecked} sentences unchecked)"
    )
    title = f"{VARIANT_TITLES[b.variant]}, sample {b.sample} ({gen})"
    counts = verbs.counts(br.results)
    view = {
        "id": b.brief_id,
        "title": title,
        "label": b.label,
        "n": len(br.results),
        "groups": groups,
        "next_step": b.next_step.parts(),
        "bar1": bar1,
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


def glance_html(block: str) -> str:
    """Compact copies of the quadrant, mutation, and judge tables from the results block, so
    the numbers beside the brief are the same numbers as RESULTS.md."""
    sections: dict[str, list[list[str]]] = {}
    current = None
    for line in block.splitlines():
        if line.startswith("### "):
            current = line[4:]
            sections[current] = []
        elif line.startswith("|") and current is not None:
            sections[current].append([c.strip() for c in line.strip("|").split("|")])
    cards = []
    for prefix, keep in GLANCE:
        name = next((h for h in sections if h.startswith(prefix)), None)
        if name is None or not sections[name]:
            continue
        rows = sections[name]
        head, body = rows[0], rows[2:]
        idx = [head.index(k) for k in keep] if keep else list(range(len(head)))
        t = ["<table>", "<tr>" + "".join(f"<th>{inline(head[i])}</th>" for i in idx) + "</tr>"]
        t += ["<tr>" + "".join(f"<td>{inline(r[i])}</td>" for i in idx) + "</tr>" for r in body]
        t.append("</table>")
        cards.append(f'<div class="card"><h3>{inline(prefix)}</h3>\n' + "\n".join(t) + "</div>")
    return '<div class="glance">\n' + "\n".join(cards) + "\n</div>"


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
        else Markup("pending run (<code>make llm</code>); none is shown or summarized here.")
    )
    total = verbs.counts([x for br in r.template + r.llm for x in br.results])
    spans = sum(len(r.snap.companies[e].spans) for e in r.snap.targets)
    spans_note = (
        f"{spans} short spans (at most 40 words each) from the latest 10-K and 10-Q."
        if spans
        else Markup(
            "pending. www.sec.gov sends filing documents only to a program whose User-Agent "
            "names a person and a contact, and this repository ships no one's contact. Receipts "
            "show the XBRL fact or the 8-K item instead. To fetch them: "
            f"<code>{html.escape(SNAPSHOT_COMMAND)}</code>."
        )
    )
    common = {
        "sha": sha,
        "as_of": SNAPSHOT_LABEL,
        "llm_note": llm_note,
        "spans_note": spans_note,
        "tables": tables,
        "glance": glance_html(extract(results_text) or ""),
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
        payload = {
            "default_brief": views[0]["id"],
            "spans_pending": spans == 0,
            "briefs": list(datas),
        }
        page = env.get_template("brief.html.j2").render(
            title=f"two-bars: {short_name(c.name)} ({c.ticker})",
            heading=f"{short_name(c.name)} ({c.ticker})",
            subheading=f"Account brief as of {SNAPSHOT_LABEL}. Each sentence has a verb chip; "
            "click it to see the receipt.",
            root="../",
            briefs=views,
            takeaway=takeaway(runs),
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
                "bars": f"Bar 1: {views[0]['bar1']}. Bar 2: {views[0]['bar2']}",
            }
        )
    index = env.get_template("index.html.j2").render(
        title="two-bars: correct, and worth acting on",
        heading="two-bars",
        subheading="An account-brief grader that separates technically correct from worth "
        "acting on.",
        root="",
        companies=companies,
        takeaway=index_takeaway(r),
        **common,
    )
    (out / "index.html").write_text(index, "utf-8")
    written.append(out / "index.html")
    return written


def index_takeaway(r: Run) -> str:
    g = [br for br in r.template if br.brief.variant == DEFAULT_VARIANT]
    s = [br for br in r.template if br.brief.variant == COMPARE_VARIANT]
    g_ok = sum(br.correct is True and br.actionable is False for br in g)
    s_ok = sum(br.correct is True and br.actionable is True for br in s)
    return (
        f"Right and still not useful. {g_ok} of {len(g)} grounded briefs are correct and not "
        f"actionable; {s_ok} of {len(s)} specific briefs, written to fill every next-step "
        "field, are correct and actionable. Each company page opens on the grounded brief and "
        "says what it lacks. All of these are templates, so they show the two bars separating, "
        "not how a model writes."
    )


def main() -> int:
    paths = build()
    print(f"wrote {len(paths)} pages under site/")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
