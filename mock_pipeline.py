"""
STAND-IN for the LangGraph pipeline.

This file fakes nothing about the *renderer*. It only stands in for the
agents you already have (context -> topic -> subtopic -> generate -> solve
-> verify -> blank-plan -> blank-verify) plus the two new agents
(page_copy, copy_verification).

Every object it emits is a real, schema-valid SubtopicBundle. Swap this
module for the real graph and the renderer does not change one line.
"""
from __future__ import annotations

import json
from pathlib import Path

from schemas import (
    Blank, FAQ, Question, SolutionBlock, StageConfig, Step,
    SubtopicBundle, TopicRecall, content_hash, slugify,
)

OUT = Path(__file__).parent / "pipeline_out"


# ---------------------------------------------------------------- helpers

def poly(b: int, c: int) -> str:
    """Render x^2 + bx + c with correct signs."""
    bt = "" if b == 0 else (f" + {b}x" if b > 0 else f" - {abs(b)}x")
    ct = "" if c == 0 else (f" + {c}" if c > 0 else f" - {abs(c)}")
    return f"x^2{bt}{ct} = 0"


def factored(p: int, q: int) -> str:
    def f(v):
        return f"(x + {v})" if v > 0 else f"(x - {abs(v)})"
    return f"{f(p)}{f(q)} = 0"


def make_stage1(qid: str, r1: int, r2: int) -> Question:
    """Four ordered steps. Mirrors the Stage 1 pages in the screenshots."""
    b, c = -(r1 + r2), r1 * r2
    p, q = -r1, -r2          # the split values that appear in the factors
    eq = poly(b, c)
    return Question(
        id=qid, stage=1,
        statement=f"Solve ${eq}$ using factorisation.",
        steps=[
            Step(prompt="Identify $b$ and $c$. Enter as $b, c$.",
                 answer=f"{b},{c}", input_format="pair",
                 input_hint="Answer (Example: 4,-21)",
                 hint="Compare the equation with $ax^2 + bx + c = 0$.",
                 audio_script=f"Compare with a x squared plus b x plus c. "
                              f"Here b is {b} and c is {c}."),
            Step(prompt=f"Find $p$ and $q$ with $p + q = {b}$ and "
                        f"$p \\times q = {c}$. Enter as $p, q$.",
                 answer=f"{p},{q}", input_format="pair",
                 input_hint="Answer (Example: 3,-7)",
                 hint=f"You need two numbers whose product is ${c}$ and "
                      f"whose sum is ${b}$.",
                 audio_script="Look for a factor pair of c that adds up to b."),
            Step(prompt=f"Write the factored form. For $p = {p}$ and $q = {q}$: "
                        f"${factored(p, q)}$. Verify by expanding, enter $b$ "
                        f"of the expanded form.",
                 answer=str(b), input_format="integer",
                 input_hint="Answer (Enter the coefficient of x in the expanded form)",
                 hint="Expand the brackets and read off the coefficient of $x$.",
                 audio_script="Expand and check the middle coefficient matches b."),
            Step(prompt=f"Solve ${factored(p, q)}$. Enter both roots as $x_1, x_2$.",
                 answer=f"{min(r1, r2)},{max(r1, r2)}", input_format="pair",
                 input_hint="Answer (Two integers, e.g. -3,7)",
                 hint="A product is zero when one of its factors is zero.",
                 audio_script="Set each bracket to zero and solve."),
        ],
        verify_code=f"assert set(solve(x**2 + ({b})*x + ({c}), x)) == "
                    f"{{{r1}, {r2}}}",
    )


