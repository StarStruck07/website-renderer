"""Batch adapter: convert a directory of graph-state JSON files into bundles.

Use this if your graph runner dumps one state file per subtopic. Each file
must have the models_v2 shape shown in graph_state.sample.json.

    python pipeline/from_graph.py path/to/states/    # dir of *.json
    python pipeline/from_graph.py one_state.json      # single file
    python build_site.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from to_bundle import emit   # noqa: E402


def run(src: str) -> None:
    p = Path(src)
    files = sorted(p.glob("*.json")) if p.is_dir() else [p]
    if not files:
        print(f"no json files in {src}")
        return
    n_new = n_skip = 0
    for f in files:
        state = json.loads(f.read_text(encoding="utf-8"))
        state.pop("_comment", None)
        r = emit(state)
        n_skip += r["skipped"]
        n_new += not r["skipped"]
        print(f"  {'skip' if r['skipped'] else 'emit'}  {r['emitted']}")
    print(f"\n{n_new} written, {n_skip} unchanged. Now: python build_site.py")


if __name__ == "__main__":
    run(sys.argv[1] if len(sys.argv) > 1 else
        str(Path(__file__).parent / "graph_state.sample.json"))
