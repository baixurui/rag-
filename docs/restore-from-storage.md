# 从 storage/files 恢复历史文件

本脚本用于把磁盘上仍存在、但当前数据库中没有记录的历史上传文件重新登记到 RAG 系统，并恢复测试账号。

## 脚本位置

```bash
/root/autodl-tmp/my-rag/backend/scripts/restore_from_storage.py
```

## 会恢复什么

- 创建或更新测试账号：
  - `admin / admin123 / SUPER_ADMIN / admin@myrag.com`
  - `kbadmin / test123 / ADMIN / kbadmin@test.com`
  - `auditor / test123 / AUDITOR / auditor@test.com`
  - `normaluser / test123 / USER / normaluser@test.com`
- 创建或复用知识库：`历史文件恢复`
- 将 `历史文件恢复` 归属给 `admin`
- 将 `kbadmin` 绑定为该知识库管理员
- 扫描历史文件目录并创建 `documents` 记录
- 调用现有解析、切块、embedding、Qdrant 入库流程

## 默认扫描目录

- `/root/autodl-tmp/my-rag/storage/files`
- `/root/autodl-tmp/my-rag/backend/storage/files`

## 预览，不写库

```bash
cd /root/autodl-tmp/my-rag/backend
python scripts/restore_from_storage.py --limit 20
```

输出包含 `DRY RUN` 时表示没有写入数据库。

## 小批量执行

建议先恢复 20 个文件观察效果：

```bash
cd /root/autodl-tmp/my-rag/backend
python scripts/restore_from_storage.py --execute --limit 20
```

## 全量执行

```bash
cd /root/autodl-tmp/my-rag/backend
python scripts/restore_from_storage.py --execute
```

## 只登记文档，不解析切块

```bash
cd /root/autodl-tmp/my-rag/backend
python scripts/restore_from_storage.py --execute --skip-processing
```

## 指定额外目录

```bash
cd /root/autodl-tmp/my-rag/backend
python scripts/restore_from_storage.py --execute --source /path/to/other/files
```

## 验证

恢复后刷新前端：

- 登录 `admin / admin123`，后台用户管理应看到 4 个测试账号。
- 知识库管理应看到 `历史文件恢复`。
- 登录 `kbadmin / test123`，应能管理 `历史文件恢复`。
- 登录 `auditor / test123`，应只读查看。

## 幂等性

脚本按 `storage_path` 去重。重复执行不会重复登记同一个文件。

## 注意事项

- 旧数据库没有可靠记录时，无法恢复原始 owner、原知识库名和原上传时间。
- 单个文件解析失败不会中断全局恢复，失败会记录在输出 summary 中。
- 如果要进入 Qdrant，运行脚本前请确保后端依赖服务已启动：Embedding、Reranker、Qdrant。
