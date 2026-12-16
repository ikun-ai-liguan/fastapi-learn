# FastAPI 待办事项 + 自然语言助手

一个用于练习 FastAPI 的完整小项目：SQLite 数据库、待办增删改查接口、原生 HTML/JS 页面，以及一个能理解自然语言的待办助手。

助手支持用一句话完成查询、推荐、新增、修改、删除、标记完成等操作；涉及数据修改的动作都会先弹窗确认，全部执行过程可在页面的「历史操作」里展开查看。

想系统学习这个项目，请看 [LEARNING.md](LEARNING.md)。

## 功能

### 待办管理

- 增、删、改、查，分页展示
- 按完成状态、优先级过滤，按标题/描述搜索
- 支持**截止日期 `due_date`**，列表标出「截止 / 已逾期」，支持 `overdue=true` 只看逾期未完成
- 一键切换完成状态、批量清除已完成
- 统计信息（总数 / 未完成 / 已完成 / 按优先级分布）
- 概览聚合接口 `GET /api/todos/summary`（今日新增 / 本周完成 / 逾期未完成 / 今日到期 / 未来 7 天到期）
- 原生管理页面，无需前端构建工具
- 首次启动自动建表并写入示例数据；老库启动时自动补齐新增列（`ensure_schema`）

### 自然语言助手

- 首页只有一个输入框，一次发起一个任务，不做连续聊天
- 支持任意待办相关表达，例如：
  - `现在应该做什么？`
  - `帮我记两件事：写周报、开产品评审会`
  - `把写周报改成写月报，优先级调高`
  - `删除 10 天前完成的事项`
  - `把「整理需求」标记为完成`
  - `把写周报延后 3 天`
  - `把写周报推迟两天`
  - `列出未完成的高优先级待办`
  - `我手头还有多少事？`
- 与待办无关的输入会被识别并礼貌拒绝，不会强行解析成待办操作
- 信息不足时弹窗追问（例如「开会」会追问开什么会），补充后继续解析
- 所有修改类操作（新增、修改、删除、切换完成）先返回预览，确认后才写库；可以只勾选其中一部分，点取消不会改数据
- 每个任务的解析方式、SQL、执行结果都会写入执行记录，可展开查看

## 技术栈

| 组件 | 版本 | 用途 |
| --- | --- | --- |
| FastAPI | 0.162.0 | Web 框架、依赖注入、自动生成 OpenAPI 文档 |
| SQLAlchemy | 2.1.8 | ORM，操作 SQLite |
| SQLite | 内置 | 单文件数据库 `app.db` |
| Pydantic | FastAPI 依赖 | 请求/响应校验 |
| Jinja2 | 3.1.6 | 渲染首页模板 |
| Uvicorn | 0.54.0 | ASGI 服务器 |
| OpenAI SDK | >= 1.0 | 以 OpenAI 兼容协议调用火山方舟大模型 |

## 环境要求

- Python 3.10+（当前在 3.14.6 上验证通过）
- 命令示例使用 Windows PowerShell，其他系统把激活命令换成 `source .../activate` 即可

## 快速开始

```powershell
# 1. 激活虚拟环境（没有就新建：python -m venv venv）
.\venv\Scripts\Activate.ps1

# 2. 安装依赖
pip install -r requirements.txt

# 3. 配置模型（可选，但推荐；已有 .env 可跳过这一行）
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
# 编辑 .env，填入 ARK_API_KEY

# 4. 启动（默认监听 PORT 环境变量，未设置时为 8000；改代码自动重启用 RELOAD=1 python main.py）
python main.py
```


# 复制为 .env 后填入真实值（.env 不会被提交到 Git）
ARK_API_KEY=
ARK_BASE_URL=https://ark.cn-beijing.volces.com/api/v3
ARK_MODEL=doubao-seed-2-1-lite-260915


说明：

.env 本来就不该由代码编辑产生，而是启动时生成；现在文件已经有了。
当前 ARK_API_KEY 为空。下次运行 start.bat 时，脚本会提示你输入一次，然后自动写回 .env，之后再启动就不会重复问了。
也可以现在就打开 .env 把 ARK_API_KEY= 后面填上真实值。
.env 已在 .gitignore 中，不会被提交到 Git。

打开：

