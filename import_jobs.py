"""后台智能导入任务。

上传文件后立刻返回，由独立线程调用大模型解析，页面刷新 / 离开也不会中断；
同一用户同一时间只允许一个解析任务，可手动取消。
任务状态保存在进程内存中（重启服务后丢失），足够覆盖「刷新页面继续等待」的场景。
"""

from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass, field

# 运行中 / 已完成 / 已取消 / 失败
STATUS_RUNNING = "running"
STATUS_DONE = "done"
STATUS_CANCELLED = "cancelled"
STATUS_FAILED = "failed"


class BusyError(RuntimeError):
    """该用户已有文件正在解析。"""

    def __init__(self, filename: str):
        super().__init__(filename)
        self.filename = filename


@dataclass
class ImportJob:
    id: str
    user_id: int
    history_user_id: int | None
    session_id: str
    filename: str
    status: str = STATUS_RUNNING
    result: dict | None = None
    error: str | None = None
    started_at: float = field(default_factory=time.time)
    finished_at: float | None = None
    cancel_event: threading.Event = field(default_factory=threading.Event, repr=False)


_jobs: dict[int, ImportJob] = {}
_lock = threading.Lock()


def start_job(
    *,
    user_id: int,
    history_user_id: int | None,
    session_id: str,
    filename: str,
    text: str,
    model: str | None,
) -> ImportJob:
    """创建并启动后台解析任务；已有运行中的任务时抛 BusyError。"""
    with _lock:
        current = _jobs.get(user_id)
        if current is not None and current.status == STATUS_RUNNING:
            raise BusyError(current.filename)
        job = ImportJob(
            id=uuid.uuid4().hex[:12],
            user_id=user_id,
            history_user_id=history_user_id,
            session_id=session_id,
            filename=filename,
        )
        _jobs[user_id] = job

    threading.Thread(target=_run, args=(job, text, model), daemon=True).start()
    return job


def _run(job: ImportJob, text: str, model: str | None) -> None:
    from database import SessionLocal
    import assistant

    db = SessionLocal()
    try:
        result = assistant.import_from_text(
            db,
            job.session_id,
            job.filename,
            text,
            model=model,
            user_id=job.history_user_id,
            cancel_check=job.cancel_event.is_set,
        )
        with _lock:
            if job.cancel_event.is_set() or job.status == STATUS_CANCELLED:
                job.status = STATUS_CANCELLED
            else:
                job.status = STATUS_DONE
                job.result = result
    except Exception as exc:  # 后台任务不能把异常丢给请求线程
        with _lock:
            if job.cancel_event.is_set() or job.status == STATUS_CANCELLED:
                job.status = STATUS_CANCELLED
            else:
                job.status = STATUS_FAILED
                job.error = f"{type(exc).__name__}: {exc}"
    finally:
        job.finished_at = time.time()
        db.close()


def cancel_job(user_id: int) -> ImportJob | None:
    """取消该用户当前任务；运行中的任务立即标记为已取消（线程返回后丢弃结果）。"""
    with _lock:
        job = _jobs.get(user_id)
        if job is None:
            return None
        if job.status == STATUS_RUNNING:
            job.cancel_event.set()
            job.status = STATUS_CANCELLED
            job.finished_at = time.time()
        return job


def get_job(user_id: int) -> ImportJob | None:
    with _lock:
        return _jobs.get(user_id)


def snapshot(job: ImportJob) -> dict:
    return {
        "job_id": job.id,
        "session_id": job.session_id,
        "filename": job.filename,
        "status": job.status,
        "result": job.result if job.status == STATUS_DONE else None,
        "error": job.error,
        "started_at": job.started_at,
        "finished_at": job.finished_at,
    }
