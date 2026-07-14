#!/usr/bin/env bash
set -e
pip install -q -r requirements.txt
python mock_pipeline.py     # stands in for the LangGraph pipeline
python test_gates.py        # proves bad content cannot be published
python build_site.py        # deterministic render, no model involved
python serve.py             # http://localhost:8000/practice/
