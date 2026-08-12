from dataclasses import replace
from datetime import datetime

from scripts.repair_storage import (
    OrphanChunk,
    OrphanCitation,
    OrphanKbAdmin,
    RepairDocument,
    RepairKnowledgeBase,
    RepairUser,
    build_integrity_repair_plan,
    build_repair_plan,
    parse_args,
)


def _document(**overrides) -> RepairDocument:
    values = {
        "document_id": "doc-valid",
        "owner_id": "owner-1",
        "kb_id": "kb-valid",
        "status": "PARSED",
        "storage_path": "storage/files/valid.pdf",
        "storage_key": "",
        "content_hash": "",
        "parse_error": "",
        "created_at": datetime(2026, 1, 1),
        "exists": True,
        "sha256": "a" * 64,
    }
    values.update(overrides)
    return RepairDocument(**values)


def test_repair_plan_is_lossless_deterministic_and_idempotent():
    documents = [
        _document(),
        _document(
            document_id="doc-orphan",
            kb_id="missing-kb",
            status="PENDING",
            storage_path="backend/storage/files/copy.pdf",
            created_at=datetime(2026, 1, 2),
        ),
        _document(
            document_id="doc-missing",
            storage_path="storage/files/missing.pdf",
            exists=False,
            sha256="",
        ),
    ]

    plan = build_repair_plan(documents, {"kb-valid"}, {})
    archive = plan["archive_knowledge_bases"][0]

    assert archive["owner_id"] == "owner-1"
    assert archive["create"] is True
    assert plan["documents"]["doc-orphan"] == {
        "kb_id": archive["id"],
        "storage_key": "backend/storage/files/copy.pdf",
        "content_hash": "a" * 64,
        "parse_status": "DUPLICATE",
        "parse_error": "Duplicate content of doc-valid",
    }
    assert plan["documents"]["doc-missing"]["parse_status"] == "MISSING"
    assert "doc-valid" not in {
        doc_id
        for doc_id, changes in plan["documents"].items()
        if "parse_status" in changes
    }

    updated = []
    for document in documents:
        changes = plan["documents"].get(document.document_id, {})
        updated.append(
            replace(
                document,
                kb_id=changes.get("kb_id", document.kb_id),
                storage_key=changes.get("storage_key", document.storage_key),
                content_hash=changes.get("content_hash", document.content_hash),
                status=changes.get("parse_status", document.status),
                parse_error=changes.get("parse_error", document.parse_error),
            )
        )
    second = build_repair_plan(
        updated,
        {"kb-valid", archive["id"]},
        {"owner-1": archive["id"]},
    )

    assert second["archive_knowledge_bases"] == []
    assert second["documents"] == {}


def test_repair_cli_is_dry_run_by_default_and_requires_explicit_execute():
    assert parse_args([]).execute is False
    assert parse_args(["--dry-run"]).execute is False
    assert parse_args(["--execute"]).execute is True


def test_integrity_plan_recovers_parent_records_and_legacy_admin_aliases():
    created_at = datetime(2026, 7, 30)
    users = [
        RepairUser(user_id="owner-1", username="normaluser"),
        RepairUser(user_id="owner-2", username="historical-admin"),
    ]
    knowledge_bases = [
        RepairKnowledgeBase(
            kb_id="kb-transport",
            owner_id="owner-1",
            name="运输风险案件知识库",
        )
    ]
    chunks = [
        OrphanChunk(
            chunk_id=f"chunk-{index}",
            document_id="missing-document",
            owner_id="owner-1",
            kb_id="missing-kb",
            index_version=0,
            created_at=created_at,
        )
        for index in range(2)
    ]
    citations = [
        OrphanCitation(
            document_id="missing-document",
            document_name="润本股份.pdf",
        )
    ]
    admins = [
        OrphanKbAdmin(kb_id="运输风险案件知识库", user_id="normaluser"),
        OrphanKbAdmin(kb_id="deleted-kb", user_id="owner-2"),
    ]

    plan = build_integrity_repair_plan(
        chunks,
        citations,
        admins,
        users,
        knowledge_bases,
        archive_by_owner={},
    )

    recovered = plan["recovered_documents"][0]
    assert recovered == {
        "id": "missing-document",
        "owner_id": "owner-1",
        "kb_id": plan["archive_knowledge_bases"][0]["id"],
        "filename": "润本股份.pdf",
        "content_type": "application/pdf",
        "storage_path": "backend/storage/recovered/missing-document/润本股份.pdf",
        "storage_key": "backend/storage/recovered/missing-document/润本股份.pdf",
        "parse_status": "MISSING",
        "parse_error": (
            "Storage file missing: "
            "backend/storage/recovered/missing-document/润本股份.pdf"
        ),
        "chunk_count": 2,
        "index_version": 0,
        "created_at": created_at.isoformat(),
    }
    assert plan["chunk_reassignments"] == [
        {
            "document_id": "missing-document",
            "chunk_ids": ["chunk-0", "chunk-1"],
            "kb_id": recovered["kb_id"],
        }
    ]
    assert plan["kb_admin_remappings"][0] == {
        "source_kb_id": "运输风险案件知识库",
        "source_user_id": "normaluser",
        "target_kb_id": "kb-transport",
        "target_user_id": "owner-1",
    }
    assert plan["kb_admin_remappings"][1]["target_user_id"] == "owner-2"
    assert plan["kb_admin_remappings"][1]["target_kb_id"] == next(
        archive["id"]
        for archive in plan["archive_knowledge_bases"]
        if archive["owner_id"] == "owner-2"
    )
    assert plan["summary"] == {
        "recovered_documents": 1,
        "chunks_reassigned": 2,
        "kb_admins_remapped": 2,
        "unresolved_orphan_documents": 0,
        "unresolved_kb_admins": 0,
    }
