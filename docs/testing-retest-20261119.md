# 2026-11-19 修复后独立重测

结论：上轮10个问题的原始复现均转绿，但扩展检查确认 **7 类遗留或相邻问题（P1 4 类、P2 3 类，其中1类仅适用于旧格式提案）**。常规创作流程通过，不能据此判定删除传播、全部编辑入口和费用同意均已完整修复。

本轮未修改业务代码。仅新增两个API回归文件、一个浏览器回归文件及本报告；已知缺陷保持失败断言，未改预期掩盖失败。

## 基线与环境

- HEAD仍为 `1b2611a7b208a2aca091788a7cf68678f1e2086e`；实际测试当前含修复的未提交工作区。来源哈希见各GUI/案例JSON及 `tests/artifacts/retest-20261119/source-manifest.json`。
- Python3.12.14、Node24.22.3、pnpm11.25.0，现有锁定依赖；Chromium Headless Shell151，headless。
- 新隔离API `127.0.0.1:8148`、Vite `127.0.0.1:5198`；DB及文件位于忽略目录 `tests/artifacts/retest-20261119/db/`。没有测试用户现有运行数据。
- 真实本地前后端、SQLite、任务及下载；合成输入、fixture模型。网络故障/取消/恢复使用HTTPX MockTransport与模拟DNS，不打开供应商连接、不发生付费调用。真实模型效果和费用未测。
- 高强度审查与全栈GUI技能；三个独立审查上下文，主控重跑全部确认缺陷并独占浏览器执行。源码线索未复现不计缺陷。
- 最终完整Python测试在导入应用前覆盖 `dotenv.load_dotenv`；本机安装的dotenv不识别 `PYTHON_DOTENV_DISABLED`，因此不将仅设置该变量视作阻止读取配置的证据。所有测试仍使用fixture/临时库和模拟传输。

## 实测结果

| 检查 | 状态与计数 | 证据 |
| --- | --- | --- |
| 原有+上轮审计后端基线 | passed：161通过 | `tests/artifacts/retest-20261119/pytest.log` |
| 新回归加入后最终完整后端 | failed：172通过、7失败，1条既有anyio弃用警告 | `tests/artifacts/retest-20261119/full-suite-final.log` |
| 前端批准选择与深链源码契约 | passed：5/5 | `tests/artifacts/retest-20261119/frontend-tests.log` |
| TypeScript/Vite构建 | passed | `tests/artifacts/retest-20261119/build.log` |
| 50个固定案例 | passed：50/50，fixture | `tests/artifacts/retest-20261119/evals.json` |
| 上轮5项GUI复现 | passed：5/5，pageErrors=[] | `tests/artifacts/frontend-audit-1795076388721/report.json` |
| 完整视频用户流程 | passed：10阶段，pageErrors=[] | `tests/artifacts/run-1795076416847/gui-report.json` |
| 完整照片用户流程 | passed：5阶段，page_errors=[] | `tests/artifacts/photos-1795076461647/photo-gui-report.json` |
| 新前端变体首批 | failed：3通过、3失败，pageErrors=[] | `tests/artifacts/retest-frontend-edges-1795076538046/report.json` |
| 合并约束实际GUI定向复现 | failed：HTTP422 | `tests/artifacts/retest-frontend-edges-1795076598567/report.json` |

最终7条后端失败断言对应4类问题：R03三个来源删除入口、R04一例、R06一例、R07历史提案双方两个变体。GUI另确认R01、R02、R05，并独立复现R04。测试失败条数不等于缺陷类别数。

常规视频完整走过创建、候选应用、故事确认、分镜生成、编辑、保存重读、JSON/Markdown/CSV实际下载解析、503恢复、409保留草稿、记忆确认删除、项目和镜头各20次切换、键盘/窄屏/减少动态/实色/深色、删除后404。照片走过创建、Prompt应用修改确认、独立占位图生成下载、SVG解析及字节核对、刷新历史、旧快照冻结、直接输入原文和项目隔离。

## 已确认问题

### R01 · P1 · 故事保存期间新增文字仍丢失

