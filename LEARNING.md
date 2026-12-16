# 完全掌握这个项目：学习说明

这份说明不是功能文档，而是一条可执行的学习路线。目标不是「把代码看一遍」，而是能独立解释、修改、扩展并排查这个项目。

建议按顺序学，每一阶段都动手验证，不要只读代码。

---

## 0. 学完之后你应该能做到

- 独立从零搭一个 FastAPI + SQLAlchemy + SQLite 的 CRUD 应用
- 解释一次 HTTP 请求从路由、依赖注入、Pydantic 校验到 ORM 的完整链路
- 说清楚同步接口在 FastAPI 中如何被线程池执行，以及为什么 SQLite 需要 `check_same_thread=False`
- 设计一个「LLM 解析 + 规则兜底」的结构化输出流程
- 实现一个 `idle → clarify → confirm → execute` 的确认式状态机
- 用 SQLAlchemy 事件机制采集真实 SQL，并解释 `threading.local` 在这里解决什么问题
- 为项目添加字段、接口、页面交互和自动化测试
- 定位端口占用、模型超时、422 校验错误、SQL 未执行等常见问题

---

## 1. 先跑起来（约 30 分钟）

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
# 编辑 .env 填入 ARK_API_KEY（已有 .env 可跳过复制）
python main.py
```

打开 http://localhost:8000/ 依次完成：

1. 手动新增 3 条待办，分别设置高 / 普通 / 低优先级
2. 搜索其中一条，切换完成状态，清除已完成
3. 在助手输入框依次试：
   - `现在应该做什么？`
   - `添加一个今天开会的todo`，在追问弹窗里补充「产品评审会」，再确认
   - `删除一个月前的完成事项`，先不勾选直接确认，观察是否取消
   - `把「写周报」标记为完成`
   - `今天天气怎么样`
4. 打开首页下方「历史操作」，展开每一步，找到 `api`、`llm` 或 `parse`、`sql`、`logic`、`confirm` 这些步骤

做完这一步，你对「用户看到的行为」有了基准，后面读代码才不会迷路。

---

## 2. 阅读路线（按依赖顺序，不要从 main.py 一路向下读）

### 阶段一：页面与请求入口

先看用户能看到的东西，再追到后端。

| 顺序 | 文件 | 重点 |
| --- | --- | --- |
| 1 | `templates/index.html` | 页面结构：待办列表、助手输入框、弹窗、历史操作 |
| 2 | `static/app.js` | `api()` 封装、`load()` 渲染、`task` 状态机、`openConfirm()` |
| 3 | `main.py` | `lifespan`、静态资源挂载、路由注册 |
| 4 | `routers/todos.py` | 每个接口如何接收参数、返回模型 |

要回答的问题：

- 页面上一次「新增待办」会发几个请求？分别是什么？
- 助手弹窗的三种模式 `info / clarify / confirm` 分别对应后端哪种 `type`？
- 为什么 `DELETE /api/todos/completed` 必须写在 `/{todo_id}` 前面？

### 阶段二：数据层

| 顺序 | 文件 | 重点 |
| --- | --- | --- |
| 1 | `database.py` | `engine`、`SessionLocal`、`Base`、`get_db` |
| 2 | `models.py` | `Todo`、`ExecutionLog` 的字段与类型 |
| 3 | `schemas.py` | 请求/响应模型与字段校验 |
| 4 | `crud.py` | 查询构造、分页、过滤、批量操作 |
| 5 | `seed.py` | 首次启动的示例数据 |

要回答的问题：

- `TodoCreate` 和 `TodoUpdate` 的差别是什么？为什么更新模型所有字段都是可选的？
- `list_todos()` 为什么要先 `count()` 再 `offset/limit`？
- `get_db()` 为什么用 `yield`？请求结束后谁负责关闭会话？
- `list_old_completed()` 中 `updated_at` 承担了什么语义？

### 阶段三：助手主流程

这是项目最值得学的部分，建议按调用顺序读 `assistant.py`：

| 顺序 | 函数 | 重点 |
| --- | --- | --- |
| 1 | `handle_message()` | 超时处理、clarify/confirm 分流、取消词/确认词 |
| 2 | `_dispatch()` / `_dispatch_plan()` | 意图到处理函数的映射 |
| 3 | `_build_plan()` | 模型优先、规则兜底、待办快照 |
| 4 | `_todo_snapshot()` | 给模型看的数据如何裁剪 |
| 5 | `_normalize_llm_plan()` | 模型输出不可信，如何逐字段兜底 |
| 6 | `_rule_plan()` / `_detect_intent()` | 没有 Key 时如何工作 |
| 7 | 各 `_recommend / _search / _create_todo / _update_todo ...` | 只读与修改的分界 |
| 8 | `_propose_create()` / `_hold_action()` | 为什么修改只生成预览 |
| 9 | `_execute()` | 确认后如何校验 id 并真正写库 |
| 10 | `_start_log() / _finish_log()` | 执行记录如何从 pending 变为 success/cancelled |

要回答的问题：

- 用户说「删除那个」时，后端为什么会追问而不是直接删？
- 模型返回 `{"intent":"delete_todo","keyword":"周报"}` 后，到真正删除之间经过了几次校验？
- 用户在确认框里一条都不勾选，代码走哪条分支？
- 为什么待确认动作只放内存，不写数据库？

### 阶段四：模型调用与可观测性

| 顺序 | 文件 | 重点 |
| --- | --- | --- |
| 1 | `llm.py` | `.env` 加载、配置优先级、JSON 提取、接口兜底 |
| 2 | `sql_trace.py` | SQLAlchemy 事件监听、线程隔离、步骤截断 |
| 3 | `models.ExecutionLog` | `steps` 为什么用 JSON 字段 |

要回答的问题：

- 系统环境变量和 `.env` 同时存在时，谁生效？
- 模型返回了带 JSON 代码块围栏的文本，`_extract_json()` 如何处理？
- 为什么 `sql_trace` 不能用全局 list？
- 执行记录为什么要在确认前就创建一条 `pending` 记录？

---

## 3. 核心机制拆解

### 3.1 FastAPI 请求生命周期

以 `POST /api/todos` 为例：

```
浏览器 fetch
  → Uvicorn 接收 HTTP
  → FastAPI 路由匹配
  → 依赖注入 get_db() 创建 Session
  → Pydantic 用 TodoCreate 校验请求体（失败返回 422）
  → crud.create_todo() 写库
  → TodoOut 序列化响应（201）
  → get_db() 的 finally 关闭 Session
