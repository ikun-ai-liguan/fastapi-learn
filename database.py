import os
from collections.abc import Generator

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

# 数据库地址优先读环境变量（测试 / 部署可指向独立库），默认使用项目根目录的 app.db
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///./app.db")

# check_same_thread=False 是 SQLite 在多线程（FastAPI 线程池）下的必要设置；
# 换成 PostgreSQL 等数据库时不再需要该参数。
_connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(DATABASE_URL, connect_args=_connect_args)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


class Base(DeclarativeBase):
    """所有 ORM 模型的基类"""


def get_db() -> Generator[Session, None, None]:
    """FastAPI 依赖：每个请求拿一个会话，结束后自动关闭"""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def ensure_schema() -> None:
    """轻量迁移：给已有 app.db 的旧表补上新列。

    create_all 不会修改已存在的表结构，所以老库需要单独 ALTER。
    新库由 create_all 直接带上全部列，这里会跳过。
    """
    with engine.begin() as conn:
        _add_column_if_missing(
            conn,
            "todos",
            "user_id",
            "INTEGER REFERENCES users(id) ON DELETE CASCADE",
            "ix_todos_user_id",
        )
        _add_column_if_missing(
            conn,
            "execution_logs",
            "user_id",
            "INTEGER REFERENCES users(id) ON DELETE SET NULL",
            "ix_execution_logs_user_id",
        )
        _add_column_if_missing(
            conn, "execution_logs", "action_json", "TEXT", None
        )
        # 截止日期：老库在线补齐，不丢已有待办
        _add_column_if_missing(
            conn, "todos", "due_date", "DATE", "ix_todos_due_date"
        )


def _add_column_if_missing(
    conn, table: str, column: str, ddl: str, index: str | None = None
) -> None:
    rows = conn.exec_driver_sql(f"PRAGMA table_info({table})").fetchall()
    cols = {row[1] for row in rows}
    if not cols:  # 表尚不存在（create_all 会建），跳过
        return
    if column not in cols:
        conn.exec_driver_sql(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")
        if index:
            conn.exec_driver_sql(f"CREATE INDEX IF NOT EXISTS {index} ON {table} ({column})")


def migrate_legacy_data() -> None:
    """一次性数据迁移：把历史共享待办（user_id 为 NULL）收归到首个超级管理员，
    让不同用户真正看到各自的数据。需在 seed_rbac 之后调用（admin 已存在）。"""
    with engine.begin() as conn:
        admin_id = conn.exec_driver_sql(
            "SELECT id FROM users WHERE is_superuser = 1 LIMIT 1"
        ).scalar()
        if admin_id is None:
            return
        conn.exec_driver_sql(
            "UPDATE todos SET user_id = ? WHERE user_id IS NULL", (admin_id,)
        )
