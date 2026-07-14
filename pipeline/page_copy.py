"""The two new agent nodes: page_copy and copy_verification.

page_copy writes the SURROUNDING copy a page needs but the question
generator does not emit: descriptions, SEO, the recall card's formula and
variable definitions, and the FAQs. It writes NO arithmetic, so it needs
no symbolic verifier -- only the judge check in copy_verification.

Wire downstream of blank_verification:

    graph.add_node("page_copy", page_copy)
    graph.add_node("copy_verification", copy_verification)
    graph.add_node("emit", emit)                     # from to_bundle.py

    graph.add_edge("blank_verification", "page_copy")
    graph.add_edge("page_copy", "copy_verification")
    graph.add_conditional_edges("copy_verification", route_copy,
                                {"repair": "page_copy", "ok": "emit"})
    graph.add_edge("emit", END)

`call_llm` and `call_judge` are stubs -- point them at your existing
multi-provider routing layer (Google AI Studio / Groq / Cerebras /
OpenRouter, Ollama fallback). The retry / rate-limit handling you already
have wraps these unchanged.
"""
from __future__ import annotations

import json

MAX_COPY_RETRIES = 3

PAGE_COPY_PROMPT = """You write the surrounding copy for a mathematics
practice page. You do NOT write questions, answers, or arithmetic.

Class: {class_no}
Chapter: {chapter}
Topic: {topic}
Sub-topic: {subtopic}
A sample verified question from this sub-topic (for context only):
{sample_statement}

Return ONLY a JSON object, no preamble, no markdown fences:
{{
  "subtopic_description": "one sentence, under 25 words, the skill this drills",
  "seo_title": "under 60 characters",
  "seo_description": "under 155 characters",
  "key_formula": "the method in one line",
  "variable_definitions": ["3 to 4 short lines"],
  "faqs": [{{"q": "...", "a": "..."}}]
}}

Rules:
- Exactly 6 FAQs.
- All mathematics uses $...$ delimiters. Never use \\( or \\[.
- Never state the answer to the sample question anywhere in the output.
{repair_note}"""

JUDGE_PROMPT = """You are checking page copy for a math practice page.
Reply ONLY with JSON: {{"ok": true}} or {{"ok": false, "reason": "..."}}.

Fail if ANY of these hold:
1. The copy states or strongly implies the answer to this sample question:
   {sample_statement}
   (its answer is: {sample_answer})
2. Any FAQ answer is off-topic for the sub-topic "{subtopic}".
3. Any math uses \\( or \\[ instead of $...$, or has an unbalanced $.
4. There are not exactly 6 FAQs.

Copy under review:
{copy_json}"""


def call_llm(prompt: str) -> str:
    """STUB. Replace with your provider-routing call. Returns raw text."""
    raise NotImplementedError("wire this to your LLM routing layer")


def call_judge(prompt: str) -> str:
    """STUB. Replace with your LLM-as-judge call. Returns raw text."""
    raise NotImplementedError("wire this to your judge call")


def _parse(raw: str) -> dict:
    raw = raw.strip()
    if raw.startswith("```"):
        raw = raw.split("```", 2)[1]
        raw = raw[4:] if raw.lower().startswith("json") else raw
    return json.loads(raw)


def page_copy(state: dict) -> dict:
    """LangGraph node. Produces state['page_copy'].
    Reads the first variant's question as the sample (models_v2 shape)."""
    sample = state["variants"][0]["question"]
    note = ""
    if state.get("copy_reject_reason"):
        note = ("\nYour previous attempt was rejected: "
                f"{state['copy_reject_reason']}. Fix exactly that.")
    raw = call_llm(PAGE_COPY_PROMPT.format(
        class_no=state["class_no"], chapter=state["chapter"],
        topic=state["topic"], subtopic=state["subtopic"],
        sample_statement=sample["statement"], repair_note=note))
    return {"page_copy": _parse(raw), "copy_reject_reason": None}


def copy_verification(state: dict) -> dict:
    """LangGraph node. Sets state['copy_ok'] and, on failure, a reason."""
    sample = state["variants"][0]
    verdict = _parse(call_judge(JUDGE_PROMPT.format(
        sample_statement=sample["question"]["statement"],
        sample_answer=sample["solution"]["final_answer"],
        subtopic=state["subtopic"],
        copy_json=json.dumps(state["page_copy"], ensure_ascii=False))))
    if verdict.get("ok"):
        return {"copy_ok": True, "copy_retries": state.get("copy_retries", 0)}
    return {"copy_ok": False,
            "copy_reject_reason": verdict.get("reason", "unspecified"),
            "copy_retries": state.get("copy_retries", 0) + 1}


def route_copy(state: dict) -> str:
    """Conditional edge: repair until the judge passes or the budget runs
    out, then emit regardless (bad copy is caught again by the build gates,
    and a human queue can pick up anything the judge could not fix)."""
    if state.get("copy_ok"):
        return "ok"
    if state.get("copy_retries", 0) >= MAX_COPY_RETRIES:
        return "ok"          # give up repairing; gates are the final backstop
    return "repair"