```

练习：在 `create_todo()` 里打印 `payload`，故意传空标题，观察 422 的响应结构。

### 3.2 Pydantic 的双重作用

- 入参校验：`title` 长度、`priority` 只能是三个字面量
- 出参约束：`response_model=TodoOut` 会过滤掉模型里多余的字段

练习：给 `TodoOut` 增加一个计算字段（例如标题长度），观察响应变化。

### 3.3 SQLAlchemy 2.0 风格

项目使用 `Mapped[...]` + `mapped_column(...)`，查询使用 `select()`：

```python
stmt = select(Todo).where(Todo.completed.is_(False))
items = list(db.scalars(stmt))
```

注意：

- `db.scalars()` 返回标量结果，不是 ORM 实体列表本身
- 分页前先用子查询 `count()`，避免把全部数据取回内存
- `update_todo()` 使用 `model_dump(exclude_unset=True)` 实现真正的部分更新

### 3.4 同步接口与线程池

路由函数是普通 `def`，FastAPI 会把它们放到线程池执行，避免阻塞事件循环。因此：

- 同一时刻可能有多个线程访问 SQLite
- 连接需要 `check_same_thread=False`
- SQL 采集必须按线程隔离，不能共用一个全局列表

如果改成 `async def`，就不能直接使用同步 SQLAlchemy 会话，需要换异步驱动或继续用线程池。

### 3.5 大模型结构化输出

`llm.py` 的做法值得记住：

1. system prompt 明确列出 intent 和字段
2. user content 附上「待办快照」，让模型基于真实数据判断
3. `temperature=0.1`，降低随机性
4. 先调 Responses 接口，失败再调 `chat.completions`
5. 用 `_extract_json()` 容忍代码块围栏和多余文本
6. 返回值永远当作「不可信输入」，由 `_normalize_llm_plan()` 再校验一遍

这就是常说的「LLM 负责理解，程序负责约束」。

### 3.6 确认式状态机

```
idle ──用户发指令──► clarify（信息不足）
  │                     │
  │                     └─用户补充──► 重新解析
  │
  └──修改意图──► confirm（已生成预览，未写库）
                     │
                     ├─确认──► execute ──► idle
                     ├─取消──► cancelled ──► idle
                     └─超时 15 分钟 ──► cancelled ──► idle
