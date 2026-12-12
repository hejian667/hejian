import json

import pytest

from scripts import evaluate_rag


def test_rag_evaluation_reports_recall_and_data_provenance(tmp_path, monkeypatch):
    documents = [
        {"id": expected_id}
        for case in evaluate_rag.EVALUATION_CASES
        for expected_id in case["expected_ids"]
    ]
    monkeypatch.setattr(evaluate_rag, "knowledge_documents", lambda: documents)
    monkeypatch.setattr(
        evaluate_rag,
        "retrieve",
        lambda query, top_k: [{
            "id": next(
                expected_id
                for case in evaluate_rag.EVALUATION_CASES
                if case["query"] == query
                for expected_id in case["expected_ids"]
            ),
        }][:top_k],
    )
    output_path = tmp_path / "rag_recall.json"

    report = evaluate_rag.evaluate(output_path=output_path)

    assert report["recall_at_5"] == 1.0
    assert report["case_count"] == len(evaluate_rag.EVALUATION_CASES)
    assert json.loads(output_path.read_text(encoding="utf-8")) == report


def test_rag_evaluation_fails_when_expected_article_is_missing(monkeypatch):
    monkeypatch.setattr(evaluate_rag, "knowledge_documents", lambda: [])

    with pytest.raises(ValueError, match="已从知识库移除"):
        evaluate_rag.evaluate(output_path=evaluate_rag.ARTIFACT)
