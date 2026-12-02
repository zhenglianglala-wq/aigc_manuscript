# 验收与复现

## 隔离与执行

所有自动测试使用临时 SQLite、合成输入和明确 fixture 模型，不读取其他项目 `.env`，不调用收费 API。API 测试 `create_app(data_dir=tmp_path)`；GUI 启动独立后端 `127.0.0.1:8100`，前端 `5173`，`VITE_API_TARGET=http://127.0.0.1:8100`。同一浏览器只有测试成员操作。

```sh
.venv/bin/pytest tests/unit tests/api -q
.venv/bin/python evals/build_cases.py
.venv/bin/python evals/runner.py --base-url http://127.0.0.1:8100 --output evals/results/fixture.json
PLAYWRIGHT_BROWSERS_PATH=/private/tmp/aigc-playwright node tests/e2e/workbench.cjs
# CSS short-viewport regression, using the synthetic project preserved by workbench.cjs
PLAYWRIGHT_BROWSERS_PATH=/private/tmp/aigc-playwright node tests/e2e/layout.cjs
```

浏览器命令需要已有 Playwright 和 Chromium；本次使用 bundled Playwright 与临时目录中的 Chromium。脚本支持 `PLAYWRIGHT_MODULE` 指定包路径、`CHROMIUM_EXECUTABLE` 指定可执行路径、`STUDIO_URL` 指定前端地址、`STUDIO_API_URL` 指定后端。运行前确认后端 `/api/settings/model` 的 mode 为 fixture。脚本拒绝非 fixture。沙箱限制 Chromium 启动时，本次经自动审批使用沙箱外隔离浏览器。Vite 使用500ms轮询以防多agent文件事件漏更新，GUI预检实际服务模块含稳定可访问名。

## 必须闭环

真实用户入口创建→扩写候选→应用→故事确认→分镜候选→应用→编辑某秒→保存→刷新重读→导出落盘解析；聊天仅产生回复/候选；记忆未确认不注入、确认后注入、项目隔离、编辑重新确认、删除传播；过期候选和双标签旧版本不得覆盖正式内容。

重复请求幂等、取消后迟到结果不得应用、重启任务 interrupted、上游失败恢复、权限与费用拦截均需程序断言。恢复备份先在临时目录重开并核对引用，损坏备份不覆盖原文件。无真实调用批准时仅测试授权门和本地 HTTP 模拟上游，不代表厂商协议/计费验收。

连续切项目/镜头至少20次、加载中切换、重复展开关闭、键盘焦点、200%缩放、窄窗口、减少动态与实色降级均需实际操作。截图必须打开检查遮挡、文字、焦点和错误反馈；截图不证明流畅。下载必须保存并解析，对照当前正式版本。

## 证据与报告

运行产物 `tests/artifacts/`、`evals/results/` 为本地证据，不加入公开源码。报告记录源码版本、环境、工具、步骤、项目/版本、状态、服务/模型/数据保真度和证据文件。使用 passed / failed / blocked / skipped；已知缺陷计入 failed。HTTP 200 或构建成功不能代替用户流程。

50固定例通过只证明 fixture 结构与程序行为，真实模型人工量表、外部视频效果、真实供应商取消/usage/成本均为另行批准后的未验证项。缺失价格或Token显示未知，取消不得自动计零费用。

## 当前结果

2026-10-13 最终执行：Python 3.12、真实本地 FastAPI/SQLite、Vite/React、Playwright Chromium headless，数据为合成、模型为 fixture。付费服务未调用。

| 验收 | 结果与证据 |
| --- | --- |
| unit/API | **31 passed**，1个anyio依赖弃用提示；涵盖取消迟到保护、幂等、版本、来源衍生链失效、删除Run/候选脱敏、审批配置绑定、有限结构修复与逐次成本未知、SQLite备份恢复/损坏保护、真实导出包装的盲评CLI |
| 固定创作案例 | **50 passed / 0 failed**；`evals/results/fixture.json`，包含源码与案例SHA256。原constraints-06保留：fixture禁止指令混入画面的缺陷修复后通过 |
| 浏览器主流程 | **10个阶段通过**，无未处理pageErrors；`tests/artifacts/run-1791854082388/`。实际创建/候选确认/人物描述保存/分镜/逐秒编辑刷新/JSON Markdown CSV下载解析；模拟poll503后仅重试GET、生成POST=1；503草稿保留重试与双标签409；聊天草稿清空、记忆确认删除；项目与镜头各20次快切；键盘、实色/减少动态、暗色；删除项目后API404 |
| 视觉复核 | 已打开8张主流程截图；200%等效短视口发现项目列表文字重叠，**原始失败证据保留**。CSS最小修复后仅针对200%/窄屏/宽屏复验，几何断言及3张截图人工复核通过：`tests/artifacts/layout-1791854200970/` |

