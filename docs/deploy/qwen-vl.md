# MinerU + Qwen3-VL 文档处理

上传的 PDF 和图片先由 MinerU 解析。系统会在 MinerU 临时目录删除前，把 Markdown 引用和 `content_list` 中的独立图片持久化到 `storage/parsed/mineru-images`，并提取图片页码、图注及邻近文本。启用视觉复核后，这些独立图片会直接交给 `qwen3-vl-flash` 生成可检索的自包含 Markdown；候选整页截图仍用于扫描页、复杂表格、流程图和页面布局复核。MinerU 原文始终保留，两类视觉补充都会在切块前追加到解析文本。

## 安全配置

不要把真实 API Key 写入代码、配置样例、日志或版本库。已经发送到聊天或其他第三方位置的 Key 应先在百炼控制台作废并重新生成。

在项目根目录的 `.env` 或部署环境密钥中设置：

```env
QWEN_VL_ENABLED=true
DASHSCOPE_API_KEY=replace-with-a-new-key
DASHSCOPE_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
QWEN_VL_MODEL=qwen3-vl-flash
```

`.env` 已被 `.gitignore` 排除。容器部署时，`docker-compose.autodl.yml` 会通过 `.env.autodl` 把这些变量注入后端。

## MinerU 独立图片

MinerU 导出的图片按文档持久化，并尽量关联以下信息：

- `content_list` 中的 `page_idx`、图注和脚注；
- Markdown 图片引用所在的最近标题；
- 图片前后相邻的正文、标题或表格说明。

每张图片与这些文本上下文一起发送给 Qwen3-VL。视觉模型输出必须是可直接进入 RAG 的自包含 Markdown，不能只写“见图”。默认每个文档最多处理 `QWEN_VL_MAX_MINERU_IMAGES=24` 张独立图片；设为 `0` 可关闭单图理解，仅保留整页复核。

图片资产保存在 `storage/parsed/mineru-images/{document-key}/`。已有文档需要重新索引，才能重新运行 MinerU 并生成图片资产与视觉补充。

## 页面路由

默认配置为 `QWEN_VL_REVIEW_MODE=auto`。系统会复核以下页面，最多处理 `QWEN_VL_MAX_PAGES` 页：

- 可提取文字少于 `QWEN_VL_MIN_TEXT_CHARS` 的扫描页；
- 图片面积占比达到 `QWEN_VL_MIN_IMAGE_AREA_RATIO` 的图表页；
- 矢量绘制对象达到 `QWEN_VL_MIN_DRAWING_COUNT` 的复杂表格或流程图页。

需要逐页复核时可设置：

```env
QWEN_VL_REVIEW_MODE=all
QWEN_VL_MAX_PAGES=100
```

全页模式会显著增加调用费用和处理时间。超过页数上限的页面不会发送给百炼。

## 失败策略

`QWEN_VL_FAIL_OPEN=true` 是默认值。单页调用失败时，文档继续使用 MinerU 结果进入索引，任务元数据会标记为 `partial` 或 `failed`。设置为 `false` 后，任一视觉复核失败都会使文档任务失败并进入现有重试流程。

如果启用了 Qwen VL 但没有配置 `DASHSCOPE_API_KEY`，任务会直接报告永久配置错误；生产启动检查也会拒绝该配置。

## 主要参数

| 参数 | 默认值 | 说明 |
|---|---:|---|
| `QWEN_VL_CONCURRENCY` | 2 | 单文档视觉请求并发数 |
| `QWEN_VL_MAX_MINERU_IMAGES` | 24 | 每个文档最多直接理解的 MinerU 独立图片数，0 表示关闭 |
| `QWEN_VL_TIMEOUT_SECONDS` | 120 | 单次请求超时 |
| `QWEN_VL_RENDER_DPI` | 144 | PDF 页面渲染清晰度 |
| `QWEN_VL_MAX_TEXT_CHARS` | 12000 | 每页随图发送的文本上限 |
| `QWEN_VL_MAX_OUTPUT_TOKENS` | 2048 | 单页最大输出 token 数 |
| `QWEN_VL_ENABLE_THINKING` | true | 启用百炼 Thinking 参数 |

修改配置并重启后端后，只对新上传或重新解析的文件生效。已有文档需要触发重新解析才能生成视觉复核补充。
