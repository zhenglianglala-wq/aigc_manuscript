# PostgreSQL、向量检索与记忆策略

2026-12-01。生产默认使用 PostgreSQL 17 + pgvector，SQLite 仅为明确选择的离线测试和旧数据迁移/便携备份格式。缺少 DATABASE_URL 时拒绝启动，不会暗中回退 SQLite。

## 本机部署与迁移

```sh
.venv/bin/python scripts/configure_postgres.py --start
# 对已有工作区：先停止旧服务，备份，再迁移空目标。新工作区可直接启动。
.venv/bin/python scripts/photo_backup.py backup data/pre-postgres.zip --data-dir data
.venv/bin/python scripts/migrate_postgres.py --source data/studio.sqlite3 --data-dir data
.venv/bin/python scripts/migrate_postgres.py --source data/studio.sqlite3 --data-dir data --confirm
.venv/bin/python scripts/dev.py
```

配置脚本生成仅本机使用的随机凭证，写入权限600的 `.env`，保留现有模型配置，不打印密码。Compose 只绑定127.0.0.1:55432，固定PG镜像摘要，数据放独立Docker volume。默认库aigc_studio、用户aigc、独立schema aigc_studio。`.env.example`只有空凭证。请勿提交 `.env`、备份或模型文件。

迁移只读源库，在临时副本中完成格式升级和引用验证，向空目标一次事务导入并比对行数/hash；目标非空、源仍有写入、媒体缺失或验证失败均拒绝切换。原 SQLite 与媒体不删除，照片/参考文件继续使用 DATA_DIR。备份包含用户内容，应自行妥善保存。

连接池默认1–6连接；领域写事务使用跨进程advisory锁，版本冲突仍由应用校验。独占runtime锁限制每schema一个任务调度器，第二实例拒绝启动；锁连接丢失的旧实例禁止继续写入。重启只把未结束任务标记interrupted，禁止自动重发付费任务。本交付没有宣称多调度器任务租约或多人认证已实现。

## 备份与恢复

设置页的便携备份仍包含schema2实体、生成图片和参考帧，可直接校验并恢复到空 PostgreSQL 目标；派生语义索引可从已确认原文重建。模型缓存和密钥不进入便携备份。

便携 ZIP 可以独立恢复数据库和媒体。使用新的媒体目录，停止对应 schema 的工作台实例后执行：

```sh
.venv/bin/python scripts/migrate_postgres.py --source /path/to/workspace.zip --data-dir /path/to/recovered-data
.venv/bin/python scripts/migrate_postgres.py --source /path/to/workspace.zip --data-dir /path/to/recovered-data --confirm
```

预检核对归档和目标。正式恢复先安装媒体，再提交数据库。若在两步之间中断，重试会复用校验一致的媒体文件。遇到同名且内容不同的文件会停止并保留原文件。

数据库原生备份保留pgvector数据，使用PG17的pg_dump/pg_restore：

```sh
.venv/bin/python scripts/postgres_backup.py backup data/database.dump --container aigc-script-studio-postgres-1
.venv/bin/python scripts/postgres_backup.py validate data/database.dump
# 恢复前停止所有写入，DATABASE_URL/POSTGRES_SCHEMA必须指向空目标
.venv/bin/python scripts/postgres_backup.py restore data/database.dump --container aigc-script-studio-postgres-1 --confirm
```

原生归档带SHA256/计数/hash清单，不含本地媒体；媒体用便携ZIP单独备份。恢复要求空目标并取得调度锁。导入及验证都在同一事务内，失败回滚。可用 `--schema` 恢复到另一空 schema 作演练。请先在独立实例验证恢复；不要在运行中的工作区替换数据库。

PG配额监控本schema活记录及实际关系分配空间，媒体和受管理备份另计。事务回滚不保证物理关系文件缩小；VACUUM/ANALYZE使死元组可复用。宿主PG WAL、Docker volume和历史原生备份仍需管理员设置磁盘配额/监控，界面不会把逻辑配额冒充宿主物理磁盘硬限。

## 本地 episode 语义检索

默认 FastEmbed 0.9.1 + ONNX CPU、BAAI/bge-small-zh-v1.5，512维中文向量。首次下载约91 MiB，缓存放 DATA_DIR/embedding-models，上限500 MiB；只保留一个活动模型，查询RAM缓存最多128条。可显式选择loopback Ollama；远程/收费嵌入服务不接入此路径。

真实模型索引与查询均在数据库事务外执行；入库和context冻结时重新核对记忆正文hash、version、确认状态、owner和项目。PG用pgvector余弦检索，模型与维度必须一致，每条记忆只有一个索引记录；编辑/停用/删除使旧向量立即失效，后续请求重建。默认阈值0.55、最多5条；阈值须按业务样例校准，不承诺所有自然语言都准确召回。长记录按重叠窗口编码并聚合，避免只编码开头。

- `GET /api/memories/semantic/status`：模型、就绪状态、已索引/待重建数量、缓存和阈值。
- `POST /api/memories/semantic/reindex`：本地重建确认过的episode索引，无付费调用。
- 创作API自动在事务外准备检索；若期间简介版本或会话策略改变，409 RETRIEVAL_STALE保留用户输入。
- 独立会话不读取用户记忆、不产生嵌入；无episode也不调用模型。
- 模型不可用返回503 SEMANTIC_UNAVAILABLE；明确 EMBEDDING_MODE=disabled 时标记skipped，不冒充关键词语义检索。

参考：[FastEmbed官方仓库](https://github.com/qdrant/fastembed)、[中文模型卡](https://huggingface.co/BAAI/bge-small-zh-v1.5)、[pgvector](https://github.com/pgvector/pgvector)。依赖许可证：FastEmbed Apache-2.0、中文模型MIT、psycopg/psycopg-binary/psycopg-pool LGPL-3.0-only；全部依赖固定在requirements.lock。

## 重要性、硬约束和项目例外

Memory新增 `priority`（0–100，默认50）、`pinned`、`required`、`conflict_key`、`overrides_memory_ids`。scope/project_id/source_version/selection_reason与覆盖版本进入context。

- core、negative、pinned、required必带，先保证完整正文；超过6000字符预算返回409 MEMORY_BUDGET_EXCEEDED，任务不会启动，也不会跳过一条重要记忆。可选旧版本注释不能挤掉当前约束。
- 普通可选偏好按项目范围、重要性和时间排序。同一声明冲突键（如ending）的项目偏好作为用户偏好的局部例外；显式override也记录覆盖依据，用户原记忆保持原状。
- 项目例外冻结目标记忆版本。negative不能按scope或冲突键自动撤销，必须显式引用，并在确认时提交 `confirm_negative_override=true`；编辑后重新确认。
- 明确禁止词与must_include/项目明确正向要求冲突返回409 MEMORY_CONFLICT。“写实战斗”不会自行推断成血腥。当前确定性检测只覆盖声明关系和保守字面冲突，不冒充通用自然语言矛盾证明。
- 覆盖目标即使未直接注入，也进入overridden_memory_ids失效链；改动目标后旧候选不可继续应用。

设置入口显示语义模型状态；记忆表单支持重要性、置顶/必带、冲突主题和项目例外；回避项例外有单独授权勾选。旧记忆默认字段保守回填，不改变正文版本。
