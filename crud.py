from collections.abc import Callable
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session

from models import Todo
from schemas import TodoCreate, TodoUpdate

# 统一的过滤 callable 类型：接收 select 语句，返回追加了 where 条件的新语句
QueryFilter = Callable[[object], object]


def _apply(stmt, extra_filter: QueryFilter | None):
    return extra_filter(stmt) if extra_filter else stmt


def create_todo(db: Session, payload: TodoCreate, user_id: int | None = None) -> Todo:
    data = payload.model_dump()
    data["user_id"] = user_id
    todo = Todo(**data)
    db.add(todo)
    db.commit()
    db.refresh(todo)
    return todo


def get_todo(
    db: Session, todo_id: int, extra_filter: QueryFilter | None = None
) -> Todo | None:
    stmt = _apply(select(Todo).where(Todo.id == todo_id), extra_filter)
    return db.scalar(stmt)


def list_todos(
    db: Session,
    *,
    page: int = 1,
    size: int = 10,
    completed: bool | None = None,
    priority: str | None = None,
    q: str | None = None,
    overdue: bool | None = None,
    extra_filter: QueryFilter | None = None,
) -> tuple[int, list[Todo]]:
    """分页 + 过滤 + 关键字搜索，返回 (总数, 当前页数据)

    排序：未完成在前；有截止日期的按日期升序排在前面；同组按 id 倒序。
    overdue=True 时只返回「已逾期且未完成」的待办。
    """
    stmt = _apply(select(Todo), extra_filter)

    if completed is not None:
        stmt = stmt.where(Todo.completed.is_(completed))
    if priority is not None:
        stmt = stmt.where(Todo.priority == priority)
    if overdue:
        stmt = stmt.where(
            Todo.completed.is_(False),
            Todo.due_date.is_not(None),
            Todo.due_date < date.today(),
        )
    if q:
        keyword = f"%{q}%"
        stmt = stmt.where(
            or_(Todo.title.ilike(keyword), Todo.description.ilike(keyword))
        )

    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    items = list(
        db.scalars(
            stmt.order_by(
                Todo.completed,
                Todo.due_date.is_(None),
                Todo.due_date,
                Todo.id.desc(),
            )
            .offset((page - 1) * size)
            .limit(size)
        )
    )
    return total, items


def update_todo(db: Session, todo: Todo, payload: TodoUpdate) -> Todo:
    data = payload.model_dump(exclude_unset=True)
    for field, value in data.items():
        setattr(todo, field, value)
    db.commit()
    db.refresh(todo)
    return todo


def delete_todo(db: Session, todo: Todo) -> None:
    db.delete(todo)
    db.commit()


def delete_todos_by_ids(
    db: Session, ids: list[int], extra_filter: QueryFilter | None = None
) -> int:
    """按 id 批量删除，返回实际删除条数"""
    if not ids:
        return 0
    stmt = _apply(select(Todo).where(Todo.id.in_(ids)), extra_filter)
    todos = list(db.scalars(stmt))
    for todo in todos:
        db.delete(todo)
    db.commit()
    return len(todos)


def list_todos_by_ids(
    db: Session, ids: list[int], extra_filter: QueryFilter | None = None
) -> list[Todo]:
    if not ids:
        return []
    stmt = _apply(select(Todo).where(Todo.id.in_(ids)), extra_filter)
    return list(db.scalars(stmt.order_by(Todo.id)))


def list_pending(
    db: Session, limit: int = 50, extra_filter: QueryFilter | None = None
) -> list[Todo]:
    """未完成待办，按 高 → 普通 → 低 排序，同优先级按 id 倒序"""
    priority_rank = case(
        (Todo.priority == "high", 0),
        (Todo.priority == "normal", 1),
        else_=2,
    )
    stmt = _apply(select(Todo).where(Todo.completed.is_(False)), extra_filter)
    return list(
        db.scalars(stmt.order_by(priority_rank, Todo.id.desc()).limit(limit))
    )


def list_completed(
    db: Session, limit: int = 200, extra_filter: QueryFilter | None = None
) -> list[Todo]:
    stmt = _apply(select(Todo).where(Todo.completed.is_(True)), extra_filter)
    return list(db.scalars(stmt.order_by(Todo.updated_at).limit(limit)))


def list_old_completed(
    db: Session, cutoff: datetime, extra_filter: QueryFilter | None = None
) -> list[Todo]:
    """已完成且最后更新时间早于 cutoff 的待办"""
    stmt = _apply(
        select(Todo).where(Todo.completed.is_(True), Todo.updated_at < cutoff),
        extra_filter,
    )
    return list(db.scalars(stmt.order_by(Todo.updated_at)))


