"""
The rendering system. Reads verified bundles, writes static pages.

NO MODEL IS CALLED ANYWHERE IN THIS FILE. It is a compiler.
A layout change is one template edit, not 10,000 regenerations.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from schemas import STAGE_SEGMENT, SubtopicBundle, slugify

# Gating is a render-time policy, not a property of the content.
# The bundles still declare the true unlocked_by chain and the gate still
# enforces it. This only decides whether the built site APPLIES it.
#   SMARTSA_GATING=on python build_site.py   -> real gating (demo the rule)
#   python build_site.py                     -> everything open (default now)
GATING = os.getenv("SMARTSA_GATING", "off").lower() == "on"

ROOT = Path(__file__).parent
BUNDLES = ROOT / "pipeline_out"
TPL = ROOT / "render" / "templates"
STATIC = ROOT / "render" / "static"
SITE = ROOT / "site"
REGISTRY = ROOT / "slug_registry.json"

WORDS = {3: "Three", 4: "Four", 5: "Five", 6: "Six",
         7: "Seven", 8: "Eight", 9: "Nine", 10: "Ten"}

# Full CBSE class-10 chapter list, so the index looks like the real site.
# Only chapters we have bundles for are clickable.
CHAPTERS = [
    ("Real Numbers", "Real numbers, Euclid's division lemma, fundamental theorem of arithmetic, rational and irrational numbers."),
    ("Polynomials", "Zeros of polynomials, relationship between zeros and coefficients, and graphical representation."),
    ("Pair of Linear Equations in Two Variables", "Graphical and algebraic methods of solving simultaneous linear equations."),
    ("Quadratic Equations", "Solve quadratic equations by factorization, completing the square, and the quadratic formula."),
    ("Arithmetic Progressions", "General term, nth term, and sum of arithmetic progressions with real-life applications."),
    ("Triangles", "Similarity of triangles, Pythagoras theorem, and practical applications."),
    ("Coordinate Geometry", "Distance formula, section formula, and area of triangles."),
    ("Trigonometry (Introduction & Identities)", "Trigonometric ratios, identities, and their applications."),
    ("Heights and Distances", "Applications of trigonometry to calculate heights and distances."),
    ("Circles", "Tangents to a circle and the number of tangents from a point."),
    ("Constructions", "Geometrical constructions involving triangles and tangents."),
    ("Areas Related to Circles", "Areas of sectors and segments of circles."),
    ("Surface Areas and Volumes", "Surface area and volume of solids like cones, spheres, and combinations."),
    ("Statistics", "Mean, median, mode of grouped data, and graphical representation."),
    ("Probability", "Basic probability concepts and simple probability calculations."),
]


class GateFailure(Exception):
    pass


# ------------------------------------------------------------------ gates

def gate_latex(bundle: SubtopicBundle) -> None:
    """Delimiter convention is $...$ inline. Anything else is rejected."""
    fields = [bundle.description, bundle.recall.key_formula]
    fields += bundle.recall.variable_definitions + bundle.recall.worked_example
    for qs in bundle.questions.values():
        for q in qs:
            fields.append(q.statement)
            fields += [s.prompt for s in q.steps] + [s.hint for s in q.steps]
            fields += [b.label for b in q.blanks]
    for f in fields:
        if f.count("$") % 2:
            raise GateFailure(f"{bundle.node_id}: unbalanced $ in {f!r}")
        if "\\(" in f or "\\[" in f:
            raise GateFailure(f"{bundle.node_id}: wrong LaTeX delimiter in {f!r}")


def gate_stages(bundle: SubtopicBundle) -> None:
    seen = {c.stage for c in bundle.stages}
    if seen != {1, 2, 3}:
        raise GateFailure(f"{bundle.node_id}: stages must be exactly 1,2,3")
    for c in bundle.stages:
        seg = STAGE_SEGMENT[c.stage]
        got = len(bundle.questions.get(seg, []))
        if got != c.question_count:
            raise GateFailure(
                f"{bundle.node_id}: {seg} declares {c.question_count} "
                f"questions but carries {got}")
    # gating must be declared, or the stages-unlocked-by-default bug returns
    by = {c.stage: c.unlocked_by for c in bundle.stages}
    if by[1] is not None or by[2] != "accuracy" or by[3] != "speed":
        raise GateFailure(f"{bundle.node_id}: stage gating chain is wrong")


def gate_answers(bundle: SubtopicBundle) -> None:
    """Every answerable field declares a format and a tolerance.
    This is what closes the 1.666 vs 1.667 truncation defect."""
    for seg, qs in bundle.questions.items():
        for q in qs:
            targets = ([(s.input_format, s.tolerance, s.answer) for s in q.steps]
                       + [(b.input_format, b.tolerance, b.answer) for b in q.blanks])
            if q.final_answer is not None:
                targets.append((q.input_format, q.tolerance, q.final_answer))
            if not targets:
                raise GateFailure(f"{q.id}: no answerable field")
            for fmt, tol, ans in targets:
                if fmt is None:
                    raise GateFailure(f"{q.id}: missing input_format")
                if fmt == "decimal" and tol <= 0:
                    raise GateFailure(
                        f"{q.id}: decimal answer {ans!r} needs a tolerance")


def gate_blanks(bundle: SubtopicBundle) -> None:
    """Every Stage 2 blank binds to a real solution block, and every block
    that expects input has at least one blank."""
    for q in bundle.questions.get("speed", []):
        block_ids = {b.id for b in q.blocks}
        for bl in q.blanks:
            if bl.group not in block_ids:
                raise GateFailure(
                    f"{q.id}: blank {bl.id!r} binds to unknown block {bl.group!r}")
        ids = [bl.id for bl in q.blanks]
        if len(ids) != len(set(ids)):
            raise GateFailure(f"{q.id}: duplicate blank ids")
        if not q.blanks:
            raise GateFailure(f"{q.id}: stage 2 question with no blanks")


def gate_verified(bundle: SubtopicBundle) -> None:
    """Nothing renders unless it carries a verification record."""
    for qs in bundle.questions.values():
        for q in qs:
            if not q.verify_code.strip():
                raise GateFailure(f"{q.id}: no verification record, refusing to publish")


GATES = [gate_latex, gate_stages, gate_answers, gate_blanks, gate_verified]


# ------------------------------------------------------------------ slugs

def load_registry() -> dict:
    if REGISTRY.exists():
        return json.loads(REGISTRY.read_text())
    return {}


def check_slug_stability(bundles: list[SubtopicBundle]) -> dict:
    """A changed slug is a dead link. The registry pins node_id -> route.
    New nodes are added; changed routes are reported, never silently applied."""
    reg = load_registry()
    drift = []
    for b in bundles:
        old = reg.get(b.node_id)
        if old and old != b.base_route:
            drift.append((b.node_id, old, b.base_route))
        reg[b.node_id] = b.base_route
    if drift:
        for node, old, new in drift:
            print(f"  SLUG DRIFT {node}\n    was {old}\n    now {new}", file=sys.stderr)
        raise GateFailure("slug drift detected — add a redirect or revert the title")
    REGISTRY.write_text(json.dumps(reg, indent=2))
    return reg


# ------------------------------------------------------------------ render

def load_bundles() -> tuple[dict, list[SubtopicBundle]]:
    manifest = json.loads((BUNDLES / "_manifest.json").read_text())
    bundles = [SubtopicBundle.model_validate_json(p.read_text(encoding="utf-8"))
               for p in sorted(BUNDLES.glob("*.json")) if p.name != "_manifest.json"]
    return manifest, bundles


def write(route: str, html: str, pages: list) -> None:
    out = SITE / route.strip("/") / "index.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")
    pages.append(route)


def main() -> int:
    manifest, bundles = load_bundles()

    print(f"loaded {len(bundles)} bundles")

    # --- gates -------------------------------------------------------
    failures = 0
    for b in bundles:
        for g in GATES:
            try:
                g(b)
            except GateFailure as e:
                print(f"  GATE FAIL: {e}", file=sys.stderr)
                failures += 1
    routes = [b.base_route for b in bundles]
    if len(routes) != len(set(routes)):
        print("  GATE FAIL: duplicate routes", file=sys.stderr)
        failures += 1
    try:
        check_slug_stability(bundles)
    except GateFailure as e:
        print(f"  GATE FAIL: {e}", file=sys.stderr)
        failures += 1

    if failures:
        print(f"\n{failures} gate failure(s). NOTHING PUBLISHED.", file=sys.stderr)
        return 1
    print(f"all {len(GATES) + 2} gates passed on every bundle")

    # --- render ------------------------------------------------------
    if SITE.exists():
        shutil.rmtree(SITE)
    SITE.mkdir()
    shutil.copytree(STATIC, SITE / "static")

    env = Environment(loader=FileSystemLoader(TPL),
                      autoescape=select_autoescape(["html"]))
    env.filters["url"] = lambda p: p if p.startswith("http") else p
    env.filters["word"] = lambda n: WORDS.get(int(n), str(n))

    pages: list[str] = []
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    ctx = dict(build_time=now, page_count="…", gating=GATING)

    cls = manifest["class_no"]
    chap = manifest["chapter"]
    chapter_href = f"/practice/class-{cls}/mathematics/{chap}"
    ready = {manifest["chapter_title"]}   # chapters we actually have bundles for

    def chapter_rows():
        # Every chapter is reachable. Ones with bundles go to the real topic
        # list; the rest go to a stub page so nothing dead-ends.
        rows = []
        for i, (title, desc) in enumerate(CHAPTERS, start=1):
            href = (chapter_href if title in ready
                    else f"/practice/class-{cls}/mathematics/{slugify(title)}")
            rows.append(dict(no=i, title=title, desc=desc, href=href))
        return rows

    # /practice  and  /practice/class-N  (all classes selectable)
    t = env.get_template("class_index.html")
    write("/practice", t.render(
        seo_title="Free Practice Questions — SMARTSA",
        seo_description="Stage-wise CBSE mathematics practice for classes 3 to 10.",
        classes=list(range(3, 11)), selected=None,
        chapters=[], **ctx), pages)

    for c in range(3, 11):
        write(f"/practice/class-{c}", t.render(
            seo_title=f"Class {c} Mathematics Practice — SMARTSA",
            seo_description=f"Chapter-wise Class {c} mathematics practice.",
            classes=list(range(3, 11)), selected=c,
            chapters=chapter_rows() if c == cls else [], **ctx), pages)

    # chapter -> topics
    t = env.get_template("topics.html")
    topics = [dict(topic_title=tp["topic_title"], desc=tp["desc"],
                   href=f"{chapter_href}/{tp['topic']}/sub-topics")
              for tp in manifest["topics"]]
    write(chapter_href, t.render(
        seo_title=f"Class {cls} {manifest['chapter_title']} Practice — SMARTSA",
        seo_description=manifest["chapter_desc"],
        bundle_class=cls, chapter_title=manifest["chapter_title"],
        topics=topics, **ctx), pages)

    # topic -> subtopics
    t = env.get_template("subtopics.html")
    for tp in manifest["topics"]:
        subs = [dict(subtopic_title=s["subtopic_title"], desc=s["desc"],
                     href=f"{chapter_href}/{tp['topic']}/{s['subtopic']}/stages")
                for s in tp["subtopics"]]
        write(f"{chapter_href}/{tp['topic']}/sub-topics", t.render(
            seo_title=f"{tp['topic_title']} — Choose Sub-topic",
            seo_description=tp["desc"],
            chapter_href=chapter_href, topic_title=tp["topic_title"],
            subtopics=subs, **ctx), pages)

    # stub pages so nothing dead-ends: every other chapter of this class,
    # and the landing page of every other class.
    tstub = env.get_template("stub.html")
    for title, desc in CHAPTERS:
        if title in ready:
            continue
        write(f"/practice/class-{cls}/mathematics/{slugify(title)}", tstub.render(
            seo_title=f"Class {cls} {title} — SMARTSA",
            seo_description=desc, bundle_class=cls,
            chapter_title=title, chapter_desc=desc, **ctx), pages)

    for c in range(3, 11):
        if c == cls:
            continue
        write(f"/practice/class-{c}/mathematics", tstub.render(
            seo_title=f"Class {c} Mathematics — SMARTSA",
            seo_description=f"Class {c} practice.", bundle_class=c,
            chapter_title=f"Class {c} Mathematics",
            chapter_desc="No bundles generated for this class yet. "
                         "Point the pipeline at it and rebuild.", **ctx), pages)

    # subtopic -> stages, and the three question pages
    tstages = env.get_template("stages.html")
    tq = env.get_template("questions.html")

    for b in bundles:
        stages = []
        for cfg in b.stages:
            d = cfg.model_dump()
            d["href"] = b.questions_route(cfg.stage)
            stages.append(d)
        view = b.model_dump()
        view["stages"] = stages
        view["stages_route"] = b.stages_route

        write(b.stages_route, tstages.render(
            seo_title=b.seo_title, seo_description=b.seo_description,
            breadcrumbs=b.breadcrumbs(b.subtopic_title)[:-1],
            b=view, **ctx), pages)

        for cfg in b.stages:
            seg = STAGE_SEGMENT[cfg.stage]
            write(b.questions_route(cfg.stage), tq.render(
                seo_title=f"{b.seo_title} — {cfg.title}",
                seo_description=b.seo_description,
                breadcrumbs=b.breadcrumbs(cfg.title),
                b=view, stage=cfg.stage, cfg=cfg.model_dump(),
                blurb=cfg.blurb,
                seconds=0,
                questions=[q.model_dump() for q in b.questions[seg]],
                **ctx), pages)

    # sitemap
    (SITE / "sitemap.xml").write_text(
        "<?xml version='1.0' encoding='UTF-8'?>\n"
        "<urlset xmlns='http://www.sitemaps.org/schemas/sitemap/0.9'>\n"
        + "".join(f"  <url><loc>http://localhost:8000{r}</loc></url>\n"
                  for r in sorted(pages))
        + "</urlset>\n", encoding="utf-8")

    # rewrite the page counter now that we know it
    for p in SITE.rglob("index.html"):
        p.write_text(p.read_text(encoding="utf-8").replace("… pages", f"{len(pages)} pages"),
                     encoding="utf-8")

    print(f"rendered {len(pages)} pages -> site/")
    for r in pages[:4]:
        print(f"    {r}")
    print(f"    ... and {len(pages) - 4} more")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
