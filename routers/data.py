"""数据导入导出：CSV 导出、模板下载、CSV 导入、大模型智能导入。"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

import auth
import crud
import data_io
import import_jobs
import models
from database import get_db
from schemas import ImportResult, TodoCreate

router = APIRouter(prefix="/api/data", tags=["数据导入导出"])


def _scope_filter(user: models.User):
    """普通用户只导出 / 导入自己的数据；超管看全部。"""
    if user.is_superuser:
        return None
    return lambda stmt: stmt.where(models.Todo.user_id == user.id)


@router.get(
    "/export",
    summary="导出当前用户的待办为 CSV",
    dependencies=[Depends(auth.require_permission("todo:read"))],
)
def export_todos(
    db: Session = Depends(get_db),
    user: models.User = Depends(auth.get_current_user),
):
    stmt = select(models.Todo)
    flt = _scope_filter(user)
    if flt is not None:
        stmt = flt(stmt)
    todos = list(db.scalars(stmt.order_by(models.Todo.id)))
    csv_text = data_io.todos_to_csv(todos)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"todos_{user.username}_{stamp}.csv"
    return Response(
        content="\ufeff" + csv_text,  # BOM 让 Excel 正确识别 UTF-8
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get(
    "/import/template",
    summary="下载 CSV 导入模板（标注必填 / 选填列）",
    dependencies=[Depends(auth.require_permission("todo:create"))],
)
def import_template():
    return Response(
        content="\ufeff" + data_io.template_csv(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="todo_import_template.csv"'},
    )


@router.post(
    "/import",
    response_model=ImportResult,
    summary="按 CSV 模板导入待办（校验必填列与取值）",
    dependencies=[Depends(auth.require_permission("todo:create"))],
)
def import_csv(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: models.User = Depends(auth.get_current_user),
):
    name = file.filename or "import.csv"
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext not in {"csv", "txt", "md"}:
        raise HTTPException(status_code=400, detail="模板导入仅支持 .csv / .txt / .md 文件")
    try:
        text = data_io.read_upload_text(file.file, name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    valid, errors = data_io.parse_todos_csv(text)
    created = 0
    skipped = 0
    for row in valid:
        try:
            crud.create_todo(
                db,
                TodoCreate(
                    title=row["title"],
                    description=row["description"],
                    priority=row["priority"],
                ),
                user_id=None if user.is_superuser else user.id,
            )
            created += 1
        except Exception as exc:  # 单条失败不阻断其它行
            errors.append({"row": 0, "message": f"「{row['title']}」写入失败：{exc}"})
            skipped += 1
    return {"created": created, "skipped": skipped, "errors": errors}


@router.post(
    "/import-file",
    summary="上传文件交给大模型解析待办（后台任务，立即返回）",
    dependencies=[Depends(auth.require_permission("chat:use"))],
)
def import_file(
    file: UploadFile = File(...),
    session_id: str = Form(..., min_length=1, max_length=64),
    model: str | None = Form(None, max_length=128),
    db: Session = Depends(get_db),
    user: models.User = Depends(auth.get_current_user),
):
    if not user.is_superuser and not auth.user_has_permission(db, user, "todo:create"):
        raise HTTPException(status_code=403, detail="没有新增待办的权限")
    try:
        text = data_io.read_upload_text(file.file, file.filename or "upload")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    try:
        job = import_jobs.start_job(
            user_id=user.id,
            # 与 /api/chat/confirm 的会话键保持一致：超级管理员在确认接口里传 None（键为 0:xxx）
            history_user_id=None if user.is_superuser else user.id,
            session_id=session_id,
            filename=file.filename or "未命名文件",
            text=text,
            model=model,
        )
    except import_jobs.BusyError as exc:
        raise HTTPException(
            status_code=409,
            detail=f"文件「{exc.filename}」正在解析中，请等待完成或先取消",
        ) from exc
    return import_jobs.snapshot(job)


@router.get("/import-file/status", summary="查询当前用户的文件解析任务状态")
def import_file_status(
    user: models.User = Depends(auth.get_current_user),
):
    job = import_jobs.get_job(user.id)
    if job is None:
        return {"job_id": None, "status": "idle"}
    return import_jobs.snapshot(job)


@router.post("/import-file/cancel", summary="取消当前用户的文件解析任务")
def import_file_cancel(
    user: models.User = Depends(auth.get_current_user),
):
    job = import_jobs.cancel_job(user.id)
    if job is None:
        return {"job_id": None, "status": "idle"}
    return import_jobs.snapshot(job)
