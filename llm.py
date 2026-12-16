"""大模型语义解析：从数据库读取管理员配置的多个 provider，前端可切换。

每个 provider 由 llm_config 管理（name 唯一，作为模型选择前缀 name::model）。
- ollama 型：走原生 HTTP（/v1/chat/completions），无需 openai 包、无需 key
- ark / openai 型：走 OpenAI SDK（base_url + api_key 来自 provider 配置）

interpret(db, ...) 未配置任何可用 provider 时返回 None，assistant 自动回退本地规则。
"""

from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
from typing import Any

import llm_config
from llm_config import ProviderConfig

# ---------- 常量（仅用于首次从 .env 生成默认 provider 的兜底） ----------

ARK_DEFAULT_BASE_URL = "https://ark.cn-beijing.volces.com/api/v3"
ARK_DEFAULT_MODEL = "doubao-seed-2-1-lite-260915"
OLLAMA_DEFAULT_BASE_URL = "http://localhost:11434/v1"


def _ollama_native(base_url: str) -> str:
    """把 OpenAI 兼容地址 http://host:11434/v1 还原为原生地址 http://host:11434。"""
    b = (base_url or "").rstrip("/")
    if b.endswith("/v1"):
        b = b[:-3]
    return b or "http://localhost:11434"


# ---------- .env 加载（保留，供 seed_from_env 读取） ----------


def load_dotenv(path=None) -> None:
    import os
    from pathlib import Path

    env_path = Path(path) if path else Path(__file__).resolve().parent / ".env"
    if not env_path.is_file():
        return
    try:
        lines = env_path.read_text(encoding="utf-8-sig").splitlines()
    except OSError:
        return
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].strip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip()
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key):
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        if key not in os.environ:
            os.environ[key] = value


load_dotenv()


# ---------- SYSTEM_PROMPT ----------

SYSTEM_PROMPT = """你是「待办助手」的语义解析器，负责把用户的任意一句自然语言解析成结构化 JSON。只输出一个 JSON 对象，不要输出解释或代码块。

可用 intent：
- recommend：询问现在该做什么、下一步做什么、请求任务推荐
- stats：统计待办数量或分布
- search：查询、列出、筛选待办（只读）
- create_todo：新增待办，可以一次新增多条
- update_todo：修改已有待办的标题、描述、优先级或截止日期
- postpone_todo：把已有待办的截止日期延后 N 天
- delete_old_completed：删除若干天前完成的待办
- clear_completed：清除全部已完成待办
- delete_todo：删除指定或符合条件的待办
- toggle_todo：把待办标记为完成 / 未完成
- answer：基于给出的待办数据回答用户的问题
- irrelevant：与待办管理系统无关的输入（闲聊、写代码、问天气、通用知识等）

请只输出这些字段（没有的用空字符串、空数组、null 或默认值）：
intent：上述之一
keyword：用于匹配标题或描述的关键字，可为空
titles：create_todo 要新增的标题数组，可多条
target_ids：用户明确指向某条待办时，从「当前待办」里选出对应编号
updates：update_todo 要修改的字段，例如 {"title": "新标题", "priority": "high", "due_date": "2026-12-20"}，没提到的字段省略；due_date 用 YYYY-MM-DD
filters：附加筛选条件 {"completed": true/false/null, "priority": "low/normal/high/null"}
days：正整数。delete_old_completed 表示「多少天前完成」，用户没说默认 30；postpone_todo 表示「延后多少天」，用户没说时填 0 并设置 needs_clarification=true
completed：toggle_todo 的目标状态（true=标记完成，false=标记未完成）
reply：answer / irrelevant 时给用户看的回答
needs_clarification：信息不足时为 true
question：needs_clarification 为 true 时给用户的一句追问
reason：一句话说明你的理解

规则：
- 用户一次提到多件事时，放进 titles 数组，不要合并成一条。
- 标题保留时间、地点等限定词（例如「今天开产品评审会」）。
- 只说了「开会」「讨论」这类没有具体内容的话时，needs_clarification=true，并给出 question。
- 用户明确指代某条待办（例如「把写周报删掉」）优先填 target_ids；不确定时用 keyword 模糊匹配。
- 「删除 N 天前 / 一个月前的完成事项」→ delete_old_completed，days 分别填 N / 30。
- 「删除所有已完成」→ clear_completed。
- 「把 X 标记完成 / 未完成」→ toggle_todo，completed 表示目标状态。
- 「把 X 延后 / 推迟 N 天」「X 的截止日期往后推 N 天」→ postpone_todo，keyword 填 X，days 填 N；用户没给天数时 needs_clarification=true，question 问「要延后多少天？」。
- 「把 X 的截止日期改到 2026-12-20」→ update_todo，updates.due_date 填 YYYY-MM-DD。
- 与待办完全无关的输入 → irrelevant，并在 reply 里礼貌说明你只负责待办管理，不要强行解析成待办操作。
- answer 必须基于「当前待办」数据回答，不要编造不存在的待办。
- 如果这次是在补充上一轮追问的信息，要结合原始任务重新判断 intent。
"""


