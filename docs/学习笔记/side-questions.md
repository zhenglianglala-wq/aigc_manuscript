# 插问档案（side-questions）

> 用法：学习中随时插问。处理流程：①先用故事/类比讲懂 → ②把解释补进对应章节文档 → ③新术语按「一词一档」归档到这里（定义 + 项目内位置 + 相关章节编号）。
> 词条持续积累；SQ05-xx 为第05章新增档案编号。

## 术语档案

### FastAPI（2026-11-19 插问，出处：01 章 §1 故事版「车间」）

- **定义**：Python 的现代 Web 框架，负责 HTTP 请求 ↔ Python 函数调用的翻译。核心机制：路由装饰器（`@app.get/post/patch/delete`）、Pydantic 类型标注驱动的自动参数校验（不合格自动 422）、原生 async 支持、从代码自动生成 OpenAPI 交互文档（`/docs` 路径）。
- **类比**：后厨门口的接待员兼传菜系统——验单、派单、端菜、贴菜单，自己不做菜。
- **项目内位置**：`backend/main.py` 的 `create_app()` 创建实例；几十个路由装饰器注册全部 API；两个异常处理器（DomainError → 业务错误、RequestValidationError → 422 统一格式）；CORS 中间件限 localhost；lifespan 钩子负责优雅关闭（取消任务、WAL checkpoint、关库）。
- **选型理由**：对比 Flask（校验靠扩展/异步后补）与 Django（全家桶 ORM 与单表自管设计冲突）；「校验内建 + 原生异步 + 自动文档」正好对上「后端是最终校验来源」和「后台任务」两个核心需求。
- **相关档案/章节**：第 03 章（任务的一生：async dispatch）、第 04 章（费用门：路由层入口校验）。

### SSE / 流式输出（2026-11-19 插问「？」，出处：01 章 §2.2 未实现清单）

- **定义**：SSE（Server-Sent Events）= 基于 HTTP 长连接的「服务器→浏览器」单向推送协议，是聊天「打字机」效果的常见实现。流式输出=生成一点推一点，不等整体完成。三档实时方案：SSE（单向推送）＜WebSocket（双向全双工）＞映序现状：轮询（定时问询）。
- **项目内位置**：前端 `App.tsx` 对进行中任务每 700ms 轮询 `GET /api/runs/{id}`（失败指数退避至 8s）；`tools/model.py` 的 `complete` 要求模型一次返回完整 JSON（`response_format: json_object`），无流式。
- **不做流式的取舍**：完整 JSON 才能过 Schema 校验（半截 JSON 无法验「时间轴恰好 N 条」）+ 单用户本地轮询延迟无感。计划书预留「聊天可后续加 SSE，正确性不依赖流式」。
- **相关档案/章节**：第 03 章（run 状态机与轮询）、第 04 章（complete 的 JSON 协议）。

### 抽取式摘要（extractive summary）（2026-11-19 插问「？」，出处：01 章 §2.2 未实现清单）

- **定义**：对话压缩的「剪报」法——从原文截取片段拼接成摘要，一个字不改。对比**生成式摘要**（abstractive）：模型用自己的话概括，压缩率高但调用要花钱、可能幻觉污染。映序是抽取式。
- **项目内位置**：`context/assembly.py` 的 `assemble`：最近 12 条全文（12000 字符预算，单条上限 4000），更早消息截前 120 字符进 2400 字符摘要预算；产物 `summary={'text', 'source_message_ids', 'method': 'extractive'}`。
- **取舍理由**（计划书原话）：「模型生成摘要也属于调用，遵守同一授权规则」——生成式不是不能做，是要花钱+过批准门。
- **论文对照（MemoBrain）**：「旧对话不全量携带，压缩有结论的部分」。映序口径：✅ 已实现机械截取版；⚠️ 未实现模型语义压缩版。
- **相关档案/章节**：第 05 章（上下文组装：三段预算）、第 07 章（记忆与上下文论文对照）。

### 竞态条件 / TOCTOU（2026-11-19 插问「？」，出处：01 章 §5.2 假设表第 3 行）

- **定义**：竞态条件（race condition）= 多个并发操作交错执行导致结果依赖时序的 bug。TOCTOU（time-of-check to time-of-use）=「检查」与「使用」之间状态被并发方改变，典型如「查无重复 → 写新记录」两步之间被插入，导致重复创建。解法：把查与写包进同一原子事务，或加锁串行化。
- **项目内位置**：`backend/main.py` 的 `run_create`/`message_send` 调 `launch`（查幂等键 + 写 run）整体包在 `with store.tx()` 里；`store.tx()` = `threading.RLock` + `BEGIN IMMEDIATE` + commit/rollback（`backend/store.py`）。
- **代价关联**：去重失败 → 重复 run → 真实模式重复付费、重复扣批准次数；去重命中返回 `(existing, None)`，`dispatch` 空转。
- **三层串行保险**：事件循环（async 端点查写间无 await）→ 进程内 RLock（同步端点）→ BEGIN IMMEDIATE（SQLite 写锁，跨连接也串行）。
- **相关档案/章节**：第 02 章（事务与 WAL）、第 03 章（幂等全链路）。