```

关键设计：

- `clarify` 和 `confirm` 都存在 `_sessions[session_id]`
- 只存内存，重启即失效，避免脏状态
- 确认时再次校验 `action_id` 和 `selected_ids ⊆ 预览 ids`
- 空勾选视为取消，且会写一条 `cancelled` 记录

### 3.7 SQL 追踪

```python
@event.listens_for(engine, "before_cursor_execute")
def _before_cursor_execute(...):
    steps = getattr(_buffer, "steps", None)
    if steps is not None:
        steps.append({...})
```

`_buffer` 是 `threading.local()`，每个线程有自己的 `steps`。`sql_trace()` 进入时挂载列表，退出时清空。这样一次请求里所有 ORM 操作产生的 SQL 都能被收集，又不会串到别的请求。

### 3.8 前端单任务交互

`static/app.js` 中的 `task` 对象保存：

- `sessionId`：存在 `sessionStorage`，刷新页面仍保持同一会话
- `mode`：`info / clarify / confirm`
- `action`：当前待确认动作
- `busy`：请求进行中，禁用输入框

没有聊天记录列表，每次任务结束后只保留「历史操作」。这是刻意的产品选择：一次只做一件事，降低状态复杂度。

---

## 4. 动手实验（从易到难）

每个实验都给出验收标准。做完再进入下一个。

### Lab 1：给待办加一个截止日期（入门）

目标：完整走一遍「模型 → 校验 → 数据库 → 接口 → 页面」的改动。

步骤：

1. `models.Todo` 增加 `due_date: Mapped[date | None]`
2. `schemas.TodoBase` 增加 `due_date`
3. 删除 `app.db` 后重启（当前项目没有迁移）
4. 页面新增/编辑表单增加日期输入
5. 助手快照 `_todo_snapshot()` 带上截止日期

验收：接口文档能看到新字段；新增待办后重启服务数据仍在；助手回答能提到截止日期。

### Lab 2：新增一个聚合接口（入门）

目标：练习路由与查询。

实现 `GET /api/todos/summary`，返回：

- 今天新增数量
- 本周完成数量
- 逾期未完成数量

验收：Swagger 可调用；无数据时返回 0 而不是报错；路由顺序不会和 `/{todo_id}` 冲突。

### Lab 3：给助手加一个意图（进阶）

目标：理解解析与执行的分层。

实现 `postpone_todo`：把某条待办的完成时间延后 N 天（可先只记录到日志）。

步骤：

1. `llm.py` 的 prompt 增加 intent 与字段
2. `assistant.INTENTS` 增加该 intent
3. `_normalize_llm_plan()` 增加字段校验
4. `_dispatch_plan()` 增加分支
5. 新增 handler，生成确认动作
6. `_execute()` 增加执行分支
7. `static/app.js` 的 `INTENT_TEXT`、`selectableAction()` 同步

验收：`把写周报延后 3 天` 能弹确认框；取消不写库；执行记录包含解析、SQL、执行方式。

### Lab 4：写自动化测试（进阶）

目标：把「手动点页面」变成可重复验证。

建议使用 `pytest` + `fastapi.testclient`：

```python
def test_create_todo(client):
    resp = client.post("/api/todos", json={"title": "测试", "priority": "high"})
    assert resp.status_code == 201
    assert resp.json()["title"] == "测试"