EXTRACT_PROMPT = """你是一个待办提取助手。从用户提供的文本中提取所有明确的待办 / 任务 / 行动项，返回一个 JSON 数组。

每个元素格式：{"title": "标题", "priority": "high|normal|low", "description": "可选描述"}
- title 必填，不超过 100 字，保留关键限定词（时间、地点、对象）
- priority 只能是 high / normal / low，默认 normal
- description 可选，不超过 2000 字
- 只提取明确的行动项，不要提取纯描述、闲聊、已完成的背景陈述
- 同一件事只输出一条，避免语义重复的条目
- 没有可提取的待办时返回空数组 []
- 只返回 JSON 数组本身，不要输出解释、代码块或多余文字
"""


# ---------- Provider 解析 ----------


def _resolve(db, model: str | None) -> tuple[ProviderConfig | None, str]:
    """根据前端传入的 model（可能带 name:: 前缀）解析出要用的 provider 与真实模型名。"""
    if model and "::" in model:
        name, real = model.split("::", 1)
        p = llm_config.get_provider(db, name.strip())
        if p is not None and p.is_active and real.strip():
            return p, real.strip()
    p = llm_config.get_default_provider(db)
    if p is None:
        return None, ""
    model_name = p.default_model
    if p.type == "ollama" and not model_name:
        listed = _ollama_list_models(_ollama_native(p.base_url))
        model_name = listed[0]["name"] if listed else "qwen3.5:4b"
    if not model_name:
        return None, ""
    return p, model_name


# ---------- 对外接口 ----------


def configured(db) -> bool:
    """是否存在可用的 provider（用于决定走模型还是回退规则）。"""
    return bool(llm_config.get_providers(db))


def default_selection(db) -> str:
    """默认选中项，形如 '本地 Ollama::qwen3.5:4b'；没有可用 provider 时返回空串。"""
    models = list_models(db)
    for m in models:
        if m.get("default"):
            return m["name"]
    return models[0]["name"] if models else ""


def list_models(db) -> list[dict]:
    """返回前端可选模型列表，每项 name 带 provider 前缀：'name::model'。"""
    result: list[dict] = []
    providers = llm_config.get_providers(db)
    default_name = llm_config.get_default_provider(db)
    default_name = default_name.name if default_name else None
    for p in providers:
        is_default_provider = p.name == default_name
        if p.type == "ollama":
            listed = _ollama_list_models(_ollama_native(p.base_url))
            if listed:
                for i, m in enumerate(listed):
                    result.append({
                        "name": f"{p.name}::{m['name']}",
                        "provider": p.name,
                        "type": "ollama",
                        "size": m.get("size", ""),
                        "default": bool(is_default_provider and (m.get("default") or i == 0)),
                    })
            elif p.default_model:
                result.append({
                    "name": f"{p.name}::{p.default_model}",
                    "provider": p.name,
                    "type": "ollama",
                    "default": is_default_provider,
                })
        else:  # ark / openai
            model = p.default_model
            if model:
                result.append({
                    "name": f"{p.name}::{model}",
                    "provider": p.name,
                    "type": p.type,
                    "default": is_default_provider,
                })
    return result


def providers_summary(db) -> list[dict]:
    """给前端状态徽章用：[{name, type, is_default, configured}]。"""
    out = []
    for p in llm_config.get_providers(db, include_inactive=True):
        out.append({
            "name": p.name,
            "type": p.type,
            "is_default": p.is_default,
            "is_active": p.is_active,
            "has_key": bool(p.api_key) or p.type == "ollama",
        })
    return out


def ping_provider(db, name: str, timeout: float = 3.0) -> dict:
    """对指定 provider 做一次连通性测试。"""
    p = llm_config.get_provider(db, name)
    if p is None:
        return {"ok": False, "latency_ms": 0.0, "error": f"未找到配置：{name}"}
    if p.type == "ollama":
        return _ping_get(_ollama_native(p.base_url) + "/api/tags", None, timeout)
    if not p.api_key:
        return {"ok": False, "latency_ms": 0.0, "error": "未配置 API Key"}
    return _ping_get(p.base_url.rstrip("/") + "/models", p.api_key, timeout)


# ---------- 模型列表 / 连通性底层 ----------


def _ollama_list_models(native_url: str) -> list[dict]:
    req = urllib.request.Request(native_url + "/api/tags", method="GET")
    try:
        with urllib.request.urlopen(req, timeout=3) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError):
        return []
    result = []
    for item in data.get("models", []) or []:
        n = item.get("name") or item.get("model")
        if not n:
            continue
        details = item.get("details") or {}
        result.append({"name": n, "size": details.get("parameter_size") or ""})
    return result


def _ping_get(url: str, api_key: str | None, timeout: float) -> dict:
    t0 = time.perf_counter()
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            ok = resp.status in (200, 201)
            error = None if ok else f"HTTP {resp.status}"
    except urllib.error.HTTPError as exc:
        # 401/403/404/405 说明网络可达，只是鉴权或接口路径问题
        ok = exc.code in (401, 403, 404, 405)
        error = None if ok else f"HTTP {exc.code}"
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        ok = False
        error = str(exc).split(":")[-1].strip() or type(exc).__name__
    return {"ok": ok, "latency_ms": round((time.perf_counter() - t0) * 1000, 1), "error": error}


