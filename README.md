# Page Rendering PoC — SMARTSA practice section

Verified pipeline output compiled into the practice section
deterministically, at scale, with no model in the rendering path.

## Run the standalone demo

    pip install -r requirements.txt
    ./run.sh            # or: chmod +x run.sh first

Open <http://localhost:8000/practice/>.

Everything is open (no gating) and the header shows `user` / `0` coins.
To demo the real gating rule instead:

    SMARTSA_GATING=on python build_site.py

## Coupling to your LangGraph pipeline

The pipeline writes bundles to `pipeline_out/`; the renderer reads them.
Neither imports the other.

    pipeline/to_bundle.py    adapter: graph state -> SubtopicBundle + emit() node
    pipeline/page_copy.py    the two new agent nodes (page_copy, copy_verification)
    pipeline/smoke_test.py   feeds a graph-shaped state through the adapter, no LLM

Prove the seam works without touching your graph:

    python pipeline/smoke_test.py    # writes one bundle from a fake state
    python build_site.py             # renders it alongside the rest

### Wiring into the real graph

Downstream of `blank_verification`:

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

Then:

    python -m your_graph_runner --class 10 --chapter "Quadratic Equations"
    python build_site.py

Two edits are all you own:
  1. `call_llm` / `call_judge` in page_copy.py -> your provider routing.
  2. the `_step` / `_blank` / `_question` key names in to_bundle.py ->
     your actual state dict keys.

Everything else is stable. `build_site.py` never changes.

## What each file is

| file | role | model |
|---|---|---|
| `schemas.py` | the contract between the two systems | no |
| `mock_pipeline.py` | stand-in for the graph; emits real bundles | (would be) |
| `pipeline/to_bundle.py` | adapter + idempotent emit() node | no |
| `pipeline/page_copy.py` | the two new agent nodes | yes |
| `pipeline/smoke_test.py` | proves the adapter end to end, no LLM | no |
| `build_site.py` | validation gates + renderer. A compiler. | **no** |
| `test_gates.py` | corrupts bundles, shows each rejected | no |
| `render/templates/` | 6 templates cover every page | no |
| `slug_registry.json` | pins node_id -> route so URLs never drift | no |

## Defects closed structurally

1. **Stages unlocked by default.** `unlocked_by` is required and gate-checked.
   Gating is now render-time policy (`SMARTSA_GATING`), so the demo can open
   everything while the schema still carries the true rule.
2. **Answers truncated to 3 digits.** Every answer carries `input_format` and
   `tolerance`; a decimal with zero tolerance is rejected at build time. The
   client compares within tolerance and never truncates.
3. **Wrong polynomial questions.** No question renders without a verification
   record. `gate_verified` refuses to publish.
4. **Slow / failing loads.** Every page is static HTML written at build time.

## The claim

A layout change is one template edit, not thousands of regenerations.
A single wrong question is one bundle regeneration; every other page and URL
is untouched. That separation is the whole architecture.