最终摘要：`tests/artifacts/gui-report.json`；原始运行报告保留视觉失败，最新摘要关联定向修复报告。没有修改测试预期或换掉固定失败输入来掩盖缺陷。

证据绑定（完整模块哈希在JSON报告中）：

- `backend/main.py`: `a1a14622b6ee7e5ff2aac0b34958cf1493f752d58097c72a14bf1023d221d551`
- `frontend/src/app/App.tsx`: `19b4bf2f429458ba61fcd6c9e719119e6a7c6789cb99345d96356c7fc42b6b80`
- 最终CSS：`2e4529959d8eb6a26007ab812b1625fc9b9fe07af3bdce0514d4b0ccf29c9bb9`
- 50案例：`606a56dec8ca65b80858abc48c01bb1e0d6cb50353ad6fa70dc58fcb4bdd5351`

仍未验证：真实模型叙事质量/供应商usage计费/外部视频生成效果、其他浏览器/系统、完整读屏测试、动效性能采样。200%验收采用720×500 CSS视口加2倍CDP pageScale的重排等效模拟与实际键盘操作，未操作浏览器菜单缩放；不能宣称所有平台的真实200%设置已验证。逐秒约束与禁止内容检查含字面规则，不能代替语义人工审查。

## 2026-10-16 物理机制写作指导

- 后端 unit/api：108 项通过；修正最终机制触发后，相关 16 项回归通过。
- 前端 TypeScript/Vite 构建通过。
- 独立 fixture 服务上的 50 个创作回归案例全部通过；这是机械与流程验证，不是物理质量评测。
- 真实浏览器分别打开照片本地诊断和视频检查页，展开物理问题，确认照片单瞬间/视频阶段差异、未验证提示与机制列表；连续展开/收起20次后状态正确。
- 独立成员复核并纠正恒力与速度表述；保留浮力、悬挂、跳跃、超现实和剪辑例外。
- 未下载基准测试数据、模型权重或新增依赖；未使用付费文字、生图、视频、GPU。原10张照片实验与冻结Prompt不变。
- 未重新验证真实模型生成效果；关键词路由不构成物理语义或视觉验证。

## 2026-10-19 场景细节与照片约束传递

- passed / local：unit/api 113项通过；最终补充简介must_avoid传递条件后对应集成用例再次通过。依赖TestClient有一条既有anyio弃用警告。
- passed / simulated：隔离端口8127/5177、临时数据库、fixture文字与httpx模拟图片服务；浏览器展开实际文本、确认一次生成、查看结果、刷新并重读历史。仅1次模拟图片请求，供应商请求、JSON导出、持久化资产文字完全一致。测试服务从未加载用户.env。
- passed / local：前端TypeScript/Vite构建；git diff --check。
- 独立审查发现预览字段默认裁剪空白会阻止直接输入原文；现已显式保留空白，并用带首尾空白和换行的直接输入API回归验证。
- 本轮未重新进行50例视频fixture评估、全量GUI/20次切换、付费模型或新图像质量对照；未修改冻结实验。
- 确认框证据：data/validation/rules-20261019/confirmation.png（忽略的本地合成测试材料）。

## 2026-10-19 工作台界面完善

- 照片项目页新增真实进度、版本、候选数、真实照片/占位图数量及最近作品；简介与扩写操作改为双栏，侧栏支持名称搜索及无结果反馈。无照片时展示明确标注的布局示意。
- 照片新建页新增3类示例、构图比例参考、实时草稿概览；视频新建页新增流程说明和故事示例。非空简介不会被示例覆盖，创建期间冻结字段，避免后续修改被提交成功清理。
- passed / local：最终TypeScript/Vite构建、git diff --check。
- passed / real browser + isolated fixture API：从示例填入、禁用覆盖、刷新草稿保留、创建后持久化重读；照片创作阶段连续切换20次；侧栏搜索空结果及恢复；明暗外观截图检查。无文字任务、无图片调用。
- passed / browser layout：1265px窗口及独立iframe中的630/390 CSS px实际页面，观察正文换行、按钮及单栏布局；630px为半宽适配检查，不等同原生浏览器200%缩放。窄屏没有手机硬件验证。
- 独立审查发现并修复两项问题：占位图误计为照片完成；创建请求期间可继续编辑导致草稿丢失。未重跑后端113项测试（本轮未改后端）、全量生成链路、其他浏览器、原生200%缩放和性能采样。
- 本地截图位于忽略目录data/validation/studio-ui-20261019/，未新增依赖、外部素材下载或付费模型调用。