- 页面：http://localhost:8000/
- 接口文档（Swagger）：http://localhost:8000/docs
- 接口文档（ReDoc）：http://localhost:8000/redoc

也可以不用 `main.py`：

```powershell
uvicorn main:app --reload --host 0.0.0.0 --port 8000
```

## 运行自动化测试

```powershell
# 安装测试依赖（pytest + httpx）
pip install -r requirements-dev.txt

# 运行全部用例（使用临时数据库，不会污染 app.db）
python -m pytest
```

当前共 29 个用例，覆盖待办 CRUD、422 校验、404、分页/搜索、截止日期与排序、概览统计、助手规则解析、追问、确认/取消、延后意图、大模型异常回退、自定义认证头，以及 CSV 导出/模板/导入与助手附件解析（管理员 / 普通用户 / 本地规则兜底 / 大模型优先）。

## Docker Compose 一键启动

```bash
docker compose up --build -d
# 打开 http://localhost:8000/
```

- 默认使用 SQLite，数据文件挂在命名卷 `app_data:/data/app.db`
- 可通过环境变量传入 `ARK_API_KEY`、`JWT_SECRET` 等，不填 Key 时助手自动走本地规则
- 容器内访问宿主机 Ollama 使用 `OLLAMA_BASE_URL=http://host.docker.internal:11434/v1`（compose 已配置）

## 部署到 Ubuntu（自动拉取 + 重启）

### 1. 启动

```bash
git clone <仓库地址> pro-intern-demo
cd pro-intern-demo
./app.sh start
```

`app.sh` 提供常用运维命令：

```bash
./app.sh start      # 后台启动（内部 nohup，自动拉起守护循环）
./app.sh stop       # 优雅停止（SIGTERM 等待，超时 SIGKILL）
./app.sh restart    # 重启
./app.sh status     # 守护进程 / 监听端口 / 健康检查
./app.sh logs -f    # 实时日志（app.log）
```

守护循环负责：

- 首次运行自动创建 `venv` 并安装 `requirements.txt`
- `requirements.txt` 有变化时自动重新安装依赖（按文件哈希判断）
- uvicorn 进程退出后 2 秒自动拉起（Webhook 更新代码后靠这个循环完成重启）

换端口：`PORT=8080 ./app.sh restart`。`./start.sh` 仍保留，等价于 `./app.sh start`。

> 服务器防火墙（ufw）需要放行端口，例如 `ufw allow 8000/tcp`。

### 2. 配置 Webhook

在代码平台（AtomGit / GitCode / Gitee 等）后台新建 Webhook：

- URL：直接访问应用端口时写 `http://<服务器IP>:8000/git`；有 nginx 代理到 80 时写 `http://<服务器IP>/git`
- 事件：勾选「推送事件」和「Pull Request 事件」
- Secret（可选）：与 `.env` 里的 `WEBHOOK_SECRET` 保持一致

nginx 反向代理示例：

```nginx
location /git {
    proxy_pass http://127.0.0.1:8000/git;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
}
```

推送或 PR 合并后，服务会在后台执行：

1. `git fetch origin`
2. `git merge --ff-only origin/<DEPLOY_BRANCH>`
3. 代码有更新时发送 `SIGTERM` 结束当前进程，由 `app.sh` 的守护循环拉起新进程（重启时会自动同步依赖）

配置项：

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `WEBHOOK_SECRET` | 空 | 校验令牌，为空不校验；支持 `X-Gitlab-Token`、`X-Gitee-Token` 等请求头或 `?token=` 参数 |
| `DEPLOY_BRANCH` | `main` | 只处理该分支的推送和 PR 合入 |

注意事项：

- 服务器需要能免密拉取仓库：HTTPS 用带 token 的地址，或者配置 SSH key
- 服务器上的仓库不要有手工改动，否则 `merge --ff-only` 会失败（原因会打印到日志）
- 手动 `git pull` 后想重启：`./app.sh restart`

## 配置说明

模型配置有两处来源，优先级从高到低：

1. 系统环境变量
2. 项目根目录 `.env`

`.env` 已被 `.gitignore` 忽略，不会提交到 Git；仓库里只保留 `.env.example`。

