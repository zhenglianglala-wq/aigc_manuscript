# 2026-12-01 存储、参考素材与 PostgreSQL 验收

基线提交 a6a982e，分支 codex/storage-hardening；本文件随最终实现提交。源指纹与本地截图/下载证据存于被Git忽略的 tests/artifacts/。源码审查、回归发现与实现分工后交叉核验；未使用收费模型。

| 验收 | 结果 | 环境/真实性 |
|---|---|---|
| 后端unit/API | 349 passed | 项目.venv，真实SQLite适配fixture、mock HTTP边界 |
| PG与语义集成 | 12 passed | 真实PostgreSQL17/pgvector、原生pg_dump/restore、真实中文ONNX CPU模型 |
| 前端构建 | passed | pnpm build，69模块 |
| 前端既有回归 | 5 passed | approval selection与草稿保存 |
| 媒体浏览器处理 | 2 passed | 真实Chromium；合成图像、2秒WebM真实解码/6帧 |
| 既有全程浏览器 | 10 steps passed | 真实PG后端与浏览器、fixture创作；含下载解析、冲突/恢复、20次切换、键盘/200%缩放 |
| 素材/摘要/清理浏览器 | 6 steps passed | PG、真实上传/分析/确认/选用/刷新/编辑/清理/备份下载，fixture模型 |
| 记忆权限浏览器 | 5 checks passed | PG、真实表单；项目结局例外、negative单独授权与context依据 |
| 50例离线创作结构评估 | 50 passed / 0 failed | 最终PostgreSQL fixture后端，50例结构机械校验 |
| 依赖 | passed | pip check，无冲突；全部版本锁定 |
| 用户真实数据迁移 | passed | 86 entities，源/目标hash和计数一致，source_unchanged=true |
| 用户原生PG备份 | passed | 本地dump与清单校验；数据库86 entities，SQLite源和完整媒体ZIP保留 |
| 真实视觉/图片模型质量 | 未验证 | 未批准或执行收费调用，不把fixture识别/占位图称为AI真实结果 |

真实模型样例：雨夜街景查询与相关记录余弦0.6481，与无关海滩记录0.4847；512维、默认0.55阈值只召回相关记录。测试同时验证错误关键词不会主导向量选择，PG表中的模型/维度/作用域与源版本检查。此样例不代表通用语义检索质量评测。

主要回归覆盖：

- 10份context只引用同一正文版本，可按范围精确重建；旧schema事务升级、近满库迁移峰值、容量不足无部分迁移。
- 快照保留后幂等重放保持同run ID；来源失效仍可经保留的ID关系传播；删除记忆/素材后的旧候选不可应用。
- 增量摘要只替换命中来源，修改尾部也更新hash版本，重复run_id写入不增版本；删除不清掉无关片段。
- 必带7604字符超过6000预算返回409，无任务/消息泄漏；普通项目偏好有明确主题/覆盖依据；negative例外新授权且目标版本冻结。
- 语义准备期间简介/策略变化返回RETRIEVAL_STALE，禁止混用旧排名与新项目版本；旧向量版本、未确认、跨owner/项目不召回。
- PG事务回滚、并发原子性、runtime排他与断锁后旧实例fencing；迁移/恢复拒绝非空目标，native vector恢复余弦为1。
- 备份验证正文hash、范围、request_refs路径和上下文结构；参考帧和照片随ZIP恢复；手工未受管理的备份不会被孤儿清理误删。

曾失败的验证保留归因：旧契约测试要求“硬记忆静默裁剪/关键词episode召回”，按新契约更新；一次pytest同名模块冲突改独立文件名；浏览器第一次错误等待空草稿发送按钮可用、第二次误触对话切换开关，均为测试定位/预期问题，修正后全程通过；启动器发现pnpm自动安装触碰不可写用户目录，已改直接使用已安装Vite并正确传播子进程退出码。迁移峰值、坏备份路径、候选失效、检索准备竞态、PG断runtime连接属于真实产品缺陷，已先红后绿固化。

已实际打开检查素材、编辑消息和存储管理截图：表单与反馈可见，文字和控件无新增遮挡；full-page截图中固定导航的采集位置不作为页面流畅度证据。视频成功/失败URL回收和真实六帧由独立浏览器测试验证。

当前仍是本地单用户/单任务调度器部署。逻辑存储配额、PG物理分配、WAL和宿主Docker磁盘分别管理；没有宣称无限负载、多调度器故障接管、多租户权限或任意自然语言冲突识别已验收。

最终源码指纹（backend/context/memory/tools/workflows/frontend/src/prompts）：`1c92b2370a4de4a2ae9b9c57e837a6487dc431dbdcb2a5d381614862b3361ed6`。本次提交不混入并行编辑的三篇学习笔记。
