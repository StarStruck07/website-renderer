"""
The contract between the two systems.

The LangGraph pipeline emits SubtopicBundle objects.
The renderer consumes them and knows nothing else.
No LLM ever sees this file; no template ever sees a model.
"""
from __future__ import annotations

from typing import Literal, Optional
from pydantic import BaseModel, Field, field_validator
import hashlib
import json
import re
import unicodedata

STAGE_SEGMENT = {1: "accuracy", 2: "speed", 3: "exam"}
STAGE_TITLE = {
    1: "Stage 1: Accuracy",
    2: "Stage 2: Speed & Accuracy",
    3: "Stage 3: Exam / Board Level",
}


# ---------------------------------------------------------------- slugs

def slugify(text: str) -> str:
    t = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    t = t.lower()
    t = re.sub(r"[^a-z0-9]+", "-", t)
    return re.sub(r"-{2,}", "-", t).strip("-")


def content_hash(payload: dict) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()[:16]


# ---------------------------------------------------------------- pieces

class Breadcrumb(BaseModel):
    label: str
    href: str


class Step(BaseModel):
    """Stage 1: one step, one page-state."""
    prompt: str                 # LaTeX allowed, $...$ convention
    answer: str
    input_format: Literal["integer", "pair", "decimal", "expression"]
    input_hint: str             # "Answer (Example: 4,-21)"
    tolerance: float = 0.0
    hint: str
    audio_script: str


class Blank(BaseModel):
    """Stage 2: a span-level blank inside the continuous solution."""
    id: str
    label: str                  # e.g. "a =", "p + q ="
    suffix: str = ""            # e.g. "(coefficient of x^2)"
    answer: str
    input_format: Literal["integer", "pair", "decimal", "expression"]
    tolerance: float = 0.0
    group: str                  # which solution block it sits in


class SolutionBlock(BaseModel):
    """Stage 2: a titled block of the continuous worked solution."""
    id: str
    title: str
    lines: list[str] = Field(default_factory=list)   # static LaTeX lines


class Question(BaseModel):
    id: str
    stage: Literal[1, 2, 3]
    statement: str

    steps: list[Step] = Field(default_factory=list)          # stage 1
    blocks: list[SolutionBlock] = Field(default_factory=list)  # stage 2
    blanks: list[Blank] = Field(default_factory=list)         # stage 2

    final_answer: Optional[str] = None                        # stage 3
    input_format: Optional[str] = None                        # stage 3
    input_hint: Optional[str] = None
    tolerance: float = 0.0

    hint: str = ""
    audio_script: str = ""
    verify_code: str = ""       # the SymPy / LLM-judge record that passed

    @field_validator("statement")
    @classmethod
    def latex_balanced(cls, v: str) -> str:
        if v.count("$") % 2 != 0:
            raise ValueError(f"unbalanced $ delimiters in statement: {v!r}")
        return v


class StageConfig(BaseModel):
    stage: Literal[1, 2, 3]
    title: str
    blurb: str
    bullets: list[str]
    min_accuracy: int = 80
    time_limit_label: str
    unlocked_by: Optional[Literal["accuracy", "speed"]] = None
    question_count: int


class TopicRecall(BaseModel):
    """The 'Quick Topic Recall' card. Worked example is REUSED from a
    verified Stage 1 solution, never regenerated."""
    key_formula: str
    variable_definitions: list[str]
    worked_example: list[str]


class FAQ(BaseModel):
    q: str
    a: str


# ---------------------------------------------------------------- bundle

class SubtopicBundle(BaseModel):
    schema_version: int = 1
    node_id: str

    class_no: int
    chapter: str
    chapter_title: str
    topic: str
    topic_title: str
    subtopic: str
    subtopic_title: str

    description: str
    seo_title: str
    seo_description: str

    recall: TopicRecall
    faqs: list[FAQ]
    stages: list[StageConfig]
    questions: dict[str, list[Question]]     # "accuracy" | "speed" | "exam"

    content_hash: str = ""

    # routes are derived, never authored
    @property
    def base_route(self) -> str:
        return (f"/practice/class-{self.class_no}/mathematics/"
                f"{self.chapter}/{self.topic}/{self.subtopic}")

    @property
    def stages_route(self) -> str:
        return self.base_route + "/stages"

    def questions_route(self, stage: int) -> str:
        return self.base_route + f"/questions/{STAGE_SEGMENT[stage]}"

    def breadcrumbs(self, tail: str) -> list[Breadcrumb]:
        return [
            Breadcrumb(label=f"Class {self.class_no}",
                       href=f"/practice/class-{self.class_no}"),
            Breadcrumb(label=self.chapter_title,
                       href=f"/practice/class-{self.class_no}/mathematics/{self.chapter}"),
            Breadcrumb(label=self.topic_title,
                       href=f"/practice/class-{self.class_no}/mathematics/"
                            f"{self.chapter}/{self.topic}/sub-topics"),
            Breadcrumb(label=self.subtopic_title, href=self.stages_route),
            Breadcrumb(label=tail, href=""),
        ]
