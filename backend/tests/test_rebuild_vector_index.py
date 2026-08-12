from scripts.rebuild_vector_index import (
    RebuildDocument,
    RebuildJob,
    build_rebuild_plan,
    compare_vector_state,
    parse_args,
)


def test_rebuild_plan_is_bounded_resumable_and_idempotent():
    documents = [
        RebuildDocument("doc-reset", "FAILED", 0, True),
        RebuildDocument("doc-active", "PENDING", 0, True),
        RebuildDocument("doc-create", "PARSED", 0, True),
        RebuildDocument("doc-duplicate", "DUPLICATE", 0, True),
        RebuildDocument("doc-indexed", "READY", 1, True),
        RebuildDocument("doc-no-file", "PARSED", 0, False),
    ]
    latest_jobs = {
        "doc-reset": RebuildJob("job-reset", "FAILED", 1),
        "doc-active": RebuildJob("job-active", "RUNNING", 1),
    }

    plan = build_rebuild_plan(documents, latest_jobs)

    assert plan["actions"] == [
        {
            "action": "create",
            "document_id": "doc-create",
            "job_id": "",
            "target_version": 1,
        },
        {
            "action": "reset",
            "document_id": "doc-reset",
            "job_id": "job-reset",
            "target_version": 1,
        },
    ]
    assert plan["active_job_ids"] == ["job-active"]
    assert plan["summary"] == {
        "documents_scanned": 6,
        "jobs_to_create": 1,
        "jobs_to_reset": 1,
        "active_jobs_kept": 1,
        "status_skipped": 1,
        "already_indexed": 1,
        "ready_reindexed": 0,
        "missing_storage": 1,
    }


def test_second_rebuild_plan_does_not_reindex_activated_documents():
    plan = build_rebuild_plan(
        [RebuildDocument("doc-ready", "READY", 1, True)],
        {"doc-ready": RebuildJob("job-done", "SUCCEEDED", 1)},
    )

    assert plan["actions"] == []
    assert plan["summary"]["already_indexed"] == 1


def test_reindex_ready_creates_a_strictly_higher_version():
    plan = build_rebuild_plan(
        [RebuildDocument("doc-ready", "READY", 1, True)],
        {"doc-ready": RebuildJob("job-done", "SUCCEEDED", 1)},
        reindex_ready=True,
    )

    assert plan["actions"] == [
        {
            "action": "create",
            "document_id": "doc-ready",
            "job_id": "",
            "target_version": 2,
        }
    ]
    assert plan["summary"]["ready_reindexed"] == 1
    assert plan["summary"]["already_indexed"] == 0


def test_rebuild_plan_filters_repeated_document_ids():
    plan = build_rebuild_plan(
        [
            RebuildDocument("doc-one", "READY", 1, True),
            RebuildDocument("doc-two", "READY", 2, True),
            RebuildDocument("doc-three", "READY", 3, True),
        ],
        {},
        reindex_ready=True,
        document_ids={"doc-one", "doc-three"},
    )

    assert [action["document_id"] for action in plan["actions"]] == [
        "doc-one",
        "doc-three",
    ]
    assert plan["summary"]["documents_scanned"] == 2
    assert plan["summary"]["ready_reindexed"] == 2


def test_rebuild_cli_accepts_repeated_document_ids():
    args = parse_args(
        ["--document-id", "doc-one", "--document-id", "doc-two"]
    )

    assert args.document_ids == ["doc-one", "doc-two"]


def test_vector_audit_compares_ready_current_ids_and_payload_state():
    audit = compare_vector_state(
        {
            "vector-1": ("doc-1", 1),
            "vector-2": ("doc-2", 2),
        },
        [
            {
                "id": "vector-1",
                "document_id": "doc-1",
                "index_version": 1,
                "active": True,
            },
            {
                "id": "vector-2",
                "document_id": "doc-2",
                "index_version": 1,
                "active": False,
            },
            {
                "id": "vector-extra",
                "document_id": "doc-extra",
                "index_version": 1,
                "active": True,
            },
        ],
    )

    assert audit["expected_points"] == 2
    assert audit["actual_points"] == 3
    assert audit["missing_ids"] == []
    assert audit["unexpected_ids"] == ["vector-extra"]
    assert audit["inactive_ids"] == ["vector-2"]
    assert audit["version_mismatch_ids"] == ["vector-2"]
    assert audit["document_mismatch_ids"] == []
    assert audit["ok"] is False
