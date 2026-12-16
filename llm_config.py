"""LLM provider 配置层：从数据库读取管理员配置的模型接入，API Key 用 Fernet 加密存储。

调用方统一通过这里拿到可用的 provider 配置，llm.py 只负责真正的 HTTP 调用。
当数据库没有任何 provider 时，seed_from_env() 会从环境变量生成一份默认配置，
让老部署无缝迁移到「界面管理」模式。
"""

from __future__ import annotations

import base64
import hashlib
import os
import threading
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

import models

# ---------- 缓存 ----------
# 避免每次请求都查库；管理员修改 provider 后调用 invalidate_cache() 清空。
_cache_lock = threading.Lock()
_providers_cache: list["ProviderConfig"] | None = None


@dataclass
class ProviderConfig:
    id: int
    name: str
    type: str  # ollama | ark | openai
    base_url: str
    api_key: str  # 解密后的明文（ollama 为空）
    default_model: str
    is_default: bool
    is_active: bool


# ---------- 加密 ----------


def _fernet():
    try:
        from cryptography.fernet import Fernet
    except ImportError:
        return None
    secret = (
        os.getenv("LLM_SECRET")
        or os.getenv("JWT_SECRET")
        or "fastapi-learn-default-secret"
    )
    key = base64.urlsafe_b64encode(hashlib.sha256(secret.encode("utf-8")).digest())
    return Fernet(key)


def encrypt_key(plain: str | None) -> str | None:
    """加密 API Key 后入库；空值返回 None。缺 cryptography 时降级为 base64（仅开发环境）。"""
    if not plain:
        return None
    f = _fernet()
    if f is None:
        return "b64:" + base64.b64encode(plain.encode("utf-8")).decode("ascii")
    return f.encrypt(plain.encode("utf-8")).decode("ascii")


def decrypt_key(cipher: str | None) -> str:
    if not cipher:
        return ""
    if cipher.startswith("b64:"):
        try:
            return base64.b64decode(cipher[4:]).decode("utf-8")
        except Exception:
            return ""
    f = _fernet()
    if f is None:
        return ""
    try:
        return f.decrypt(cipher.encode("utf-8")).decode("utf-8")
    except Exception:
        return ""


def mask_key(plain: str) -> str:
    """给前端展示用的脱敏 Key：保留前 4 后 4。"""
    if not plain:
        return ""
    if len(plain) <= 8:
        return "*" * len(plain)
    return plain[:4] + "*" * (len(plain) - 8) + plain[-4:]


# ---------- 缓存失效 ----------


def invalidate_cache() -> None:
    global _providers_cache
    with _cache_lock:
        _providers_cache = None


# ---------- 读取 ----------


def get_providers(db: Session, include_inactive: bool = False) -> list[ProviderConfig]:
    global _providers_cache
    with _cache_lock:
        cached = _providers_cache
    if cached is not None:
        return [p for p in cached if p.is_active] if not include_inactive else list(cached)

    stmt = select(models.LLMProvider)
    if not include_inactive:
        stmt = stmt.where(models.LLMProvider.is_active.is_(True))
    stmt = stmt.order_by(models.LLMProvider.sort_order, models.LLMProvider.id)
    rows = list(db.scalars(stmt))
    result = [
        ProviderConfig(
            id=p.id,
            name=p.name,
            type=p.type,
            base_url=p.base_url,
            api_key=decrypt_key(p.api_key),
            default_model=p.default_model,
            is_default=p.is_default,
            is_active=p.is_active,
        )
        for p in rows
    ]
    with _cache_lock:
        _providers_cache = result
    return (
        [p for p in result if p.is_active] if not include_inactive else result
    )


def get_provider(db: Session, name: str) -> ProviderConfig | None:
    for p in get_providers(db, include_inactive=True):
        if p.name == name:
            return p
    return None


def get_default_provider(db: Session) -> ProviderConfig | None:
    active = get_providers(db)
    if not active:
        return None
    for p in active:
        if p.is_default:
            return p
    return active[0]


def has_any(db: Session) -> bool:
    return db.scalar(select(models.LLMProvider.id).limit(1)) is not None


# ---------- 从环境变量同步默认 provider（首次启动） ----------


def seed_from_env(db: Session) -> None:
    """根据 .env 同步默认 provider。

    - 空库：写入 Ollama（默认）与可选的 Ark，保证老部署无缝迁移到 DB 配置
    - 已有配置：如果 .env 里补填了 ARK_API_KEY，而库里还没有 ark provider，
      自动补一条，避免「填了 Key 却仍显示无可用模型」
    """
    if has_any(db):
        _add_missing_ark(db)
        return

    # 延迟 import，避免与 llm 的循环导入
    from llm import (  # noqa: PLC0415
        ARK_DEFAULT_BASE_URL,
        ARK_DEFAULT_MODEL,
        OLLAMA_DEFAULT_BASE_URL,
    )

    ollama_url = os.getenv("OLLAMA_BASE_URL") or OLLAMA_DEFAULT_BASE_URL
    db.add(
        models.LLMProvider(
            name="本地 Ollama",
            type="ollama",
            base_url=ollama_url,
            api_key=None,
            default_model=os.getenv("OLLAMA_MODEL") or "",
            is_active=True,
            is_default=True,
            sort_order=0,
        )
    )
    ark_key = os.getenv("ARK_API_KEY")
    if ark_key:
        db.add(
            models.LLMProvider(
                name="火山方舟",
                type="ark",
                base_url=os.getenv("ARK_BASE_URL") or ARK_DEFAULT_BASE_URL,
                api_key=encrypt_key(ark_key),
                default_model=os.getenv("ARK_MODEL") or ARK_DEFAULT_MODEL,
                is_active=True,
                is_default=False,
                sort_order=1,
            )
        )
    db.commit()
    invalidate_cache()


def _add_missing_ark(db: Session) -> None:
    """库里已有配置时，把 .env 后补的 ARK_API_KEY 落成一条 provider。"""
    ark_key = os.getenv("ARK_API_KEY")
    if not ark_key:
        return
    if db.scalar(select(models.LLMProvider).where(models.LLMProvider.type == "ark")):
        return

    from llm import ARK_DEFAULT_BASE_URL, ARK_DEFAULT_MODEL  # noqa: PLC0415

    # 原来的默认 provider 若不可用（Ollama 且未配置模型），让火山方舟做默认
    default = db.scalar(
        select(models.LLMProvider).where(models.LLMProvider.is_default.is_(True))
    )
    make_default = default is None or (
        default.type == "ollama" and not default.default_model
    )
    if make_default and default is not None:
        default.is_default = False
    db.add(
        models.LLMProvider(
            name="火山方舟",
            type="ark",
            base_url=os.getenv("ARK_BASE_URL") or ARK_DEFAULT_BASE_URL,
            api_key=encrypt_key(ark_key),
            default_model=os.getenv("ARK_MODEL") or ARK_DEFAULT_MODEL,
            is_active=True,
            is_default=make_default,
            sort_order=1,
        )
    )
    db.commit()
    invalidate_cache()
