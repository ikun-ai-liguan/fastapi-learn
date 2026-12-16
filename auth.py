"""认证与 RBAC：JWT + bcrypt + 权限门禁。

用法示例：
    @router.post("/todos")
    def create(
        payload: TodoCreate,
        db: Session = Depends(get_db),
        user: User = Depends(get_current_user),  # 要求登录
        _: None = Depends(require_permission("todo:create")),  # 要求权限
    ):
        ...

JWT 配置从环境变量读：JWT_SECRET / JWT_ALGORITHM (默认 HS256) / JWT_EXPIRE_MINUTES (默认 1440)
密码哈希：passlib[bcrypt]
"""

from __future__ import annotations

import os
import time
from datetime import datetime, timedelta, timezone
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from passlib.context import CryptContext
from sqlalchemy import select
from sqlalchemy.orm import Session

import models
from database import get_db

# 确保 .env 在读取 JWT 配置前已经加载（llm 模块自带轻量 dotenv 加载器）
try:
    from llm import load_dotenv

    load_dotenv()
except Exception:  # pragma: no cover - 加载失败不影响默认配置
    pass

# ---------- 配置 ----------

JWT_SECRET = os.getenv("JWT_SECRET", "dev-only-secret-key-please-change-in-production-2026")
JWT_ALGORITHM = os.getenv("JWT_ALGORITHM", "HS256")
JWT_EXPIRE_MINUTES = int(os.getenv("JWT_EXPIRE_MINUTES", "1440"))  # 24h

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
bearer = HTTPBearer(auto_error=False)


# ---------- 密码 ----------


def hash_password(plain: str) -> str:
    return pwd_context.hash(plain)


def verify_password(plain: str, hashed: str) -> bool:
    return pwd_context.verify(plain, hashed)


# ---------- JWT ----------


def create_token(user: models.User) -> str:
    now = datetime.now(timezone.utc)
    exp = now + timedelta(minutes=JWT_EXPIRE_MINUTES)
    payload = {
        "sub": str(user.id),
        "username": user.username,
        "exp": exp,
        "iat": now,
        # 版本号：将来如果 token 格式变了可以做校验
        "v": 1,
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)


def decode_token(token: str) -> dict:
    try:
        return jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "登录已过期，请重新登录") from exc
    except jwt.InvalidTokenError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "无效的令牌") from exc


# ---------- 用户查找 ----------


def get_user_by_id(db: Session, user_id: int) -> models.User | None:
    return db.get(models.User, user_id)


def get_user_by_username(db: Session, username: str) -> models.User | None:
    return db.scalar(select(models.User).where(models.User.username == username))


def authenticate(db: Session, username: str, password: str) -> models.User | None:
    user = get_user_by_username(db, username)
    if user is None or not verify_password(password, user.password_hash):
        return None
    if not user.is_active:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "账号已被禁用")
    return user


# ---------- 权限计算 ----------


def _load_user_permissions(db: Session, user: models.User) -> set[str]:
    """加载用户所有 effective 权限（UserRole→Role→RolePermission→Permission）。"""
    stmt = (
        select(models.Permission.name)
        .join(models.RolePermission, models.RolePermission.permission_id == models.Permission.id)
        .join(models.Role, models.Role.id == models.RolePermission.role_id)
        .join(models.UserRole, models.UserRole.role_id == models.Role.id)
        .where(models.UserRole.user_id == user.id, models.Role.is_active.is_(True))
    )
    return set(db.scalars(stmt))


def user_has_permission(db: Session, user: models.User, perm: str) -> bool:
    if not user.is_active:
        return False
    # 超级管理员直接放行
    if user.is_superuser:
        return True
    return perm in _load_user_permissions(db, user)


def user_roles(db: Session, user: models.User) -> list[str]:
    stmt = (
        select(models.Role.name)
        .join(models.UserRole, models.UserRole.role_id == models.Role.id)
        .where(models.UserRole.user_id == user.id)
    )
    return list(db.scalars(stmt))


# ---------- FastAPI 依赖 ----------


def _extract_token(creds: HTTPAuthorizationCredentials | None) -> str | None:
    if creds and creds.credentials:
        return creds.credentials
    # 也支持 ?token=xxx 方便开发工具（Swagger UI 里 Bearer 不方便时用）
    return None


def get_current_user(
    request: Request,
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    db: Session = Depends(get_db),
) -> models.User:
    """从 Authorization: Bearer <token> 解析出用户；未登录返回 401。"""
    # 优先读自定义头 X-Auth-Token：部分托管平台的网关会改写/截断 Authorization 头，
    # 导致 Bearer token 到手即失效；Authorization 与 ?token= 仍保留兼容本地调试与 Swagger。
    token = (
        request.headers.get("x-auth-token")
        or _extract_token(creds)
        or request.query_params.get("token")
    )
    if not token:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            detail="未登录",
            headers={"WWW-Authenticate": "Bearer"},
        )

    payload = decode_token(token)
    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "令牌缺少 sub 字段")

    try:
        user_id_int = int(user_id)
    except (TypeError, ValueError):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "令牌 sub 无效")

    user = get_user_by_id(db, user_id_int)
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "用户不存在")
    if not user.is_active:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "账号已被禁用")
    return user


def require_permission(perm: str):
    """返回一个 FastAPI 依赖，检查当前用户是否拥有指定权限。"""

    def _check(
        current_user: models.User = Depends(get_current_user),
        db: Session = Depends(get_db),
    ) -> None:
        if not user_has_permission(db, current_user, perm):
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                detail=f"缺少权限：{perm}",
            )
        return None

    return _check


def require_superuser(
    current_user: models.User = Depends(get_current_user),
) -> None:
    if not current_user.is_superuser:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "需要超级管理员权限")


# ---------- 可选登录（匿名访问兼容） ----------


def get_optional_user(
    request: Request,
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    db: Session = Depends(get_db),
) -> models.User | None:
    """有 token 就解析，没有就返回 None（老接口匿名兼容用）。"""
    token = (
        request.headers.get("x-auth-token")
        or _extract_token(creds)
        or request.query_params.get("token")
    )
    if not token:
        return None
    try:
        payload = decode_token(token)
        user_id = payload.get("sub")
        if user_id:
            return get_user_by_id(db, int(user_id))
    except Exception:
        return None
    return None
