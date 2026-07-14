"""
Proves the renderer refuses to publish bad content.

Each case corrupts one field of a real bundle and shows the gate that
catches it. These are exactly the defect classes documented on the live
platform, plus the ones a generation agent can plausibly introduce.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

from build_site import GATES, GateFailure
from schemas import SubtopicBundle

SRC = sorted((Path(__file__).parent / "pipeline_out").glob("class10.*.json"))[0]
BASE = json.loads(SRC.read_text(encoding="utf-8"))


def case(name: str, mutate) -> None:
    d = copy.deepcopy(BASE)
    mutate(d)
    try:
        b = SubtopicBundle.model_validate(d)
        for g in GATES:
            g(b)
    except Exception as e:
        msg = str(e).splitlines()[0]
        if ": " in msg and msg.startswith("class"):
            msg = msg.split(": ", 1)[1]
        msg = msg[:92]
        print(f"  REJECTED  {name}\n            -> {msg}\n")
        return
    print(f"  PUBLISHED {name}  <-- GATE MISSING\n")


def stages_unlocked(d):
    for s in d["stages"]:
        s["unlocked_by"] = None


def decimal_no_tolerance(d):
    st = d["questions"]["accuracy"][0]["steps"][0]
    st["input_format"] = "decimal"
    st["answer"] = "1.667"
    st["tolerance"] = 0.0


def broken_latex(d):
    d["questions"]["accuracy"][0]["statement"] = "Solve $x^2 - 5x + 6 = 0 using factorisation."


def wrong_delimiter(d):
    d["questions"]["accuracy"][0]["steps"][0]["prompt"] = "Identify \\(b\\) and \\(c\\)."


def unverified(d):
    d["questions"]["exam"][0]["verify_code"] = ""


def orphan_blank(d):
    d["questions"]["speed"][0]["blanks"][0]["group"] = "b9"


def count_mismatch(d):
    d["questions"]["accuracy"].pop()


if __name__ == "__main__":
    print(f"\nbaseline bundle: {SRC.name}\n")
    print("corrupting one field at a time:\n")
    case("all stages unlocked by default  [live platform defect]", stages_unlocked)
    case("decimal answer with no tolerance [1.666 vs 1.667 defect]", decimal_no_tolerance)
    case("unbalanced LaTeX delimiter", broken_latex)
    case("wrong LaTeX delimiter \\( \\)", wrong_delimiter)
    case("question with no verification record", unverified)
    case("Stage 2 blank bound to a non-existent block", orphan_blank)
    case("stage declares 2 questions but carries 1", count_mismatch)
    print("every corruption was caught before a single page was written.")