### BEGIN IMMEDIATE（2026-11-19 插问「？」，出处：01 章 §5.2 假设表第 3 行）

- **定义**：SQLite 事务启动模式。默认 `BEGIN` 懒加锁：到第一条写语句才申请写锁，并发「先读后写」的后到者在提交时才报 database is locked（迟到失败）。`BEGIN IMMEDIATE` 在事务开始时就独占写锁，其他写事务排队等待——把「迟到的报错」前置为「早到的排队」，使「先查后写」整块原子。
- **项目内位置**：`backend/store.py` 的 `tx()`：`self.conn.execute('BEGIN IMMEDIATE')`；配合 WAL 日志模式（`PRAGMA journal_mode=WAL`）与进程内 `RLock` 构成三层串行。
- **边界提醒**：它保证的是同一数据库文件上的写事务串行（跨连接、跨进程都算）；不替代进程内任务管理（asyncio `tasks` 集合仍是单进程的）。
- **相关档案/章节**：第 02 章（存储引擎：事务、WAL、备份停服约定）、第 03 章（幂等）。

### Redis（为什么不用）（2026-11-19 插问，出处：01 章 §5.2 假设表延伸）

- **定义**：独立网络服务 + 内存键值存储。强项：多进程/多机共享、微秒级读写、TTL 键、发布订阅、分布式锁（Redlock）。代价：多一个系统服务要安装/启动/监控 + 每次操作的网络往返序列化 + 默认持久化较弱（快照式，宕机丢最近写入；AOF 可缓解）。
- **映序不用它的逐项替代**：缓存→同进程读 SQLite；任务队列→`asyncio.create_task` 进程内任务 + run 实体持久化 + 重启标 `interrupted`；分布式锁→`RLock` + `BEGIN IMMEDIATE`；TTL→批准单 `expires_at` 字段 + 用时比较（惰性过期，见 `preflight`/`complete` 的复核）；计数→`calls_used`/`spent` 事务加减；推送→前端轮询。
- **两条硬理由**：开箱即用与测试隔离（conftest 只需临时目录）；默认持久性 SQLite 反而占优。
- **何时该上**：单机假设被破坏之时（多实例/高并发/跨机/推送 fan-out）；候选还包括 Postgres LISTEN/NOTIFY 等。
- **文档依据**：agent.md「没有明确需求时不引入向量库、消息队列或重型 Agent 框架」；project-plan.md §10。
- **相关档案/章节**：01 章 §5.2（单机假设表 + BEGIN IMMEDIATE 补档）；第 02 章（存储）、第 03 章（任务执行与取消）。

### 乐观锁（2026-11-23 插问「？」，出处：02 章 §1 全景图）

- **定义**：不预先加锁、提交时验证前提条件的并发控制。对立面是悲观锁（先锁再改）。验证凭据通常是版本号（数据每次修改 +1，提交时比对「我看到的版本」与「当前版本」）；硬件级同款思想是 CPU 的 CAS 指令（Java AtomicInteger 底层）。
- **类比**：维基百科编辑冲突提示（提交时检测，编辑时不锁）；Git push 遇远端更新要求 rebase。
- **项目内位置**：请求字段 `base_revision`（schemas 各 Patch 的必填）；`backend/store.py` 的 `match_version`（一行比对，不等抛 409 REVISION_CONFLICT）；`write_revision` 每次 current_revision+1；记忆编辑的 `expected_version` 是同一思想在记忆实体上的复用（`memory_edit`/`memory_confirm`）。
- **选型标准**：冲突窗口小 + 重试代价低 → 乐观；冲突频繁 + 持锁代价高 → 悲观。映序：单用户双标签页场景，冲突损失被前端草稿兜底。
- **相关档案/章节**：02 章 §5（版本引擎）、§10 Q2/Q3；第 03 章（launch 的版本校验关卡）。

### 快照式版本 vs diff（2026-11-23 插问「数据库也不能直接增删查改吗？后面追加的是json？」，出处：02 章 §2/§5）