# ---------- 调用 ----------


def interpret(
    db,
    message: str,
    *,
    context: str | None = None,
    snapshot: str | None = None,
    model: str | None = None,
) -> dict | None:
    """让大模型把一句话解析成结构化意图；未配置或调用失败时返回 None。"""
    provider, use_model = _resolve(db, model)
    if provider is None:
        return None

    parts: list[str] = []
    if snapshot:
        parts.append(f"当前待办数据：\n{snapshot}")
    if context:
        parts.append(
            "这是一次需要补充信息的任务。\n"
            f"原始任务：{context}\n"
            f"用户补充：{message}\n"
            "请结合原始任务和补充信息重新解析。"
        )
    else:
        parts.append(f"用户输入：{message}")
    user_content = "\n\n".join(parts)

    if provider.type == "ollama":
        raw = _ollama_chat(_ollama_native(provider.base_url), use_model, user_content)
    else:
        raw = _openai_chat(provider.base_url, provider.api_key, use_model, user_content)

    data = _extract_json(raw)
    data["_model"] = use_model
    data["_provider"] = provider.name
    data["_raw"] = raw
    data["_prompt"] = user_content
    return data


def _extract_json(raw: str) -> dict:
    text = (raw or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start >= 0 and end > start:
            return json.loads(text[start: end + 1])
        raise


def _ollama_chat(native_url: str, model: str, user_content: str, system_prompt: str = SYSTEM_PROMPT) -> str:
    """用原生 HTTP 调用 Ollama 的 OpenAI 兼容端点（无需 openai 包）。"""
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_content},
        ],
        "temperature": 0.1,
        "stream": False,
    }
    url = native_url + "/v1/chat/completions"
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url, data=data, headers={"Content-Type": "application/json"}, method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=180) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace") if exc.fp else ""
        raise RuntimeError(f"Ollama HTTP {exc.code}: {detail[:300]}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise RuntimeError(f"Ollama 连接失败: {exc}") from exc

    choices = body.get("choices") or []
    if not choices:
        raise RuntimeError(
            f"Ollama 响应缺少 choices: {json.dumps(body, ensure_ascii=False)[:200]}"
        )
    msg = choices[0].get("message") or {}
    content = (msg.get("content") or "").strip()
    if not content:
        content = (msg.get("reasoning_content") or "").strip()
    return content


def _openai_chat(base_url: str, api_key: str, model: str, user_content: str, system_prompt: str = SYSTEM_PROMPT) -> str:
    """调用任意 OpenAI 兼容接口（Ark / OpenAI 等），使用 OpenAI SDK（延迟 import）。"""
    try:
        from openai import OpenAI
    except ImportError as exc:
        raise RuntimeError(
            "缺少 openai 包，请 pip install openai"
        ) from exc
    client = OpenAI(base_url=base_url, api_key=api_key, timeout=120)
    response = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_content},
        ],
        temperature=0.1,
    )
    return response.choices[0].message.content or ""


def _extract_json_array(raw: str) -> list[dict]:
    """从模型回复里解析出 JSON 数组；解析失败返回空列表。"""
    text = (raw or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()
    try:
        value = json.loads(text)
        return value if isinstance(value, list) else []
    except json.JSONDecodeError:
        start, end = text.find("["), text.rfind("]")
        if start >= 0 and end > start:
            try:
                value = json.loads(text[start : end + 1])
                return value if isinstance(value, list) else []
            except json.JSONDecodeError:
                return []
        return []


def extract_todos(db, text: str, *, model: str | None = None) -> dict | None:
    """让大模型从任意文本中提取待办列表。

    返回 {"items": [...], "_raw":..., "_prompt":..., "_model":..., "_provider":...}；
    未配置可用 provider 时返回 None。
    """
    provider, use_model = _resolve(db, model)
    if provider is None:
        return None
    user_content = f"请从以下文本中提取待办事项，返回 JSON 数组：\n\n{text}"
    if provider.type == "ollama":
        raw = _ollama_chat(
            _ollama_native(provider.base_url), use_model, user_content, system_prompt=EXTRACT_PROMPT
        )
    else:
        raw = _openai_chat(
            provider.base_url, provider.api_key, use_model, user_content, system_prompt=EXTRACT_PROMPT
        )
    items = _extract_json_array(raw)
    return {
        "items": items,
        "_raw": raw,
        "_prompt": user_content,
        "_model": use_model,
        "_provider": provider.name,
    }


# 兼容旧引用：某些地方可能 import 了这些名字，保留为别名（基于 DB 的默认 provider）
def current_provider(db=None) -> str:
    if db is None:
        return "ollama"
    p = llm_config.get_default_provider(db)
    return p.type if p else "ollama"


def default_model(db=None) -> str:
    return default_selection(db) if db is not None else ""
