"""待办 CRUD / 校验 / 分页 / 截止日期 / 概览接口测试。"""

from __future__ import annotations

from datetime import date, timedelta


def _create(client, headers, **payload):
    body = {"title": "测试待办", "priority": "normal"}
    body.update(payload)
    return client.post("/api/todos", json=body, headers=headers)


def test_health_and_home(client):
    assert client.get("/health").json() == {"status": "ok"}
    home = client.get("/")
    assert home.status_code == 200
    assert "截止日期" in home.text
    assert "due-date" in home.text
    traced = client.get("/health")
    assert traced.headers.get("X-Request-ID")
    assert float(traced.headers.get("X-Process-Time-Ms", "0")) >= 0


def test_requires_login(client):
    assert client.get("/api/todos").status_code == 401
    assert client.get("/api/todos/summary").status_code == 401


def test_crud_lifecycle(client, admin_headers):
    resp = _create(
        client,
        admin_headers,
        title="写周报",
        description="周五前提交",
        priority="high",
        due_date="2026-12-20",
    )
    assert resp.status_code == 201, resp.text
    todo = resp.json()
    todo_id = todo["id"]
    assert todo["title"] == "写周报"
    assert todo["due_date"] == "2026-12-20"
    assert todo["completed"] is False

    got = client.get(f"/api/todos/{todo_id}", headers=admin_headers)
    assert got.status_code == 200
    assert got.json()["description"] == "周五前提交"

    # 部分更新：只改传入字段，其余字段保持不变
    upd = client.put(
        f"/api/todos/{todo_id}",
        json={"title": "写月报", "priority": "low"},
        headers=admin_headers,
    )
    assert upd.status_code == 200
    data = upd.json()
    assert data["title"] == "写月报"
    assert data["priority"] == "low"
    assert data["description"] == "周五前提交"
    assert data["due_date"] == "2026-12-20"

    toggled = client.patch(f"/api/todos/{todo_id}/toggle", headers=admin_headers)
    assert toggled.status_code == 200
    assert toggled.json()["completed"] is True

    cleared = client.put(
        f"/api/todos/{todo_id}", json={"due_date": None}, headers=admin_headers
    )
    assert cleared.status_code == 200
    assert cleared.json()["due_date"] is None

    deleted = client.delete(f"/api/todos/{todo_id}", headers=admin_headers)
    assert deleted.status_code == 204
    assert client.get(f"/api/todos/{todo_id}", headers=admin_headers).status_code == 404


def test_validation_returns_422(client, admin_headers):
    cases = [
        {"title": "", "priority": "normal"},
        {"title": "x" * 101, "priority": "normal"},
        {"title": "合法标题", "priority": "urgent"},
        {"title": "日期非法", "priority": "normal", "due_date": "2026-13-40"},
        {"title": "描述超长", "description": "d" * 2001},
    ]
    for payload in cases:
        resp = client.post("/api/todos", json=payload, headers=admin_headers)
        assert resp.status_code == 422, (payload, resp.text)


def test_missing_todo_returns_404(client, admin_headers):
    assert client.get("/api/todos/999999", headers=admin_headers).status_code == 404
    assert (
        client.put("/api/todos/999999", json={"title": "x"}, headers=admin_headers).status_code
        == 404
    )
    assert client.patch("/api/todos/999999/toggle", headers=admin_headers).status_code == 404
    assert client.delete("/api/todos/999999", headers=admin_headers).status_code == 404


def test_pagination_filter_and_search(client, admin_headers):
    for i in range(3):
        assert _create(
            client,
            admin_headers,
            title=f"分页专用条目-{i}",
            priority="high" if i == 0 else "normal",
        ).status_code == 201
    _create(client, admin_headers, title="其他事项", priority="low")

    page1 = client.get(
        "/api/todos?q=分页专用条目&page=1&size=2", headers=admin_headers
    ).json()
    assert page1["total"] == 3
    assert len(page1["items"]) == 2

    page2 = client.get(
        "/api/todos?q=分页专用条目&page=2&size=2", headers=admin_headers
    ).json()
    assert len(page2["items"]) == 1
    assert {t["id"] for t in page1["items"]}.isdisjoint({t["id"] for t in page2["items"]})

    high = client.get(
        "/api/todos?q=分页专用条目&priority=high", headers=admin_headers
    ).json()
    assert high["total"] == 1
    assert high["items"][0]["title"] == "分页专用条目-0"


