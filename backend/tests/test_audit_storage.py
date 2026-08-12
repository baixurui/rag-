from pathlib import Path

from scripts.audit_storage import DocumentRef, build_storage_audit, sha256_file


def test_sha256_file_is_content_based(tmp_path: Path):
    first = tmp_path / "first.txt"
    second = tmp_path / "second.txt"
    first.write_text("same", encoding="utf-8")
    second.write_text("same", encoding="utf-8")

    assert sha256_file(first) == sha256_file(second)


def test_build_storage_audit_classifies_orphans_missing_and_duplicates(tmp_path: Path):
    source = tmp_path / "files"
    source.mkdir()
    first = source / "first.txt"
    duplicate = source / "duplicate.txt"
    unreferenced = source / "unreferenced.txt"
    first.write_text("same", encoding="utf-8")
    duplicate.write_text("same", encoding="utf-8")
    unreferenced.write_text("other", encoding="utf-8")

    documents = [
        DocumentRef("doc-1", "kb-1", "first.txt", str(first)),
        DocumentRef("doc-2", "missing-kb", "duplicate.txt", str(duplicate)),
        DocumentRef("doc-3", "kb-1", "missing.txt", str(source / "missing.txt")),
    ]

    report = build_storage_audit(documents, {"kb-1"}, [source])

    assert report["summary"] == {
        "documents": 3,
        "files": 3,
        "orphan_documents": 1,
        "missing_files": 1,
        "duplicate_hash_groups": 1,
        "unreferenced_files": 1,
    }
    by_id = {item["document_id"]: item for item in report["documents"]}
    assert by_id["doc-1"]["classification"] == "VALID"
    assert by_id["doc-2"]["classification"] == "ORPHAN_KB"
    assert by_id["doc-3"]["classification"] == "MISSING"
    assert report["duplicate_hash_groups"][0]["document_ids"] == ["doc-1", "doc-2"]
    assert report["unreferenced_files"][0]["path"] == str(unreferenced.resolve())


def test_build_storage_audit_deduplicates_overlapping_sources(tmp_path: Path):
    source = tmp_path / "files"
    source.mkdir()