- **定义**：版本存储的两种哲学。**快照式**：每个版本存全量数据副本（整份 document JSON），自足完整；**diff 式**（Git 类）：只存与父版本的差异，读取需从基线重放补丁链。
- **分层澄清**：SQLite 引擎层完全支持直接增删查改（无触发器/外键拦截）；「不许直接改」是**应用纪律**——唯一 SQL 入口 `store.py` 五动作（get/list=SELECT、put=UPSERT、delete=DELETE、tx=事务），业务代码无裸 SQL；防涂改历史靠代码组织（`write_revision` 对 revision 只 INSERT）+ `user_version` 闸门 + 备份校验，不靠引擎强制。
- **项目内位置**：revision 行的 value 列 = `{version,parent_version,source,document,brief,title,created_at}` 全量 JSON；`dumps`（store.py，compact 分隔符 + ensure_ascii=False）序列化，`get` 时 `json.loads` 还原。
- **取舍**：快照式换「恢复=读一行、逐版本独立校验、无补丁链损坏风险」，代价是存储翻倍（单用户几 KB 量级可忽略）；若规模到多人协作/大文档，才值得换 diff 或行级存储。
- **相关档案/章节**：02 章 §2（单表设计）、§5（版本引擎）、§10 Q4；Redis 词条（同款「简单换规模」决策风格）。

### 一致快照与撕裂读（2026-11-23 插问「？」，出处：02 章 §4 读路径）

- **定义**：一致快照（consistent snapshot）= 读操作看到的数据库定格在某一个提交点，绝无「写了一半」的中间态。SQLite 每条单独 SELECT 自带隐式事务，WAL 模式下读者用「读标记」在语句开始时定住快照点。**撕裂读**（torn read）= 连续多条查询各自取到不同时刻的快照，单条都对、合起来矛盾。
- **概念三分家**：锁=互斥（谁能用）；事务=原子（全有或全无）；隔离性=不见未提交数据（引擎保证，非锁的功劳）。
- **项目内位置**：`backend/store.py` 的 `get`/`list`（锁内单条 SELECT，无显式事务）；撕裂读防线实例：`backend/main.py` 的 `conversations` 端点把 `conversation_summary` 循环包在 `with store.lock:` 里（三条查询一组定格）；`launch` 的连读写进 `tx()`。
- **边界**：RLock 只管本进程；跨进程写者可造成连读组不一致（单机假设的又一面），单条读不受影响。
- **相关档案/章节**：02 章 §3（WAL）、§4；01 章 §5.2 假设表；第 03 章（launch 在事务内读冻结快照）。

### WAL（Write-Ahead Log，写前日志）（2026-11-23 插问「详细解释 wal」，出处：02 章 §3）

- **定义**：日志模式一种——事务修改先以「帧」（页内容+校验和）顺序追加到 `-wal` 文件，提交=追加提交标记帧；主库文件由 checkpoint（合账）批量合并更新。redo 思路（记录新值、崩溃重放），相对回滚日志的 undo 思路（备份旧值、崩溃撤销）。MySQL InnoDB redo log 同思想。
- **收益**：读写不互斥（写者追加日志、读者读主库+日志前缀快照）；写变顺序 I/O；崩溃恢复简单（标记前断电=孤儿帧无视，标记后断电=重放不丢）。
- **代价**：文件×3（主库+`-wal`+`-shm` 共享内存索引）；运行中 cp 主库=旧状态；网络文件系统不可靠；只写不合账会膨胀（默认约 1000 页 auto-checkpoint）。
- **项目内位置**：`backend/store.py` 初始化 `PRAGMA journal_mode=WAL`；`backend/main.py` lifespan 关停 `wal_checkpoint(TRUNCATE)`；`scripts/backup.py`/`photo_backup.py` 恢复前查 `-wal`/`-shm` 存在即拒绝；备份统一走 `conn.backup()` 快照 API。
- **面试速答**：为什么开 WAL（并发+快照+顺序写）/ checkpoint 是什么（合并回主库+截断）/ 为什么备份不能 cp（数据可能还在 WAL 未合并）。
- **相关档案/章节**：02 章 §3（三层串行）、§4（一致快照词条）、§7（备份）；「一致快照与撕裂读」词条。

### 依赖失效原则（2026-11-23 插问「？」标三个特殊入口整段，出处：02 章 §5）