## 2026-10-20 统一配色与切换动效

- 新增styles/color-motion.css：蓝色主操作、青色辅助内容；明暗主题分别定义底色、边线、文字和浅色衬底，统一导航、表单、概览及构图示意。
- useViewMotion通过Web Animations为主内容提供220ms淡入和6px位移；不添加React key、不重挂载编辑器。快速切换取消前一动画；系统减少动态或data-reduced开启时跳过/取消。动画不控制业务状态，也不等待动画完成才能操作。
- 导航滑块与详情面板提供CSS轻量动效；保留全局减少动态/强制色降级。App初始化读取本机外观偏好，照片首次打开也继承减少动态和实色设置。
- passed / local：最终TypeScript/Vite构建，git diff --check；独立成员只读复核未发现必修问题。
- passed / browser：实际页面20次照片阶段切换、视频/照片切换、面板展开收起、深浅主题截图；在设置中勾选减少动态后验证data-reduced=true并跨工作区保留，随后恢复原false与浅色偏好。未点击模型生成或修改项目内容。
- 本轮未测原生200%缩放、强制色实际渲染、帧时间或其他浏览器；浏览器只读DOM代理不提供getAnimations，因此未取得动画队列运行计数，不将静态截图当作流畅度测量。未重跑后端测试，无后端改动。
- 本地证据：data/validation/color-motion-20261020/workspace.png。页面服务已启动于5173/8000，未发生付费调用。

## 2026-10-22 会话隔离、工作状态与表演指导

- 新增可选人物情绪短镜头规则，按初态、主要变化、余韵组织可见动作；保留用户时长与逐秒覆盖，环境运动仅使用已有对象。没有首帧上传时不声称读取或锁定真实首帧；照片规则保持独立。
- 用户偏好和视频/照片工作位置写入SQLite；视频支持命名会话、历史计数与上下文策略，新会话默认隔离。正式项目剧本仍按项目共享，照片目前提供版本历史，不提供聊天。
- passed / local：125项unit/api测试、50个离线fixture案例、最终TypeScript/Vite构建。已有一条Starlette/anyio弃用警告。离线案例验证流程与结构，不代表生成画面质量。
- passed / browser + isolated fixture：两会话20次切换，消息和草稿隔离；刷新恢复当前会话；保存偏好后停止并重启测试API，确认偏好与工作位置重读；照片新建表单继承默认风格和比例。
- 独立审查发现并修复首次发送失败后草稿不可见、启动读取工作状态与项目加载竞态；验证403失败保留草稿，成功接收后清理，以及工作状态读取延迟500毫秒时恢复正确会话。书签写入按产品跨组件挂载串行化。
- 本轮无付费模型调用、无真实图片或视频生成；未验证新规则对真实视频观感的提升，未重测其他浏览器及原生200%缩放。隔离验收数据与截图位于忽略目录data/validation/sessions-20261022/。

## 2026-10-28 视频新建页灵感与时长

- 新增StoryInspiration本地灵感库：8个原创故事种子、6类筛选、镜头切入建议；分类切换同步选择匹配故事。非空草稿禁止填入覆盖。
- 时长支持直接清空重输、5/15/30/60/90/120秒快捷按钮和滑块，仍遵守5–120整数秒。节奏提示只作参考，不改分镜或发模型请求。
- 参考链接为StudioBinder创意文章、BFI NETWORK和Project Gutenberg短篇目录（2026-10-28检索核对）；仅新窗口外链，无自动抓取/导入。原创种子与外部参考分开。
- passed / real browser：快捷选择、75秒直接输入、滑块键盘调至76秒、20次分类切换、示例填入与非空保护、刷新草稿和时长恢复；121秒及5.5秒原生校验拒绝。未创建测试项目、未调用付费服务，恢复空简介与30秒。
- passed / local：前端构建、diff空白检查；独立成员只读复核。无后端改动，未重复后端测试、50例生成评估、真实生成或原生200%缩放/其他设备。截图位于忽略目录data/validation/inspiration-20261028/。

## 2026-10-28 一秒时长与简化对话