| 变量 | 必填 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `ARK_API_KEY` | 否 | 空 | 火山方舟 API Key；为空时助手回退到本地规则解析 |
| `ARK_BASE_URL` | 否 | `https://ark.cn-beijing.volces.com/api/v3` | OpenAI 兼容接口地址 |
| `ARK_MODEL` | 否 | `doubao-seed-2-1-lite-260915` | 模型名称 |

配置后需要重启服务才会生效。

## 目录结构

```
pro-intern-demo/
├── main.py              # 应用入口：lifespan 建表/写入示例数据、挂载静态资源、注册路由
├── database.py          # 引擎、Session、Base、get_db 依赖
├── models.py            # ORM 模型：Todo、ExecutionLog
├── schemas.py           # Pydantic 请求/响应模型
├── crud.py              # 数据库操作：分页、过滤、搜索、统计、批量删除
├── seed.py              # 空库时写入示例数据
├── assistant.py         # 自然语言助手：解析、追问、确认、执行、记录
├── llm.py               # 大模型调用与 .env 加载；失败时返回 None 由规则兜底
├── sql_trace.py         # 监听 SQLAlchemy 执行事件，收集真实 SQL
├── routers/
│   ├── todos.py         # /api/todos 路由（含 /summary、overdue 过滤）
│   └── chat.py          # /api/chat 路由
├── tests/
│   ├── conftest.py      # 临时数据库、管理员登录、用例间清理
│   ├── test_todos.py    # CRUD / 校验 / 分页 / 截止日期 / 概览
│   └── test_assistant.py# 助手规则解析 / 追问 / 确认取消 / 延后 / 模型回退
├── templates/
│   └── index.html       # 首页模板
├── static/
│   ├── style.css        # 页面样式
│   ├── app.js           # 待办 CRUD + 助手单任务交互 + 弹窗 + 执行记录
│   └── favicon.svg      # 站点图标
├── Dockerfile           # 容器镜像
├── docker-compose.yml   # 一键启动 + SQLite 数据卷
├── pytest.ini           # pytest 配置
├── requirements-dev.txt # 测试依赖
├── .env.example         # 环境变量示例（可提交）
├── .env                 # 本地密钥（已被 git 忽略）
├── requirements.txt
└── app.db               # 运行后自动生成，已被 git 忽略
```

## 接口一览

### 待办

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/` | 待办管理页面 |
| GET | `/health` | 健康检查 |
| GET | `/api/hello` | 示例接口，返回 `Hello Shanghai` |
| GET | `/api/todos` | 分页查询，支持 `page` `size` `completed` `priority` `q` `overdue` |
| GET | `/api/todos/stats` | 统计信息 |
| GET | `/api/todos/summary` | 概览：今日新增 / 本周完成 / 逾期未完成 / 今日到期 / 未来 7 天到期 |
| GET | `/api/todos/{todo_id}` | 查询单条，不存在返回 404 |
| POST | `/api/todos` | 创建，成功返回 201 |
| PUT | `/api/todos/{todo_id}` | 更新，只改传入的字段 |
| PATCH | `/api/todos/{todo_id}/toggle` | 切换完成状态 |
| DELETE | `/api/todos/{todo_id}` | 删除，返回 204 |
| DELETE | `/api/todos/completed` | 批量清除已完成 |

### 自然语言助手

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/chat` | 发起一个任务 |
| POST | `/api/chat/confirm` | 确认并执行待确认动作 |
| POST | `/api/chat/cancel` | 取消待确认动作或追问 |
| GET | `/api/chat/logs` | 执行记录列表，支持 `session_id` `limit` |

`/api/chat` 的响应有三种 `type`：

- `answer`：直接回答，读 `reply`
- `clarify`：需要补充信息，读 `reply` 里的追问
- `confirm`：需要确认，读 `action`，前端据此渲染弹窗

确认示例：

```json
{
  "type": "confirm",
  "reply": "找到 3 条一个月前完成的待办，请勾选要删除的。",
  "action": {
    "action_id": "b1c2...",
    "kind": "delete_old_completed",
    "title": "删除 3 条一个月前完成的待办",
    "confirm_text": "确认删除",
    "items": [
      {"id": 5, "title": "整理旧需求", "meta": "完成于 2026-09-01", "checked": true}
    ]
  },
  "log_id": 12
}
```

确认时把选中条目的 `id` 传回：

