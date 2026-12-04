"""Measures retrieval accuracy on eval/knowledge_questions.json with the configured backend.

A question passes if its expected source (a document, or a specific section) is in the top 3
results. Results are saved to eval/results/ so the number in the README is reproducible.

    uv run python -m scripts.knowledge_eval
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

from app.core.config import get_settings
from app.knowledge.corpus import KnowledgeCorpus
from app.knowledge.factory import KnowledgeSearchFactory
from app.knowledge.search import KnowledgeSearch
from app.voice.latency import percentile

ROOT = Path(__file__).resolve().parents[1]
QUESTIONS = ROOT / "eval" / "knowledge_questions.json"
TOP_K = 3


def matches(expected: str, passage_id: str) -> bool:
    return passage_id == expected or ("§" not in expected and passage_id.split(" §")[0] == expected)


async def evaluate(search: KnowledgeSearch, questions: list[dict]) -> dict:
    rows, timings = [], []
    for q in questions:
        started = time.perf_counter()
        hits = await search.search(q["q"], TOP_K)
        timings.append((time.perf_counter() - started) * 1000)
        found = [h.passage.id for h in hits]
        rank = next((i + 1 for i, pid in enumerate(found) if matches(q["expect"], pid)), None)
        rows.append({"q": q["q"], "expect": q["expect"], "found": found, "rank": rank})
    passed = sum(r["rank"] is not None for r in rows)
    return {
        "backend": search.backend,
        "questions": len(rows),
        "hit_at_3": round(passed / len(rows), 3),
        "hit_at_1": round(sum(r["rank"] == 1 for r in rows) / len(rows), 3),
        "search_ms_p50": round(percentile(timings, 50)),
        "search_ms_p95": round(percentile(timings, 95)),
        "rows": rows,
    }


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    settings = get_settings()
    search = KnowledgeSearchFactory(settings, KnowledgeCorpus.from_folder()).build()
    questions = json.loads(QUESTIONS.read_text(encoding="utf-8"))["questions"]
    report = asyncio.run(evaluate(search, questions))
    for row in report["rows"]:
        mark = f"#{row['rank']}" if row["rank"] else "MISS"
        print(f"  {mark:<5} {row['q']}  ->  {', '.join(row['found']) or 'nothing'}")
    print(
        f"\n{report['backend']}: hit@3 {report['hit_at_3']:.0%}, hit@1 {report['hit_at_1']:.0%}"
        f" over {report['questions']} questions; search p50 {report['search_ms_p50']} ms,"
        f" p95 {report['search_ms_p95']} ms"
    )
    out = ROOT / "eval" / "results"
    out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    path = out / f"knowledge-{stamp}-{report['backend']}.json"
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Saved {path.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
