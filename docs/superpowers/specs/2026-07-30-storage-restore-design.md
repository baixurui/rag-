# 历史文件与测试账号恢复设计

日期：2026-07-30

## 背景

当前运行数据库是 `/root/autodl-tmp/my-rag/data/rag.db`，其中只有 `admin` 用户，没有知识库、文档和切块记录。磁盘上仍存在大量历史上传文件，主要位于 `/root/autodl-tmp/my-rag/storage/files` 和 `/root/autodl-tmp/my-rag/backend/storage/files`。需要用安全、幂等、可验证的方式把这些文件重新登记到当前数据库，并调用现有解析、切块、embedding 和 Qdrant 入库流程。

## 目标

1. 创建或更新测试账号：`kbadmin`、`auditor`、`normaluser`，密码均为 `test123`，角色按 `docs/权限区别.md` 设置。
2. 确保 `admin` 是 `SUPER_ADMIN`。
3. 创建或复用 `历史文件恢复` 知识库，归属 `admin`。
4. 将 `kbadmin` 绑定为该知识库管理员，写入 `kb_admins`。
5. 扫描历史 storage 文件，重新创建 `documents` 记录。
6. 批量调用现有 `process_doc()`，完成解析、切块、embedding 和 Qdrant 入库。
7. 默认 dry-run，不写数据库；只有传 `--execute` 才真正执行。

## 范围

纳入本次：

- 编写 CLI 恢复脚本：`backend/scripts/restore_from_storage.py`。
- 添加单元测试覆盖文件名解析、文件扫描去重、账号 upsert 和 dry-run 行为。
- 添加文档说明运行命令和风险提示。

不纳入本次：

- 不从旧数据库恢复原 owner、原 KB 名、原上传时间；当前没有可靠数据库记录可用。
- 不删除磁盘历史文件。
- 不覆盖已有文档记录。
- 不绕过现有解析/切块/embedding/Qdrant 逻辑。
- 不修改前端页面。

## 恢复策略

历史文件统一导入到 `admin` 名下的 `历史文件恢复` 知识库。`admin` 作为 `SUPER_ADMIN` 可以管理全部；`kbadmin` 作为 `ADMIN` 通过 `kb_admins` 绑定管理该知识库；`auditor` 只读；`normaluser` 保持普通用户权限。

## 脚本行为

脚本默认扫描以下目录：

1. `/root/autodl-tmp/my-rag/storage/files`
2. `/root/autodl-tmp/my-rag/backend/storage/files`

支持参数：

- `--execute`：真正写入数据库并处理文档；未提供时只输出计划。
- `--limit N`：限制处理文件数量，便于小批量验证。
- `--source PATH`：追加扫描目录，可重复传入。
- `--kb-name NAME`：目标知识库名称，默认 `历史文件恢复`。
- `--skip-processing`：只登记文档，不解析切块和入 Qdrant。

幂等规则：

- 用户按 username/email upsert。
- 知识库按 name + owner_id upsert。
- `kb_admins` 按 `(user_id, kb_id)` upsert。
- 文档按 `storage_path` 去重；数据库已有同路径记录则跳过。
- 同一次扫描中同一路径只处理一次。

文件名规则：

历史文件名通常是 `<uuid>-<原始文件名>`。脚本会识别前 36 位 UUID 加连字符的前缀，并恢复展示用 `filename`。无法识别时保留原文件名。

## 错误处理

- 单个文件处理失败不终止全局任务，记录到 summary。
- 解析/embedding/Qdrant 失败由 `process_doc()` 写入文档状态和 `parse_error`。
- 脚本结束输出：扫描数量、跳过数量、登记数量、处理成功数量、失败数量和失败文件列表。
- dry-run 不写入数据库、不调用 `process_doc()`。

## 测试策略

1. 测试文件名解析：带 UUID 前缀和不带前缀两种情况。
2. 测试扫描去重：同一路径只出现一次，目录不存在不报错。
3. 测试测试账号 upsert：角色和密码 hash 被正确设置。
4. 测试知识库和 `kb_admins` upsert：重复执行不产生重复记录。
5. 测试 dry-run：不会创建用户、知识库和文档。
6. 运行后端完整测试。

## 运行命令

预览：

```bash
cd /root/autodl-tmp/my-rag/backend
python scripts/restore_from_storage.py --limit 20
```

执行小批量：

```bash
cd /root/autodl-tmp/my-rag/backend
python scripts/restore_from_storage.py --execute --limit 20
```

执行全量：

```bash
cd /root/autodl-tmp/my-rag/backend
python scripts/restore_from_storage.py --execute
```

## 自检结果

- 无待定项。
- 范围聚焦：只做历史文件登记、切块入库和测试账号恢复。
- 权限策略与 `docs/权限区别.md` 一致。
- 默认 dry-run，避免误写库。
- 幂等设计避免重复导入。
