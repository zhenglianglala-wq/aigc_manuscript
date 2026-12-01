# 2026-11-19 用户流程与对抗测试报告

结论：确认 **10 个缺陷（P1 7 个，P2 3 个）**。完整常规创作流程可以完成，但存在删除后的正文残留/恢复、未确认记忆注入、保存中输入丢失、重复创建生成任务等问题。本轮仅审查、复现和补测试，未修复业务代码，未提交或推送。

## 范围与环境

- 基线提交：`1b2611a7b208a2aca091788a7cf68678f1e2086e`。工作区已有大量用户修改及未跟踪功能，测试对象为当前工作区，不是干净 HEAD；GUI/案例报告记录实际源码 SHA256。
- Python 3.12.14、Node 24.22.3、pnpm 11.25.0、现有项目依赖。macOS Chromium Headless Shell 151.0.7922.34，Playwright。
- 真实本地 React/Vite、FastAPI、SQLite、文件与任务；全部输入为合成数据。文本/图片使用 fixture，供应商故障及并发取消测试使用 HTTPX MockTransport，不打开供应商连接。真实模型质量与费用未验收。
- 隔离 API `127.0.0.1:8138`、前端 `127.0.0.1:5188`，数据仅在忽略目录 `tests/artifacts/audit-20261119/db/`。启动器禁止 dotenv 加载，并清空模型 Key、关闭收费调用。
- 使用 high-intensity-testing 和 fullstack-gui-testing；三个独立审查上下文分别检查数据状态、照片/任务、前端契约，主控亲自重跑全部高优先级复现并独占 GUI 操作。
- OCR 不可用，按技能退回 git 状态、规则文件和历史检索。新记忆代码主要在未提交修改中，不能给出其引入提交；照片约束合并可追溯至 `baeaa2e`。

## 运行结果

| 检查 | 结果 | 保真度与证据 |
| --- | --- | --- |
| 原有 unit/API 权威基线 | passed，151 passed，1 条既有 anyio 弃用警告 | 项目 `.venv`，临时 SQLite；主控工具输出 |
| 原有前端批准选择 | passed，2/2 | `node --test frontend/tests/approval-selection.test.mjs` |
| TypeScript/Vite 构建 | passed | 前端 `pnpm build` |
| 固定案例 | passed，50/50 | fixture；`tests/artifacts/audit-20261119/fixture-evals.json`，含源码哈希 |
| 新增后端对抗测试 | failed，5 failed / 5 passed | `tests/artifacts/audit-20261119/confirmed-defects-final.log`；失败即下述已知缺陷，保留红回归 |
| 加入对抗测试后的完整 unit/API | failed，5 failed / 156 passed，1 条既有警告 | 权威 `.venv/bin/python -m pytest tests/unit tests/api -q --tb=short`；`tests/artifacts/audit-20261119/full-suite.log` |
| 视频完整 GUI | passed，10 个阶段，pageErrors=[] | `tests/artifacts/run-1795055034628/gui-report.json` |
| 照片完整 GUI | passed，5 个阶段，page_errors=[] | `tests/artifacts/photos-1795055066244/photo-gui-report.json` |
| GUI 定向草稿/费用测试 | failed，3 个缺陷 | `tests/artifacts/frontend-audit-1795054994734/report.json` 的前三项 |
| GUI 定向重复任务/深链 | failed，2/2 | `tests/artifacts/frontend-audit-1795055106277/report.json` |
| 深链源契约测试 | failed，2 passed / 1 failed | `node --test tests/e2e/audit-frontend-contract.cjs` |

视频连续完成：创建→扩写候选→应用→人物编辑→确认故事→分镜候选→应用→逐秒修改→保存→刷新重读→JSON/Markdown/CSV 下载落盘解析；模拟进度 503 不重发生成、保存 503 保留草稿可重试、双标签 409 不覆盖、聊天与记忆确认/删除、项目和分镜分别 20 次切换、键盘/窄屏/深色/减少动态/实色、确认删除后 API 404。

照片连续完成：创建→Prompt 候选→应用→手动修改→保存确认→独立生成离线占位图→下载真实 SVG 并解析/比对字节→刷新历史→修改后历史快照冻结→直接 Prompt 原文保留→项目隔离。占位图不代表真实照片生成质量。

## 已确认缺陷

以下复现全部在当前业务代码上失败；P1 已由主控实际执行，不以多代理共识替代证据。

### A01 · P1 · 逐秒保存期间继续输入，后续草稿丢失

- 源码：`frontend/src/features/storyboard/Storyboard.tsx:12`，输入框 `:13` 未随保存禁用。
- 操作：已有时间轴，画面改为 A；保存并延迟真实 PATCH 响应；等待期间输入 B；放行响应后刷新并重开该秒。
- 期望：B 仍是未保存草稿，或保存中明确禁止编辑。实际：重新显示 A，B 丢失。完成回调无条件删掉该秒 localStorage 草稿。
- 复现：`tests/e2e/audit-frontend-contract.cjs --gui` 中 `beat-save-retains-later-edit`。仅延迟真实响应，不伪造成功。
- 最小方向：提交快照与最新草稿比较后才能清缓存，或一致禁用保存期间所有编辑入口。

