from __future__ import annotations

import json

from scripts.evaluate_v4_plus_chunks import (
    EvaluationOptions,
    V4ChunkRecord,
    build_bad_ids,
    build_document_summaries,
    build_summary,
    evaluate_records,
    write_outputs,
)


class FakeTokenizer:
    def __init__(self) -> None:
        self._ids: dict[str, int] = {}

    def _tokens(self, text: str) -> list[str]:
        return [token for token in text.split() if token]

    def count(self, text: str) -> int:
        return len(self._tokens(text))

    def ids(self, text: str) -> list[int]:
        values: list[int] = []
        for token in self._tokens(text):
            if token not in self._ids:
                self._ids[token] = len(self._ids) + 1
            values.append(self._ids[token])
        return values


def _metrics(total: int, parents: int, children: int) -> dict:
    return {
        "strategy": "v4_plus",
        "strategy_version": "v4_plus",
        "total_count": total,
        "parent_count": parents,
        "child_count": children,
        "config": {
            "parent_min_tokens": 4,
            "parent_target_tokens": 6,
            "parent_max_tokens": 10,
            "child_min_tokens": 2,
            "child_target_tokens": 4,
            "child_max_tokens": 6,
            "child_overlap_tokens": 1,
        },
    }


def _context(content: str, title: str = "案件 > 分析") -> str:
    return f"知识库：测试库\n文件：sample.pdf\n标题路径：{title}\n\n{content}"


def _record(
    chunk_id: str,
    content: str,
    *,
    index: int,
    parent_id: str,
    is_parent: bool,
    embedding: list[float] | None = None,
    metrics: dict | None = None,
    stored_tokens: int | None = None,
) -> V4ChunkRecord:
    tokenizer = FakeTokenizer()
    return V4ChunkRecord(
        id=chunk_id,
        document_id="doc-1",
        kb_id="kb-1",
        owner_id="owner-1",
        filename="sample.pdf",
        chunk_index=index,
        title_path="案件 > 分析",
        content=content,
        context_text=_context(content),
        token_count=stored_tokens if stored_tokens is not None else tokenizer.count(content),
        vector_id=f"vector-{chunk_id}",
        embedding=list(embedding or []),
        parent_id=parent_id,
        is_parent=is_parent,
        index_version=4,
        job_metrics=metrics or _metrics(3, 1, 2),
    )


def _good_records() -> list[V4ChunkRecord]:
    parent_text = "甲项说明完整。 乙项说明完整。 丙项说明完整。 丁项说明完整。"
    return [
        _record("parent-1", parent_text, index=0, parent_id="parent-1", is_parent=True),
        _record(
            "child-1",
            "甲项说明完整。 乙项说明完整。 丙项说明完整。",
            index=1,
            parent_id="parent-1",
            is_parent=False,
            embedding=[0.1, 0.2, 0.3],
        ),
        _record(
            "child-2",
            "丙项说明完整。 丁项说明完整。",
            index=2,
            parent_id="parent-1",
            is_parent=False,
            embedding=[0.3, 0.2, 0.1],
        ),
    ]


def test_valid_v4_parent_child_chunks_pass() -> None:
    evaluations, context_data = evaluate_records(
        _good_records(),
        FakeTokenizer(),
        EvaluationOptions(expected_embedding_dimension=3),
    )

    assert all(evaluation["is_bad"] is False for evaluation in evaluations)
    assert evaluations[2]["dimensions"]["overlap_redundancy"]["metrics"]["prefix_overlap_tokens"] == 1
    assert evaluations[0]["dimensions"]["hierarchy"]["metrics"]["child_coverage"] == 1.0
    assert context_data.document_sequence_valid["doc-1"] is True


def test_extremely_short_and_invalid_embedding_child_is_bad() -> None:
    bad_child = _record(
        "bad-child",
        "-",
        index=0,
        parent_id="missing-parent",
        is_parent=False,
        embedding=[0.1, 0.2],
        metrics=_metrics(1, 0, 1),
    )
    evaluations, _context_data = evaluate_records(
        [bad_child],
        FakeTokenizer(),
        EvaluationOptions(expected_embedding_dimension=3),
    )

    evaluation = evaluations[0]
    assert evaluation["is_bad"] is True
    assert "hierarchy" in evaluation["critical_dimensions"]
    assert "retrieval_readiness" in evaluation["critical_dimensions"]
    assert any(item["code"] == "missing_parent" for item in evaluation["issues"])
    assert any(item["code"] == "embedding_dimension_mismatch" for item in evaluation["issues"])


def test_token_count_mismatch_and_hard_limit_are_critical() -> None:
    records = _good_records()
    records[1] = _record(
        "child-1",
        "甲。 乙。 丙。 丁。 戊。 己。 庚。",
        index=1,
        parent_id="parent-1",
        is_parent=False,
        embedding=[0.1, 0.2, 0.3],
        stored_tokens=2,
    )
    evaluations, _context_data = evaluate_records(
        records,
        FakeTokenizer(),
        EvaluationOptions(expected_embedding_dimension=3),
    )

    child = evaluations[1]
    assert child["dimensions"]["token_size"]["score"] == 0
    assert "token_size" in child["critical_dimensions"]
    assert any(item["code"] == "token_limit_exceeded" for item in child["issues"])
    assert any(item["code"] == "token_count_mismatch" for item in child["issues"])


def test_duplicate_sibling_chunks_fail_overlap_dimension() -> None:
    parent_text = "甲项说明完整。 乙项说明完整。 丙项说明完整。"
    duplicate_text = "甲项说明完整。 乙项说明完整。"
    metrics = _metrics(3, 1, 2)
    records = [
        _record("parent-1", parent_text, index=0, parent_id="parent-1", is_parent=True, metrics=metrics),
        _record("child-1", duplicate_text, index=1, parent_id="parent-1", is_parent=False, embedding=[0.1, 0.2, 0.3], metrics=metrics),
        _record("child-2", duplicate_text, index=2, parent_id="parent-1", is_parent=False, embedding=[0.3, 0.2, 0.1], metrics=metrics),
    ]

    evaluations, _context_data = evaluate_records(
        records,
        FakeTokenizer(),
        EvaluationOptions(expected_embedding_dimension=3),
    )

    assert evaluations[1]["dimensions"]["overlap_redundancy"]["score"] == 10
    assert evaluations[2]["is_bad"] is True
    assert any(item["code"] == "duplicate_sibling" for item in evaluations[2]["issues"])


def test_outputs_store_bad_chunk_ids_separately(tmp_path) -> None:
    records = _good_records()
    bad_child = _record(
        "bad-child",
        "-",
        index=3,
        parent_id="missing-parent",
        is_parent=False,
        embedding=[],
        metrics=_metrics(4, 1, 3),
    )
    evaluations, context_data = evaluate_records(
        [*records, bad_child],
        FakeTokenizer(),
        EvaluationOptions(expected_embedding_dimension=3),
    )
    options = EvaluationOptions(expected_embedding_dimension=3)
    documents = build_document_summaries(evaluations, context_data)
    summary = build_summary(evaluations, documents, options)
    bad_ids = build_bad_ids(evaluations, options)

    paths = write_outputs(tmp_path, evaluations, summary, bad_ids)
    stored_ids = json.loads(paths["bad_ids"].read_text(encoding="utf-8"))

    assert "bad-child" in stored_ids["chunk_ids"]
    assert paths["bad_details"].read_text(encoding="utf-8").count("bad-child") >= 1