- **定义**：当某产物的生成依据（上游数据/前提）发生变更时，产物必须失效或清空，不能带着旧依据「假装有效」。失效方式按爆炸半径分：局部失效（重新编译/打回待确认）与清空重建（核弹按钮），但历史/备份永不删除（可恢复兜底）。
- **映序三实例**：简介本体变更→document 清空（`project_update` 比对时排除 prompt_profile/performance_mode——表述变更不算依据变更）；故事编辑→confirmed 打回 False + beats/shots 清空（`story_update`；逐秒引用 character_ids/scene_id，防悬空引用）；恢复历史→追加而非篡改（`restore`，历史不可改写）。
- **跨域投影**：第 07 章记忆失效传播（`memory/lifecycle.py` 的 `invalidate`/`erase_source_outputs`：删来源消息→上下文快照→任务→衍生回复整链失效）是同一原则在记忆域的实现。
- **面试价值**：能把这个原则从版本链讲到记忆失效，是架构级理解的展示点。
- **相关档案/章节**：02 章 §5（三个入口）、§8 速查表；第 07 章（invalidate 全链路）。

### 在线备份 API 与相容视图（2026-11-23 插问「？」标 §7.1，出处：02 章 §7.1）

- **定义**：`sqlite3` 的 `source.backup(target)`——通过数据库连接（非文件拷贝）把源库在某一提交点的完整一致快照复制到目标库；复制途中源库再有提交会自动推倒重来。兄弟方案 `VACUUM INTO`。
- **cp 的两个坑**：①拷旧不拷新——只拷主库文件，WAL 里已提交未合账的数据没进备份（静默丢最近写入，拷出的是更早时刻的自洽快照）；②撕裂中间态——撞上 checkpoint 逐页誊写进行到一半，拷出「部分页新、部分页旧」的杂交状态，页内完整、页间矛盾，任何提交点上都不存在过，恢复时才暴露。
- **相容视图**：`photo_backup.py` 的 `create_bundle` 持 `store.lock` 走「快照库→按库清单读照片→打包」全流程——库快照与磁盘文件集合定格同一瞬间；防「项目删除半路抽走文件」「生图半路落盘不进备份」两类对不上账。
- **面试速答**：「运行中为什么不能 cp SQLite 文件？」→ 数据可能还在 WAL 未合并（拷旧）+ 撞 checkpoint 出页级杂交（拷裂）；backup API 经连接的一致视图 + 自动重试解决两者。
- **相关档案/章节**：「WAL」词条；02 章 §3（checkpoint）、§4（一致快照）、§7（备份全流程）。

### 事件循环与 FastAPI 端点模型（2026-11-23 插问「？」标 Q2，出处：02 章 §10 Q2）

- **定义**：FastAPI 端点两种执行模型——`async def` 跑事件循环（单线程，协程唯一换班点是 `await`：「等慢事就让出线程」），两 await 之间的代码进程内原子；普通 `def` 被丢进线程池（多系统线程并行，共享资源需加锁）。
- **映序布局**：`backend/main.py` 几乎全部端点为 `def`；仅 `run_create`/`message_send` 为 `async def`（事务后需 `asyncio.create_task` 派后台任务）——写请求两路进场，防线必须两路都覆盖。
- **三层防线分工**（Q2 总答案）：①事件循环不让座纪律（launch 查写间无 await → 协程无插队点；副作用：锁不跨 await，避免同步等锁卡死循环线程）；②`RLock`（线程池串行+可重入，实际两班都罩住）；③`BEGIN IMMEDIATE`（防进程外写者+冲突前移+纵深防御）。
- **面试点**：被问「三层冗余吗」→ 一二层主防与结构安全，三层墙外防御与冲突前移，职责不可互相替代。
- **相关档案/章节**：「竞态条件/TOCTOU」「BEGIN IMMEDIATE」词条；02 章 §3、§10 Q2；第 03 章（dispatch 后台任务、execute 状态机）。

### dispatch（2026-11-23 插问「dispatch？」，出处：02 章 §10 Q2 补档）

- **定义**：路由层的「派单员」——事务提交后把已落账的任务交给事件循环后台执行，自己立刻返回。模式名：fire-and-forget（派后即忘），进度靠前端轮询。
- **项目内位置**：`backend/main.py` 的 `dispatch`（`execute` 的派发）与 `backend/photo_api.py` 的 `dispatch`（`execute_photo` 的派发，孪生实现）；调用点：`run_create`/`message_send`/`prompt_run`/`image_run`/`recover_image`，全部在 `store.tx()` **之后**调用（先落账再派单）。
- **四个零件**：`config is None` 即返回（幂等命中不重派）；`asyncio.create_task(..., name=run['id'])`（登记即走；name=身份证，`project_delete`/`photo` 删除按 `get_name()` 定向取消）；`tasks` 集合 + `add_done_callback(tasks.discard)`（花名册：lifespan 关服统一取消、删项目定向取消、结束自动除名防引用滞留）。
- **单机归属**：任务活在单进程事件循环内（01 章 §5.2 假设 1/3），进程死任务丢，靠启动标 `interrupted` 兜底。
- **相关档案/章节**：02 章 §10 Q2 补档；第 03 章（execute 状态机、取消与迟到结果、重启 interrupted）。

