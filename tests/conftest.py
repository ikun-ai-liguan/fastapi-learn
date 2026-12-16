"""pytest 公共夹具：独立临时数据库 + 管理员登录 + 每条用例前清理业务数据。

注意：DATABASE_URL 必须在 import database / main 之前设置，
否则 database 模块会按默认值连接项目根目录的 app.db。
"""

from __future__ import annotations

import os
import pathlib
import tempfile

_TMP_DIR = pathlib.Path(tempfile.mkdtemp(prefix="pro_intern_test_"))
os.environ["DATABASE_URL"] = f"sqlite:///{(_TMP_DIR / 'test.db').as_posix()}"
# 测试不依赖真实大模型：清掉可能从 .env 带入的 Key，后面还会清空 provider 表
os.environ.pop("ARK_API_KEY", None)

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402


@pytest.fixture(scope="session")
def client():
    import main  # noqa: PLC0415

    with TestClient(main.app) as test_client:
        yield test_client


@pytest.fixture(scope="session")
def admin_headers(client):
    resp = client.post(
        "/api/auth/login", json={"username": "admin", "password": "admin123"}
    )
    assert resp.status_code == 200, resp.text
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(autouse=True)
def clean_business_data(client):
    """每条用例前清空业务表、模型 provider 与助手内存状态，保证规则回退路径稳定。"""
    import assistant  # noqa: PLC0415
    import llm_config  # noqa: PLC0415
    import models  # noqa: PLC0415
    from database import SessionLocal  # noqa: PLC0415

    with SessionLocal() as db:
        db.query(models.Todo).delete()
        db.query(models.ExecutionLog).delete()
        db.query(models.ConversationMessage).delete()
        db.query(models.LlmInteraction).delete()
        db.query(models.LLMProvider).delete()
        db.commit()
    llm_config.invalidate_cache()
    with assistant._sessions_lock:
        assistant._sessions.clear()
    yield