```powershell
Invoke-RestMethod -Uri http://localhost:8000/api/chat/confirm -Method Post `
  -ContentType "application/json" `
  -Body '{"session_id":"demo","action_id":"b1c2...","selected_ids":[5]}'
```

### 请求示例

创建待办：

```powershell
Invoke-RestMethod -Uri http://localhost:8000/api/todos -Method Post `
  -ContentType "application/json" `
  -Body '{"title":"写 README","priority":"high"}'
```

带条件查询：

```powershell
Invoke-RestMethod "http://localhost:8000/api/todos?page=1&size=10&completed=false&q=README"
```

字段说明：

- `priority`：只能是 `low` / `normal` / `high`
- `title`：1–100 个字符，必填
- `description`：最多 2000 个字符，可选
- `due_date`：截止日期，`YYYY-MM-DD`，可选；更新时传 `null` 可清空
- `completed`：布尔值，默认 `false`

`GET /api/todos/summary` 返回示例：

```json
{
  "today_created": 2,
  "week_completed": 1,
  "overdue_pending": 1,
  "due_today": 0,
  "upcoming_week": 3
}
```

口径说明：`created_at` / `updated_at` 由 SQLite `CURRENT_TIMESTAMP` 写入（UTC 无时区），
因此「今天 / 本周」的本地自然日边界会先换算成 UTC 再比较；`due_date` 是纯日期，按本地日期比较。
逾期 = 未完成且 `due_date < 今天`。

## 助手工作流程

```
用户输入一句话
   │
   ▼
POST /api/chat
   │
   ├─ 读取待办快照（编号、标题、状态、优先级、时间）
   ├─ 大模型解析意图（未配置 Key 或调用失败时走本地规则）
   │
   ├─ 只读意图（推荐 / 统计 / 搜索 / 回答）──► 直接返回 answer
   ├─ 信息不足 ─────────────────────────────► 返回 clarify，弹窗追问
   └─ 修改意图 ─────────────────────────────► 返回 confirm，只生成预览
                                                │
                             用户在弹窗勾选并确认
                                                ▼
                                   POST /api/chat/confirm
                                                │
                                   _execute 真正写库并记录 SQL
```

支持的动作类型：

| intent | 说明 | 是否需要确认 |
| --- | --- | --- |
| `recommend` | 根据未完成待办推荐先做什么 | 否 |
| `stats` | 数量与优先级分布 | 否 |
| `search` | 按关键字/状态/优先级查询 | 否 |
| `answer` | 基于待办数据自由回答 | 否 |
| `irrelevant` | 与待办无关的输入 | 否 |
| `create_todo` | 新增一条或多条 | 是 |
| `update_todo` | 修改标题、描述、优先级、截止日期 | 是 |
| `postpone_todo` | 把选中的待办截止日期延后 N 天（未设置则从今天起算） | 是 |
| `delete_old_completed` | 删除 N 天前完成的待办 | 是 |
| `clear_completed` | 清除全部已完成 | 是 |
| `delete_todo` | 删除指定或符合条件的待办 | 是 |
| `toggle_todo` | 标记完成 / 未完成 | 是 |

助手状态与待确认动作保存在进程内存中：

- 状态：`idle` / `clarify` / `confirm`
- 超过 15 分钟未处理自动作废
- 服务重启后待确认动作失效，需要重新发起

## 数据库

- 使用 SQLite，文件为项目根目录下的 `app.db`（可通过 `DATABASE_URL` 覆盖，测试和 Docker 都依赖它）
- 启动时由 `Base.metadata.create_all()` 自动建表，无需迁移脚本
- `ensure_schema()` 轻量迁移：老库启动时自动补 `user_id` / `action_json` / `due_date` 列与索引，已有数据不丢
- `seed.py` 检测到待办表为空时写入 4 条示例数据
- 想重置数据：停掉服务 → 删除 `app.db` → 重新启动

两张表：

- `todos`：待办事项
- `execution_logs`：助手执行记录，`steps` 以 JSON 保存步骤列表

执行记录的步骤类型：

| kind | 含义 |
| --- | --- |
| `api` | 请求进入的接口 |
| `llm` | 大模型解析结果 |
| `parse` | 本地规则解析结果 |
| `sql` | 真实执行的 SQL 与参数 |
| `logic` | 业务判断、匹配条件、执行方式 |
| `confirm` | 用户确认 |
| `cancel` | 用户取消或超时作废 |