- 位置：`frontend/src/app/App.tsx:112` 的父保存回调、`:131` 的故事表单成功回调；StoryView按项目版本重挂载。
- 操作：编辑故事为A→点击保存→延迟真实PATCH响应→仍可输入B→放行响应→刷新后重开故事编辑。
- 期望：保留未保存B，或保存期间禁用编辑。实际：显示A，B丢失；API确认仅A已提交。
- 复现：`tests/e2e/retest-frontend-edges.cjs` 的 `story-save-retains-later-edit`，5秒条件断言期望B、实际A。
- 建议：将提交快照与最新草稿比较的修复覆盖故事编辑；父/子统一负责草稿清理，重挂载前保留后续输入及正确基线。

### R02 · P1 · 人物与场景保存期间新增描述仍丢失

- 位置：`frontend/src/app/App.tsx:112` 的onBibleSave、`:139` 的BibleEditor提交完成回调。
- 操作：人物1描述改A→保存等待期间继续写B→放行真实响应→刷新并展开人物编辑。
- 实际：描述为A，B不再存在。编辑框保存期间可继续操作，但成功回调无条件清缓存，版本key触发重挂载。
- 复现：GUI `bible-save-retains-later-edit`。与R01为不同用户入口，分别保留回归。
- 建议：同逐秒/照片Prompt的提交快照机制，保护描述、名称和场景所有编辑字段。

### R03 · P1 · 删除来源未使跨项目记忆消费者失效

- 位置：`memory/lifecycle.py:94` 至 `:118`。失效闭包先处理消息和现有memids，最后才把来源命中的记忆停用，未继续从该记忆向消费者传播。
- 操作：项目A发送消息→从其创建并确认用户级记忆→项目B运行任务引用记忆→分别删除A的来源消息、会话或整个项目→重读B的上下文。
- 期望：依赖快照失效并清除来源正文。实际：三个入口均留下 `valid=true`、memories含正文的B上下文。
- 复现：`tests/api/test_retest_memory_edges.py::test_retest_deleting_source_invalidates_cross_project_memory_context`，参数message/conversation/project，主控均重跑失败。
- 边界：证明既有快照失效链不完整，不声称新创建上下文仍读取已停用记忆。
- 建议：将来源命中的记忆ID纳入同一失效闭包，继续传播至快照、任务、衍生消息；同时验证跨项目的用户级记忆。

### R04 · P1 · 照片合并约束后的真实编辑器仍无法保存

- 位置：`backend/photo_schemas.py:51` 修改请求仍≤30；`frontend/src/features/photos/PhotoPromptEditor.tsx:7` 回填合并列表、`:19` 每次全量提交。
- 操作：简介1项must_avoid，加30项手动避免项保存成功，持久化31项；打开照片编辑器，仅改变光线，点击保存。
- 期望：合法保存后的内容可以继续编辑。实际：GUI与API均 `422 INVALID_INPUT`：最多30项，实际31项；旧值不变，编辑受阻。
- 修复对照：原A07的partial PATCH lighting已经通过，因为持久化Schema改为60；真实前端仍全量携带31项，所以该修复没有闭合跨层契约。
- 复现：API `test_retest_editor_full_payload_keeps_merged_constraints_editable`；GUI `photo-merged-constraints-remain-editable`，截图可见422错误与未保存光线。
- 建议：明确手动项与简介项的存储/展示/提交边界，统一请求、持久化和编辑器契约；不要仅放宽持久化模型。

### R05 · P2 · 照片图片服务地址改变后保留费用接受勾选

- 位置：`frontend/src/features/photos/PhotoWorkspace.tsx:122` 的PhotoSettings key仅含部分配置；`PhotoSettings.tsx:15` 的PhotoApprovalForm未按配置变化重置accept。
- 操作：图片价格未知，勾选接受→改变图片服务地址并保存。
- 期望：勾选清除，重新明确同意新配置。实际：仍checked，批准图片调用按钮仍可用。
- 复现：GUI `photo-address-change-resets-consent`。仅fixture配置保存，未创建批准或发图像请求。
- 建议：将已保存的完整费用绑定和项目归属作为重置条件，照片文字/图片批准各自处理。原A09视频模型配置变更场景已通过，但没有覆盖此入口。

### R06 · P2 · 重新确认停用记忆仍能突破容量

