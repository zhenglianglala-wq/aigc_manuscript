# 项目代码与协作边界

已实现本地工作台。完整方案见 docs/project-plan.md；接口见 docs/api-contract.md；团队见 docs/agent-team.md。验收状态以 docs/validation.md 为准，离线测试不代表真实模型效果。

## 目录职责

- frontend/src/app/App.tsx：工作台协调；features/：用户、项目、对话、记忆、分镜与候选；styles/：主题材质；api/：HTTP 与下载。
- backend/main.py：FastAPI 入口、API 和配置；schemas.py：边界校验；store.py：SQLite 事务、版本与数据库版本检查。
- agents/：角色判断与结构化输出，不直接访问数据库。
- tools/model.py：兼容文本接口和受批准的调用；compiler.py：逐秒/分镜 Prompt 和机械检查。导出目前位于 backend/main.py，不做视频生成。
- skills/：任务方法；prompts/：版本化提示词。
- workflows/runner.py：编排、输出校验、候选与有限修复；API/store 负责幂等和版本事务。memory_extract/memory_evolve 走同一编排与批准门，只产出记忆候选或演化提案，不产生剧本候选。
- context/assembly.py：有长度预算的上下文与来源摘录，不自动保存长期记忆。
- memory/lifecycle.py：失效沿来源消息→上下文→任务→衍生回复传播，不直接修改剧本。记忆分 core/preference/episode/negative 四类：前三类全量注入，episode 按 keywords 对简介+指令焦点过滤、未填 keywords 保守带上、最多5条；每类容量上限 core/preference/negative 各20、episode 100，用户桶与项目桶独立，candidate 占额，创建与确认双入口校验，超限 MEMORY_LIMIT 只报错不删数据；记忆块渲染固定带"没有记录"弃答指令，照片任务不注入；旧数据启动回填 preference 不改 version/updated_at。AI 提炼（memory_extract run，扫描项目最近 30 条未排除消息）与冲突分析（memory_evolve run，最近确认记忆+同桶同伴）产物只能是候选/待处理提案；提炼提交事务内重查引用来源，失效来源的候选跳过且不回显正文；演化提案冻结双方版本与桶归属，apply 校验状态+版本，被编辑后返回 EVOLUTION_STALE；确认时本地规则自动生成 rule 提案；提案 apply 才停用旧记忆并写 supersededBy，注入呈现 previous 且快照记录 previous_memory_ids 纳入失效链。设计与边界见 docs/memory-design.md。
- tests/：unit、api、e2e；evals/：50 个固定创作案例与质量量表。
- data/：本地运行数据，Git 忽略。

照片：`backend/photo_api.py`、`photo_schemas.py` 管理独立项目；`workflows/photo.py` 分别编排 Prompt 与图生任务；`tools/photo_model.py` 管理通用 Base64 和明确选择的阿里云官方 URL 图片协议，独立 Key/开关/用途批准。URL 下载不得携带 Key；须限制官方主机、解析地址、重定向、大小和解码。`frontend/src/features/photos/` 为独立工作区。`scripts/photo_backup.py` 处理包含照片文件的完整 ZIP 备份。

照片 Prompt 操作不能隐式调用图片模型；直接输入 Prompt 生图不应调用文字模型。图片区分项目来源与直接输入，保持实际文本和版本快照。Pillow 仅验证图片字节可解码；不将离线占位图标为真实照片。新增照片验收见 docs/photo-validation.md。

前后端职责由各子 agent 独立承担，测试成员独立验收。共享契约和其他成员目录的修改由主 agent 协调。普通聊天只产生消息或候选；正式剧本变更需要用户应用且基础版本一致。

## 测试要求

必须验证时间覆盖 [0,N)、版本冲突、刷新持久化、导出解析、取消和重复请求、项目记忆隔离、确认前不注入、删除传播以及费用批准拦截。

真实 GUI 验证完整创作与对话/记忆流程、连续切换至少 20 次、错误恢复、键盘和 200% 缩放。离线 fixture、真实模型和外部视频效果分别报告。

权威命令：`.venv/bin/python -m pytest tests/unit tests/api -q`；前端目录 `pnpm build`；fixture服务下 `.venv/bin/python evals/runner.py --base-url http://127.0.0.1:8000`。浏览器命令和环境见 docs/validation.md。

## 依赖策略

使用项目虚拟环境、requirements.lock、frontend/pnpm-lock.yaml。Python 3.11+，Node 22.13+，pnpm 11.25.0。新增依赖说明用途并核验许可证，选择兼容稳定版本。没有明确需求时不引入向量库、消息队列或重型 Agent 框架。不要读取其他项目密钥；.env.example 只允许空值或假值，.env 不入 Git。付费调用需用户批准，配置 Key 本身不构成授权。