```

覆盖优先级：

1. CRUD 正常路径
2. 422 非法输入
3. 404 不存在
4. 助手：无关输入、追问、确认、取消
5. 模型不可用时回退规则

技巧：测试时把 `DATABASE_URL` 指向临时文件，避免污染 `app.db`；用 monkeypatch 替换 `assistant.llm.interpret` 模拟模型返回。

### Lab 5：流式输出（高阶）

目标：解决「等 20 秒没有反馈」的体验问题。

方案：新增 `POST /api/chat/stream`，用 `StreamingResponse` + SSE；前端用 `fetch` 读取流，逐段显示。

验收：模型思考期间页面有「正在解析」状态；用户可以中途取消请求（`AbortController`）。

### Lab 6：接入数据库迁移（高阶）

当前项目用 `create_all()`，改字段只能删库。引入 Alembic：

1. `alembic init migrations`
2. 配置 `sqlalchemy.url`
3. `alembic revision --autogenerate -m "add due_date"`
4. `alembic upgrade head`

验收：已有数据的 `app.db` 能在不删除的情况下新增字段。

### Lab 7：多用户与权限（高阶）

目标：理解当前项目为什么「只能是一个 Demo」。

需要改：

- `Todo` 增加 `owner_id`
- 所有查询加 `where(Todo.owner_id == current_user.id)`
- 助手快照、匹配、确认执行都必须带用户上下文
- 增加登录与 token 校验

验收：A 用户无法查询、修改、删除 B 用户的数据；助手也不能越权。

---

## 5. 调试手册

### 先看三个地方

1. **Swagger**：http://localhost:8000/docs，直接试接口，排除前端问题
2. **终端日志**：Uvicorn 会打印请求状态码和异常堆栈
3. **浏览器 DevTools → Network**：看请求体、响应体、耗时、状态码

### 常用命令

```powershell
# 健康检查
Invoke-RestMethod http://localhost:8000/health

# 查看统计
Invoke-RestMethod http://localhost:8000/api/todos/stats

# 直接调助手
Invoke-RestMethod -Uri http://localhost:8000/api/chat -Method Post `
  -ContentType "application/json" `
  -Body '{"session_id":"debug","message":"现在应该做什么"}'
```

### 打开 SQL 日志

在 `database.py` 创建引擎时加 `echo=True`，终端会打印每条 SQL。调试完记得关掉。

### 常见现象对照表

| 现象 | 可能原因 | 排查 |
| --- | --- | --- |
| 页面打不开 | 端口被占用、进程卡死 | `Get-NetTCPConnection -LocalPort 8000` |
| 422 | 请求体字段不合法 | 看响应里的 `detail[0].msg` |
| 404 | 路径参数不存在 / 路由顺序 | 对照 Swagger |
| 助手一直转圈 | 模型响应慢或网络不通 | 看终端是否在等模型；临时清空 Key 走规则 |
| 助手答非所问 | 模型输出不符合 schema | 展开执行记录看 `llm` 步骤的 JSON |
| 执行记录没有 SQL | 操作是只读或模型直接回答 | 看是否有 `logic` 步骤 |
| 改字段后报错 | 旧表结构未更新 | 删除 `app.db` 或引入迁移 |

### 打断点

在 VS Code 中选择「Python Debugger: FastAPI」，或在 `assistant._build_plan()`、`_execute()` 里下断点，重点观察：

- `plan` 的最终结构
- `ids` 与预览 ids 的关系
- `status` 从 `pending` 到 `success/cancelled` 的时机

---

## 6. 代码地图

| 想改什么 | 先看哪里 |
| --- | --- |
| 页面布局、弹窗结构 | `templates/index.html`、`static/style.css` |
| 页面交互、请求封装 | `static/app.js` |
| 新增 REST 接口 | `routers/todos.py` → `crud.py` → `schemas.py` |
| 修改表结构 | `models.py`（并处理旧库） |
| 助手支持新说法 | `llm.py` prompt、`assistant._detect_intent()` |
| 助手新增动作 | `assistant.INTENTS`、`_dispatch_plan()`、`_execute()`、`app.js` |
| 调整推荐规则 | `assistant._recommend()`、`crud.list_pending()` |
| 调整追问逻辑 | `_clarify_question()`、`_ask_clarify()`、`_resume_clarify()` |
| 调整执行记录展示 | `models.ExecutionLog`、`assistant._start_log()`、`app.js renderLogs()` |
| 采集更多 SQL | `sql_trace.py` |

---

## 7. 推荐扩展学习

按「先补基础，再学工程化，最后做 AI 能力」的顺序。

### 基础

