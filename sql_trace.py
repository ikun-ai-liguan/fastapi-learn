"""把一次请求真正执行的 SQL 收集起来，供「执行记录」展开查看。

实现方式是监听 SQLAlchemy 引擎的 before_cursor_execute 事件，
并用 threading.local 按线程隔离，避免并发请求之间互相串数据。
"""

import threading
from contextlib import contextmanager

from sqlalchemy import event

from database import engine

_buffer = threading.local()


@event.listens_for(engine, "before_cursor_execute")
def _before_cursor_execute(conn, cursor, statement, parameters, context, executemany):
    steps = getattr(_buffer, "steps", None)
    if steps is None:
        return
    steps.append(
        {
            "statement": " ".join(str(statement).split()),
            "parameters": parameters,
        }
    )


@contextmanager
def sql_trace():
    """在 with 块内执行的 SQL 都会被收集到返回的 list 里"""
    steps: list[dict] = []
    _buffer.steps = steps
    try:
        yield steps
    finally:
        _buffer.steps = None


def _format_parameters(parameters) -> str:
    text = repr(parameters)
    return text if len(text) <= 300 else text[:300] + " …"


def steps_to_log(sql_steps: list[dict], *, title: str = "执行 SQL") -> list[dict]:
    """把收集到的 SQL 转成执行记录里的步骤"""
    result = []
    for item in sql_steps[:12]:
        detail = item["statement"]
        if item["parameters"]:
            detail += f"\n参数：{_format_parameters(item['parameters'])}"
        result.append(
            {"kind": "sql", "title": title, "detail": detail[:900]}
        )
    if len(sql_steps) > 12:
        result.append(
            {
                "kind": "sql",
                "title": title,
                "detail": f"其余 {len(sql_steps) - 12} 条 SQL 未展开",
            }
        )
    return result