def find_todos(
    db: Session,
    keyword: str,
    *,
    completed: bool | None = None,
    limit: int = 10,
    extra_filter: QueryFilter | None = None,
) -> list[Todo]:
    """按标题/描述模糊匹配"""
    stmt = _apply(select(Todo), extra_filter)
    if keyword:
        like = f"%{keyword}%"
        stmt = stmt.where(or_(Todo.title.ilike(like), Todo.description.ilike(like)))
    if completed is not None:
        stmt = stmt.where(Todo.completed.is_(completed))
    return list(db.scalars(stmt.order_by(Todo.id.desc()).limit(limit)))


def find_todos_filtered(
    db: Session,
    *,
    keyword: str | None = None,
    completed: bool | None = None,
    priority: str | None = None,
    limit: int = 20,
    extra_filter: QueryFilter | None = None,
) -> list[Todo]:
    """按关键字 + 完成状态 + 优先级组合筛选"""
    stmt = _apply(select(Todo), extra_filter)
    if keyword:
        like = f"%{keyword}%"
        stmt = stmt.where(or_(Todo.title.ilike(like), Todo.description.ilike(like)))
    if completed is not None:
        stmt = stmt.where(Todo.completed.is_(completed))
    if priority:
        stmt = stmt.where(Todo.priority == priority)
    return list(db.scalars(stmt.order_by(Todo.id.desc()).limit(limit)))


def delete_completed(db: Session, extra_filter: QueryFilter | None = None) -> int:
    """删除所有已完成的待办，返回删除条数"""
    stmt = _apply(select(Todo).where(Todo.completed.is_(True)), extra_filter)
    todos = list(db.scalars(stmt))
    for todo in todos:
        db.delete(todo)
    db.commit()
    return len(todos)


def get_stats(db: Session, extra_filter: QueryFilter | None = None) -> dict:
    base = _apply(select(Todo), extra_filter)
    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0

    completed_stmt = _apply(
        select(func.count()).select_from(Todo).where(Todo.completed.is_(True)),
        extra_filter,
    )
    completed = db.scalar(completed_stmt) or 0

    rows = db.execute(
        _apply(select(Todo.priority, func.count()).group_by(Todo.priority), extra_filter)
    ).all()

    return {
        "total": total,
        "completed": completed,
        "pending": total - completed,
        "by_priority": {priority: count for priority, count in rows},
    }


def _count(db: Session, stmt) -> int:
    return db.scalar(select(func.count()).select_from(stmt.subquery())) or 0


def _local_to_utc_naive(value: datetime) -> datetime:
    """本地时间转成「无时区的 UTC 时间」，与 SQLite CURRENT_TIMESTAMP 的存储口径一致。"""
    return value.astimezone(timezone.utc).replace(tzinfo=None)


def get_summary(db: Session, extra_filter: QueryFilter | None = None) -> dict:
    """聚合概览：今日新增 / 本周完成 / 逾期未完成 / 今日到期 / 未来 7 天到期。

    说明：
    - created_at / updated_at 由 SQLite CURRENT_TIMESTAMP 写入（UTC 无时区），
      所以「今天 / 本周」的本地自然日边界要先换算为 UTC 再比较。
    - due_date 是纯日期，直接按本地日期比较。
    """
    today = date.today()
    start_today_local = datetime.combine(today, time.min)
    start_tomorrow_local = start_today_local + timedelta(days=1)
    start_week_local = start_today_local - timedelta(days=today.weekday())

    start_today_utc = _local_to_utc_naive(start_today_local)
    start_tomorrow_utc = _local_to_utc_naive(start_tomorrow_local)
    start_week_utc = _local_to_utc_naive(start_week_local)

    today_created = _count(
        db,
        _apply(
            select(Todo).where(
                Todo.created_at >= start_today_utc,
                Todo.created_at < start_tomorrow_utc,
            ),
            extra_filter,
        ),
    )
    week_completed = _count(
        db,
        _apply(
            select(Todo).where(
                Todo.completed.is_(True),
                Todo.updated_at >= start_week_utc,
                Todo.updated_at < start_tomorrow_utc,
            ),
            extra_filter,
        ),
    )
    overdue_pending = _count(
        db,
        _apply(
            select(Todo).where(
                Todo.completed.is_(False),
                Todo.due_date.is_not(None),
                Todo.due_date < today,
            ),
            extra_filter,
        ),
    )
    due_today = _count(
        db,
        _apply(
            select(Todo).where(
                Todo.completed.is_(False),
                Todo.due_date == today,
            ),
            extra_filter,
        ),
    )
    upcoming_week = _count(
        db,
        _apply(
            select(Todo).where(
                Todo.completed.is_(False),
                Todo.due_date > today,
                Todo.due_date <= today + timedelta(days=7),
            ),
            extra_filter,
        ),
    )
    return {
        "today_created": today_created,
        "week_completed": week_completed,
        "overdue_pending": overdue_pending,
        "due_today": due_today,
        "upcoming_week": upcoming_week,
    }