### 接单事务与冻结快照（2026-11-23 插问「？」标 §2 T+0.034s 行，出处：03 章 §2/§4）

- **定义**：`execute` 开段在**单个事务**内完成的接单流程：sleep 0.03（让 202 先出门，保险+测试时序）→ 重读 run（数据库唯一真相；execute 只收 run_id，且挂单到接单间可能已被取消）→ 标 running → 按 `base_revision` 读 revision 行（整份 JSON 冻结快照，02 章 §5）→ `deepcopy` 出工作副本 `doc` → 读 context 快照。
- **为什么读 revision 不读当前 project.document**：任务承诺过「基于版本 N」工作，幂等/审计/范围校验全锚定于此；用户可能在启动后又编辑（当前版本前进），读当前=背约、diff 失锚。
- **为什么 deepcopy**：`doc` 供生成/校验/重编译改写；`revision['document']` 原件封存，落袋 diff 以 pristine 原件为基线。
- **项目内位置**：`workflows/runner.py` 的 `execute` 开段（`store.get('run')` → `store.project` → `store.get('revision', f"{id}:{base}")` → `deepcopy` → `store.get('context')`）。
- **相关档案/章节**：「快照式版本 vs diff」「dispatch」词条；02 章 §5；03 章 §4（检查点）、§6（落袋 diff）。

### fixture（测试假人模式）（2026-11-23 插问「？」标 §5 fixture 段，出处：03 章 §5）

- **定义**：来自测试术语 test fixture（固定样本）——已知、固定、可重复的测试环境。映序的 fixture 模式 = 站在「模型」位置的确定性假人：同样输入永远同样输出（纯函数、零随机、零网络），接管 expand/timeline/rewrite/chat/extract/evolve 全部生成职责但不真思考。类比：汽车碰撞测试假人。
- **为什么测试离不开确定性**：真模型每次输出不同 → 断言没法写死 → 测试随机挂；fixture 让断言可写「请求→精确输出」，161 项测试与 50/50 案例零成本零网络秒级跑完，CI 稳定。
- **项目内位置**：`agents/fixture.py`（视频侧：creative_topic 字面子句过滤 + 四阶段模板 + compile_document 同一编译器；extract/evolve 假人，evolve 直接复用 rule_conflicts）；`agents/photo_fixture.py`（照片模板 + 离线占位 SVG）。
- **诚实边界**：字面过滤不懂语义（必避「红色」滤不掉「赤色」）；UI 恒显「离线示例」横幅；产物 generation_mode='fixture' 标记；50/50 是结构验证非质量验证。
- **面试话术**：「被测对象是管线不是模型」——fixture 占住生成插槽，让整条异步管线的每个环节都能稳定复测。
- **相关档案/章节**：03 章 §5（修复一次）、§7 速查表；01 章 §2.3（数字口径）；第 04 章（真实模式 complete 是 fixture 的对面）。

### complete 三重保险（预告版）（2026-11-23 插问「？」标「批准复核和三次退避重试」，出处：03 章 §5）

- **① 批准复核**：preflight（launch 时）与 complete（每次模型尝试前）是两道门——安检 vs 登机口。时间差内批准单可能被撤销/过期/耗尽/改配置/预算被并行任务占用；complete 在事务内重查并同步扣次数+预留，无时间窗。
- **② 预算预留**：预留公式 =（请求 UTF-8 字节数×输入单价 + max_output_tokens×输出单价）/1e6，记入批准单 `reserved`；结束时释放并按 usage 记入 `spent`；usage 缺失则预留保守转 spent。类比酒店信用卡预授权。
- **③ 退避重试**：range(3)=首发+2 重试；429/5xx/网络超时可重试（间隔 0.15s→0.3s；勘误：attempt==2 时直接抛错，第三次尝试前无等待），鉴权错误不重试；与「结构修复一次」同哲学但对象不同（修复教模型换说法，退避重发同一请求）。
- **完整节拍**：事务{查取消→查批准→扣次数→预留}→HTTP 请求→事务{释放预留→usage 记账}。
- **相关档案/章节**：03 章 §5、§7（UPSTREAM 错误码）；第 04 章（逐行拆解版）。

### Langfuse（为什么不用）（2026-11-23 插问「本模型没有使用langfuse是吗？」，出处：04 章 §9）

