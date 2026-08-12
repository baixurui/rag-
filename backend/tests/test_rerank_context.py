from types import SimpleNamespace

import pytest

from app.models.document import DocumentChunk
from app.retrievers.hybrid_retriever import HybridRetriever


@pytest.mark.asyncio
async def test_parent_rerank_uses_filename_and_title_context() -> None:
    seen: list[str] = []

    class Reranker:
        async def rerank(self, _query, documents):
            seen.extend(documents)
            return [SimpleNamespace(index=0, score=0.9)]

    parent = DocumentChunk(
        id="parent-1",
        document_id="doc-1",
        kb_id="kb-1",
        owner_id="owner-1",
        chunk_index=0,
        title_path="检查要求",
        content="检查绝缘与运输震动器。",
        context_text=(
            "知识库：运输风险案件知识库\n"
            "文件：气体绝缘组合电器-SD_23_05.pdf\n"
            "标题路径：检查要求\n\n检查绝缘与运输震动器。"
        ),
        token_count=12,
        vector_id="vector-parent-1",
        embedding=[],
        parent_id="parent-1",
        is_parent=True,
        index_version=1,
    )
    retriever = HybridRetriever(None, Reranker(), query_rewriter=object())

    results = await retriever._rerank_parents(
        "文档标题：气体绝缘组合电器-SD_23_05",
        [parent],
        {"parent-1": 0.5},
    )

    assert seen == [parent.context_text]
    assert results[0].document_id == "doc-1"
