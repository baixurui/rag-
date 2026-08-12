# V4+ Chunk 多维质量评估报告

生成时间：`2026-08-06T07:57:14.958594+00:00`

## 评估范围

- 仅评估 `READY` 文档当前 `index_version` 的 chunk。
- 仅包含成功任务且 `chunk_strategy_version=v4_plus` 的父块和子块。
- 文档数：8；chunk 数：1285。
- 不合格：0（0.0%）。
- 判定：总分低于 70.0，或关键维度低于 40.0。

## 各维度结果

| 维度 | 平均分 | 中位数 | 最低分 | 低于 70 数 |
|---|---:|---:|---:|---:|
| Token 长度适配 | 80.53 | 85.00 | 40.12 | 317 |
| 边界完整性 | 88.83 | 80.00 | 35.00 | 37 |
| 文本清洁度 | 99.51 | 100.00 | 50.00 | 2 |
| 信息密度 | 99.71 | 100.00 | 77.90 | 0 |
| 上下文与元数据 | 99.81 | 100.00 | 90.00 | 0 |
| 父子结构完整性 | 100.00 | 100.00 | 96.28 | 0 |
| 检索就绪度 | 100.00 | 100.00 | 100.00 | 0 |
| 重叠与冗余 | 100.00 | 100.00 | 100.00 | 0 |

## 父块与子块

| 类型 | 数量 | 不合格数 | 不合格率 | 平均总分 | Token 维度均分 |
|---|---:|---:|---:|---:|---:|
| 父块 | 525 | 0 | 0.0% | 91.83 | 66.53 |
| 子块 | 760 | 0 | 0.0% | 96.59 | 90.20 |

## 高频问题

| 问题代码 | 数量 |
|---|---:|
| abrupt_end | 641 |
| below_min_tokens | 435 |
| unbalanced_brackets | 61 |
| duplicate_lines | 47 |
| suspicious_title_path | 24 |
| dangling_end | 20 |
| abrupt_start | 13 |
| starts_mid_list | 7 |
| mostly_numeric | 7 |
| context_dependent_start | 4 |
| control_characters | 2 |
| incomplete_child_coverage | 1 |

## 文档结果

| 文档 | chunks | 父/子 | 坏块 | 坏块率 | 均分 | 语义降级信息 |
|---|---:|---:|---:|---:|---:|---|
| 2024年大模型产业发展报告.pdf | 123 | 58/65 | 0 | 0.0% | 94.46 | - |
| 2025-11-16_12页_华金证券_新股覆盖研究：摩尔线程_【发现报告 fxbaogao.com】.pdf | 43 | 15/28 | 0 | 0.0% | 95.40 | - |
| 【兴证电子】世运电路2023中报点评.pdf | 38 | 14/24 | 0 | 0.0% | 95.26 | - |
| 中金公司2025年中期报告.pdf | 713 | 287/426 | 0 | 0.0% | 94.72 | - |
| 同仁堂研报.pdf | 163 | 70/93 | 0 | 0.0% | 94.11 | - |
| 国电电力.pdf | 80 | 30/50 | 0 | 0.0% | 94.62 | - |
| 润本股份.pdf | 14 | 5/9 | 0 | 0.0% | 96.18 | - |
| 芯片发展.pdf | 111 | 46/65 | 0 | 0.0% | 94.50 | - |

## 最低分坏块

| chunk_id | 文档 | 类型 | tokens | 总分 | 低分维度 | 主要问题 |
|---|---|---|---:|---:|---|---|

## 输出文件

- 汇总：`/root/autodl-tmp/my-rag/评估结果/finance_chunk_eval_final_clean_20260806T075708Z/evaluation_summary.json`
- 全量逐块评分：`/root/autodl-tmp/my-rag/评估结果/finance_chunk_eval_final_clean_20260806T075708Z/chunk_scores.jsonl`
- 坏块 ID：`/root/autodl-tmp/my-rag/评估结果/finance_chunk_eval_final_clean_20260806T075708Z/bad_chunk_ids.json`
- 坏块明细：`/root/autodl-tmp/my-rag/评估结果/finance_chunk_eval_final_clean_20260806T075708Z/bad_chunks.jsonl`