Prompt质量：tools/prompt_quality.py只做有原文依据的启发式检查，不输出美学总分或模型胜率。优化方向及assumptions保存创作来源；诊断不改稿、不调用模型。photo_feedback按资产冻结来源，项目删除时同步清理。动作优先视频适配1.2须保留全部后续动作，不能回退为只取首秒。对照实验方案和未实现边界见docs/prompt-quality.md。

tools/photo_guidance.py按当前简介、媒介和修改指令提供本地场景写作检查项，workflows/photo.py将完整的版本化writing_guidance_snapshot存入任务，文字调用仅接收匹配场景的写作提示及可见物理线索；不引入额外模型调用，不改写用户的硬约束或直接生图Prompt，不自动学习全局偏好。照片人工对照与改进说明见docs/photo-prompt-improvements.md。

prompts/physics.json与tools/physics_guidance.py提供照片/视频共用的物理机制写作指导和人工核查问题，不执行仿真、不读图片、不输出物理通过分。视频指导快照必须放任务顶层，不能改写用于幂等比较的request。动作优先适配1.2保留每秒连续性，不能强制碰撞/急停平滑。研究与输入输出边界见docs/physics-grounded-prompts.md。

tools/photo_submission.py为照片项目提交格式1.0：正向与避免段分开组装，实际文本在任务创建时冻结。前端submission.ts镜像格式并通过expected_submission_prompt接受后端核对；变更格式须同步预览、复制、导出、供应商及资产测试。直接输入逐字，旧任务恢复不得重编译。场景指导1.2默认只细化已有实体，通常选择2至3条必要可见线索，不截断硬约束；明确媒介、光线、裁切与超现实要求优先。

backend/workspace_state.py负责SQLite偏好和分产品工作位置的白名单API；context/assembly.py按会话context_policy隔离历史与已确认记忆。新会话isolated、旧会话显式回填project_memory；跨会话消息引用拒绝。frontend/components/WorkspacePreferences.tsx启动读取服务端偏好，hooks/useWorkspaceCheckpoint.ts串行保存导航；features/chat/SessionHistory.tsx与ChatPanel.tsx分别管理会话选择及按会话隔离的浏览器草稿。WorkStatus.tsx只汇总真实任务/候选，不启动任务。prompts/performance.json/tools/performance_guidance.py为可选人物情绪短镜头指导；任务快照放顶层，不修改request幂等，不强制固定表演。测试要覆盖策略切换、迟到回复、草稿隔离、重启读取、导航产品归属和模式切换保留已有事实。边界见docs/session-preferences.md。

frontend/src/domain/approvals.ts负责前端可用文字批准筛选，ProjectCallAccess.tsx提供项目内批准；项目与模型配置切换需重置未提交的接受费用勾选，不继承到其他项目。后端仍执行最终费用门。前端回归：node --test frontend/tests/approval-selection.test.mjs（使用已有TypeScript编译依赖，无新增依赖）。

存储schema2：backend/content_store.py负责不可变正文哈希、source_refs截取范围和透明hydrate；Store所有读须持锁完成hydrate，写须在tx中，消息/排除来源/删除hook同步更新context/summaries.py的每会话32来源增量摘要。只更新命中的源片段，不触发模型；任务输入仍冻结版本。维护通过backend/storage.py压缩引用和GC、轮转备份、回收孤儿文件，独立限制DB512MiB/持久数据2GiB，并发4任务。WAL/VACUUM临时占用另报。脚本备份校验正文hash、范围、request_refs路径和业务归属。backend/style_references.py管理有界图片/视频抽帧、确认和受批准的视觉分析；style_selection.py冻结最多3份参考、6000字符维度描述。素材修改/删除/重分析传播失效，不能绕过候选应用和费用门。实现与验收见docs/storage-and-references.md。

生产库改为PostgreSQL17+pgvector，backend/database.py显式选库（缺DATABASE_URL不回退），postgres_store.py提供连接池/事务/单调度锁与断锁写入fencing；SQLite仅兼容fixture/迁移。scripts/configure_postgres.py和compose.yaml负责本机服务，migrate_postgres.py只读源/空目标/原子导入核hash，postgres_backup.py提供原生向量备份恢复。memory/resolution.py负责必带预算和明确项目例外，memory/semantic.py/tools/embeddings.py负责事务外本地中文嵌入、版本复核和pgvector余弦；禁止用关键词兜底冒充语义检索，远程付费embedding不接入。新增依赖许可证和运行限制见docs/postgresql-operations.md。测试须显式STORE_BACKEND=sqlite且隔离DATA_DIR，真实PG用TEST_POSTGRES_URL/AIGC_TEST_POSTGRES_URL独立schema；真实模型用AIGC_REAL_EMBEDDING_TEST=1。
