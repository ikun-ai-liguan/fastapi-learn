"""聊天后台任务。

发送消息后立即返回，由独立线程调用大模型处理；页面刷新 / 离开不会中断，
重新打开页面会恢复「处理中」状态，完成后补上回复或确认框。
同一用户同一时间只允许一条消息在处理中，可手动取消。
"""

from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass, field

STATUS_RUNNING = "running"
STATUS_DONE = "done"
STATUS_CANCELLED = "cancelled"
STATUS_FAILED = "failed"


class BusyError(RuntimeError):
    """上一条消息还在处理中。"""


@dataclass
class ChatJob:
    id: str
    user_id: int
    history_user_id: int | None
    session_id: str
    message: str
    status: str = STATUS_RUNNING
    result: dict | None = None
    error: str | None = None
    started_at: float = field(default_factory=time.time)
    finished_at: float | None = None
    cancel_event: threading.Event = field(default_factory=threading.Event, repr=False)


_jobs: dict[int, ChatJob] = {}
_lock = threading.Lock()


def start_job(
    *,
    user_id: int,
    history_user_id: int | None,
    session_id: str,
    message: str,
    model: str | None,
) -> ChatJob:
    with _lock:
        current = _jobs.get(user_id)
        if current is not None and current.status == STATUS_RUNNING:
            raise BusyError(current.message[:30])
        job = ChatJob(
            id=uuid.uuid4().hex[:12],
            user_id=user_id,
            history_user_id=history_user_id,
            session_id=session_id,
            message=message,
        )
        _jobs[user_id] = job

    threading.Thread(target=_run, args=(job, model), daemon=True).start()
    return job


def _run(job: ChatJob, model: str | None) -> None:
    from database import SessionLocal
    import assistant

    db = SessionLocal()
    try:
        result = assistant.handle_message(
            db,
            job.session_id,
            job.message,
            model_override=model,
            user_id=job.history_user_id,
        )
        with _lock:
            cancelled = job.cancel_event.is_set() or job.status == STATUS_CANCELLED
            if not cancelled:
                job.status = STATUS_DONE
                job.result = result
        if cancelled:
            # 仍是最新任务时才清理，避免误伤用户取消后新发起的对话状态
            with _lock:
                is_current = _jobs.get(job.user_id) is job
            if is_current:
                try:
                    assistant.cancel_action(
                        db, job.session_id, None, user_id=job.history_user_id
                    )
                except Exception:
                    pass
    except Exception as exc:  # 后台任务不把异常抛给请求线程
        with _lock:
            if job.cancel_event.is_set() or job.status == STATUS_CANCELLED:
                job.status = STATUS_CANCELLED
            else:
                job.status = STATUS_FAILED
                job.error = f"{type(exc).__name__}: {exc}"
    finally:
        job.finished_at = time.time()
        db.close()


def cancel_job(user_id: int) -> ChatJob | None:
    with _lock:
        job = _jobs.get(user_id)
        if job is None:
            return None
        if job.status == STATUS_RUNNING:
            job.cancel_event.set()
            job.status = STATUS_CANCELLED
            job.finished_at = time.time()
        return job


def get_job(user_id: int) -> ChatJob | None:
    with _lock:
        return _jobs.get(user_id)


def snapshot(job: ChatJob) -> dict:
    return {
        "job_id": job.id,
        "session_id": job.session_id,
        "status": job.status,
        "result": job.result if job.status == STATUS_DONE else None,
        "error": job.error,
        "started_at": job.started_at,
        "finished_at": job.finished_at,
    }
