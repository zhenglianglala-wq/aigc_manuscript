# 2026-11-19 第二轮缺陷修复验收

结论：重测报告R01–R07均已修复。当前工作区的189项后端测试、8项前端测试、50个fixture案例与构建通过；7项扩展GUI、15阶段完整用户流程通过。额外验证保留的新故事/人物草稿刷新后可以再次保存，旧5项GUI审计也重新执行。

本轮没有付费服务调用、没有新增依赖、没有提交或推送；保留用户此前全部未提交修改。验收针对当前工作区，不将HEAD视为本轮代码快照；各GUI/案例报告及 `tests/artifacts/fix-20261119/source-manifest.json` 绑定实际源码哈希。

## 修复台账

| 编号 | 最终行为与实现 | 验证 |
| --- | --- | --- |
| R01 故事保存中输入丢失 | `frontend/src/app/App.tsx:112` 保存回调返回实际提交版本，不清缓存；`:130` 只清理提交的那份草稿，后续输入保留并更新基线；StoryView不再按每次版本重挂载 | 原GUI失败转绿；刷新后B仍在，继续保存后API为B |
| R02 人物/场景保存中输入丢失 | `frontend/src/app/App.tsx:150` 使用相同快照完成逻辑；稳定挂载、没有缓存时同步正式版本 | 原GUI失败转绿，B描述刷新与再次保存通过；完整人物编辑/故事确认/分镜流程通过 |
| R03 来源删除传播缺口 | `memory/lifecycle.py:102` 在失效闭包中加入来源记忆ID，继续传播至其他项目快照和衍生消息；删除清理覆盖这些run和proposal；`backend/main.py:131` 项目删除也执行来源输出脱敏 | 删除消息/会话/项目三变体全绿；跨项目候选不可应用、memory→assistant→memory链清理、原取消/删除回归通过 |
| R04 合并约束全量保存失败 | `backend/photo_schemas.py:52` 编辑请求最多60项；`backend/photo_api.py:160` 排除当前简介必带项并去重，额外手动项仍最多30；编译保留简介必带项，模型原始产出上限仍30 | API与真实GUI31项保存均绿；60项连续全量往返、31额外项原子拒绝、去重/必带项/61原始项边界通过 |
| R05 照片费用接受残留 | `frontend/src/features/photos/PhotoSettings.tsx:8` 按项目和文字/图片各自完整已保存配置重建批准表单，分别重置未提交同意 | 图片地址变化后勾选清除、批准禁用；视频项目切换及旧视频配置变更回归通过 |
| R06 重新确认突破容量 | `backend/main.py:321` 同时核对candidate+confirmed总容量与confirmed容量，均排除自身 | 20候选+inactive恢复被拒；满桶原候选确认及已确认项自身确认允许，不重复计额 |
| R07 旧提案跳过版本门 | `backend/main.py:348` 缺少任一有效冻结版本时返回EVOLUTION_STALE，要求忽略后重新分析，不把当前版本冒充原始版本 | 旧/新双方变体、缺任一字段控制均绿，新提案原流程通过 |

修复前：`tests/artifacts/fix-20261119/before.log` 为 **7 failed / 11 passed**，保留原失败断言。前端原红证据见重测报告关联的截图与JSON。修复未通过改预期或延长等待消除失败。

## 最终执行

环境：macOS、Python3.12.14项目虚拟环境、Node24.22.3、pnpm11.25.0、现有Playwright和Chromium Headless Shell151。独立API8158/Vite5208，独立fixture数据库及文件目录。文本/图片Key为空且付费开关关闭；供应商故障/取消测试使用MockTransport与模拟DNS，不打开真实供应商连接。真实本地服务与合成输入分别标注。

