# 项目开发状态

> 本文档记录本项目的**已开发内容**和**待开发内容**，作为活的进度清单。
> 做完一项就把对应 `- [ ]` 改成 `- [x]`，并在「变更记录」里补一条。
> 优先级：P0 必修 / P1 重要 / P2 可选。

***

## 一、已开发内容 ✅

### 1. 待办事项核心

- [x] 待办 CRUD（新增 / 列表分页 / 详情 / 修改 / 删除）—— `models.Todo`、`crud.py`、`routers/todos.py`
- [x] 优先级（高 / 普通 / 低）与完成状态切换
- [x] 关键字搜索 + 状态 / 优先级筛选
- [x] 待办统计接口 `GET /api/todos/stats`
- [x] 清除已完成 `DELETE /api/todos/completed`

### 2. 自然语言助手

- [x] 确认式状态机：`idle → clarify → confirm → execute`，修改类操作先预览再确认—— `assistant.py`
- [x] 意图解析：模型优先 + 规则兜底（无 Key 也能跑）—— `llm.py`、`assistant._rule_plan()`
- [x] 待办快照喂给模型，基于真实数据回答
- [x] 执行记录（pending / success / cancelled / failed）与步骤拆解
- [x] SQL 追踪：采集一次请求内真实 SQL，按线程隔离—— `sql_trace.py`

### 3. 多模型切换

- [x] 多 Provider 接入：`ollama` / `ark` / `openai`（任意 OpenAI 兼容接口），前端下拉按 provider 分组切换—— `llm.list_models()`（`provider名::模型` 前缀）
- [x] 连通性测试按钮，3 秒超时快速判断是否可用—— `llm.ping_provider()`、`GET /api/chat/ping`
- [x] **Provider 改为数据库管理**：新增 `LLMProvider` 表，管理员在界面增删改、设默认、测试连接—— `llm_config.py`、`routers/admin.py`
- [x] API Key **Fernet 加密存储**（`cryptography`），前端只返回脱敏后的 Key，不泄露明文
- [x] 启动时从 `.env` 幂等同步默认 provider，老部署无缝迁移；调用链统一走 `llm_config.get_providers()` 单点取配置
- [x] Ollama 用原生 HTTP 调用，不依赖 openai 包；Ark / OpenAI 兼容接口延迟 import openai SDK

### 4. RBAC 用户与权限

- [x] 五表模型：`User / Role / Permission / UserRole / RolePermission`—— `models.py`
- [x] 认证：bcrypt 密码哈希 + JWT—— `auth.py`
- [x] 注册 / 登录 / 我的信息 / 改自己密码—— `routers/auth.py`
- [x] 权限门禁：`get_current_user` + `require_permission(perm)`，**以后端为准**
- [x] 预置角色：`admin`（全部）/ `user`（增改待办）/ `viewer`（只读）
- [x] 管理端：用户管理、角色权限配置、分配角色—— `routers/admin.py`
- [x] 数据隔离：待办按用户归属，普通用户只能看/改自己的；历史 `user_id IS NULL` 数据启动时自动收归 admin—— `database.migrate_legacy_data()`
- [x] 启动时幂等 seed 角色权限与默认管理员—— `rbac_seed.py`
- [x] 前端：登录注册弹层、用户条、权限管理面板，按权限显隐功能

### 5. 工程与启动

- [x] SQLite 数据库 + 首次启动示例数据—— `database.py`、`seed.py`
- [x] 一键启动脚本 `start.bat`：自动创建/检测 `venv`、缺依赖自动 `pip install` 修复、`.env` 自动生成
- [x] API 文档（Swagger /docs、ReDoc）与健康检查 `/health`
- [x] 前端单页 UI（原生 JS）：待办列表、助手交互、历史操作、模型切换条、权限面板

### 6. 界面布局与模型配置管理

- [x] 专业布局重做：左侧暗色侧边栏导航 + 顶部栏 + 内容区，按权限显隐导航项—— `templates/index.html`、`static/style.css`
- [x] 多视图切换：仪表盘 / 待办事项 / 自然语言助手 / 系统管理，视图间数据按需懒加载
- [x] 系统管理分 tab：用户 / 角色权限 / 模型配置，分别受 `user:manage` / `role:manage` / `llm:manage` 控制
- [x] 模型配置面板：表单增改 provider、表格展示（含脱敏 Key）、测试连接、设默认、删除
- [x] 响应式：窄屏下侧边栏自动变为顶部横向导航
- [x] 新增 `llm:manage` 权限点，默认仅 admin 拥有

