"""Evaluate whether top-ranked passages contain expected source and topic signals."""

import json
from pathlib import Path
from statistics import median
from time import perf_counter

import store


if __name__ == "__main__":
    cases = json.loads((Path(__file__).parent / "evaluation/questions.json").read_text())
    passed = 0
    times = []
    for case in cases:
        start = perf_counter()
        rows = store.search("evaluation", case["question"])
        times.append((perf_counter() - start) * 1000)
        ranks = [rank for rank, row in enumerate(rows, 1)
                 if case["source_contains"] in row["url"]
                 and any(term.casefold() in row["body"].casefold() for term in case["terms"])]
        print(f"{'PASS' if ranks else 'MISS'} · rank {min(ranks) if ranks else '—'} · {case['question']}")
        passed += bool(ranks)
    print(f"source/topic match@5 {passed}/{len(cases)} · median retrieval {median(times):.1f} ms")
    raise SystemExit(passed != len(cases))