- 视频简介/用户默认时长前后端下限统一1秒，上限120秒；新增1秒两种适配器生成、重写、检查与导出回归，验证[0,1)且拒绝0/-1/小数/121。
- 对话默认不显示命名表单；首条消息自动建立独立会话，会话历史、记忆范围、消息操作与高级对话方式渐进展开。项目内直接批准文字调用，已有有效批准自动选择，配置/项目切换重置未知费用接受状态。
- 文字价格与价格日期明确可选；空值保持null，未知费用必须明确接受。独立审查发现预算耗尽批准被自动选择，已排除并固化前端边界测试。
- passed / local：130项unit/api测试，2项前端批准选择测试；最终前端构建和diff检查。已有一条Starlette/anyio弃用警告。
- passed / browser + isolated fixture：创建1秒项目、无需命名首次发送、刷新消息恢复、会话区域连续展开/收起20次、输入/输出价格从已知改留空保存并刷新读取。未调用真实文字/图片/视频服务；未重测50例评估、原生200%缩放与其他设备。截图位于忽略目录data/validation/simple-20261028/。

## 2026-11-15 记忆类型、注入策略与容量上限

- 记忆新增四类 `memory_type`（core/preference/episode/negative）与 `keywords`；旧数据启动回填 preference，不改 version/updated_at。注入按核心事实→创作偏好→回避项→相关事件排序，episode 按 keywords 对"简介+指令"焦点过滤、未填 keywords 保守带上、最多5条；6000字符总预算不变。创建/确认双入口容量校验（core/preference/negative 各20、episode 100，用户桶/项目桶独立，candidate 计数占额），超限返回 MEMORY_LIMIT 中文提示，不自动删。记忆块渲染进 system prompt 并固定带"没有记录，不得编造"弃答指令与冲突以记忆为准；照片任务 payload 无 context，不注入。设计全文见 docs/memory-design.md。
- passed / local：139 项 unit/api 测试通过（本轮新增9项：类型回填、容量桶与占位、注入排序与 episode 过滤红线、预算牺牲顺序、事件5条上限、记忆块标签与弃答文案、照片 payload 不注入、旧数据回填保版本保时间），既有测试无回归；50 个离线 fixture 案例 50/50 通过；前端 TypeScript/Vite 构建通过；前端批准选择测试 2/2。
- passed / simulated：`complete()` 记忆块注入经 httpx MockTransport 断言，传输层不开真实连接。
- 本轮沙盒验证环境为 Linux + Python 3.10（项目声明基线 3.11+/3.12），需在本机 3.12 重跑权威命令确认；新记忆面板 UI（类型下拉、关键词输入、分组列表）未经真实浏览器验收，LongMemEval 五维场景（真实模型模式手动验收）尚未执行，未调用付费服务。

## 2026-11-16 记忆提炼与演化（二、三期）

- 新增 `memory_extract` / `memory_evolve` 两种 run 类型：提炼扫描项目最近 30 条未排除消息（用户与助手）产出 candidate（含 keywords、来源消息 id、建议类型），重复与容量超限逐条跳过并记入结果，不整批失败；冲突分析以最近确认记忆为 target、同桶同伴（≤40）为 peers 产出 pending 演化提案。记忆确认时本地规则（内容互相包含；core 共享关键词；episode 不参与）自动生成 rule 提案。提案 apply 才停用旧记忆并写 supersededBy（版本+1），依赖上下文随之失效；dismiss 不动记忆；已处理提案再操作 409 EVOLUTION_DECIDED，相关记忆状态变化 409 EVOLUTION_STALE；空桶冲突分析 409 MEMORY_EVOLVE_EMPTY。注入时替代链以 previous 呈现（"此前：……；已按你的确认调整"）。角色提示词 prompts/roles.json 升至 v1.6（memory_extract / memory_evolve）；项目删除级联含 evolution 实体。
- passed / local：151 项 unit/api 测试通过（本轮新增 12 项：提炼候选与来源链、候选不注入红线、重复/容量跳过不整批失败、提炼幂等与用户范围、真实模式批准门 403 与 MockTransport 输出解析全链路、规则提案应用与替代链注入、包含规则与忽略路径、演化 run 去重与忽略后再生成、空桶拒绝、解析器边界（坏索引/坏类型/未知 old_id/超长关键词）、previous 渲染），既有测试无回归；50 个离线案例 50/50 通过；前端 TypeScript/Vite 构建通过，批准选择测试通过。
- passed / simulated：真实模式提炼经 httpx MockTransport 断言批准门、扫描窗口、system prompt（角色词与弃答指令）与输出解析入库；传输层无真实连接。
- 本轮修复一处缺陷：fixture 提炼路径未把 source_indexes 映射为真实消息 id 导致候选创建失败（新增 _map_proposals 统一映射）。
- 未验证：真实浏览器中的提炼按钮/冲突分析按钮/演化提案卡片流程、真实模型的提炼与冲突判断质量、原生 200% 缩放；沙盒为 Linux + Python 3.10，需在本机 3.12 重跑权威命令。未调用付费服务。