### 7. 历史记录与数据导入导出

- [x] **操作历史按用户隔离**：`ExecutionLog` 补 `user_id` 弱迁移列，`/api/chat/logs` 按当前用户过滤（超管看全部），内存确认态键含 `user_id` 防串台—— `assistant.py`、`routers/chat.py`
- [x] **对话历史**：新增 `ConversationMessage` 表，记录每轮用户输入与助手最终回复（role / 模型 / 时间），`GET /api/chat/conversations` 按用户隔离—— `models.py`、`assistant.py`
- [x] **大模型交互历史**：新增 `LlmInteraction` 表，记录每轮喂给模型的 prompt、原始回复、耗时、成败与错误，`GET /api/chat/llm-interactions` 按用户隔离—— `llm.py`、`assistant.py`
- [x] **数据导出**：`GET /api/data/export` 导出当前用户待办为带 BOM 的 CSV（Excel 直接打开不乱码）—— `data_io.py`、`routers/data.py`
- [x] **模板导入**：`GET /api/data/import/template` 下载标必填/选填的 CSV 模板；`POST /api/data/import` 逐行校验，失败行精确报错、不阻断其它行
- [x] **智能导入**：`POST /api/data/import-file` 上传任意文本 / PDF → 大模型提取待办 → 预览确认入库，自动忽略非待办内容—— `llm.extract_todos()`
- [x] **智能导入后台化**：上传后立即返回，服务端独立线程解析，页面刷新 / 离开仍继续，完成自动弹确认；同一用户同一时间只允许一个任务，可手动取消（取消前不能上传新文件）—— `import_jobs.py`
- [x] **聊天后台化**：发消息后立即返回，服务端线程处理；刷新 / 离开后状态条恢复并继续轮询，完成后补上回复或确认框，可取消—— `chat_jobs.py`
- [x] **文件类型与大小限制**：仅允许 `.csv / .json / .md / .pdf / .txt`，单文件 ≤ 2MB，前端预校验 + 后端强校验，超限返回明确中文报错
- [x] 模型配置表格「测试」按钮结果常驻显示（✓ 正常 123ms / ✗ 错误原因），不再只靠 2 秒 toast
- [x] 前端：历史记录卡片三 tab（操作 / 对话 / 模型交互），模型交互可展开查看 prompt 与原始回复；待办视图提供导出 / 模板 / 导入 / 智能导入入口，按 `todo:create` 权限显隐
- [x] **操作历史重新提交**：待确认动作快照存入 `execution_logs.action_json`；已取消 / 待确认 / 失败的任务可「重新提交这条任务」，**复用当时解析好的动作，只重做确认 → 执行，不再调用大模型**；旧记录无快照则不显示该按钮
- [x] **弹窗改为手动关闭**：确认后不自动收起，结果原地显示在弹窗内，需点「关闭」；点击遮罩不再关闭弹窗

### 8. 期末增强：截止日期 / 概览 / 延后意图 / 测试 / 部署

- [x] 待办新增 **截止日期 `due_date`**（模型 / schema / CRUD / 接口 / 前端表单 / 助手快照）
- [x] 老库轻量迁移：`ensure_schema()` 自动补 `due_date` 列与索引，已有数据不丢
- [x] 聚合接口 `GET /api/todos/summary`（今日新增 / 本周完成 / 逾期未完成 / 今日到期 / 未来 7 天到期）
- [x] `GET /api/todos?overdue=true` 过滤；列表按截止日期排序并高亮逾期
- [x] 助手新增意图 **`postpone_todo`**：规则 + 模型双解析、缺天数追问、确认预览、按勾选执行
- [x] `update_todo` 支持 `due_date` 字段（模型输出校验、变更描述、执行写库）
- [x] **自动化测试**：pytest + TestClient 共 23 条（CRUD / 422 / 404 / 分页 / 概览 / 助手确认取消 / 延后 / 模型回退）
- [x] 测试用 `DATABASE_URL` 指向临时库，用例间清理业务表，不污染 `app.db`
- [x] 访问日志中间件：请求 id / 方法 / 路径 / 状态码 / 耗时，响应头回传 `X-Request-ID`、`X-Process-Time-Ms`
- [x] **Docker / Docker Compose**：镜像构建 + SQLite 数据卷 + 宿主机 Ollama 映射

***

## 二、待开发内容 🚧

### 8. 数据模型与迁移（P0）

- [ ] 引入 **Alembic 数据库迁移**——当前改字段只能删 `app.db`，已有数据无法平滑升级（目前已用 `ensure_schema` 轻量补列过渡）
- [ ] 待办增加 **标签 / 分组 / 子任务**（截止日期 `due_date` 已完成）
- [ ] 支持 **PostgreSQL**（替换 SQLite，连接池与并发）

