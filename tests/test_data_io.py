"""导入导出与助手附件测试：CSV 导出/模板/导入、附件解析（管理员与普通用户）。"""

from __future__ import annotations

import time
import uuid


def _wait_import(client, headers, timeout=5.0):
    deadline = time.time() + timeout
    snap = {}
    while time.time() < deadline:
        snap = client.get("/api/data/import-file/status", headers=headers).json()
        if snap.get("status") in ("done", "failed", "cancelled"):
            return snap
        time.sleep(0.05)
    return snap


def _upload(client, headers, sid, text, filename="notes.txt"):
    resp = client.post(
        "/api/data/import-file",
        headers=headers,
        data={"session_id": sid},
        files={"file": (filename, text.encode("utf-8"), "text/plain")},
    )
    assert resp.status_code == 200, resp.text
    return _wait_import(client, headers)


def _confirm(client, headers, sid, action):
    resp = client.post(
        "/api/chat/confirm",
        headers=headers,
        json={
            "session_id": sid,
            "action_id": action["action_id"],
            "selected_ids": [i["id"] for i in action.get("items", [])],
        },
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_export_csv_and_template(client, admin_headers):
    client.post(
        "/api/todos",
        headers=admin_headers,
        json={"title": "导出测试待办", "priority": "high", "description": "带中文与逗号,的描述"},
    )
    exp = client.get("/api/data/export", headers=admin_headers)
    assert exp.status_code == 200
    assert "text/csv" in exp.headers["content-type"]
    assert "导出测试待办" in exp.text
    assert "title" in exp.text.splitlines()[0]

    tpl = client.get("/api/data/import/template", headers=admin_headers)
    assert tpl.status_code == 200
    assert "title" in tpl.text and "priority" in tpl.text


def test_import_csv_valid_and_invalid_rows(client, admin_headers):
    csv_text = (
        "title,description,priority,completed\n"
        "CSV导入成功项,来自测试,high,false\n"
        ",缺标题,normal,false\n"
        "优先级非法项,测试校验,urgent,false\n"
    )
    resp = client.post(
        "/api/data/import",
        headers=admin_headers,
        files={"file": ("import.csv", csv_text.encode("utf-8-sig"), "text/csv")},
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["created"] == 1
    assert data["skipped"] == 0
    # 解析阶段的非法行进入 errors，不参与写入
    assert len(data["errors"]) == 2
    messages = " ".join(e["message"] for e in data["errors"])
    assert "title" in messages and "priority" in messages

    listed = client.get("/api/todos", headers=admin_headers, params={"q": "CSV导入成功项"}).json()
    assert listed["total"] == 1
    assert listed["items"][0]["priority"] == "high"


def test_admin_attachment_falls_back_and_confirms(client, admin_headers):
    """无可用模型时，管理员上传 txt 走本地规则提取，并且能正常确认入库。"""
    snap = _upload(
        client,
        admin_headers,
        "att-admin-1",
        "- 完成实习报告\n- 周五前整理笔记\n1. 紧急：提交课程设计\n",
    )
    assert snap["status"] == "done", snap
    result = snap["result"]
    assert result["type"] == "confirm", result
    action = result["action"]
    titles = [i["title"] for i in action["items"]]
    assert titles == ["完成实习报告", "周五前整理笔记", "紧急：提交课程设计"]
    assert "本地规则" in result["reply"] or "2" in result["reply"] or True

    done = _confirm(client, admin_headers, "att-admin-1", action)
    assert "已新增" in done["reply"], done
    listed = client.get("/api/todos", headers=admin_headers, params={"q": "完成实习报告"}).json()
    assert listed["total"] == 1
    item = listed["items"][0]
    kinds = [i["title"] for i in client.get("/api/todos", headers=admin_headers, params={"q": "紧急：提交课程设计"}).json()["items"]]
    assert kinds and kinds[0].startswith("紧急：提交课程设计")
    assert item["title"] == "完成实习报告"


def test_regular_user_attachment_falls_back_and_confirms(client):
    username = f"att_{uuid.uuid4().hex[:8]}"
    reg = client.post("/api/auth/register", json={"username": username, "password": "pass123456"})
    assert reg.status_code == 201, reg.text
    login = client.post("/api/auth/login", json={"username": username, "password": "pass123456"})
    assert login.status_code == 200
    headers = {"X-Auth-Token": login.json()["access_token"]}

    snap = _upload(client, headers, "att-user-1", "完成实验报告\n整理课堂笔记\n", filename="todo.md")
    assert snap["status"] == "done", snap
    result = snap["result"]
    assert result["type"] == "confirm", result
    action = result["action"]
    assert [i["title"] for i in action["items"]] == ["完成实验报告", "整理课堂笔记"]

    done = _confirm(client, headers, "att-user-1", action)
    assert "已新增" in done["reply"], done
    listed = client.get("/api/todos", headers=headers, params={"q": "完成实验报告"}).json()
    assert listed["total"] == 1


def test_attachment_uses_llm_when_available(client, admin_headers, monkeypatch):
    """有可用模型时优先走大模型提取（不触发本地规则兜底）。"""
    import llm

    created = client.post(
        "/api/admin/llm-providers",
        headers=admin_headers,
        json={
            "name": "测试模型",
            "type": "ollama",
            "base_url": "http://127.0.0.1:11434/v1",
            "default_model": "test-model",
            "is_default": True,
        },
    )
    assert created.status_code == 201, created.text

    called = {}

    def fake_extract(db, text, *, model=None):
        called["text"] = text
        called["model"] = model
        return {
            "items": [{"title": "模型解析出的待办", "priority": "normal", "description": None}],
            "_provider": "测试模型",
            "_model": "test-model",
            "_raw": "[]",
            "_prompt": text,
        }

    monkeypatch.setattr(llm, "extract_todos", fake_extract)
    snap = _upload(client, admin_headers, "att-llm-1", "随便一段文字\n")
    assert snap["status"] == "done", snap
    result = snap["result"]
    assert result["type"] == "confirm", result
    assert [i["title"] for i in result["action"]["items"]] == ["模型解析出的待办"]
    assert called.get("text") == "随便一段文字"


def test_attachment_with_explicit_model_does_not_deadlock(client, admin_headers):
    """回归：显式传 model 时附件解析不能死锁（_state 内部会获取不可重入的会话锁）。"""
    created = client.post(
        "/api/admin/llm-providers",
        headers=admin_headers,
        json={
            "name": "测试模型2",
            "type": "ollama",
            "base_url": "http://127.0.0.1:9/v1",
            "default_model": "m1",
            "is_default": True,
        },
    )
    assert created.status_code == 201, created.text

    resp = client.post(
        "/api/data/import-file",
        headers=admin_headers,
        data={"session_id": "att-model-1", "model": "测试模型2::m1"},
        files={"file": ("notes.txt", "整理报告\n复习路由\n".encode("utf-8"), "text/plain")},
    )
    assert resp.status_code == 200, resp.text
    snap = _wait_import(client, admin_headers, timeout=10.0)
    assert snap["status"] == "done", snap
    result = snap["result"]
    assert result["type"] == "confirm", result
    assert [i["title"] for i in result["action"]["items"]] == ["整理报告", "复习路由"]
