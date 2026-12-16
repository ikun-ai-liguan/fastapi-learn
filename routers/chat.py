from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

import assistant
import auth
import chat_jobs
import llm
import models
from database import get_db
from schemas import (
    ChatCancel,
    ChatConfirm,
    ChatRequest,
    ChatResponse,
    ChatRetry,
    ConversationList,
    ExecutionLogList,
    LlmInteractionList,
    ModelList,
    PingResponse,
)

router = APIRouter(prefix="/api/chat", tags=["自然语言助手"])

ChatUse = Depends(auth.require_permission("chat:use"))


@router.get("/models", response_model=ModelList, summary="列出可用的 LLM 模型（来自管理员配置的 provider）")
def list_models(db: Session = Depends(get_db)):
    return {
        "active_provider": llm.current_provider(db),
        "default_model": llm.default_selection(db),
        "models": llm.list_models(db),
        "providers": llm.providers_summary(db),
    }


@router.get(
    "/ping",
    response_model=PingResponse,
    summary="轻量连通性测试（3 秒超时）",
)
def ping(
    provider: str = Query(..., description="provider 的显示名"),
    db: Session = Depends(get_db),
):
    return llm.ping_provider(db, provider)


@router.post(
    "",
    response_model=ChatResponse,
    summary="自然语言对话：查询直接回答，修改返回待确认动作",
    dependencies=[ChatUse],
)
def chat(
    payload: ChatRequest,
    db: Session = Depends(get_db),
    user: models.User = Depends(auth.get_current_user),
):
    return assistant.handle_message(
        db,
        payload.session_id,
        payload.message,
        model_override=payload.model,
        user_id=None if user.is_superuser else user.id,
    )


@router.post(
    "/job",
    summary="后台处理一条消息（立即返回，刷新页面后仍可继续）",
    dependencies=[ChatUse],
)
def chat_job(
    payload: ChatRequest,
    user: models.User = Depends(auth.get_current_user),
):
    try:
        job = chat_jobs.start_job(
            user_id=user.id,
            history_user_id=None if user.is_superuser else user.id,
            session_id=payload.session_id,
            message=payload.message,
            model=payload.model,
        )
    except chat_jobs.BusyError:
        raise HTTPException(status_code=409, detail="上一条消息还在处理中，请稍候或点取消") from None
    return chat_jobs.snapshot(job)


@router.get("/job/status", summary="查询当前用户的消息处理状态")
def chat_job_status(
    user: models.User = Depends(auth.get_current_user),
):
    job = chat_jobs.get_job(user.id)
    if job is None:
        return {"job_id": None, "status": "idle"}
    return chat_jobs.snapshot(job)


@router.post("/job/cancel", summary="取消当前用户正在处理的消息")
def chat_job_cancel(
    user: models.User = Depends(auth.get_current_user),
):
    job = chat_jobs.cancel_job(user.id)
    if job is None:
        return {"job_id": None, "status": "idle"}
    return chat_jobs.snapshot(job)


@router.post(
    "/confirm",
    response_model=ChatResponse,
    summary="确认并执行待确认动作",
    dependencies=[ChatUse],
)
def confirm(
    payload: ChatConfirm,
    db: Session = Depends(get_db),
    user: models.User = Depends(auth.get_current_user),
):
    return assistant.confirm_action(
        db,
        payload.session_id,
        payload.action_id,
        payload.selected_ids,
        user_id=None if user.is_superuser else user.id,
    )


@router.post(
    "/cancel",
    response_model=ChatResponse,
    summary="取消待确认动作",
    dependencies=[ChatUse],
)
def cancel(
    payload: ChatCancel,
    db: Session = Depends(get_db),
    user: models.User = Depends(auth.get_current_user),
):
    return assistant.cancel_action(
        db,
        payload.session_id,
        payload.action_id,
        user_id=None if user.is_superuser else user.id,
    )


def _filter_uid(user: models.User) -> int | None:
    """超管看全部，普通用户只看自己的。"""
    return None if user.is_superuser else user.id


@router.get(
    "/logs",
    response_model=ExecutionLogList,
    summary="执行记录列表（按当前用户隔离，超管看全部）",
    dependencies=[ChatUse],
)
def logs(
    session_id: str | None = Query(None, max_length=64, description="按会话过滤"),
    limit: int = Query(30, ge=1, le=100, description="最多返回条数"),
    db: Session = Depends(get_db),
    user: models.User = Depends(auth.get_current_user),
):
    total, items = assistant.list_logs(
        db, session_id=session_id, limit=limit, user_id=_filter_uid(user)
    )
    for item in items:
        item.has_action = bool(item.action_json)
    return {"total": total, "items": items}


@router.post(
    "/retry-log/{log_id}",
    response_model=ChatResponse,
    summary="重新提交历史操作：复用已解析动作，只重做确认与执行",
    dependencies=[ChatUse],
)
def retry_log(
    log_id: int,
    payload: ChatRetry,
    db: Session = Depends(get_db),
    user: models.User = Depends(auth.get_current_user),
):
    return assistant.retry_action(
        db,
        log_id,
        payload.session_id,
        user_id=None if user.is_superuser else user.id,
        is_superuser=user.is_superuser,
    )


@router.get(
    "/conversations",
    response_model=ConversationList,
    summary="对话历史：用户输入与助手最终回复（按当前用户隔离）",
    dependencies=[ChatUse],
)
def conversations(
    session_id: str | None = Query(None, max_length=64, description="按会话过滤"),
    limit: int = Query(50, ge=1, le=200, description="最多返回条数"),
    db: Session = Depends(get_db),
    user: models.User = Depends(auth.get_current_user),
):
    total, items = assistant.list_conversations(
        db, session_id=session_id, limit=limit, user_id=_filter_uid(user)
    )
    return {"total": total, "items": items}


@router.get(
    "/llm-interactions",
    response_model=LlmInteractionList,
    summary="大模型交互历史：每轮 prompt 与原始回复（按当前用户隔离）",
    dependencies=[ChatUse],
)
def llm_interactions(
    session_id: str | None = Query(None, max_length=64, description="按会话过滤"),
    limit: int = Query(50, ge=1, le=200, description="最多返回条数"),
    db: Session = Depends(get_db),
    user: models.User = Depends(auth.get_current_user),
):
    total, items = assistant.list_llm_interactions(
        db, session_id=session_id, limit=limit, user_id=_filter_uid(user)
    )
    return {"total": total, "items": items}