### A02 · P1 · 照片 Prompt 保存期间继续输入，同样丢草稿

- 源码：`frontend/src/features/photos/PhotoWorkspace.tsx:104`、`PhotoPromptEditor.tsx:19`。
- 操作：主体改 A，保存等待期间改 B，放行响应再刷新。
- 期望：保留 B。实际：主体恢复 A。父回调和子表单均无条件删除草稿，后续项目重读覆盖后续输入。
- 复现：GUI `photo-save-retains-later-edit`，实际 API 确认仅 A 已保存，刷新后 B 缺失。
- 最小方向：由单一层负责草稿提交，按提交时快照决定是否清理，保留后续修改及其版本基线。

### A03 · P1 · 生成分镜等待期间仍能重复创建任务

- 源码：`frontend/src/features/storyboard/Storyboard.tsx:17` 未接收 busy/running；`frontend/src/app/App.tsx:76` 每次新建幂等键。
- 操作：已确认故事但没有时间轴，进入分镜空态，点击生成；延迟第一个真实 POST 响应，再点一次生成。
- 期望：一次生成意图只有一个任务。实际：后端有 **2 个 timeline 任务**；相同键的后端去重无法保护前端两次不同键。
- 复现：GUI `timeline-pending-request-blocks-repeat`，`2 !== 1`。
- 影响：重复工作和候选；真实模式可能产生额外调用。未执行真实收费服务，未验证实际费用。
- 最小方向：空态按钮接入统一忙碌状态，startRun 添加同步重入保护，并在请求结果明确前复用同一幂等键。

### A04 · P1 · 删除来源消息后，在途提炼任务恢复被删正文

- 源码：`memory/lifecycle.py:37`；`workflows/runner.py:94` 在最终提交时未重新校验扫描来源。
- 操作：聊天发送合成偏好→启动提炼→在读取来源后设置确定性屏障→删除消息→放行提炼。
- 期望：来源失效，禁止重新保存正文。实际：run succeeded，新 candidate 及 run.result.created 又出现已删文本。
- 测试：`test_audit_deleting_message_during_extraction_cannot_restore_text`。
- 最小方向：提炼扫描来源纳入失效依赖，提交事务内重查消息存在/排除标记，处理已失效候选和结果正文。

### A05 · P1 · 旧演化提案可注入后来编辑、未经确认的记忆

- 源码：`backend/main.py:339` 仅检查旧记忆未 deleted、新记忆 confirmed，未绑定双方版本或要求旧记忆仍 confirmed。
- 操作：两条已确认 core 记忆产生提案→把旧记忆编辑成新内容（candidate）→应用旧提案→生成任务并读取上下文。
- 期望：409 EVOLUTION_STALE，不注入 candidate。实际：200，candidate 新正文作为 replacement 的 previous 进入上下文。
- 测试：`test_audit_stale_evolution_cannot_inject_unconfirmed_edited_memory`。
- 最小方向：提案冻结双方版本，应用时同时校验状态、内容版本和桶归属。

### A06 · P1 · 删除已被替代的记忆，历史有效上下文仍残留正文

- 源码：`context/assembly.py:62` 至 `:72` 将旧内容复制为 previous，却仅记录新 memory_id；`memory/lifecycle.py:91` 按 memory_ids 传播失效。
- 操作：应用记忆替代→生成上下文→删除旧记忆→重读该 run/context。
- 期望：旧正文副本清除，依赖快照失效。实际：valid=true，previous 仍保留旧正文。
- 测试：`test_audit_deleting_superseded_memory_invalidates_context_copy`。
- 边界：本条证明既有上下文快照漏删，未声称删除后新建的上下文仍会取到同一已删记录。
- 最小方向：previous 记录完整来源 ID/版本，纳入删除、编辑与衍生失效链。

### A07 · P1 · 合法照片保存产生超限数据，后续编辑报错

- 源码：`workflows/photo.py:19` 在校验后合并避免项；`backend/photo_schemas.py:33` 上限 30；`backend/photo_api.py:160` 再次编辑触发校验。
- 操作：简介有 1 项 must_avoid，生成并应用 Prompt；保存 30 项互不重复的 negative_constraints；随后仅修改 lighting。
- 期望：第一次拒绝超限，或保存后的 Prompt 仍能继续编辑。实际：第一次 200 存入 31 项；第二次未捕获 ValidationError，对外 500。UI 提交全部 31 项则 422。
- 测试：`test_audit_photo_accepted_constraints_remain_editable`。
- 最小方向：合并后再验证并原子拒绝超限，统一简介约束和手动约束的容量契约。

### A08 · P2 · 修改记忆类型绕过容量限制

