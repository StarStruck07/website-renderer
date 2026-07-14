"""Adapter: v2 LangGraph state (models_v2 shape) -> SubtopicBundle.

This is the ONLY file that knows both shapes. It reads the exact field
names your v2 pipeline emits:

  Question       : id, subtopic_name, method, statement, variant_index
  SolutionStep   : step_number, title, working, result, display,
                   values[{text, provenance}], hint, audio_script
  Solution       : question_id, method_used, final_answer, steps[]
  Blank          : step_number, answer, occurrence, prompt, hint, rationale
  BlankPlan      : question_id, blanks[]
  Stage2 (assemble.build_stage2): continuous_solution, blanks[]

The `state` here is one PER-SUBTOPIC slice with a `variants` list, each
variant carrying question + solution + verifications + blank_plan +
stage2, plus a top-level `page_copy`. See graph_state.sample.json.

Nothing upstream imports the renderer; nothing downstream imports the graph.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from schemas import (                       # noqa: E402
    Blank, FAQ, Question, SolutionBlock, StageConfig, Step,
    SubtopicBundle, TopicRecall, content_hash, slugify,
)

OUT = Path(__file__).resolve().parent.parent / "pipeline_out"

STAGE_CONFIGS = [
    StageConfig(stage=1, title="Stage 1: Accuracy",
                blurb="Guided concept-building questions focused on method "
                      "correctness with no time pressure.",
                bullets=["Step-by-step guided questions",
                         "Small subjective checks"],
                time_limit_label="No time limit",
                unlocked_by=None, question_count=2),
    StageConfig(stage=2, title="Stage 2: Speed & Accuracy",
                blurb="Timed fluency practice with reduced guidance while "
                      "preserving correctness.",
                bullets=["Timed fill-in-the-blank factorisation flow",
                         "Minimal guidance solving"],
                time_limit_label="90% of Stage 1 completion time",
                unlocked_by="accuracy", question_count=2),
    StageConfig(stage=3, title="Stage 3: Exam Stage",
                blurb="Exam-pattern questions mapped to board-style framing "
                      "and time pressure.",
                bullets=["Board exam style subjective questions",
                         "Sample/PYQ pattern style prompts"],
                time_limit_label="90% of Stage 2 completion time",
                unlocked_by="speed", question_count=2),
]

# --------------------------------------------------------------------------
# small helpers to turn plain-math strings into the $...$ the renderer wants.
# your pipeline stores plain math (LaTeX is a separate concern), so we wrap
# whole display lines and inline equation-like statements at the adapter.
# --------------------------------------------------------------------------

def _wrap(s: str) -> str:
    """Wrap a plain-math fragment in $...$ if it isn't already."""
    s = s.strip()
    if not s:
        return s
    if s.startswith("$") and s.endswith("$"):
        return s
    return f"${s}$"


def _statement_to_latex(stmt: str) -> str:
    """'Solve x^2 - x - 12 = 0 using factorisation.' ->
       'Solve $x^2 - x - 12 = 0$ using factorisation.'
    Wrap the equation-looking middle, leave prose alone."""
    m = re.search(r"([A-Za-z0-9()^{}+\-*/=.,\s]*=[^.]*?)(?=\s+using|\s*\.|$)", stmt)
    if m and "=" in m.group(1):
        eq = m.group(1).strip()
        return stmt.replace(eq, _wrap(eq), 1)
    return stmt


# --------------------------------------------------------------------------
# Stage 1: solution steps -> guided Step objects
# --------------------------------------------------------------------------

def _stage1_question(variant: dict) -> Question:
    q = variant["question"]
    sol = variant["solution"]
    steps = []
    for st in sol["steps"]:
        steps.append(Step(
            prompt=_wrap_prompt(st),
            answer=st["result"],
            input_format="expression",     # step results are free-form here
            input_hint="Answer",
            tolerance=0.0,
            hint=st["hint"],
            audio_script=st.get("audio_script", st["hint"]),
        ))
    return Question(
        id=f"{q['id']}.s1", stage=1,
        statement=_statement_to_latex(q["statement"]),
        steps=steps,
        verify_code=variant["solution_verification"]["record"],
    )


def _wrap_prompt(step: dict) -> str:
    """Show the step title as the ask, and the working as guidance."""
    return f"{step['title']}. {step['working']}"


# --------------------------------------------------------------------------
# Stage 2: continuous_solution + span blanks -> blocks + Blank objects.
# We turn each 'Step N: <display>' line of continuous_solution into one
# SolutionBlock, and each [[BLANK:i]] marker into a Blank bound to that block.
# --------------------------------------------------------------------------

_BLANK_RE = re.compile(r"\[\[BLANK:(\d+)\]\]")


