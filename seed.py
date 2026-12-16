from sqlalchemy import func, select
from sqlalchemy.orm import Session

from models import Todo, User

SAMPLE_TODOS = [
    {"title": "学习 FastAPI 的路由与依赖注入", "priority": "high"},
    {"title": "把待办事项存进 SQLite 数据库", "priority": "normal"},
    {"title": "写一个页面展示接口数据", "priority": "normal"},
    {"title": "给接口补上分页与搜索", "priority": "low", "completed": True},
]


def seed_if_empty(db: Session) -> None:
    """表为空时写入几条示例数据，归属到首个超级管理员，避免所有用户看到同一份数据"""
    count = db.scalar(select(func.count()).select_from(Todo)) or 0
    if count > 0:
        return

    admin = db.scalar(select(User).where(User.is_superuser.is_(True)).limit(1))
    admin_id = admin.id if admin else None
    db.add_all(Todo(user_id=admin_id, **item) for item in SAMPLE_TODOS)
    db.commit()