def make_stage2(qid: str, r1: int, r2: int) -> Question:
    """Continuous worked solution with span-level blanks. Mirrors Stage 2."""
    b, c = -(r1 + r2), r1 * r2
    p, q = -r1, -r2
    eq = poly(b, c)
    sign_note = "note c < 0" if c < 0 else "constant term"
    return Question(
        id=qid, stage=2,
        statement=f"Solve ${eq}$ using factorisation.",
        blocks=[
            SolutionBlock(id="b1", title="Step 1: Identify the coefficients"),
            SolutionBlock(id="b2", title="Step 2: Find factor pair p and q"),
            SolutionBlock(id="b3", title="Step 3: Write the factored form",
                          lines=[]),
            SolutionBlock(id="b4", title="Step 4: Solve each factor"),
        ],
        blanks=[
            Blank(id="a", label="$a =$", suffix="(coefficient of x²)",
                  answer="1", input_format="integer", group="b1"),
            Blank(id="b", label="$b =$", suffix="(coefficient of x)",
                  answer=str(b), input_format="integer", group="b1"),
            Blank(id="c", label="$c =$", suffix=f"({sign_note})",
                  answer=str(c), input_format="integer", group="b1"),
            Blank(id="sum", label="$p + q =$", suffix="(must equal b)",
                  answer=str(b), input_format="integer", group="b2"),
            Blank(id="prod", label="$p \\times q =$",
                  suffix="(must equal c, since a = 1)",
                  answer=str(c), input_format="integer", group="b2"),
            Blank(id="p", label="$p =$", suffix="",
                  answer=str(p), input_format="integer", group="b2"),
            Blank(id="q", label="$q =$", suffix="",
                  answer=str(q), input_format="integer", group="b2"),
            Blank(id="fac", label=f"$(x +$", suffix=f"$)(x {'+' if q>0 else '-'} {abs(q)}) = 0$",
                  answer=str(p), input_format="integer", group="b3"),
            Blank(id="root1", label=f"$x {'+' if p>0 else '-'} {abs(p)} = 0 "
                                    f"\\rightarrow x =$",
                  answer=str(r1), input_format="integer", group="b4"),
            Blank(id="root2", label=f"$x {'+' if q>0 else '-'} {abs(q)} = 0 "
                                    f"\\rightarrow x =$",
                  answer=str(r2), input_format="integer", group="b4"),
        ],
        hint="Split the middle term, then set each factor to zero.",
        verify_code=f"assert set(solve(x**2 + ({b})*x + ({c}), x)) == "
                    f"{{{r1}, {r2}}}",
    )


def make_stage3(qid: str, r1: int, r2: int) -> Question:
    b, c = -(r1 + r2), r1 * r2
    return Question(
        id=qid, stage=3,
        statement=f"Solve ${poly(b, c)}$ using factorisation. "
                  f"Enter the roots as $a, b$.",
        final_answer=f"{min(r1, r2)},{max(r1, r2)}",
        input_format="pair",
        input_hint="Enter your answer",
        hint="Factorise by splitting the middle term.",
        verify_code=f"assert set(solve(x**2 + ({b})*x + ({c}), x)) == "
                    f"{{{r1}, {r2}}}",
    )


def stage_configs() -> list[StageConfig]:
    return [
        StageConfig(
            stage=1, title="Stage 1: Accuracy",
            blurb="Guided concept-building questions focused on method "
                  "correctness with no time pressure.",
            bullets=["Step-by-step guided questions", "Small subjective checks"],
            time_limit_label="No time limit",
            unlocked_by=None, question_count=2),
        StageConfig(
            stage=2, title="Stage 2: Speed & Accuracy",
            blurb="Timed fluency practice with reduced guidance while "
                  "preserving correctness.",
            bullets=["Timed fill-in-the-blank factorisation flow",
                     "Minimal guidance solving"],
            time_limit_label="90% of Stage 1 completion time",
            unlocked_by="accuracy", question_count=2),
        StageConfig(
            stage=3, title="Stage 3: Exam Stage",
            blurb="Exam-pattern questions mapped to board-style framing and "
                  "time pressure.",
            bullets=["Board exam style subjective questions",
                     "Sample/PYQ pattern style prompts"],
            time_limit_label="90% of Stage 2 completion time",
            unlocked_by="speed", question_count=2),
    ]


# ---------------------------------------------------------------- taxonomy