def _stage2_question(variant: dict) -> Question:
    q = variant["question"]
    s2 = variant["stage2"]
    blank_meta = {b["index"]: b for b in s2["blanks"]}

    blocks: list[SolutionBlock] = []
    blanks: list[Blank] = []

    for line_no, raw_line in enumerate(s2["continuous_solution"].splitlines()):
        if not raw_line.strip():
            continue
        block_id = f"b{line_no}"
        # split "Step 3: (x + 3)(x - 4) = 0" into title + body
        if ":" in raw_line:
            title, body = raw_line.split(":", 1)
        else:
            title, body = f"Step {line_no + 1}", raw_line
        title, body = title.strip(), body.strip()

        idxs = [int(m.group(1)) for m in _BLANK_RE.finditer(body)]
        if idxs:
            # a line with blanks becomes a titled block; each marker a Blank.
            # keep the static text around the blank(s) as the block's line.
            static = _BLANK_RE.sub("____", body)
            blocks.append(SolutionBlock(id=block_id, title=title,
                                        lines=[_wrap(static)]))
            for i in idxs:
                bm = blank_meta[i]
                blanks.append(Blank(
                    id=f"{block_id}_{i}",
                    label=bm.get("prompt", f"blank {i}"),
                    suffix="",
                    answer=str(bm["answer"]),
                    input_format="integer" if _looks_int(bm["answer"]) else "expression",
                    tolerance=0.0,
                    group=block_id,
                ))
        else:
            # a fully-visible line becomes a static block (no input)
            blocks.append(SolutionBlock(id=block_id, title=title,
                                        lines=[_wrap(body)]))

    return Question(
        id=f"{q['id']}.s2", stage=2,
        statement=_statement_to_latex(q["statement"]),
        blocks=blocks, blanks=blanks,
        hint=variant.get("blank_plan", {}).get("blanks", [{}])[0].get("hint", ""),
        verify_code=variant["blank_verification"]["reason"]
                    or variant["solution_verification"]["record"],
    )


def _looks_int(v) -> bool:
    try:
        int(str(v))
        return True
    except ValueError:
        return False


# --------------------------------------------------------------------------
# Stage 3: statement + final_answer -> final-answer-only Question
# --------------------------------------------------------------------------

def _stage3_question(variant: dict) -> Question:
    q = variant["question"]
    sol = variant["solution"]
    fa = _final_answer_pair(sol["final_answer"])
    return Question(
        id=f"{q['id']}.s3", stage=3,
        statement=_statement_to_latex(q["statement"]) +
                  " Enter the roots as $a, b$.",
        final_answer=fa,
        input_format="pair" if "," in fa else "expression",
        input_hint="Enter your answer",
        tolerance=0.0,
        hint="Factorise by splitting the middle term.",
        verify_code=variant["solution_verification"]["record"],
    )


def _final_answer_pair(fa: str) -> str:
    """'x = -3, x = 4' -> '-3,4'. Falls back to the raw string."""
    nums = re.findall(r"-?\d+(?:\.\d+)?", fa)
    if len(nums) >= 2:
        vals = sorted(nums, key=float)
        return f"{vals[0]},{vals[-1]}"
    return fa


# --------------------------------------------------------------------------
# whole-subtopic assembly
# --------------------------------------------------------------------------

def to_bundle(state: dict) -> SubtopicBundle:
    cls = state["class_no"]
    chapter = state["chapter"]
    topic = state["topic"]
    subtopic = state["subtopic"]
    copy = state["page_copy"]
    variants = state["variants"]

    chap_s, top_s, sub_s = slugify(chapter), slugify(topic), slugify(subtopic)
    node_id = f"class{cls}.{chap_s}.{top_s}.{sub_s}"

    accuracy = [_stage1_question(v) for v in variants[:2]]
    speed    = [_stage2_question(v) for v in variants[:2]]
    exam     = [_stage3_question(v) for v in variants[:2]]

    # recall worked example is LIFTED from a verified Stage 1 solution
    src = accuracy[0]
    worked = [src.statement] + [
        f"{s.prompt.split('.')[0]} $\\Rightarrow$ {_wrap(s.answer)}"
        for s in src.steps
    ]

    b = SubtopicBundle(
        node_id=node_id, class_no=cls,
        chapter=chap_s, chapter_title=chapter,
        topic=top_s, topic_title=topic,
        subtopic=sub_s, subtopic_title=subtopic,
        description=copy["subtopic_description"],
        seo_title=copy["seo_title"],
        seo_description=copy["seo_description"],
        recall=TopicRecall(
            key_formula=copy["key_formula"],
            variable_definitions=copy["variable_definitions"],
            worked_example=worked,
        ),
        faqs=[FAQ(**f) for f in copy["faqs"]],
        stages=STAGE_CONFIGS,
        questions={"accuracy": accuracy, "speed": speed, "exam": exam},
    )
    b.content_hash = content_hash(
        b.model_dump(mode="json", exclude={"content_hash"}))
    return b


def emit(state: dict) -> dict:
    """LangGraph node. Idempotent: unchanged content is not rewritten."""
    OUT.mkdir(exist_ok=True)
    b = to_bundle(state)
    path = OUT / f"{b.node_id}.json"

    if path.exists():
        try:
            prev = SubtopicBundle.model_validate_json(
                path.read_text(encoding="utf-8"))
            if prev.content_hash == b.content_hash:
                return {"emitted": b.node_id, "skipped": True}
        except Exception:
            pass

    path.write_text(b.model_dump_json(indent=2), encoding="utf-8")
    return {"emitted": b.node_id, "skipped": False}


# --------------------------------------------------------------------------
# CLI: read a graph_state json (or the sample) and emit a bundle
# --------------------------------------------------------------------------

if __name__ == "__main__":
    src = sys.argv[1] if len(sys.argv) > 1 else \
        str(Path(__file__).parent / "graph_state.sample.json")
    state = json.loads(Path(src).read_text(encoding="utf-8"))
    state.pop("_comment", None)
    print("emit ->", emit(state))
    print(f"read: {src}")
    print("now run: python build_site.py")
