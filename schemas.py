from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Priority = Literal["low", "normal", "high"]


class TodoBase(BaseModel):
    title: str = Field(..., min_length=1, max_length=100, description="标题")
    description: str | None = Field(default=None, max_length=2000, description="描述")
    priority: Priority = Field(default="normal", description="优先级")
    due_date: date | None = Field(default=None, description="截止日期（YYYY-MM-DD，可选）")


class TodoCreate(TodoBase):
    """创建待办时的请求体"""


class TodoUpdate(BaseModel):
    """更新待办时的请求体，所有字段可选（部分更新）"""

    title: str | None = Field(default=None, min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=2000)
    priority: Priority | None = None
    completed: bool | None = None
    due_date: date | None = None


class TodoOut(TodoBase):
    """返回给前端的待办结构"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    completed: bool
    created_at: datetime
    updated_at: datetime


class TodoList(BaseModel):
    total: int
    items: list[TodoOut]


class Stats(BaseModel):
    total: int
    completed: int
    pending: int
    by_priority: dict[str, int]


class Summary(BaseModel):
    """待办概览：聚合统计，供仪表盘 / 课程演示使用。"""

    today_created: int = 0
    week_completed: int = 0
    overdue_pending: int = 0
    due_today: int = 0
    upcoming_week: int = 0


# ---------- 自然语言助手 ----------

ChatType = Literal["answer", "clarify", "confirm"]


class ChatRequest(BaseModel):
    """一句自然语言指令"""

    session_id: str = Field(..., min_length=1, max_length=64)
    message: str = Field(..., min_length=1, max_length=500)
    model: str | None = Field(default=None, max_length=128, description="可选，覆盖默认模型")


class ModelInfo(BaseModel):
    """一个可用的 LLM 模型"""

    name: str
    provider: str = ""
    type: str = ""
    size: str = ""
    default: bool = False


class ProviderInfo(BaseModel):
    """一个已配置的 provider 摘要（给前端状态徽章用）"""

    name: str
    type: str
    is_default: bool = False
    is_active: bool = True
    has_key: bool = True


class ModelList(BaseModel):
    active_provider: str
    default_model: str
    models: list[ModelInfo]
    providers: list[ProviderInfo] = []


class LLMProviderOut(BaseModel):
    id: int
    name: str
    type: str
    base_url: str
    default_model: str
    is_active: bool
    is_default: bool
    sort_order: int
    has_key: bool
    masked_key: str = ""


class LLMProviderCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=64)
    type: str = Field(..., pattern=r"^(ollama|ark|openai)$")
    base_url: str = Field(..., min_length=1, max_length=255)
    api_key: str | None = Field(default=None, max_length=500)
    default_model: str = Field(default="", max_length=128)
    is_active: bool = True
    is_default: bool = False
    sort_order: int = 0


class LLMProviderUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=64)
    type: str | None = Field(default=None, pattern=r"^(ollama|ark|openai)$")
    base_url: str | None = Field(default=None, min_length=1, max_length=255)
    api_key: str | None = Field(default=None, max_length=500)
    default_model: str | None = Field(default=None, max_length=128)
    is_active: bool | None = None
    is_default: bool | None = None
    sort_order: int | None = None


class PingResponse(BaseModel):
    ok: bool
    latency_ms: float = 0.0
    error: str | None = None


class ChatItem(BaseModel):
    """确认框里展示的一条数据"""

    id: int = 0
    title: str
    meta: str | None = None
    checked: bool = True


class ChatAction(BaseModel):
    """需要用户确认的动作（不包含内部执行参数）"""

    action_id: str
    kind: str
    title: str
    hint: str | None = None
    confirm_text: str = "确认"
    items: list[ChatItem] = Field(default_factory=list)


class ChatResponse(BaseModel):
    # answer=直接回答，clarify=需要追问，confirm=等待用户确认
    type: ChatType
    reply: str
    action: ChatAction | None = None
    log_id: int | None = None


class ChatConfirm(BaseModel):
    session_id: str
    action_id: str
    selected_ids: list[int] = Field(default_factory=list)


class ChatCancel(BaseModel):
    session_id: str
    action_id: str | None = None


class ChatRetry(BaseModel):
    """重新提交一条历史操作（复用已解析的动作）"""

    session_id: str = Field(..., min_length=1, max_length=64)


class LogStep(BaseModel):
    kind: str
    title: str
    detail: str


class ExecutionLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    session_id: str
    user_id: int | None = None
    user_message: str
    intent: str
    summary: str
    status: str
    steps: list[LogStep]
    has_action: bool = False
    created_at: datetime


class ExecutionLogList(BaseModel):
    total: int
    items: list[ExecutionLogOut]


class ConversationMessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    session_id: str
    role: str
    content: str
    model: str | None = None
    created_at: datetime


class ConversationList(BaseModel):
    total: int
    items: list[ConversationMessageOut]


class LlmInteractionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    session_id: str
    provider: str
    model: str
    prompt: str
    response_raw: str | None = None
    parsed: str | None = None
    latency_ms: int
    success: bool
    error: str | None = None
    created_at: datetime


class LlmInteractionList(BaseModel):
    total: int
    items: list[LlmInteractionOut]


class ImportError(BaseModel):
    row: int
    message: str


class ImportResult(BaseModel):
    created: int
    skipped: int
    errors: list[ImportError] = Field(default_factory=list)


# ---------- 认证 ----------


class LoginRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=64)
    password: str = Field(..., min_length=1, max_length=128)


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


class UserRegister(BaseModel):
    username: str = Field(..., min_length=3, max_length=64)
    password: str = Field(..., min_length=6, max_length=128)
    display_name: str | None = Field(default=None, max_length=64)
    email: str | None = Field(default=None, max_length=255)


class UserUpdateMe(BaseModel):
    display_name: str | None = Field(default=None, max_length=64)
    email: str | None = Field(default=None, max_length=255)
    old_password: str | None = Field(default=None, max_length=128)
    new_password: str | None = Field(default=None, min_length=6, max_length=128)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    display_name: str | None = None
    email: str | None = None
    is_active: bool = True
    is_superuser: bool = False
    roles: list[str] = Field(default_factory=list)
    permissions: list[str] = Field(default_factory=list)


# ---------- 管理员 ----------


class UserCreateByAdmin(BaseModel):
    username: str = Field(..., min_length=3, max_length=64)
    password: str = Field(..., min_length=6, max_length=128)
    display_name: str | None = Field(default=None, max_length=64)
    email: str | None = Field(default=None, max_length=255)
    is_active: bool = True
    is_superuser: bool = False
    roles: list[str] = Field(default_factory=list)


class UserUpdateByAdmin(BaseModel):
    display_name: str | None = Field(default=None, max_length=64)
    email: str | None = Field(default=None, max_length=255)
    is_active: bool | None = None
    is_superuser: bool | None = None
    new_password: str | None = Field(default=None, min_length=6, max_length=128)


class UserRoleAssign(BaseModel):
    """替换式分配：提交后用户只拥有 roles 里列出的角色。"""

    roles: list[str] = Field(default_factory=list)


class RoleCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=64)
    description: str | None = Field(default=None, max_length=255)
    permissions: list[str] = Field(default_factory=list)


class RolePermsUpdate(BaseModel):
    permissions: list[str] = Field(default_factory=list)


class RoleOut(BaseModel):
    id: int
    name: str
    description: str | None = None
    is_system: bool = False
    is_active: bool = True
    permissions: list[str] = Field(default_factory=list)


class PermissionOut(BaseModel):
    id: int
    name: str
    description: str | None = None
    is_system: bool = False