SQL 收集通过监听 SQLAlchemy 的 `before_cursor_execute` 事件实现，并用 `threading.local` 按线程隔离，避免并发请求互相串数据。

## 常见问题

**启动时报 `address already in use`，页面打不开**

8000 端口被旧的 Python 进程占用。先结束占用进程再启动：

```powershell
Get-NetTCPConnection -LocalPort 8000 -State Listen | Select-Object OwningProcess
Stop-Process -Id <上面的 PID> -Force
python main.py
```

**助手回复很慢**

大模型单次响应通常需要 10–30 秒，等待期间输入框会禁用，这是正常现象。代码里设置了 60 秒超时，并优先使用响应更快的 Responses 接口。

**助手总是回「我暂时处理不了」**

检查 `.env` 里的 `ARK_API_KEY` 是否为空或失效；没有 Key 时会回退到本地规则，只能识别常见句式。填好后重启服务。

**修改了 `.env` 但不生效**

`.env` 只在进程启动时读取，需要重启服务。

**执行记录里没有 SQL**

只读统计类操作可能没有写 SQL；另外 SQL 最多展开 12 条、单条截断 900 字符。

## 在线演示

已部署到公网，可直接访问：

- 地址：https://todo-assistant-37834.app.workbuddy.host/?sharecode=J4A4OEPKO6
- 演示账号：`admin` / `admin123`（管理员，可见系统管理与全部待办）

> 托管平台会改写 `Authorization` 请求头，前端同时发送 `X-Auth-Token` 自定义头，后端优先读取该头，本地与线上均可用。

## 课程任务完成对照

| 课程任务 | 状态 | 实现位置 / 证据 |
| --- | --- | --- |
| 1119 升级系统：从环境变量读取 API KEY、接入对话请求 | 已完成 | `llm.py` 多 Provider、`SYSTEM_PROMPT`；`.env` 中 `ARK_API_KEY`；`llm_config.py` 用 Fernet 加密存储 Key |
| 1126 接入本地 Ollama、支持多模型切换 | 已完成 | `llm.py` 的 `_ollama_chat` / `_ollama_list_models`；`llm_config.py` 支持 `ollama` / `ark` / `openai` 三类 Provider，管理页可切换默认模型 |
| 1126 加入 RBAC：注册登录、管理员配置角色权限 | 已完成 | `auth.py`（JWT + bcrypt）+ `models.py` 的 User/Role/Permission/UserRole/RolePermission 五表 + `require_permission` 数据隔离；`routers/auth.py`、`routers/admin.py` |
| 1203 待办导入导出 | 已完成 | `routers/data.py`：`GET /api/data/export` 导出 CSV、`GET /api/data/import/template` 模板、`POST /api/data/import` CSV 导入、`POST /api/data/import-file` 智能导入；前端按钮「导出 CSV / 下载导入模板 / 导入 CSV / 智能导入」 |
| 1203 助手对话框加附件操作 | 已完成 | 助手输入区「📎 上传文件，让 AI 自动提取待办」（`.txt/.md/.csv/.json/.pdf`），解析后进入确认弹窗再批量创建；未配置模型或调用失败时，`.txt/.md` 自动降级为本地按行规则提取，保证附件功能可用 |
| 1210 公网部署（笔记中的 5 种方案任选） | 已完成 | 托管平台部署，线上地址见「在线演示」；另附 `Dockerfile`、`docker-compose.yml`、`app.sh`（WSL / 云服务器可用） |
| 期末增强（额外） | 已完成 | 截止日期 `due_date` 全链路、轻量迁移、概览统计 `/api/todos/summary`、逾期筛选、助手 `postpone_todo` 延后意图、访问日志中间件、23 条 pytest 用例 |

## 进一步学习

- 项目源码学习路线、核心机制拆解、动手实验与扩展方向：[LEARNING.md](LEARNING.md)
- FastAPI 官方文档：https://fastapi.tiangolo.com/
- SQLAlchemy 2.0 文档：https://docs.sqlalchemy.org/en/20/
- Pydantic 文档：https://docs.pydantic.dev/
