# API contract v1

All APIs use JSON unless exports. Error: `{ "error": {"code":"...","message":"...","retryable":false} }`. IDs are UUID strings. Revision is an integer (initial 1). API prefix `/api`; health `/health`. Fixture mode is explicitly synthetic, no external call.

## Project
`POST /api/projects`: `{ "title":"optional", "brief":{"description":"...","duration_seconds":15,"aspect_ratio":"9:16","style":"电影感","language":"zh","audience":"大众","must_include":[],"must_avoid":[]} }`.
Returns Project: `{id,title,brief,current_revision:1,document:{story:null,beats:[],shots:[]},created_at,updated_at}`. List `GET /api/projects` returns array. GET by id same shape. PATCH requires `{base_revision:1,title?:string,brief?:Brief}`. DELETE cascades.
Document story: `{title,synopsis,assumptions:[],characters:[{id,name,description}],scenes:[{id,name,description}],confirmed:false}`. Beat: `{start_second:0,end_second:1,visual,action,camera,dialogue,sound,prompt,character_ids:[],scene_id,continuity}`. Shot: `{id,start_second,end_second,prompt,beat_seconds:[],continuity}`.
`POST /api/projects/{id}/story/confirm`: `{base_revision:N}`. PATCH `/beats/{second}`: `{base_revision:N,changes:{visual?:...,action?:...,camera?:...,dialogue?:...,sound?:...,continuity?:...}}`. Compiles prompts atomically; returns Project.
GET revisions returns array `{version,parent_version,source,document,created_at}`. POST `/revisions/{version}/restore`: `{base_revision:N}` returns Project.

## Tasks and candidates
POST `/api/projects/{id}/runs`: `{kind:"expand"|"timeline"|"rewrite"|"check"|"prompt_polish",base_revision:N,idempotency_key:"unique",instruction:"optional",start_second:0,end_second:5,locked_fields:[],approval_id:null}`. Returns Run `{id,project_id,kind,status,base_revision,steps:[],proposal_id:null,result:null,error:null,usage:{input_tokens:null,output_tokens:null,cost:null,cost_status:"unknown"},mode:"fixture",created_at}`. Poll GET `/api/runs/{id}` until terminal succeeded/failed/cancelled/interrupted. Cancel POST `/cancel`.
Expansion/timeline/rewrite produce candidate, never silently apply. GET `/projects/{id}/proposals` array: `{id,project_id,base_revision,kind,status:"pending",document,diff,issues,created_at}`. POST `/api/proposals/{id}/apply` `{base_revision:N}` returns Project; reject stale base with 409. POST `/dismiss` empty object returns Proposal.
GET `/projects/{id}/checks`: `{issues:[],valid:true}`. GET exports `?format=json|markdown|csv` attachment, rejects incomplete timeline. Check run succeeds with result checks; no proposal.

分镜润色任务须提交 `shot_id`。任务依据该分镜的逐秒六字段、关联人物与场景以及项目约束，返回首帧图片 Prompt 与视频 Prompt。发给文字模型的时间码从镜头起点计时，画面、机位与衔接只发变化，动作、对白与声音仍逐次传入。真实调用使用项目文字模型批准。先在候选中预览，应用后写入 `document.prompt_polishes[shot_id]`，存储 `image_prompt`、`video_prompt`、`mode`、`model` 和 `source_fingerprint`。改动该分镜的输入会使旧润色结果退出当前版本。Markdown、JSON 和 CSV 可导出当前已应用的润色结果，含润色结果的 CSV 增加 `image_prompt`、`video_prompt` 和 `polish_mode` 列。

新编译的分镜规则 Prompt 和新润色的视频 Prompt 都包含连续运镜要求。逐秒时间码标记动作进度，镜头速度与位置跨秒承接，保留剧本的定镜、停顿和切镜，并根据生成工具能力请求原生高帧率和不同的中间帧。图片首帧 Prompt 保持静态描述。旧规则版本仍可检查和导出。