- Python 类型标注与 `typing`：本项目大量使用 `str | None`、`Mapped[...]`
- HTTP 基础：方法、状态码、请求头、JSON
- SQL 基础：`WHERE`、`ORDER BY`、`LIMIT/OFFSET`、聚合与分组
- FastAPI 官方教程：依赖注入、请求体、响应模型、错误处理
  - https://fastapi.tiangolo.com/zh/tutorial/
- Pydantic：字段校验、`model_dump(exclude_unset=True)`
  - https://docs.pydantic.dev/

### 数据与工程化

- SQLAlchemy 2.0 ORM：`select()`、关系、事务
  - https://docs.sqlalchemy.org/en/20/
- Alembic 迁移
  - https://alembic.sqlalchemy.org/
- pytest + httpx：接口测试
  - https://docs.pytest.org/
  - https://www.python-httpx.org/
- 日志与配置管理：`logging`、环境变量、`.env`
- Docker：把应用和依赖打包
- PostgreSQL：替换 SQLite，理解连接池与并发

### 前端

- Fetch API 与 `AbortController`
  - https://developer.mozilla.org/zh-CN/docs/Web/API/Fetch_API
- SSE（Server-Sent Events）与流式渲染
- 组件化思路：当前是原生 JS，可以尝试迁移到 Vue/React，对比复杂度

### AI 应用

- 结构化输出：JSON schema、字段约束、失败重试
- Function Calling / Tool Use：让模型选择工具而不是直接输出动作
- 流式响应：降低首字延迟
- Prompt 设计：少样本示例、边界条件、无关输入处理
- 评测：为助手准备一组固定输入，比较不同 prompt 的解析准确率
- 成本与延迟：模型选择、超时、重试、缓存
- 火山方舟文档：https://www.volcengine.com/docs/82379

### 可观测性

- 结构化日志：请求 id、耗时、意图、是否确认
- OpenTelemetry：链路追踪
- 指标：请求量、模型耗时、确认率、取消率

---

## 8. 自测清单

能全部打勾，说明你已经掌握这个项目：

- [ ] 能画出一次 `POST /api/chat` 从输入到返回的完整时序
- [ ] 能解释 `answer / clarify / confirm` 三种响应的区别
- [ ] 能说清楚为什么修改类操作要先确认，以及确认时如何防止越权删改
- [ ] 能解释 `.env` 与环境变量的优先级
- [ ] 能说明模型调用失败后会发生什么
- [ ] 能解释 `_normalize_llm_plan()` 存在的必要性
- [ ] 能说明 `threading.local()` 在 SQL 追踪中的作用
- [ ] 能独立完成 Lab 1 和 Lab 2
- [ ] 能为助手新增一个意图并跑通确认流程
- [ ] 能写出至少 5 个接口测试
- [ ] 能定位「端口占用导致首页打不开」和「模型慢导致疑似卡死」

---

## 9. 进阶方向

### 方向一：产品化

- 待办分组、标签、子任务、截止日期与提醒
- 自然语言批量操作（按标签、按时间段）
- 操作撤销（保留变更前快照）
- 移动端适配

### 方向二：工程化

- Alembic 迁移 + PostgreSQL
- pytest 测试体系与 CI
- Docker Compose 一键启动
- 多用户、登录、权限隔离
- 结构化日志与监控

### 方向三：AI 能力

- 流式输出与可中断请求
- Function Calling 替代固定 intent
- 多轮任务规划（一次拆成多个待办并批量确认）
- 基于历史完成情况的智能推荐
- 解析质量评测集与回归测试

---

## 10. 学习节奏建议

| 时间 | 做什么 |
| --- | --- |
| 第 1 天 | 跑通项目，完成第 1 节体验清单 |
| 第 2 天 | 读完阶段一、二，完成 Lab 1 |
| 第 3 天 | 读完阶段三，画出助手状态机，完成 Lab 2 |
| 第 4 天 | 读 `llm.py` 与 `sql_trace.py`，完成 Lab 3 |
| 第 5 天 | 写测试，完成 Lab 4，整理自己的调试笔记 |
| 之后 | 从第 9 节选一个方向做深 |

判断是否真正掌握的标准不是「看完」，而是：**能不看源码讲清楚一条请求怎么走，能独立加一个功能并验证它。**