## 2026-11-19 审计缺陷修复（A01–A10）

- 逐条修复 2026-11-19 用户流程与对抗测试报告确认的 10 个缺陷：A01/A02 逐秒与照片 Prompt 保存改为"提交快照与最新草稿比较后清理"，保存等待期间的后续输入保留为新草稿并同步版本基线（PhotoPromptEditor.onSave 改为返回新版本号，草稿清理归编辑器单层负责）；A03 生成分镜空态按钮接入忙碌状态，startRun 增加同步重入保护并在请求结果明确前复用同一幂等键；A04 提炼提交事务内重查每条引用来源的存在与排除标记，失效来源的候选整体跳过且回执不回显正文（reason=source_invalidated）；A05 演化提案冻结双方版本与桶归属，apply 校验状态+版本，提案后被编辑的记忆返回 409 EVOLUTION_STALE，未经确认内容不得经提案进入上下文；A06 上下文快照新增 previous_memory_ids 并纳入失效传播，删除被替代旧记忆后携带其正文副本的依赖快照整体作废；A07 照片约束容量契约统一：手动/模型产出各≤30、持久化为合并简介 must_avoid 后≤60，模型产出超 30 进入结构修复，保存后的 Prompt 仍可继续编辑；A08 记忆编辑（含类型/状态变更）对目标桶做容量校验并排除自身计数；A09 设置面板重挂载 key 纳入全部费用绑定配置（模式/地址/模型/Token上限/价格/价格日期），配置变化重置未提交的费用接受勾选；A10 显式 ?project= 路由优先于上次产品偏好。
- passed / local：161 项 unit/api 测试通过（151 既有 + 审计红回归 10 项全部转绿，含并发/取消/删除原子性 5 项）；50 个离线案例 50/50；前端 TypeScript/Vite 构建通过；深链源码契约测试 3/3（node --test tests/e2e/audit-frontend-contract.cjs）。
- 未在本沙盒执行：GUI 审计脚本（需真实 Chromium，建议本机以 AUDIT_ONLY=beat-save-retains-later-edit,photo-save-retains-later-edit,timeline-pending-request-blocks-repeat,model-change-resets-pending-consent,video-deeplink-overrides-photo-preference 定向复验）、真实供应商与费用路径、原生 200% 缩放。本轮未新增依赖；沙盒为 Python 3.10，本机 3.12 需重跑权威命令。

## 2026-11-19 第二轮修复与本机验收

- 修复重测报告的R01–R07：故事与人物/场景编辑改为编辑器单层清理提交快照，保留保存中的后续草稿并更新基线；照片批准按项目及各自完整费用绑定重置未提交同意；来源删除沿消息→记忆→跨项目快照/任务/衍生消息传播，并清理待应用候选；重新确认记忆校验candidate+confirmed总容量且排除自身；缺失任一冻结版本的旧演化提案返回EVOLUTION_STALE；照片编辑接收合并后的60项，但简介之外的去重手动项仍最多30。
- passed / local：Python3.12.14权威虚拟环境全量 **189项unit/api通过**，1条既有anyio弃用警告；前端 **8项测试通过**；最终TypeScript/Vite构建、diff检查通过；50个fixture案例全部通过。新增API/前端测试保留已通过的先红后绿记录。
- passed / actual browser + isolated fixture：7项扩展GUI全部通过，完整视频10阶段通过；真实请求延迟下保留故事/人物后写草稿、照片31项全量保存成功、图片地址改变后未知费用同意清除。证据和后续完整照片/旧审计复验见 `docs/testing-fixes-20261119.md`。
- 本轮没有新增依赖或付费调用，使用独立8158/5208端口、临时SQLite/文件和fixture模型；MockTransport测试不连接真实供应商。新测试在导入应用前禁用dotenv加载。业务文件保留用户原有修改，未提交/推送。
- 人物一致性边界未改变：本项目保存人物文字设定，通用视频Prompt重复相关描述；当前照片接口没有参考人像/固定seed，且本项目不直接生成视频或3D人物。实际人物身份、脸型和服装跨次生成的一致性未验收。

2026-12-01：存储去重与维护、增量摘要、照片/视频参考、PostgreSQL+pgvector、中文语义检索和记忆项目例外完成；完整命令、结果、失败归因和运行边界见 [本批验收](validation-20261201.md)。

2026-12-02 的 PostgreSQL 长跑、备份恢复、episode 和记忆冲突故障注入，见[复审记录](validation-20261202.md)。