## Conversation and memory
GET/POST `/projects/{id}/conversations`; POST `{title:"讨论"}`. Returns `{id,project_id,title,created_at}`. GET `/conversations/{id}/messages` array `{id,conversation_id,project_id,role,content,references:[],created_at,run_id}`.
POST messages `{content:"...",idempotency_key:"unique",references:[{type:"beat",id:"0"}],intent:"chat"|"rewrite",start_second:0,end_second:5,approval_id:null}` -> Run; user message stored immediately. Rewrite intent produces candidate; chat only reply. References types `beat`, `shot`, `revision`, `message` checked against project. DELETE message/conversation invalidates dependent context and memory sources.
GET `/runs/{id}/context`: `{id,project_id,revision,message_ids:[],memory_ids:[],reference_ids:[],summary:{text,source_message_ids:[],method:"extractive"},messages:[],memories:[],valid:true}`. Message edits and deletions retain attributable excerpts in affected snapshots. These snapshots return `source_revised:true` and `valid:false`, with the original dependency IDs preserved for audit.
GET memories `?project_id=ID` gives project plus user scope; no project parameter gives user scope only. POST `{scope:"project"|"user",project_id:ID|null,content:"...",source_message_ids:[],source_revision:N|null}` creates candidate. PATCH `{content?:string,status?:"inactive",expected_version:N}` edits into candidate, requiring reconfirmation. POST `/{id}/confirm` `{expected_version:N}`. DELETE removes body, tombstones source messages, invalidates contexts. Shape `{id,scope,project_id,content,status,version,source_message_ids,source_revision,created_at,updated_at}`.

## Settings, approvals, metadata
GET/PATCH profile `{display_name,language,default_duration_seconds,default_aspect_ratio,default_style}`.
GET/PATCH `/settings/model`: `{mode:"fixture"|"openai-compatible",base_url,model,max_output_tokens:12000,temperature:0.7,input_price_per_million:null,output_price_per_million:null,price_date:null,key_present:false,paid_calls_enabled:false}`. Key and paid switch ONLY process environment, never API setters. Compatible protocol POST `base_url/chat/completions`, one JSON document response. Config validates HTTPS or loopback HTTP. Setting endpoint does not call upstream.
GET/POST approvals; POST `{project_id:ID,max_calls:1,accept_unknown_cost:true,budget:null,expires_in_minutes:60}`. Unknown price requires explicit acceptance. Shape `{id,project_id,max_calls,calls_used,accept_unknown_cost,budget,spent,expires_at,status}`; DELETE revoke. Each retry consumes approval call. Budget is conservative local preflight, no billing guarantee.
GET/POST `/projects/{id}/references`: `{url:"https://...",title:"...",prompt:"...",notes:"...",model:"..."}`. No network fetch. GET/POST feedback `{url:"https://...",model:"...",actual_prompt:"...",rating:1..5,notes:"...",revision:N}`.
POST `/backups` returns `{id,filename,created_at}`. GET `/backups/{id}/download` SQLite attachment. Backup contains local conversations and projects, no credentials; files only under data/backups.

All writes validate referenced entity ownership; version writes are transactional. Data dir env `DATA_DIR`; default `data`. Restart marks in-flight tasks interrupted. Default fixture output adapts brief deterministically but has no claim of AI quality.

## Additions frozen during implementation
Brief has `prompt_profile: "generic_text_to_video" | "motion_first_image_to_video"` (default generic). GET `/api/prompt-profiles` array `{id,label,version,source,verified:false}`. Shots include profile/version/unverified capability; document includes profile metadata and negative constraints separately. These are rule profiles, not vendor guarantees.
PATCH `/api/projects/{id}/story`: `{base_revision:N,changes:{title?,synopsis?,characters?,scenes?,assumptions?}}`. Returns Project; clears timeline and confirmed flag when story changes to avoid stale facts. GET `/api/projects/{id}/runs` array.

## Message erasure and independent artifacts
DELETE message/conversation redacts affected `Run.request.content/instruction/message_body` and `Run.result`, clears associated proposal copies, and marks proposals dismissed. Provenance-linked assistant echoes are redacted; derived memory bodies are tombstoned. Audit IDs/status/usage remain. Return includes `derived_outputs_redacted:true` and `retained_independent_artifacts:["applied_project_revisions","existing_backups"]`. Previously applied project versions are independent user artifacts, so deleting a message does not rewrite them; pre-existing backup copies are separately managed. This describes logical application deletion, not a forensic disk-erasure guarantee.

## 本机偏好、工作位置与会话策略（2026-10-22）

