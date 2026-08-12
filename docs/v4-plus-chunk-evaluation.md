# V4+ Chunk 多维质量评估

`backend/scripts/evaluate_v4_plus_chunks.py` 专门评估当前生产使用的 V4+ 父子分块，不读取旧策略或非活动索引。

## 评估范围

脚本从应用数据库读取同时满足以下条件的 `document_chunks`：

- 文档状态为 `READY`；
- chunk 的 `index_version` 等于文档当前 `index_version`；
- 对应 `document_jobs` 状态为 `SUCCEEDED`；
- `chunk_strategy_version` 为 `v4_plus`。

因此历史 V1/V2/V3 版本以及未完成任务不会混入结果。父块和子块都会评分，坏块 ID 使用数据库中的真实 UUID。

## 评估维度

| 维度 | 权重 | V4+ 专用检查 |
|---|---:|---|
| Token 长度适配 | 20% | 使用 BGE-M3 tokenizer 复算，并按任务实际 parent/child min、target、max 阈值评分 |
| 边界完整性 | 12% | 异常起止、列表中途开始、括号不平衡、长文本无句界 |
| 文本清洁度 | 13% | 乱码、替换字符、HTML、控制字符、编码串、重复行与异常符号 |
| 信息密度 | 12% | 有效文字/数字比例、极短无信息内容、纯数字块 |
| 上下文与元数据 | 10% | UUID、文档/知识库/用户、版本、标题路径、context prefix 和原文包含关系 |
| 父子结构完整性 | 18% | 父块自引用、子块父引用、标题一致性、子块包含度、父块覆盖率和 chunk_index 连续性 |
| 检索就绪度 | 10% | 子块 1024 维有效 embedding、父块无 embedding、vector_id 和 context_text |
| 重叠与冗余 | 5% | 允许配置中的 40-token 句子重叠，识别超量重叠和同父块近重复 |

默认情况下，总分低于 70，或者任一关键维度低于 40，都会被判定为坏块。硬 token 上限、token_count 不一致、缺失父块、embedding 异常、极低信息和重复子块会触发关键维度失败。

## 运行

从项目根目录执行：

```bash
/root/miniconda3/envs/rag/bin/python backend/scripts/evaluate_v4_plus_chunks.py
```

仅评估指定文档：

```bash
/root/miniconda3/envs/rag/bin/python backend/scripts/evaluate_v4_plus_chunks.py \
  --document-id <document-uuid>
```

调整阈值或输出目录：

```bash
/root/miniconda3/envs/rag/bin/python backend/scripts/evaluate_v4_plus_chunks.py \
  --bad-threshold 75 \
  --critical-threshold 45 \
  --output-dir /path/to/output
```

增加 `--fail-on-bad` 后，只要存在坏块就返回退出码 2，可用于 CI 或定期巡检。

## 输出

默认保存在 `/root/autodl-tmp/my-rag/评估结果/v4_plus_chunk评估`：

- `evaluation_report.md`：人工可读报告；
- `evaluation_summary.json`：总体、父/子块、各维度及逐文档统计；
- `chunk_scores.jsonl`：全部活动 v4+ chunk 的逐维评分；
- `bad_chunk_ids.json`：独立保存坏块 UUID，并按父/子类型和文档分组；
- `bad_chunks.jsonl`：坏块分数、问题原因和文本预览。

## 坏块处理

不要直接从 SQLite 或 Qdrant 手工删除坏块。正确流程是先修复解析或分块根因，再通过文档任务生成更高的 `index_version`，由管线原子切换活动版本并清理旧版本数据。

定向预览指定文档：

```bash
/root/miniconda3/envs/rag/bin/python backend/scripts/rebuild_vector_index.py \
  --dry-run \
  --reindex-ready \
  --document-id <document-uuid>
```

确认备份后执行；`--document-id` 可以重复传入：

```bash
/root/miniconda3/envs/rag/bin/python backend/scripts/rebuild_vector_index.py \
  --execute \
  --reindex-ready \
  --document-id <document-uuid-1> \
  --document-id <document-uuid-2>
```

建议按问题类型处理：

- 伪标题、页码孤块、被切断的编号正文：修复结构识别或相邻块合并后版本化重建；
- embedding、父子引用、context 或索引版本异常：必须重建并通过 Qdrant 审计；
- 整份内容本身不足建议下限、单值表格、图片占位和视觉纠错附注：保留坏块 ID 做人工复核，不应强行拼接或直接删除；
- 目录、乱码 OCR 和低信息图表：优先在解析清洗层处理，不在数据库中做一次性内容修改。

## 2026-08-03 处理记录

- 初始：51 份文档、4045 chunks、1125 个坏块（27.81%）；
- 修复后：51 份文档、2694 chunks、40 个坏块（1.48%）；
