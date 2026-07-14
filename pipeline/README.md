# Coupling the LangGraph pipeline to the renderer

Your v2 graph state (models_v2 shape) -> SubtopicBundle -> pipeline_out/ -> site.

## Files

    graph_state.sample.json  EXACT shape one subtopic slice must have, using
                             your real models_v2 field names. This is the
                             contract. Make your graph emit this.
    to_bundle.py             adapter + idempotent emit() node. Reads Question /
                             SolutionStep / Blank / stage2 exactly as v2 emits.
    from_graph.py            batch: convert a directory of state files.
    page_copy.py             the two new agent nodes (page_copy, copy_verification).

## Prove it works right now (no graph, no LLM)

    python pipeline/to_bundle.py          # emits a bundle from the sample
    python build_site.py                  # renders it
    python serve.py

The sample is real-shaped: Stage 1 uses the solution steps, Stage 2 uses the
assembled continuous_solution with span blanks ([[BLANK:i]] markers), Stage 3
uses statement + final_answer. All three render.

## What your graph must produce per subtopic

One dict with:
  - class_no, chapter, topic, subtopic
  - variants: list, each { question, solution, solution_verification,
              blank_plan, blank_verification, stage2 }
  - page_copy: from the new page_copy agent

Field names inside each are your existing models_v2 names. If your stage2
assembly marks blanks differently from [[BLANK:i]], change the _BLANK_RE
regex and the marker split in to_bundle._stage2_question — that is the only
place that parses the marker.

## Wire emit into the graph

    from pipeline.page_copy import page_copy, copy_verification, route_copy
    from pipeline.to_bundle import emit

    graph.add_node("page_copy", page_copy)
    graph.add_node("copy_verification", copy_verification)
    graph.add_node("emit", emit)
    graph.add_edge("blank_verification", "page_copy")
    graph.add_edge("page_copy", "copy_verification")
    graph.add_conditional_edges("copy_verification", route_copy,
                                {"repair": "page_copy", "ok": "emit"})
    graph.add_edge("emit", END)

emit expects the WHOLE subtopic state (all variants). If your graph fans out
per-variant, collect the variants back into one dict before the emit node, or
call to_bundle once per subtopic after the fan-in.

## Two edits you own

1. call_llm / call_judge in page_copy.py -> your provider routing layer.
2. If your input_format / tolerance live on the questions, thread them through
   _stage1_question / _stage2_question instead of the defaults. Right now step
   results default to "expression" and blanks to "integer"; the gates will
   tell you the exact id if anything needs a real format.