- **定义**：LLM 应用观测/追踪 SaaS——SDK 埋点收集每次模型调用的完整轨迹（prompt/completion/延迟/token/成本/调用链）到外部平台，提供 Web 仪表盘：trace 浏览、成本聚合、prompt 实验 A/B、评测数据集管理。类比：飞行黑匣子+地面分析中心。
- **映序的决策**：明确不用，且是讨论过的决策——memory-design.md §3「明确不抄的」清单原文：「工作台已有等价物——运行快照 memory_ids + 步骤级 usage，不引入外部观测服务」。
- **等价物对照**：trace→run.steps（每步耗时/attempt）；prompt 记录→request 全量+context 快照；成本→步骤级+汇总 usage（未知标未知）；prompt 版本→run.prompt_version（roles.json v1.6）；记忆使用审计→context.memory_ids。查看入口=工作台运行记录页。
- **拒绝三理由**：①隐私红线（用户对话/记忆送第三方违背本地单用户根基）——最硬；②规模不匹配（单用户逐 run 检查已够，与不用 Redis 同一推理）；③依赖纪律+测试零依赖隔离。
- **诚实边界**：跨 run 聚合、prompt A/B 追踪、数据集管理确实缺失；多用户/生产化阶段应评估**自托管**观测方案（仍不送第三方）。
- **相关档案/章节**：「Redis（为什么不用）」词条（同一决策三件套）；04 章 §9 补档；05/06 章（context 快照审计）。

### context 快照（证据袋）（2026-11-23 插问「本项目对应context具体是哪个部分？什么作用？数据库？」，出处：04 章 §9 Langfuse 对照表）

- **定义**：每次任务启动时封存的「证据袋」——该任务选中的消息、摘要、记忆及编号清单；完整模型请求还包含正式剧本、简介、任务请求与指导等。**存数据库**：entities 表 kind='context'。由 `context/assembly.py` 的 `assemble()` 在 launch 四关后现场封新袋（每任务一袋、新 uid），工单 `context_id` 一对一绑定。
- **袋内字段**：messages（最近12条候选窗口、正文最多12000字符，不保证带满12条）、summary（抽取式摘要+source_message_ids）、memories（已确认记忆/6000 预算）、message_ids/memory_ids/reference_ids（编号清单）、revision、context_policy（isolated 物证）、preferences_snapshot、valid（封条）。
- **三作用**：①模型内容包（payload.context；记忆块从袋内 memories 渲染）；②审计黑匣子（`GET /api/runs/{id}/context` → 运行记录页查看）；③失效传播挂点（删来源 → 按编号清单扫袋 → valid=False 贴作废封条 → 在跑任务 `CONTEXT_INVALIDATED` 拦截）。
- **三级渐进**：仓库（message 历史）→ 袋子（context 封存）→ 信封（payload.context）。照片侧是空袋（method='photo-snapshot'），隔离但机制统一。
- **相关档案/章节**：「一致快照与撕裂读」「接单事务与冻结快照」词条；03 章 §6（CONTEXT_INVALIDATED）；第 05 章（预算与策略详解）、第 07 章（invalidate 全链路）。

### model_binding 绑定比对（2026-11-23 插问「绑定一致我没看到在代码里」，出处：04 章 §4）

- **定义**：批准单防「批便宜用贵」的机制——创建时把模型配置五元组（base_url/model/输入单价/输出单价/max_output_tokens）快照进 `model_binding` 字段，每次调用比对当前配置，任一键变值即 403 `APPROVAL_CONFIG_CHANGED`。
- **代码位置（学习者没找到的原因：埋在超长单行 if 里）**：创建= `backend/main.py` 的 `approval_create`（照片版 `photo_api.py` 的 `approve`，多 `expected_model_binding` 409 核对）；比对= ① `main.py` 的 `preflight` ② `tools/model.py` 的 `complete` ③ `tools/photo_model.py` 的 `require_approval`（`model_binding()` helper + IMAGE_BINDING/PROMPT_BINDING 常量）；前端镜像= `domain/approvals.ts` 的 `usableApprovals`（非防线）。
- **实现细节**：字典推导式拼当前五元组与快照 `!=`（键值对比较、顺序无关）；`ap.get('model_binding') and` 护栏兼容无字段老批准单。
- **检索技巧**：本项目标识符全英文，搜中文词无效；从错误码倒查（grep 错误码）是高效路径。
- **相关档案/章节**：04 章 §4 补档；「complete 三重保险」词条。

### DAO（2026-11-23 插问「？」，出处：02 章 §2 单表设计第 3 条理由）

