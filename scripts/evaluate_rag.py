"""Measure top-k recall on a small, versioned set of local agriculture questions."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.services.rag_documents import knowledge_documents
from app.services.rag_service import retrieve

TOP_K = 5
MIN_RECALL_AT_5 = 0.75
ARTIFACT = ROOT / "scripts" / "artifacts" / "rag_recall.json"

# Expected IDs refer to the existing knowledge base; its article text is not copied here.
EVALUATION_CASES = (
    {"query": "叶子发黄起黑斑", "expected_ids": ["tomato-early-blight"]},
    {"query": "水稻返青后应该怎么灌水", "expected_ids": ["rice-irrigation"]},
    {"query": "温室番茄湿度大如何减少病害", "expected_ids": ["greenhouse-humidity"]},
    {"query": "土壤氮磷钾怎么按测土结果施肥", "expected_ids": ["soil-testing"]},
)


def evaluate(*, output_path: Path = ARTIFACT) -> dict:
    available_ids = {document["id"] for document in knowledge_documents()}
    for case in EVALUATION_CASES:
        missing = set(case["expected_ids"]) - available_ids
        if missing:
            raise ValueError(f"RAG 评估条目已从知识库移除：{', '.join(sorted(missing))}")

    rows = []
    for case in EVALUATION_CASES:
        results = retrieve(case["query"], top_k=TOP_K)
        retrieved_ids = [result["id"] for result in results]
        hits = sorted(set(case["expected_ids"]) & set(retrieved_ids))
        rows.append({
            "query": case["query"],
            "expected_ids": case["expected_ids"],
            "retrieved_ids": retrieved_ids,
            "hit": bool(hits),
            "matched_ids": hits,
        })

    recall_at_5 = sum(row["hit"] for row in rows) / len(rows)
    report = {
        "metric": "recall_at_5",
        "recall_at_5": recall_at_5,
        "required_minimum": MIN_RECALL_AT_5,
        "case_count": len(rows),
        "cases": rows,
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"RAG 评估报告已写入：{output_path}")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    try:
        report = evaluate()
    except (OSError, RuntimeError, ValueError) as error:
        parser.exit(1, f"RAG 评估失败：{error}\n")
    return 0 if report["recall_at_5"] >= MIN_RECALL_AT_5 else 1


if __name__ == "__main__":
    sys.exit(main())