- 源码：`backend/main.py:300` 至 `:304` 修改类型后未调用容量检查。
- 操作：创建 20 条 core 候选，再把一条 episode 改成 core。
- 期望：409 MEMORY_LIMIT，原桶内容不变。实际：200，core 占额变成 21。
- 测试：`test_audit_changing_memory_type_respects_candidate_capacity`。
- 最小方向：编辑类型/状态也执行目标桶容量检查，并排除当前条自身的重复计数。

### A09 · P2 · 模型参数改变后保留未提交的费用接受勾选

- 源码：`frontend/src/features/profile/SettingsPanel.tsx:6`；`frontend/src/app/App.tsx:99` 的重挂载 key 未包含完整配置。
- 操作：设置页接受未知费用→只改变输出 Token 上限并保存。
- 期望：费用接受勾选清除，再次明确确认。实际：仍 checked，“批准当前项目调用”仍 enabled。
- 复现：GUI `model-change-resets-pending-consent`。无批准或收费调用发生。
- 最小方向：依据项目 ID 和全部费用绑定配置重置待提交接受状态，和项目内批准组件保持一致。

### A10 · P2 · 照片工作区偏好覆盖显式视频项目链接

- 源码：`frontend/src/app/App.tsx:31`。
- 操作：通过产品按钮切到照片（写入浏览器偏好），随后打开已有视频项目 `?project=<id>`。
- 期望：显示对应视频。实际：视频按钮 aria-pressed=false，仍在照片工作区。
- 复现：GUI `video-deeplink-overrides-photo-preference`；Node 源初始化契约测试也失败。
- 最小方向：显式项目路由优先于上次产品偏好。

## 并发、取消与死锁控制

新增 `tests/api/test_audit_task_photo.py` 实际通过：

- 16 个线程同时发送相同 image 幂等键，仅 1 任务、1 资产；删除项目后任务和下载均 404，health 正常。
- 参数化 cancel/delete：供应商 MockTransport 屏障固定任务处于 running；取消或删除后第二独立任务仍能完成；放行迟到结果后原任务不复活、不写旧资产、不自动重试，后台任务集合最终清空。
- 以上覆盖内未复现死锁，不等于证明不存在其他锁等待或真实供应商取消问题。

另有两个通过的记忆控制：删除发生在扫描前不会恢复消息；新替代记忆编辑成 candidate 后已有守卫拒绝应用提案。

## 证据复核与初始失败归因

- 原配置下 Chromium 文件不完整，工具连接亦超时；使用临时目录的匹配 Headless Shell，沙箱外经自动审批启动成功。初始启动失败不是产品缺陷，日志保留于 audit-20261119。
- 原 workbench 脚本未展开新增“消息操作”，还使用旧实色复选框名称及旧自动保存方式，因此前两次 GUI 中断属于测试过时。补真实展开动作、当前名称和显式偏好保存后，完整 10 阶段通过；未修改业务代码或放宽断言。
- 初次深链 GUI 用 URL 直接进入照片，没有写入产品偏好，不满足缺陷前提；改为实际点击照片产品按钮后定向失败。以修正后的执行结果为准，原始报告保留。
- 已实际打开：视频最终 200%等效重排、窄屏键盘焦点、深色截图；照片占位图及窄屏历史；草稿丢失和费用接受三个失败截图。所查布局未发现新的确定性遮挡缺陷，文本 A 替代 B 和勾选残留与断言一致。
- 200%采用720×500 CSS视口及CDP pageScale，不能宣称原生浏览器菜单缩放已验收。未以截图证明流畅度。

## 复现命令与交付

后端（期望当前红，5 failed / 5 passed）：

```sh
PYTHON_DOTENV_DISABLED=1 .venv/bin/python -m pytest tests/api/test_audit_backend_state.py tests/api/test_audit_task_photo.py -q --tb=short
```

完整权威命令现在会包含新增的 5 个已知失败，不能继续只引用旧的151项通过作为全量结论。

GUI 需先启动相同隔离服务；启动器位于忽略目录 `tests/artifacts/audit-20261119/fixture_server.py`。匹配浏览器和包路径按本机配置设置：

```sh
STUDIO_URL=http://127.0.0.1:5188 STUDIO_API_URL=http://127.0.0.1:8138 \
CHROMIUM_EXECUTABLE=/path/to/chrome-headless-shell \
node tests/e2e/audit-frontend-contract.cjs --gui
```

该脚本以 API 准备下游状态，待测编辑、设置、导航和重复点击均通过真实可见控件。结束清理自己创建的合成项目、恢复文字模型设置；`AUDIT_ONLY` 可用逗号分隔检查名称作定向复验。完整脚本现在包含 5 个已知失败检查。

本轮修改仅为新增两个 API 复现文件、一个前端契约/GUI 复现文件、本报告，以及修复现有 workbench 测试的过时操作。业务功能未修复；后续修复需逐条跑本报告红回归转绿，再执行相关用户闭环。

未验证：真实文字/图片服务、真实视频质量、供应商费用和网络中断、Safari/其他平台、原生200%设置、屏幕阅读器、长时间运行/超大数据库性能。真实业务数据可信性不适用；合成数据与离线占位图均明确标注。
