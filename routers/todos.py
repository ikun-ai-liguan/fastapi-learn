from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

import auth
import crud
import models
from database import get_db
from schemas import (
    Priority,
    Stats,
    Summary,
    TodoCreate,
    TodoList,
    TodoOut,
    TodoUpdate,
)

router = APIRouter(prefix="/api/todos", tags=["待办事项"])


def _own_todos_filter(db: Session, user: models.User):
    """返回一个 crud 层的过滤 callable：普通用户只能看到自己的待办；
    admin 能看到所有人。不再把 user_id IS NULL 的数据共享给所有人。"""

    def apply(query):
        if user.is_superuser:
            return query  # admin 看全部
        return query.where(models.Todo.user_id == user.id)

    return apply


@router.get("", response_model=TodoList, summary="分页查询待办", dependencies=[Depends(auth.require_permission("todo:read"))])
def read_todos(
    page: int = Query(1, ge=1, description="页码，从 1 开始"),
    size: int = Query(10, ge=1, le=100, description="每页数量"),
    completed: bool | None = Query(None, description="是否完成，不传表示全部"),
    priority: Priority | None = Query(None, description="按优先级过滤"),
    q: str | None = Query(None, max_length=50, description="标题/描述关键字"),
    overdue: bool | None = Query(None, description="为 true 时只返回已逾期且未完成的待办"),
    db: Session = Depends(get_db),
    user: models.User = Depends(auth.get_current_user),
):
    total, items = crud.list_todos(
        db,
        page=page,
        size=size,
        completed=completed,
        priority=priority,
        q=q,
        overdue=overdue,
        extra_filter=_own_todos_filter(db, user),
    )
    return {"total": total, "items": items}


@router.get("/stats", response_model=Stats, summary="统计信息", dependencies=[Depends(auth.require_permission("todo:read"))])
def read_stats(
    db: Session = Depends(get_db),
    user: models.User = Depends(auth.get_current_user),
):
    return crud.get_stats(db, extra_filter=_own_todos_filter(db, user))


@router.get(
    "/summary",
    response_model=Summary,
    summary="待办概览（今日新增 / 本周完成 / 逾期未完成）",
    dependencies=[Depends(auth.require_permission("todo:read"))],
)
def read_summary(
    db: Session = Depends(get_db),
    user: models.User = Depends(auth.get_current_user),
):
    return crud.get_summary(db, extra_filter=_own_todos_filter(db, user))


@router.delete("/completed", summary="清除已完成的待办", dependencies=[Depends(auth.require_permission("todo:clear_completed"))])
def clear_completed(
    db: Session = Depends(get_db),
    user: models.User = Depends(auth.get_current_user),
):
    deleted = crud.delete_completed(db, extra_filter=_own_todos_filter(db, user))
    return {"deleted": deleted}


@router.get("/{todo_id}", response_model=TodoOut, summary="获取单条待办", dependencies=[Depends(auth.require_permission("todo:read"))])
def read_todo(
    todo_id: int,
    db: Session = Depends(get_db),
    user: models.User = Depends(auth.get_current_user),
):
    todo = crud.get_todo(db, todo_id, extra_filter=_own_todos_filter(db, user))
    if todo is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="待办不存在")
    return todo


@router.post(
    "",
    response_model=TodoOut,
    status_code=status.HTTP_201_CREATED,
    summary="创建待办",
    dependencies=[Depends(auth.require_permission("todo:create"))],
)
def create_todo(
    payload: TodoCreate,
    db: Session = Depends(get_db),
    user: models.User = Depends(auth.get_current_user),
):
    return crud.create_todo(db, payload, user_id=user.id)


@router.put(
    "/{todo_id}",
    response_model=TodoOut,
    summary="更新待办",
    dependencies=[Depends(auth.require_permission("todo:update"))],
)
def update_todo(
    todo_id: int,
    payload: TodoUpdate,
    db: Session = Depends(get_db),
    user: models.User = Depends(auth.get_current_user),
):
    todo = crud.get_todo(db, todo_id, extra_filter=_own_todos_filter(db, user))
    if todo is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="待办不存在")
    return crud.update_todo(db, todo, payload)


@router.patch(
    "/{todo_id}/toggle",
    response_model=TodoOut,
    summary="切换完成状态",
    dependencies=[Depends(auth.require_permission("todo:update"))],
)
def toggle_todo(
    todo_id: int,
    db: Session = Depends(get_db),
    user: models.User = Depends(auth.get_current_user),
):
    todo = crud.get_todo(db, todo_id, extra_filter=_own_todos_filter(db, user))
    if todo is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="待办不存在")
    return crud.update_todo(db, todo, TodoUpdate(completed=not todo.completed))


@router.delete(
    "/{todo_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="删除待办",
    dependencies=[Depends(auth.require_permission("todo:delete"))],
)
def delete_todo(
    todo_id: int,
    db: Session = Depends(get_db),
    user: models.User = Depends(auth.get_current_user),
):
    todo = crud.get_todo(db, todo_id, extra_filter=_own_todos_filter(db, user))
    if todo is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="待办不存在")
    crud.delete_todo(db, todo)
