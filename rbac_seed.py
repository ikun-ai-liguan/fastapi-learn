"""启动时自动 seed RBAC 基础数据：权限点 + 预置角色 + 首个 admin。

幂等：已存在的权限/角色/用户不会重复创建。
默认 admin 用户名 "admin"，密码 "admin123"（首次启动时创建，可在前端/API 修改）。
"""

from __future__ import annotations

import os

from sqlalchemy import select
from sqlalchemy.orm import Session

import models
from auth import hash_password

# ---------- 预置权限 ----------

PRESET_PERMISSIONS: list[tuple[str, str]] = [
    ("todo:read", "查看待办列表/详情/统计"),
    ("todo:create", "新增待办"),
    ("todo:update", "修改待办 / 切换完成"),
    ("todo:delete", "删除单条待办"),
    ("todo:clear_completed", "清除已完成"),
    ("chat:use", "使用自然语言助手"),
    ("auth:me", "查看自己的信息"),
    ("user:manage", "用户增删改查"),
    ("role:manage", "角色权限配置"),
    ("role:assign", "给用户分配角色"),
    ("llm:manage", "管理大模型配置与 API Key"),
]

# 每个角色的默认权限
ROLE_DEFAULT_PERMS: dict[str, list[str]] = {
    "admin": [p for p, _ in PRESET_PERMISSIONS],  # 全部
    "user": [
        "todo:read",
        "todo:create",
        "todo:update",
        "chat:use",
        "auth:me",
    ],
    "viewer": ["todo:read", "auth:me"],
}


def seed_rbac(db: Session) -> None:
    """确保权限点、角色、角色-权限绑定存在（幂等）。"""
    # 1. 权限点
    perm_map: dict[str, models.Permission] = {}
    for name, desc in PRESET_PERMISSIONS:
        perm = db.scalar(select(models.Permission).where(models.Permission.name == name))
        if perm is None:
            perm = models.Permission(name=name, description=desc, is_system=True)
            db.add(perm)
            db.flush()
        perm_map[name] = perm

    # 2. 角色 + 绑定权限
    role_map: dict[str, models.Role] = {}
    for role_name in ("admin", "user", "viewer"):
        role = db.scalar(select(models.Role).where(models.Role.name == role_name))
        if role is None:
            desc = {
                "admin": "系统管理员（所有权限）",
                "user": "普通用户（增改待办）",
                "viewer": "只读用户（只能看）",
            }[role_name]
            role = models.Role(name=role_name, description=desc, is_system=True)
            db.add(role)
            db.flush()
        role_map[role_name] = role

        # 绑定权限（幂等）
        existing_perm_ids = {rp.permission_id for rp in db.scalars(
            select(models.RolePermission).where(models.RolePermission.role_id == role.id)
        )}
        for p_name in ROLE_DEFAULT_PERMS[role_name]:
            perm = perm_map[p_name]
            if perm.id not in existing_perm_ids:
                db.add(models.RolePermission(role_id=role.id, permission_id=perm.id))

    db.commit()

    # 3. 默认 admin 用户
    admin_username = os.getenv("ADMIN_USERNAME", "admin")
    admin_password = os.getenv("ADMIN_PASSWORD", "admin123")

    admin_user = db.scalar(select(models.User).where(models.User.username == admin_username))
    admin_role = role_map["admin"]
    if admin_user is None:
        admin_user = models.User(
            username=admin_username,
            display_name="默认管理员",
            password_hash=hash_password(admin_password),
            is_active=True,
            is_superuser=True,
        )
        db.add(admin_user)
        db.flush()
        db.add(models.UserRole(user_id=admin_user.id, role_id=admin_role.id))
        db.commit()


def seed_if_empty(db: Session) -> None:
    """原 seed.py 里的入口，保留兼容：先调 seed_rbac 再调业务 seed。"""
    from seed import seed_if_empty as _biz_seed  # noqa: PLC0415  循环导入但只在被调用时发生

    seed_rbac(db)
    _biz_seed(db)