- GET/PATCH `/api/preferences`：theme、reduce_motion、solid_material、photo_style、photo_aspect_ratio、photo_direction、video_performance_mode；部分更新，Schema禁止额外字段，持久化SQLite，不接受密钥。
- GET/PATCH `/api/workspace-state/{video|photo}`：project_id、conversation_id、view、side。产品和会话归属错误422；GET清理被删对象，旧非法视图回默认。null明确清空项目/会话。
- POST `/api/projects/{id}/conversations`与PATCH `/api/conversations/{id}`支持title/context_policy。新默认isolated，旧无策略会话回填project_memory。列表新增message_count/last_message_at/active_run_count/updated_at，不返回别的会话正文。
- 消息引用检查拒绝跨会话message指针；上下文标明conversation_id/context_policy/preferences_snapshot，策略修改不重写旧快照。
- Brief.performance_mode=`standard|emotional_micro`，默认standard。仅模式/适配变更保留既有故事与动作，重编译Prompt。详细行为与未实现边界见session-preferences.md。

2026-10-28：视频brief.duration_seconds与用户default_duration_seconds下限为1秒，上限120秒；1秒完整覆盖[0,1)。文字输入/输出价格、价格日期可留null，表示未知而非免费；真实调用仍须有效批准，未知价格须显式接受。

## 记忆提炼与演化（2026-11-16）

POST `/api/projects/{id}/runs` 新增 kind：`memory_extract`（body 可带 `scope:"project"|"user"`，默认 project）与 `memory_evolve`。两者复用 run 编排：幂等键、取消、批准门（真实模式必须有效批准）、运行记录与 usage。`memory_extract` 扫描项目最近 30 条未排除消息（用户与助手），产出 candidate 记忆（含 keywords 与 source_message_ids），与桶内重复或容量超限的候选逐条跳过并记入结果；`result={created:[{id,content,memory_type,keywords}],skipped:[{content,reason}],scanned:N}`。`memory_evolve` 以最近确认记忆为 target、同桶其他已确认记忆（≤40）为 peers 分析替代关系，产出 pending 演化提案；`result={created_proposals:[{id,memory_id,superseded_by,reason}],skipped:[{old_id,reason}],target}`；无已确认记忆创建即 409 `MEMORY_EVOLVE_EMPTY`。记忆确认时本地规则（内容互相包含；core 共享关键词；episode 不参与）自动产生 `source:"rule"` 提案。

GET `/api/memories/evolutions?project_id=ID`：提案列表，可见性与 memories 一致；形状 `{id,scope,project_id,memory_id,superseded_by,reason,source:"rule"|"model",status:"pending"|"applied"|"dismissed",created_at,decided_at}`。
POST `/api/memories/evolutions/{id}/apply`：旧记忆转 inactive 并写 `supersededBy`（版本+1），依赖上下文失效；提案已处理返回 409 `EVOLUTION_DECIDED`，相关记忆状态变化返回 409 `EVOLUTION_STALE`。POST `.../dismiss` 忽略提案，不影响记忆。替代链在注入时以 `previous` 呈现（“此前：……；已按你的确认调整”）。设计与边界见 docs/memory-design.md。

## 存储与参考素材接口（schema2）

消息编辑 `PATCH /api/messages/{id}` 使用 `{base_version,content}`，冲突409。编辑或删除消息后，历史摘要和回复按来源修订。修订后的回复标注 `source_repair.method` 及保留片段的来源 ID。保留部分正文的关联记忆需重新确认。`GET /api/conversations/{id}/summary`返回增量摘要版本/来源。`GET /api/storage`和`POST /api/storage/maintenance?reclaim=true`负责统计与维护。参考素材CRUD、标准分析run及项目选用完整契约见 [存储和参考素材设计](storage-and-references.md)。SQLite持久化仅保留正文版本引用，读取API仍重建原有正文结构；schema1备份可迁移。

Memory新增priority/pinned/required/conflict_key/overrides_memory_ids；确认请求新增confirm_negative_override，服务端冻结目标版本与授权状态。409 MEMORY_BUDGET_EXCEEDED/MEMORY_CONFLICT/RETRIEVAL_STALE不会创建新任务或丢弃输入。GET /api/memories/semantic/status与POST /api/memories/semantic/reindex用于本地索引状态与重建；context包含memory_resolution、semantic分数和overridden_memory_ids。生产数据库与备份见[PostgreSQL运行手册](postgresql-operations.md)。
