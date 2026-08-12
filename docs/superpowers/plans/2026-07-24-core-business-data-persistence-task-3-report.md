# 任务 3 报告：文档、切块与预览持久化

## 状态
DONE

## 修改文件清单
- D:/myproject/RAG搭建/my-rag/backend/app/services/document_service.py
- D:/myproject/RAG搭建/my-rag/backend/tests/test_document_persistence.py

## 红灯测试命令和失败摘要
命令：
```bash
python -m pytest tests/test_documents.py tests/test_document_persistence.py -q
```

结果：
- 3 passed, 1 failed
- 新增测试 `test_document_preview_and_chunks_survive_restart` 在 `reload(document_service)` 后访问预览返回 404。
- 失败断言：`assert preview.status_code == 200`，实际为 `404`。
- 失败原因符合预期：文档记录仍依赖模块级内存字典，服务模块重载后文档不可读取。

## 绿灯测试命令和通过摘要
命令：
```bash
python -m pytest tests/test_documents.py tests/test_document_persistence.py -q
```

结果：
- 4 passed in 0.37s

完成前重新验证命令：
```bash
python -m pytest tests/test_documents.py tests/test_document_persistence.py -q
```

结果：
- 4 passed in 0.39s

## 自审结果
- 已按 TDD 先新增持久化测试，并观察到符合预期的红灯失败。
- `document_service.py` 已改为通过 `session_scope()` 持久化读取和写入 `Document`、`DocumentChunk`。
- 上传时保存原始文件并创建数据库文档记录，预览可从原文件恢复。
- 处理文档时写入解析文本文件，清理旧切块并重新创建数据库切块，更新 `parse_status`、`parse_error`、`parsed_text_path` 和 `chunk_count`。
- 预览读取优先使用 `parsed_text_path`，回退到 `storage_path`。
- 切块读取按 `chunk_index` 排序。
- 删除文档时删除数据库记录，并尽量清理原始文件和解析文本文件。
- 保留普通用户只能访问自己文档、管理员可访问全部的权限规则。
- 未 commit；当前目录不是 git 仓库。

## 未解决疑虑
- `reset_document_store()` 仅清理数据库记录，不清理历史 storage 文件；本任务测试未要求该行为。
- 上传阶段未额外写入初始 parsed 文本文件，而是按简报允许的方式从原文件路径恢复预览。