| 检查 | 结果 | 证据 |
| --- | --- | --- |
| 完整unit/API | passed，189项，1条既有anyio弃用警告 | `tests/artifacts/fix-20261119/pytest.log` |
| 前端Node测试 | passed，8项，含草稿快照与迟到回调不降低新版基线 | `tests/artifacts/fix-20261119/frontend-tests.log` |
| TypeScript/Vite构建 | passed | `tests/artifacts/fix-20261119/build.log` |
| 固定案例 | passed，50/50，fixture | `tests/artifacts/fix-20261119/evals.json` |
| 7项扩展GUI | passed，7/7，pageErrors=[]、cleanupErrors=[] | `tests/artifacts/retest-frontend-edges-1795087509535/report.json` |
| 后续草稿再次保存专项 | passed，2/2；比原复现增加API重读B已写入断言 | `tests/artifacts/retest-frontend-edges-1795088330429/report.json` |
| 完整视频流程 | passed，10阶段，pageErrors=[] | `tests/artifacts/run-1795087565996/gui-report.json` |
| 完整照片流程 | passed，5阶段，page_errors=[] | `tests/artifacts/photos-1795088282413/photo-gui-report.json` |
| 旧5项前端审计 | passed，5/5，pageErrors=[] | `tests/artifacts/frontend-audit-1795088353311/report.json` |
| 静态完整性 | diff空白检查与浏览器脚本语法检查通过 | 主控执行记录 |

视频闭环包含真实控件创建、扩写/候选应用、人物编辑、故事确认、分镜生成、逐秒保存刷新、三格式实际下载解析、503恢复、409草稿保留、聊天记忆删除、项目/镜头各20次切换、键盘、窄屏、深色及项目删除后404。照片包含Prompt编辑确认、独立fixture占位图生成、下载实际字节/SVG解析、刷新历史、旧图快照、直接输入原文和项目隔离。

照片完整GUI首次启动遇自动审批超时，未启动浏览器；工具允许的一次重试成功，5阶段通过。不是产品失败，也没有更改测试条件。保留调用记录及成功日志。

实际打开并查看了修复后的故事B保留、费用接受清除截图；最终视觉清单见 `tests/artifacts/fix-20261119/visual-review.json`。截图用于文字/控件状态核对，不证明真实模型质量或动画性能。200%仍为现有脚本的重排/CDP等效模拟，未操作原生菜单缩放。

## 回归命令

为确保应用导入前不加载dotenv，权威后端跑法为：

```sh
.venv/bin/python -c 'import dotenv; dotenv.load_dotenv=lambda *a,**k:False; import pytest; raise SystemExit(pytest.main(["tests/unit","tests/api","-q","--tb=short"]))'
node --test frontend/tests/*.test.mjs tests/e2e/audit-frontend-contract.cjs
```

在frontend目录运行 `pnpm build`。GUI沿用脚本的STUDIO_URL/STUDIO_API_URL/CHROMIUM_EXECUTABLE参数；扩展脚本使用RETEST_ISOLATED=1时还会核对双fixture、无Key、关闭付费。API启动器和全部运行数据位于忽略目录，不提交。

新增回归：`tests/api/test_memory_fix_propagation.py`、`tests/api/test_photo_constraint_roundtrip.py`、`frontend/tests/draft-save.test.mjs`；扩展浏览器脚本增强了B草稿再次保存的持久化断言。没有放宽现有失败断言。

## 人物生成的当前边界

当前没有3D人物建模或视觉身份锁定。视频项目保存 `{id,name,description}` 人物设定，通用视频编译器把相关描述重复放入逐秒/分镜Prompt（`tools/compiler.py:16`、`:30`）；动作优先适配主要输出动作，外部图生视频的真实首帧不由本项目提供或验证。项目本身不生成视频文件。

照片请求（`tools/photo_model.py:203`）发送model、冻结Prompt、size、n等，没有参考人像或固定seed。描述未写明的外貌由模型补全；即便同一文字Prompt重复生成，当前实现也没有保证同一脸型/身份的机制。人物文字设定固定不等于画面人物被锁定。fixture是可重复离线样例，不代表真实模型人物一致性。

未验证：真实文字/图片模型、供应商费用、外部视频效果、人物跨次视觉一致性、Safari/其他设备、原生200%设置、读屏和长期负载。已通过的取消/并发/删除测试不构成对全部死锁路径的证明。