- **定义**：Data Access Object（数据访问对象），分层架构模式：数据库读写全部隔离到专门一层，业务层只调 DAO 接口、不写 SQL。好处：换库只改一层、查询集中可审查、「谁能碰库」边界清晰。类比档案室管理员。
- **经典形态**：一类实体一个 DAO（ProjectDao/MessageDao…，Java 生态 XxxRepository/XxxMapper 即此）。
- **项目内位置**：`backend/store.py` 的 Store 类就是映序的 DAO 层（极简版）——实体同构使其「一个通用 Store 当几十套 DAO」，五个通用动作（get/list/put/delete/tx）无定制查询；代价是复杂查询退化为取回后 Python 过滤（如幂等查重遍历）。
- **相关档案/章节**：02 章 §2（单表设计）、「快照式版本 vs diff」词条（应用纪律层的执行者即 Store）。

### SQ05-01 · payload（2026-11-27，第05章）

- **定义**：一次调用传递的整包业务数据；像寄给编剧的大信封，context只是里面的资料袋。
- **项目内位置**：`workflows/runner.py` 的 `execute` 真实模式组装 task/brief/document/request/context 等；`tools/model.py` 的 `complete` 将整包序列化为user消息，另把记忆渲染进system。
- **边界**：context审计接口不是完整模型请求；本轮指令也在request里，不能只查看context就断言完整输入。
- **相关档案/章节**：05章§1、§7；「context快照（证据袋）」；SQ05-02。

### SQ05-02 · 字符预算（2026-11-27，第05章）

- **定义**：按字符串长度分配选材空间；类比限制纸张字数。字符、UTF-8字节和模型token是不同计数单位。
- **项目内位置**：`context/assembly.py` 的 `assemble`：recent正文12000、旧摘录目标2400、记忆当前正文6000；`character_limit=20400`是名义合计，未约束整个模型请求。
- **已复现边界**：旧摘录扣换行后可能变负，负切片继续加正文；临时40条长消息实验得到2526字符摘要。previous、包装、完整剧本和system等也不在三段正文合计中。不能宣称严格20400 token上限。
- **相关档案/章节**：05章§4—§7、§10；SQ05-01；「抽取式摘要」。

### SQ05-03 · context_policy（2026-11-27，第05章）

- **定义**：会话选材策略，像讨论室是否允许带老板长期偏好卡的开关。isolated不注入长期记忆；project_memory可读用户级与本项目已确认记忆。两者都只自动带本会话消息，仍共享项目正式剧本。
- **项目内位置**：`backend/schemas.py` 的 `ConversationNew` 默认isolated；`Store.__init__`给旧会话回填project_memory；`assemble`实际按策略选材。无会话的项目任务默认project_memory。
- **关联概念focus**：`main.py`的`launch`拼项目简介与本轮指令，仅供episode关键词子串匹配；无向量语义检索。
- **边界**：改变策略只影响新任务；合法引用只保证归属，不保证老消息正文被装入。共享项目产物与多人权限是另外两回事。
- **相关档案/章节**：05章§3、§6；第06章；SQ05-04。

### SQ05-04 · provenance / 来源关系（2026-11-27，第05章）

- **定义**：记录某份产物依据哪些原材料，像复印件附原档编号；用来追查和让依赖旧来源的副本失效。
- **项目内位置**：`assemble`记录message_ids、memory_ids、previous_memory_ids与记忆version；`memory/lifecycle.py`的`invalidate`沿context→run→衍生回复传播，`execute`提交前复查取消与valid。
- **边界**：快照通常冻结选材，但来源删除或修改时会作废脱敏；不能撤回已发往供应商的材料。已应用版本和既有备份有独立保留契约。
- **相关档案/章节**：05章§7—§8；第07章；「依赖失效原则」「context快照（证据袋）」。

## 已插问记录