def test_summary_endpoint(client, admin_headers):
    today = date.today()
    overdue = _create(
        client, admin_headers, title="逾期任务", due_date=(today - timedelta(days=1)).isoformat()
    ).json()
    _create(client, admin_headers, title="今天到期", due_date=today.isoformat())
    _create(
        client, admin_headers, title="本周到期", due_date=(today + timedelta(days=3)).isoformat()
    )
    done = _create(client, admin_headers, title="今天完成的任务").json()
    assert _create(client, admin_headers, title="普通任务").status_code == 201
    assert client.patch(f"/api/todos/{done['id']}/toggle", headers=admin_headers).status_code == 200

    resp = client.get("/api/todos/summary", headers=admin_headers)
    assert resp.status_code == 200
    assert resp.json() == {
        "today_created": 5,
        "week_completed": 1,
        "overdue_pending": 1,
        "due_today": 1,
        "upcoming_week": 1,
    }

    # 已完成的逾期任务不再计入逾期未完成
    client.put(
        f"/api/todos/{overdue['id']}",
        json={"due_date": (today - timedelta(days=2)).isoformat(), "completed": True},
        headers=admin_headers,
    )
    assert client.get("/api/todos/summary", headers=admin_headers).json()["overdue_pending"] == 0


def test_summary_empty_returns_zeros(client, admin_headers):
    resp = client.get("/api/todos/summary", headers=admin_headers)
    assert resp.status_code == 200
    assert resp.json() == {
        "today_created": 0,
        "week_completed": 0,
        "overdue_pending": 0,
        "due_today": 0,
        "upcoming_week": 0,
    }


def test_overdue_filter_and_due_date_ordering(client, admin_headers):
    today = date.today()
    _create(client, admin_headers, title="无截止")
    late = _create(
        client, admin_headers, title="截止较晚", due_date=(today + timedelta(days=5)).isoformat()
    ).json()
    early = _create(
        client, admin_headers, title="截止较早", due_date=(today + timedelta(days=1)).isoformat()
    ).json()
    overdue = _create(
        client, admin_headers, title="已逾期", due_date=(today - timedelta(days=1)).isoformat()
    ).json()
    done_overdue = _create(
        client,
        admin_headers,
        title="已完成但曾逾期",
        due_date=(today - timedelta(days=1)).isoformat(),
    ).json()
    client.patch(f"/api/todos/{done_overdue['id']}/toggle", headers=admin_headers)

    items = client.get("/api/todos?size=20", headers=admin_headers).json()["items"]
    pending_titles = [t["title"] for t in items if not t["completed"]]
    assert pending_titles == ["已逾期", "截止较早", "截止较晚", "无截止"]

    only_overdue = client.get("/api/todos?overdue=true", headers=admin_headers).json()
    assert only_overdue["total"] == 1
    assert only_overdue["items"][0]["id"] == overdue["id"]

    # 两个有截止日期的任务 id 顺序与日期顺序相反，确认排序确实按 due_date
    assert late["id"] < early["id"]


def test_stats_and_clear_completed(client, admin_headers):
    a = _create(client, admin_headers, title="事项A", priority="high").json()
    _create(client, admin_headers, title="事项B", priority="normal")
    _create(client, admin_headers, title="事项C", priority="low")
    client.patch(f"/api/todos/{a['id']}/toggle", headers=admin_headers)

    stats = client.get("/api/todos/stats", headers=admin_headers).json()
    assert stats["total"] == 3
    assert stats["completed"] == 1
    assert stats["pending"] == 2
    assert stats["by_priority"] == {"high": 1, "normal": 1, "low": 1}

    cleared = client.delete("/api/todos/completed", headers=admin_headers)
    assert cleared.status_code == 200
    assert cleared.json()["deleted"] == 1
    assert client.get("/api/todos", headers=admin_headers).json()["total"] == 2


def test_custom_auth_header_works(client, admin_headers):
    """托管平台网关会改写 Authorization，客户端改用 X-Auth-Token 仍可认证。"""
    token = admin_headers["Authorization"].split(" ", 1)[1]
    r = client.get("/api/auth/me", headers={"X-Auth-Token": token})
    assert r.status_code == 200
    assert r.json()["username"] == "admin"
    # 同时带一个被网关篡改的 Authorization 也不受影响（自定义头优先）
    r2 = client.get(
        "/api/auth/me",
        headers={"X-Auth-Token": token, "Authorization": "Bearer broken"},
    )
    assert r2.status_code == 200