- 位置：`backend/main.py:318` 只统计confirmed，没有在inactive重新进入有效桶时核对candidate+confirmed总数。
- 操作：确认1条core后停用→创建20条core候选→点击停用条目的确认入口。
- 期望：409 MEMORY_LIMIT，总占额维持20。实际：200，总占额21。
- 复现：`test_retest_confirming_inactive_memory_counts_candidate_capacity`。
- 建议：确认入口同时核对总占额且排除自身，覆盖inactive恢复；编辑类型入口的原A08已经通过。

### R07 · 条件性P2 · 旧格式演化提案可绕过版本检查

- 位置：`backend/main.py:345` 至 `:346` 遇到缺失old_version/new_version时跳过检查；Store启动未处理这种既有提案。
- 前提：存在修复前创建、仍pending且没有双方版本字段的演化提案。本轮在临时Store构造旧格式，没有读取用户数据库，不断言用户当前一定存在这种记录。
- 操作：旧提案任一侧记忆编辑并重新确认→应用旧提案。
- 期望：拒绝无法证明版本一致的旧提案，要求重新分析。实际：200应用。旧/新两侧变体均失败。
- 复现：`test_retest_legacy_unversioned_proposal_rejects_edit_reconfirm`。
- 建议：对旧提案明确失效/重新分析策略；不能用应用当时的版本反填并当作原始版本证据。

## 通过的专项与未采信线索

- 逐秒与照片Prompt：原保存中继续输入保留、连续两次保存均实际通过。源码上“只删缓存未显式更新base”的线索经GUI未复现，不记缺陷。
- 视频项目切换：未提交费用同意实际重置，未以key缺少项目ID的静态线索报告问题。
- 新提案双方编辑后重新确认均拒绝旧提案；直接删除任一侧拒绝；编辑被替代旧记忆后依赖快照清除。旧格式兼容问题单列R07。
- 照片60项合并持久化、partial PATCH、版本恢复和导出通过；全量UI契约失败单列R04。
- 文本任务取消/项目删除后，迟到坏输出未触发第二次修复；资产落库失败后文件清理，后续任务可完成。
- 图片恢复失败后并发新键仅一次下载；恢复取消后迟到资产不提交，新恢复可以完成。上轮16线程相同幂等键、取消/删除释放测试本轮亦通过。
- 当前取消、删除、并发恢复覆盖内没有复现死锁；没有以此证明所有供应商/长时运行不存在锁等待。

## 复现与证据

完整后端权威解释器（当前预期7失败/172通过）：

```sh
.venv/bin/python -c 'import dotenv; dotenv.load_dotenv=lambda *a,**k:False; import pytest; raise SystemExit(pytest.main(["tests/unit","tests/api","-q","--tb=short"]))'
```

只跑新增API回归可将参数替换为 `tests/api/test_retest_memory_edges.py`、`tests/api/test_retest_photo_edges.py`。

浏览器新增7项检查（当前合并结果3通过/4失败；六项首批与R04定向分别保留原始报告）：

```sh
RETEST_ISOLATED=1 STUDIO_URL=http://127.0.0.1:5198 STUDIO_API_URL=http://127.0.0.1:8148 \
CHROMIUM_EXECUTABLE=/path/to/chrome-headless-shell \
node tests/e2e/retest-frontend-edges.cjs
```

仅允许本轮自建隔离服务，显式模式还会检查文字/图片都fixture、无Key、关闭付费；不具备这些条件时拒绝写入。`RETEST_ONLY` 支持逗号分隔的定向检查。脚本清理自己创建的项目，并恢复模型配置和工作位置；原始报告cleanupErrors均为空。

已实际打开四张失败截图，分别确认故事/人物描述为A、图片费用仍勾选、照片31项被拒。已查看本轮视频窄屏和照片历史等常规截图；未用截图证明动画性能。完整视觉记录见 `tests/artifacts/retest-20261119/visual-review.json`。

服务与数据、模型与数据真实性分别判断：本地功能按上述结果通过或失败；真实业务数据不适用；图像仅fixture占位，显示已标注。不对真实模型、费用、原生浏览器200%菜单缩放、Safari/其他设备、读屏或长期压力作通过声明。200%仍为现有测试的重排/CDP等效模拟。