### 9. 助手能力（P1）

- [ ] **流式输出**：新增 `POST /api/chat/stream`，SSE 逐段返回，前端可中断（`AbortController`），解决「等 20 秒无反馈」
- [x] 新增意图 **`postpone_todo`**（把某条待办延后 N 天，截止日期自动顺延）
- [ ] **自然语言批量操作**（按标签、按时间段批量改/删）
- [ ] 用 **Function Calling / Tool Use** 替代固定 intent，让模型自选工具
- [ ] **多轮任务规划**：一句话拆成多个待办并批量确认
- [ ] 解析质量**评测集与回归测试**

### 10. 测试与质量（P1）

- [x] **自动化测试**：`pytest` + `fastapi.testclient`，覆盖 CRUD / 422 / 404 / 概览 / 助手确认取消 / 追问 / 延后 / 模型不可用回退（23 条）
- [x] 测试时 `DATABASE_URL` 指向临时库，不污染 `app.db`
- [ ] 结构化日志补全：请求 id、耗时已加；意图、是否确认待补

### 11. 前端体验（P1/P2）

- [ ] **操作撤销**：保留变更前快照，支持回滚
- [x] **移动端适配**（响应式）：窄屏侧边栏自动变为顶部横向导航
- [ ] 前端组件化重构（Vue / React，对比原生 JS 复杂度）—— P2
- [ ] 基于历史完成情况的**智能推荐**排序

### 12. 工程化与运维（P1/P2）

- [x] **Docker / Docker Compose** 一键启动（SQLite 数据卷，支持注入 ARK Key）
- [ ] CI 流水线（测试 + 构建）
- [ ] **监控**：OpenTelemetry 链路追踪、请求量/模型耗时/确认率指标
- [ ] 生产化 JWT：外部化 `JWT_SECRET`、刷新 token、密码强度策略
- [ ] 本地 Ollama 模型**拉取 / 卸载**管理（provider 配置与连通性测试已完成）—— P2

***

## 三、变更记录

| 日期         | 内容                                                          |
| ---------- | ----------------------------------------------------------- |
| 2026-12-17 | 修复附件解析显式传 `model` 时的线程死锁（`_import_from_text` 在已持有 `_sessions_lock` 时又调用 `_state()` 二次加锁）；补回归测试，pytest 30 条；README 用例数同步 |
| 2026-12-16 | 期末增强：due_date + 轻量迁移、/api/todos/summary、postpone_todo 意图、pytest 29 条（含导入导出与附件解析），修复管理员附件确认会话键不一致；附件无模型时本地规则兜底、访问日志、Docker Compose |
| 2026-12-03 | 初始化 STATUS.md，梳理已开发（待办 CRUD / 助手 / 多模型 / RBAC / 启动脚本）与待开发清单 |
| 2026-12-03 | 修复数据隔离（历史共享待办收归 admin）；重做专业侧边栏布局；新增管理员多模型与 Key 配置（加密存储、DB 管理、界面增删改测） |
| 2026-12-03 | 新增历史记录三类隔离（操作 / 对话 / 模型交互）；数据导入导出（CSV 模板校验 + 智能导入 + 文件类型大小限制） |
| 2026-12-03 | 智能导入改为后台任务（刷新继续 / 可取消 / 防重复上传）；模型测试结果常驻显示；静态资源改协商缓存 |
| 2026-12-03 | 聊天助手改为后台任务（刷新继续 / 可取消 / 单条互斥），刷新后自动恢复处理状态与结果 |
| 2026-12-03 | 操作历史支持重新提交（复用动作快照、跳过模型解析）；弹窗不再自动关闭，确认后原地展示结果并手动关闭 |
| 2026-11-26 | 完成多模型切换（Ollama + Ark）与连通性测试按钮                               |
| 2026-11-26 | 完成 RBAC：认证、角色权限、数据隔离、前端管理面板                                 |
| 2026-11-26 | 完成 `start.bat` 改用 `venv` 并自动修复缺失依赖                          |

***

## 四、怎么用这份文档

1. 想做新功能：先在「待开发内容」里加一条，标优先级和验收标准。
2. 做完后：把 `- [ ]` 改成 `- [x]`，移到「已开发内容」对应分组，并在「变更记录」加一行。
3. 与 `LEARNING.md` 的关系：`LEARNING.md` 是学习路线，本文档是**开发进度**，两者分开维护。