TAXONOMY = {
    "class_no": 10,
    "chapter_title": "Quadratic Equations",
    "chapter_desc": "Solve quadratic equations by factorization, completing "
                    "the square, and the quadratic formula.",
    "topics": [
        {
            "title": "Factorisation Method",
            "desc": "Split the middle term and factorise to solve quadratic "
                    "equations with stage-wise mastery.",
            "subtopics": [
                ("Monic Quadratics (a = 1)",
                 "Solve equations of form x^2 + bx + c = 0 using "
                 "split-and-factorize with guided reasoning.",
                 [(2, 3), (3, 5), (1, 6)]),
                ("Word Problems to Quadratics",
                 "Convert contextual statements into quadratic equations and "
                 "solve using factorisation method.",
                 [(7, 8), (4, 6), (5, 9)]),
                ("a = 1, Both Roots Positive",
                 "Equations where b < 0 and c > 0 — both roots are positive "
                 "integers. Find a pair that multiplies to c and sums to |b|.",
                 [(2, 3), (4, 5), (3, 7)]),
                ("a = 1, One Root Positive, One Negative",
                 "Equations where c < 0 — one root is positive and one is "
                 "negative. The sign of b tells which root has greater "
                 "magnitude.",
                 [(5, -2), (4, -3), (6, -1)]),
                ("a = 1, Both Roots Negative",
                 "Equations where b > 0 and c > 0 — both roots are negative "
                 "integers. Find two positive numbers that add to b and "
                 "multiply to c.",
                 [(-3, -5), (-2, -6), (-4, -4)]),
                ("a = 1, One Root Is Zero (c = 0)",
                 "Equations with no constant term — one root is always zero. "
                 "Factor out x directly and solve the remaining linear factor.",
                 [(0, 4), (0, -7), (0, 3)]),
                ("a = 1, Equal and Opposite Roots (b = 0)",
                 "Equations with no middle term — roots are +k and -k. "
                 "Recognise the difference of squares pattern.",
                 [(3, -3), (5, -5), (2, -2)]),
            ],
        },
        {
            "title": "Quadratic Formula",
            "desc": "Apply x = (-b ± √(b²-4ac)) / 2a to solve any quadratic "
                    "equation with guided stage-wise practice.",
            "subtopics": [
                ("Integer Roots via Formula",
                 "Apply the quadratic formula where the discriminant is a "
                 "perfect square.",
                 [(2, 5), (1, 4), (3, 6)]),
                ("Nature of Roots from Discriminant",
                 "Read off the sign of b² - 4ac to classify the roots without "
                 "solving.",
                 [(2, 2), (1, 1), (4, 4)]),
            ],
        },
        {
            "title": "Completing the Square Method",
            "desc": "Rewrite x² + bx + c = 0 as (x + b/2)² = k and read off "
                    "the roots directly — with sub-topics from integer roots "
                    "to equal and zero roots.",
            "subtopics": [
                ("Integer Roots by Completing the Square",
                 "Complete the square on a monic quadratic with integer roots.",
                 [(1, 5), (2, 6), (3, 4)]),
                ("Equal Roots by Completing the Square",
                 "Perfect square trinomials where both roots coincide.",
                 [(3, 3), (5, 5), (2, 2)]),
            ],
        },
        {
            "title": "Word Problems on Quadratic Equations",
            "desc": "Convert real-world contexts — consecutive integers, "
                    "rectangle areas, ages, and speed-distance-time — into "
                    "quadratic equations and solve with stage-wise guided "
                    "practice.",
            "subtopics": [
                ("Consecutive Integer Problems",
                 "Model products of consecutive integers as a quadratic and "
                 "select the feasible root.",
                 [(7, -8), (6, -7), (5, -6)]),
                ("Rectangle Area Problems",
                 "Translate area and perimeter conditions into a quadratic in "
                 "one dimension.",
                 [(4, -9), (6, -10), (5, -12)]),
            ],
        },
    ],
}

