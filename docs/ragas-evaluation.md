# RAGAS 离线评测

项目先使用 `backend/scripts/evaluate_rag_dataset.py` 生成回答与引用报告，再由
`backend/scripts/evaluate_with_ragas.py` 离线评分。RAGAS 不会重新调用 RAG
检索接口，评分输入直接来自报告：

2026-08-03 的 v4+ 四指标结果与低分分析见
`docs/v4-plus-评估指标.md`。

| RAGAS 字段 | 报告字段 |
| --- | --- |
| `user_input` | `question` |
| `response` | `answer` |
| `reference` | `expected_answer` |
| `retrieved_contexts` | `citations[].snippet` |

## 环境

不要把 RAGAS 安装进后端 `rag` 环境。RAGAS 0.4.3 与 LangChain 1.x
存在导入冲突，使用隔离环境和项目中的版本约束：

```bash
cd /root/autodl-tmp/my-rag
/root/miniconda3/bin/python -m venv .venv-ragas
.venv-ragas/bin/pip install -r backend/requirements-ragas.txt
```

安装后检查：

```bash
.venv-ragas/bin/python -c "import ragas; print(ragas.__version__)"
.venv-ragas/bin/python -m pip check
```

## 输入预检

预检只读取报告，不调用模型，也不会创建输出文件：

```bash
.venv-ragas/bin/python backend/scripts/evaluate_with_ragas.py \
  --input-report 测试集/RAG测试集_v4_plus.report.json \
  --dry-run
```

## 正式评分

先确保以下本地服务可用：

- Qwen OpenAI API：`http://127.0.0.1:8000/v1`
- BGE-M3 Embedding：`http://127.0.0.1:8001/v1/embeddings`

运行四个核心指标：

```bash
.venv-ragas/bin/python backend/scripts/evaluate_with_ragas.py \
  --input-report 测试集/RAG测试集_v4_plus.report.json \
  --batch-size 1
```

默认的四个核心指标：

- `faithfulness`：回答是否得到检索片段支持；
- `answer_relevancy`：回答是否回应问题；
- `context_precision`：高排名检索片段是否相关；
- `context_recall`：检索片段是否覆盖参考答案；

这四项分别覆盖生成可信度、答案相关性、检索精度和检索召回。分数均为
`0~1`，越高越好。`context_precision` 与 `context_recall` 依赖人工参考答案，
因此输入报告必须包含 `expected_answer`。

项目仍保留两个扩展指标，可按需通过 `--metrics all` 一并运行：

- `factual_correctness`：回答与参考答案的事实一致性；
- `semantic_similarity`：回答与参考答案的向量相似度。

默认输出在输入报告旁边：

```text
*.ragas.json  # 完整输入、逐题分数、理由、错误、汇总
*.ragas.csv   # 便于 Excel 查看和排序的逐题分数
```

## 小样本验证与恢复

首次建议先跑 1 条：

```bash
.venv-ragas/bin/python backend/scripts/evaluate_with_ragas.py \
  --input-report 测试集/RAG测试集_v4_plus.report.json \
  --limit 1 \
  --output-json 测试集/ragas-smoke.json \
  --output-csv 测试集/ragas-smoke.csv
```

脚本在每个批次后原子保存检查点。中断后使用完全相同的输入、行数和指标恢复：

```bash
.venv-ragas/bin/python backend/scripts/evaluate_with_ragas.py \
  --input-report 测试集/RAG测试集_v4_plus.report.json \
  --resume
```

默认评判指标使用 `1536` token，`context_recall` 单独使用 `512` token，
避免 4096 上下文模型因 RAGAS 长提示词而溢出。若评判输出仍被截断，可在恢复时
调整 `--judge-max-tokens` 或 `--context-recall-max-tokens`。JSON 元数据中的
对应 `*_history` 字段会保留初次运行和各次恢复实际使用过的预算。

已有同名输出时默认拒绝覆盖；明确重新计算时添加 `--overwrite`。

常用可选参数：

```text
--metrics faithfulness,context_recall
--metrics core
--metrics all
--batch-size 1
--limit 5
--answer-relevancy-strictness 1
--timeout 300
--judge-max-tokens 1536
--context-recall-max-tokens 512
--max-context-chars 1800
--skip-preflight
--fail-on-error
```

模型配置默认读取项目 `.env` 中的 `VLLM_LLM_BASE_URL`、
`VLLM_EMBEDDING_BASE_URL`、`VLLM_LLM_MODEL` 和
`VLLM_EMBEDDING_MODEL`，也可以用对应的 `RAGAS_LLM_*`、
`RAGAS_EMBEDDING_*` 环境变量或 CLI 参数覆盖。

## 结果解释

不要只看 `macro_average`。它只是不同指标均值的快速摘要，正式判断应查看
逐项分数和低分样本：

- `context_recall` 低：解析、切块或召回遗漏；
- `context_precision` 低：召回噪声较多；
- 检索指标高但 `faithfulness` 低：生成模型没有遵循上下文；
- `faithfulness` 高但 `factual_correctness` 低：回答偏离参考答案；
- `.doc` 解析乱码应保留在 `retrieved_contexts` 中，它是真实质量问题。
