"""Retrieve scoped passages and synthesize a cited research answer."""

import logging
from time import perf_counter
from urllib.parse import quote, urldefrag

import store
from agent import backend, model_report

LOGGER = logging.getLogger(__name__)


def answer(owner, question, snapshot=None):
    started = perf_counter()
    rows = store.search(owner, question)
    telemetry = {"retrieval_ms": round((perf_counter() - started) * 1000, 1)}
    evidence = {}
    for index, row in enumerate(rows, 1):
        url = urldefrag(row["url"]).url
        fragment = row["fragment"]
        if fragment:
            url += "#" + quote(fragment, safe="")
        evidence[f"D{index}"] = {
            "title": row["title"], "url": url, "section": row["section"],
            "passage": row["passage"], "excerpt": row["body"],
        }
    if rows and snapshot:
        evidence.update(snapshot["evidence"])
    report = [{"text": row["excerpt"], "citations": [key]}
              for key, row in evidence.items() if key.startswith("D")]
    engine = "extractive"
    failures = dict(snapshot["failures"]) if snapshot else {}
    if rows and backend():
        try:
            report = model_report(evidence, question, telemetry)
            engine = backend()
        except Exception as error:
            LOGGER.warning("Research synthesis failed (%s)", type(error).__name__)
            failures["모델"] = "모델 대신 검색된 원문 문단을 제공합니다."
    return {
        "question": question, "status": "no_evidence" if not rows else "partial" if failures else "ok",
        "engine": engine, "report": report, "evidence": evidence, "failures": failures,
        "telemetry": telemetry,
    }
