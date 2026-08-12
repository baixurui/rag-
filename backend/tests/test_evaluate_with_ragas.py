import json
from argparse import Namespace
from pathlib import Path

import pytest

from scripts import evaluate_with_ragas as ragas_eval


def _write_report(path: Path) -> None:
    path.write_text(
        json.dumps(
            {
                "metadata": {"knowledge_base_name": "测试知识库"},
                "results": [
                    {
                        "index": 1,
                        "question": "问题一",
                        "answer": "答案一",
                        "expected_answer": "参考答案一",
                        "expected_source": "文档一",
                        "citations": [
                            {"snippet": "片段一"},
                            {"snippet": "片段一"},
                            {"text": "片段二"},
                        ],
                        "error": "",
                    },
                    {
                        "index": 2,
                        "question": "失败问题",
                        "answer": "",
                        "expected_answer": "参考答案",
                        "citations": [],
                        "error": "request failed",
                    },
                    {
                        "index": 3,
                        "question": "无上下文问题",
                        "answer": "无上下文答案",
                        "expected_answer": "无上下文参考答案",
                        "citations": [],
                        "error": "",
                    },
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )


def test_load_samples_maps_report_and_deduplicates_contexts(tmp_path: Path):
    report = tmp_path / "input.report.json"
    _write_report(report)

    samples, stats, metadata = ragas_eval.load_samples(report)

    assert [sample.index for sample in samples] == [1, 3]
    assert samples[0].retrieved_contexts == ["片段一", "片段二"]
    assert samples[0].expected_source == "文档一"
    assert samples[1].retrieved_contexts == []
    assert stats.total_rows == 3
    assert stats.loaded_rows == 2
    assert stats.skipped_failed_rows == 1
    assert stats.rows_without_contexts == 1
    assert metadata["knowledge_base_name"] == "测试知识库"


def test_load_samples_rejects_duplicate_indexes(tmp_path: Path):
    report = tmp_path / "duplicates.json"
    row = {
        "index": 1,
        "question": "q",
        "answer": "a",
        "expected_answer": "r",
        "retrieved_contexts": ["c"],
    }
    report.write_text(json.dumps([row, row]), encoding="utf-8")

    with pytest.raises(ValueError, match="duplicate result index"):
        ragas_eval.load_samples(report)


def test_metric_summary_counts_scored_failed_and_pending():
    payload = {
        "results": [
            {
                "metrics": {
                    "faithfulness": {"score": 0.8, "error": ""},
                    "context_recall": {"score": None, "error": "timeout"},
                }
            },
            {"metrics": {"faithfulness": {"score": 0.4, "error": ""}}},
        ]
    }

    summary = ragas_eval._metric_summary(
        payload, ["faithfulness", "context_recall"]
    )

    assert summary["metrics"]["faithfulness"]["mean"] == 0.6
    assert summary["metrics"]["faithfulness"]["scored"] == 2
    assert summary["metrics"]["context_recall"]["failed"] == 1
    assert summary["metrics"]["context_recall"]["pending"] == 1


def test_checkpoint_writes_json_and_utf8_csv(tmp_path: Path):
    args = Namespace(
        output_json=tmp_path / "result.json",
        output_csv=tmp_path / "result.csv",
        metrics=["faithfulness"],
    )
    payload = {
        "metadata": {},
        "summary": {},
        "results": [
            {
                "index": 1,
                "question": "中文问题",
                "answer": "中文答案",
                "expected_answer": "参考答案",
                "expected_source": "来源",
                "context_count": 1,
                "metrics": {
                    "faithfulness": {
                        "score": 0.75,
                        "reason": "",
                        "error": "",
                    }
                },
            }
        ],
    }

    ragas_eval._checkpoint(payload, args)

    saved = json.loads(args.output_json.read_text(encoding="utf-8"))
    assert saved["summary"]["metrics"]["faithfulness"]["mean"] == 0.75
    assert "中文问题" in args.output_csv.read_text(encoding="utf-8-sig")


def test_url_and_output_normalization():
    assert ragas_eval._normalize_openai_base_url(
        "http://localhost:8000/"
    ) == "http://localhost:8000/v1"
    assert ragas_eval._normalize_openai_base_url(
        "http://localhost:8000/v1"
    ) == "http://localhost:8000/v1"
    assert ragas_eval._default_output(
        Path("run.report.json"), "json"
    ) == Path("run.ragas.json")


def test_core_metrics_are_the_default_and_all_keeps_optional_metrics():
    assert ragas_eval.DEFAULT_METRICS == (
        "faithfulness",
        "answer_relevancy",
        "context_precision",
        "context_recall",
    )
    assert ragas_eval._parse_metrics("core") == list(ragas_eval.CORE_METRICS)
    assert ragas_eval._parse_metrics("all") == list(
        ragas_eval.SUPPORTED_METRICS
    )


def test_metric_specific_token_budgets_have_safe_defaults():
    args = ragas_eval._parse_args(["--input-report", "report.json"])
    assert args.judge_max_tokens == 1536
    assert args.context_recall_max_tokens == 512


def test_judge_max_tokens_history_records_changed_resume_budgets():
    metadata = {"judge_max_tokens": 1024}

    ragas_eval._record_judge_max_tokens(metadata, 1280)
    ragas_eval._record_judge_max_tokens(metadata, 1280)
    ragas_eval._record_judge_max_tokens(metadata, 1536)

    assert metadata["judge_max_tokens"] == 1536
    assert metadata["judge_max_tokens_history"] == [1024, 1280, 1536]


def test_context_recall_token_history_records_changed_resume_budgets():
    metadata = {"context_recall_max_tokens": 512}

    ragas_eval._record_context_recall_max_tokens(metadata, 640)
    ragas_eval._record_context_recall_max_tokens(metadata, 640)
    ragas_eval._record_context_recall_max_tokens(metadata, 512)

    assert metadata["context_recall_max_tokens"] == 512
    assert metadata["context_recall_max_tokens_history"] == [512, 640, 512]