- 2026-11-19 · 「FastAPI 给我介绍一下」（01 章 §1）→ 已讲解并补入 01 章 §5.1 前补档框。
- 2026-11-19 · 「？」标在「无 SSE/流式输出；无模型生成摘要」（01 章 §2.2）→ 已讲解 SSE/轮询取舍与抽取式摘要，补入 01 章 §2.2 补档框，含 MemoBrain 论文对照。
- 2026-11-19 · 「？」标在「幂等去重靠先查后写同一事务」（01 章 §5.2 假设表）→ 已讲解竞态/TOCTOU 与 BEGIN IMMEDIATE，并精化了表格「跨进程会竞态」的不严谨表述（去重判断跨进程安全，任务执行/取消才是真单进程假设）。
- 2026-11-19 · 「为什么这个项目不用redis？」→ 已讲解（类比 + 逐项替代表 + 惰性过期 + 持久性对比 + 何时该上），补入 01 章 §5.2 补档框，词条「Redis（为什么不用）」。
- 2026-11-23 · 「？」标在「乐观锁」（02 章 §1 全景图）→ 已从零讲解（锁为何存在 / 悲观 vs 乐观 / 版本号验证 / 维基百科类比 / CAS 延伸），补入 02 章 §1 后补档框，词条「乐观锁」。
- 2026-11-23 · 「数据库也不能直接增删查改吗？后面追加的是json？」→ 已分层讲解（引擎层 vs 应用纪律层 / 五动作映射 / 全量快照非 diff），补入 02 章 §1 后补档框（并修复了误吞乐观锁标题的合并框），词条「快照式版本 vs diff」。
- 2026-11-23 · 「？」标在「DAO」（02 章 §2）→ 已讲解（档案室管理员类比 / 一实体一 DAO 的经典形态 / Store=极简 DAO 层），补入 02 章 §2 补档框，词条「DAO」。
- 2026-11-23 · 「？」标在「读在锁内但不在事务内」（02 章 §4）→ 已讲解（锁/事务/隔离性三分家、快门比喻、撕裂读与 conversations 防线），补入 02 章 §4 后补档框，词条「一致快照与撕裂读」。
- 2026-11-23 · 「给我详细解释wal」→ 已讲解（undo→redo 演进、写者/读者/checkpoint 三角色、崩溃语义、映序三落点、InnoDB redo log 类比），补入 02 章 §3 补档框，词条「WAL」。
- 2026-11-23 · 「？」标在「三个入口的语义」（02 章 §5 整段）→ 已用一条剧情串讲三条特殊入口（恢复=抄贴不穿越 / 简介变更=核弹按钮半径可控 / 故事编辑=确认承诺不自动继承），提炼出「依赖失效原则」并预告第 07 章投影，补入 02 章 §5 后补档框，词条「依赖失效原则」。
- 2026-11-23 · 「？」标在 §7.1「为什么不能直接 cp」（02 章 §7.1 整段）→ 已拆解 cp 两个坑（拷旧缺新账 / 撞合账页级撕裂）与 backup API 原理（连接视图+自动重试）+ create_bundle 相容视图，并修正了原文「日志没跟上」的不精确措辞（日志领先主库），改写 §7.1 段落 + 补档框，词条「在线备份 API 与相容视图」。
- 2026-11-23 · 「？」标在 Q2「并发写三层」（02 章 §10）→ 已补讲 FastAPI 两班人马（def 线程池 / async def 事件循环）、await=换班点与「不让座」纪律、第三层的真实职责（墙外防御+冲突前移+纵深防御），补入 Q2 后补档框，词条「事件循环与 FastAPI 端点模型」。
- 2026-11-23 · 「dispatch？」→ 已讲解（派单员类比、四零件：幂等暗号/create_task 即走/name 身份证/花名册除名、先落账再派单），补入 Q2 后补档框，词条「dispatch」（第 03 章展开 execute）。
- 2026-11-23 · 「？」标在接单那行（03 章 §2 T+0.034s）→ 已逐行拆解（sleep 的保险意义 / 重读=数据库唯一真相 / 冻结快照=兑现「基于版本5」承诺 / deepcopy=工作副本与 diff 基线分离），补入 03 章 §2 后补档框，词条「接单事务与冻结快照」。
- 2026-11-23 · 「？」标在 fixture 模式段（03 章 §5）→ 已讲解（test fixture 词源、碰撞假人类比、确定性=断言的命门、字面过滤不懂语义、被测对象是管线不是模型、简历口径），补入 03 章 §5 补档框，词条「fixture（测试假人模式）」。
- 2026-11-23 · 「？」标在「complete 内部还有批准复核和三次退避重试」（03 章 §5）→ 已给够用版讲解（登机口再查票 / 酒店预授权式预算预留 / 占线退避重试），补入 03 章 §5 补档框，词条「complete 三重保险（预告版）」，04 章逐行拆。
- 2026-11-23 · 「本模型没有使用langfuse是吗？」→ 已确认不用并讲解（观测 SaaS 定位 / 五项等价物对照 / 拒绝三理由：隐私红线最硬 / 自托管边界），补入 04 章 §9 补档框，词条「Langfuse（为什么不用）」。
- 2026-11-23 · 「context 具体是哪个部分？什么作用？数据库？」→ 已讲解（证据袋定位 / entities 表 kind='context' / 袋内字段 / 三作用：内容包·审计·失效挂点 / 仓库→袋子→信封三级），补入 04 章 §9 补档框，词条「context 快照（证据袋）」，05/07 章展开。
- 2026-11-23 · 「？绑定一致我没看到在代码里」→ 已对原文定位四处（创建拍照 + preflight/complete/require_approval 三比对点 + 前端镜像），讲解字典 != 比较与老数据护栏，补入 04 章 §4 补档框，词条「model_binding 绑定比对」，并给出「从错误码倒查」检索技巧。