FAQS = [
    FAQ(q="Interesting fact about quadratic equations",
        a="Methods for solving quadratics appear on Babylonian clay tablets "
          "from around 2000 BC, long before algebraic notation existed."),
    FAQ(q="In which competitive exams are quadratic equations tested?",
        a="They appear in JEE Main, NTSE, olympiad screening rounds, and in "
          "the quantitative sections of most aptitude tests."),
    FAQ(q="Why do students find quadratic equation word problems difficult?",
        a="The algebra is rarely the obstacle. The difficulty is translating "
          "the sentence into an equation and then discarding the root that "
          "does not fit the context."),
    FAQ(q="What is the most common mistake in quadratic equation word problems?",
        a="Accepting a negative or fractional root for a quantity that must "
          "be a positive whole number, such as an age or a count of objects."),
    FAQ(q="Are quadratic equation word problems asked in CBSE board exams?",
        a="Yes. They are a recurring 3-mark or 4-mark question in the Class 10 "
          "board paper."),
    FAQ(q="How do I start solving a quadratic word problem?",
        a="Name the unknown, write every other quantity in terms of it, then "
          "turn the one condition you have not used yet into an equation."),
]


def recall_for(topic_title: str, sample: Question) -> TopicRecall:
    """The worked example is LIFTED from a verified Stage 1 question.
    It is not regenerated, so it inherits that question's verification."""
    return TopicRecall(
        key_formula="Split $b$ into $p + q$ with $p \\times q = a \\cdot c$, "
                    "then factorise and set each factor to zero",
        variable_definitions=[
            "$a, b, c$: coefficients of the quadratic",
            "$p, q$: the split values, $p + q = b$ and $p \\times q = c$",
            "Root: a value of $x$ that makes the expression zero",
        ],
        worked_example=[sample.statement] +
                       [f"{s.prompt.split('.')[0]} $\\Rightarrow$ ${s.answer}$"
                        for s in sample.steps],
    )


# ---------------------------------------------------------------- emit

def build() -> None:
    OUT.mkdir(exist_ok=True)
    for f in OUT.glob("*.json"):
        f.unlink()

    cls = TAXONOMY["class_no"]
    chap = slugify(TAXONOMY["chapter_title"])

    manifest = {
        "class_no": cls,
        "chapter": chap,
        "chapter_title": TAXONOMY["chapter_title"],
        "chapter_desc": TAXONOMY["chapter_desc"],
        "topics": [],
    }

    for t in TAXONOMY["topics"]:
        tslug = slugify(t["title"])
        manifest["topics"].append({
            "topic": tslug, "topic_title": t["title"], "desc": t["desc"],
            "subtopics": [{"subtopic": slugify(s[0]), "subtopic_title": s[0],
                           "desc": s[1]} for s in t["subtopics"]],
        })

        for title, desc, roots in t["subtopics"]:
            sslug = slugify(title)
            node_id = f"class{cls}.{chap}.{tslug}.{sslug}"

            s1 = [make_stage1(f"{node_id}.s1.{i}", *r)
                  for i, r in enumerate(roots[:2])]
            s2 = [make_stage2(f"{node_id}.s2.{i}", *r)
                  for i, r in enumerate(roots[:2])]
            s3 = [make_stage3(f"{node_id}.s3.{i}", *r)
                  for i, r in enumerate(roots[1:3])]

            bundle = SubtopicBundle(
                node_id=node_id,
                class_no=cls,
                chapter=chap, chapter_title=TAXONOMY["chapter_title"],
                topic=tslug, topic_title=t["title"],
                subtopic=sslug, subtopic_title=title,
                description=desc,
                seo_title=f"Class {cls} {TAXONOMY['chapter_title']} — "
                          f"{title} Practice Questions",
                seo_description=desc[:155],
                recall=recall_for(t["title"], s1[0]),
                faqs=FAQS,
                stages=stage_configs(),
                questions={"accuracy": s1, "speed": s2, "exam": s3},
            )
            payload = bundle.model_dump(mode="json", exclude={"content_hash"})
            bundle.content_hash = content_hash(payload)

            path = OUT / f"{node_id}.json"
            path.write_text(bundle.model_dump_json(indent=2), encoding="utf-8")

    (OUT / "_manifest.json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8")

    n = len(list(OUT.glob("*.json"))) - 1
    print(f"pipeline_out: {n} subtopic bundles + manifest")


if __name__ == "__main__":
    build()
