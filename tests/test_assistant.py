"""自然语言助手测试：规则兜底、追问、确认/取消、延后意图、模型异常回退。"""

from __future__ import annotations

from datetime import date, timedelta

import assistant


def _chat(client, headers, message, sid="s1"):
    resp = client.post(
        "/api/chat",
        json={"session_id": sid, "message": message},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def _confirm(client, headers, sid, action_id, ids):
    resp = client.post(
        "/api/chat/confirm",
        json={"session_id": sid, "action_id": action_id, "selected_ids": ids},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def _cancel(client, headers, sid, action_id=None):
    resp = client.post(
        "/api/chat/cancel",
        json={"session_id": sid, "action_id": action_id},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def _create(client, headers, **payload):
    body = {"title": "测试待办", "priority": "normal"}
    body.update(payload)
    resp = client.post("/api/todos", json=body, headers=headers)
    assert resp.status_code == 201, resp.text
    return resp.json()


def _todos(client, headers):
    return client.get("/api/todos?size=100", headers=headers).json()["items"]


def test_irrelevant_or_unknown_input_is_not_executed(client, admin_headers):
    data = _chat(client, admin_headers, "今天天气怎么样")
    assert data["type"] == "answer"
    assert "待办" in data["reply"]
    assert _todos(client, admin_headers) == []


def test_create_preview_confirm_and_cancel(client, admin_headers):
    first = _chat(client, admin_headers, "添加一条 todo：提交实验报告", sid="create-1")
    assert first["type"] == "confirm"
    action = first["action"]
    assert action["kind"] == "create_todo"
    assert action["items"][0]["title"] == "提交实验报告"
    # 确认前不写库
    assert _todos(client, admin_headers) == []

    cancelled = _cancel(client, admin_headers, "create-1", action["action_id"])
    assert cancelled["type"] == "answer"
    assert "取消" in cancelled["reply"]
    assert _todos(client, admin_headers) == []

    second = _chat(client, admin_headers, "添加一条 todo：提交实验报告", sid="create-1")
    done = _confirm(
        client, admin_headers, "create-1", second["action"]["action_id"], []
    )
    assert done["type"] == "answer"
    assert "已新增待办" in done["reply"]

    todos = _todos(client, admin_headers)
    assert [t["title"] for t in todos] == ["提交实验报告"]

    logs = client.get("/api/chat/logs", headers=admin_headers).json()["items"]
    statuses = {log["status"] for log in logs if log["intent"] == "create_todo"}
    assert "cancelled" in statuses and "success" in statuses


def test_vague_create_clarify_then_confirm(client, admin_headers):
    first = _chat(client, admin_headers, "添加一个今天开会的todo", sid="clarify-1")
    assert first["type"] == "clarify"
    assert "开什么会" in first["reply"]

    second = _chat(client, admin_headers, "产品评审会", sid="clarify-1")
    assert second["type"] == "confirm"
    assert second["action"]["kind"] == "create_todo"
    assert second["action"]["items"][0]["title"] == "今天开产品评审会"

    done = _confirm(
        client, admin_headers, "clarify-1", second["action"]["action_id"], []
    )
    assert "已新增待办" in done["reply"]
    assert [t["title"] for t in _todos(client, admin_headers)] == ["今天开产品评审会"]


def test_toggle_with_subset_selection(client, admin_headers):
    a = _create(client, admin_headers, title="写周报")
    b = _create(client, admin_headers, title="写周报-补充")
    data = _chat(client, admin_headers, "把写周报标记为完成")
    assert data["type"] == "confirm"
    assert data["action"]["kind"] == "toggle_todo"
    assert len(data["action"]["items"]) == 2

    done = _confirm(
        client, admin_headers, "s1", data["action"]["action_id"], [a["id"]]
    )
    assert "已把 1 条待办标记为已完成" in done["reply"]

    items = {t["id"]: t for t in _todos(client, admin_headers)}
    assert items[a["id"]]["completed"] is True
    assert items[b["id"]]["completed"] is False


def test_postpone_with_existing_due_date(client, admin_headers):
    todo = _create(client, admin_headers, title="写周报", due_date="2026-12-20")
    data = _chat(client, admin_headers, "把写周报延后3天", sid="postpone-1")
    assert data["type"] == "confirm"
    action = data["action"]
    assert action["kind"] == "postpone_todo"
    assert "延后" in action["title"]
    assert "2026-12-20 → 2026-12-23" in action["items"][0]["meta"]

    # 只生成预览，未确认前日期不变
    got = client.get(f"/api/todos/{todo['id']}", headers=admin_headers).json()
    assert got["due_date"] == "2026-12-20"

    cancelled = _cancel(client, admin_headers, "postpone-1", action["action_id"])
    assert "取消" in cancelled["reply"]
    got = client.get(f"/api/todos/{todo['id']}", headers=admin_headers).json()
    assert got["due_date"] == "2026-12-20"

    again = _chat(client, admin_headers, "把写周报延后3天", sid="postpone-1")
    done = _confirm(
        client,
        admin_headers,
        "postpone-1",
        again["action"]["action_id"],
        [todo["id"]],
    )
    assert done["type"] == "answer"
    assert "延后 3 天" in done["reply"]
    got = client.get(f"/api/todos/{todo['id']}", headers=admin_headers).json()
    assert got["due_date"] == "2026-12-23"

    logs = client.get("/api/chat/logs", headers=admin_headers).json()["items"]
    postpone_log = next(log for log in logs if log["intent"] == "postpone_todo")
    kinds = {step["kind"] for step in postpone_log["steps"]}
    assert {"api", "parse", "logic"}.issubset(kinds)


def test_postpone_without_due_date_uses_today(client, admin_headers):
    todo = _create(client, admin_headers, title="写周报")
    data = _chat(client, admin_headers, "把写周报推迟两天", sid="postpone-2")
    assert data["type"] == "confirm"
    expected = (date.today() + timedelta(days=2)).isoformat()
    assert expected in data["action"]["items"][0]["meta"]
    assert "从今天起算" in data["action"]["items"][0]["meta"]

    done = _confirm(
        client, admin_headers, "postpone-2", data["action"]["action_id"], [todo["id"]]
    )
    assert "延后 2 天" in done["reply"]
    got = client.get(f"/api/todos/{todo['id']}", headers=admin_headers).json()
    assert got["due_date"] == expected


def test_postpone_clarify_days_then_confirm(client, admin_headers):
    todo = _create(client, admin_headers, title="写周报", due_date="2026-12-20")
    first = _chat(client, admin_headers, "把写周报延后", sid="postpone-3")
    assert first["type"] == "clarify"
    assert "多少天" in first["reply"]

    second = _chat(client, admin_headers, "3天", sid="postpone-3")
    assert second["type"] == "confirm"
    assert second["action"]["kind"] == "postpone_todo"
    assert "2026-12-20 → 2026-12-23" in second["action"]["items"][0]["meta"]

    _confirm(
        client,
        admin_headers,
        "postpone-3",
        second["action"]["action_id"],
        [todo["id"]],
    )
    got = client.get(f"/api/todos/{todo['id']}", headers=admin_headers).json()
    assert got["due_date"] == "2026-12-23"


def test_postpone_multiple_only_selected_is_updated(client, admin_headers):
    a = _create(client, admin_headers, title="写周报-A", due_date="2026-12-20")
    b = _create(client, admin_headers, title="写周报-B", due_date="2026-12-21")
    data = _chat(client, admin_headers, "把写周报延后一周", sid="postpone-4")
    assert data["type"] == "confirm"
    assert len(data["action"]["items"]) == 2
    metas = {item["id"]: item["meta"] for item in data["action"]["items"]}
    assert "2026-12-20 → 2026-12-27" in metas[a["id"]]
    assert "2026-12-21 → 2026-12-28" in metas[b["id"]]

    done = _confirm(
        client, admin_headers, "postpone-4", data["action"]["action_id"], [b["id"]]
    )
    assert "已把 1 条待办延后 7 天" in done["reply"]

    items = {t["id"]: t for t in _todos(client, admin_headers)}
    assert items[a["id"]]["due_date"] == "2026-12-20"
    assert items[b["id"]]["due_date"] == "2026-12-28"


def test_postpone_no_match_returns_answer(client, admin_headers):
    data = _chat(client, admin_headers, "把不存在的事情延后3天", sid="postpone-5")
    assert data["type"] == "answer"
    assert "没有找到" in data["reply"]


def test_confirm_wrong_action_id_does_nothing(client, admin_headers):
    todo = _create(client, admin_headers, title="写周报", due_date="2026-12-20")
    _chat(client, admin_headers, "把写周报延后3天", sid="postpone-6")
    stale = _confirm(client, admin_headers, "postpone-6", "not-a-real-action", [todo["id"]])
    assert stale["type"] == "answer"
    assert "失效" in stale["reply"]
    got = client.get(f"/api/todos/{todo['id']}", headers=admin_headers).json()
    assert got["due_date"] == "2026-12-20"


def test_normalize_llm_plan_fields():
    plan = assistant._normalize_llm_plan(
        {"intent": "postpone_todo", "keyword": "写周报", "days": 3}, "把写周报延后3天"
    )
    assert plan["intent"] == "postpone_todo"
    assert plan["days"] == 3
    assert plan["keyword"] == "写周报"

    no_days = assistant._normalize_llm_plan(
        {"intent": "postpone_todo", "keyword": "写周报"}, "把写周报延后"
    )
    assert no_days["days"] == 0

    updated = assistant._normalize_llm_plan(
        {
            "intent": "update_todo",
            "keyword": "写周报",
            "updates": {"priority": "high", "due_date": "2026-12-31"},
        },
        "把写周报改成高优先级，截止 12 月 31 日",
    )
    assert updated["updates"] == {"priority": "high", "due_date": "2026-12-31"}

    ignored = assistant._normalize_llm_plan(
        {"intent": "update_todo", "keyword": "写周报", "updates": {"due_date": "not-a-date"}},
        "把写周报截止日期改一下",
    )
    assert "due_date" not in ignored["updates"]

    toggle = assistant._normalize_llm_plan(
        {"intent": "toggle_todo", "keyword": "写周报", "completed": "false"},
        "把写周报标记为未完成",
    )
    assert toggle["completed"] is False


def test_llm_failure_falls_back_to_rules(client, admin_headers, monkeypatch):
    _create(client, admin_headers, title="任务一", priority="high")

    monkeypatch.setattr(assistant.llm, "configured", lambda db: True)

    def boom(*args, **kwargs):
        raise RuntimeError("模拟模型超时")

    monkeypatch.setattr(assistant.llm, "interpret", boom)
    data = _chat(client, admin_headers, "现在应该做什么？", sid="fallback-1")
    assert data["type"] == "answer"
    assert "任务一" in data["reply"]

    logs = client.get("/api/chat/logs", headers=admin_headers).json()["items"]
    log = next(item for item in logs if item["intent"] == "recommend")
    assert any(step["kind"] == "parse" for step in log["steps"])
    assert "回退本地规则" in next(step["detail"] for step in log["steps"] if step["kind"] == "parse")

    interactions = client.get(
        "/api/chat/llm-interactions", headers=admin_headers
    ).json()["items"]
    assert interactions and interactions[0]["success"] is False
    assert "模拟模型超时" in (interactions[0]["error"] or "")


def test_llm_plan_is_normalized_and_confirmed(client, admin_headers, monkeypatch):
    todo = _create(client, admin_headers, title="写周报", due_date="2026-12-20")

    monkeypatch.setattr(assistant.llm, "configured", lambda db: True)

    def fake_interpret(db, message, **kwargs):
        return {
            "intent": "postpone_todo",
            "keyword": "写周报",
            "days": 5,
            "reason": "用户要求延后",
            "_provider": "fake",
            "_model": "fake-model",
            "_raw": '{"intent":"postpone_todo"}',
            "_prompt": f"用户输入：{message}",
        }

    monkeypatch.setattr(assistant.llm, "interpret", fake_interpret)
    data = _chat(client, admin_headers, "把这个任务往后挪一挪", sid="llm-1")
    assert data["type"] == "confirm"
    assert data["action"]["kind"] == "postpone_todo"
    assert "2026-12-20 → 2026-12-25" in data["action"]["items"][0]["meta"]

    done = _confirm(
        client, admin_headers, "llm-1", data["action"]["action_id"], [todo["id"]]
    )
    assert "延后 5 天" in done["reply"]
    got = client.get(f"/api/todos/{todo['id']}", headers=admin_headers).json()
    assert got["due_date"] == "2026-12-25"

    interactions = client.get(
        "/api/chat/llm-interactions", headers=admin_headers
    ).json()["items"]
    assert interactions[0]["success"] is True
    assert interactions[0]["provider"] == "fake"
    logs = client.get("/api/chat/logs", headers=admin_headers).json()["items"]
    assert any(step["kind"] == "llm" for step in logs[0]["steps"])
