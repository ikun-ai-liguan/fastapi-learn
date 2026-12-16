"""管理员面板：用户管理、角色权限配置。所有接口要求 user:manage 或 role:manage 等。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

import auth
import llm
import llm_config
import models
import schemas
from database import get_db

router = APIRouter(prefix="/api/admin", tags=["管理员"])


def PermissionCheck(perm: str):
    """便捷构造一个权限依赖：dependencies=[PermissionCheck("user:manage")]"""
    return Depends(auth.require_permission(perm))


# ---------- 用户管理 ----------


@router.get("/users", response_model=list[schemas.UserOut], dependencies=[PermissionCheck("user:manage")])
def list_users(
    q: str | None = Query(None, description="用户名模糊搜索"),
    db: Session = Depends(get_db),
    _: models.User = Depends(auth.get_current_user),
):
    stmt = select(models.User)
    if q:
        stmt = stmt.where(models.User.username.contains(q))
    stmt = stmt.order_by(models.User.id.desc())
    users = list(db.scalars(stmt))
    return [
        schemas.UserOut(
            id=u.id,
            username=u.username,
            display_name=u.display_name,
            email=u.email,
            is_active=u.is_active,
            is_superuser=u.is_superuser,
            roles=auth.user_roles(db, u),
            permissions=sorted(auth._load_user_permissions(db, u)),
        )
        for u in users
    ]


@router.post(
    "/users",
    response_model=schemas.UserOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[PermissionCheck("user:manage")],
)
def create_user(
    payload: schemas.UserCreateByAdmin,
    db: Session = Depends(get_db),
    _: models.User = Depends(auth.get_current_user),
):
    if auth.get_user_by_username(db, payload.username):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "用户名已存在")
    user = models.User(
        username=payload.username,
        display_name=payload.display_name or payload.username,
        email=payload.email,
        password_hash=auth.hash_password(payload.password),
        is_active=payload.is_active,
        is_superuser=payload.is_superuser,
    )
    db.add(user)
    db.flush()
    for role_name in payload.roles or []:
        role = db.scalar(select(models.Role).where(models.Role.name == role_name))
        if role:
            db.add(models.UserRole(user_id=user.id, role_id=role.id))
    db.commit()
    db.refresh(user)
    return _user_out(db, user)


@router.get("/users/{user_id}", response_model=schemas.UserOut, dependencies=[PermissionCheck("user:manage")])
def get_user(
    user_id: int,
    db: Session = Depends(get_db),
    _: models.User = Depends(auth.get_current_user),
):
    user = db.get(models.User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "用户不存在")
    return _user_out(db, user)


@router.patch("/users/{user_id}", response_model=schemas.UserOut, dependencies=[PermissionCheck("user:manage")])
def update_user(
    user_id: int,
    payload: schemas.UserUpdateByAdmin,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(auth.get_current_user),
):
    user = db.get(models.User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "用户不存在")
    # 不允许取消自己的 superuser（留个安全阀）
    if current_user.id == user_id and payload.is_superuser is False and user.is_superuser:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "不能在这里把自己降级为非 superuser，请通过改角色实现")

    if payload.display_name is not None:
        user.display_name = payload.display_name
    if payload.email is not None:
        user.email = payload.email
    if payload.is_active is not None:
        user.is_active = payload.is_active
    if payload.is_superuser is not None:
        user.is_superuser = payload.is_superuser
    if payload.new_password is not None:
        user.password_hash = auth.hash_password(payload.new_password)
    db.commit()
    db.refresh(user)
    return _user_out(db, user)


@router.delete("/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[PermissionCheck("user:manage")])
def delete_user(
    user_id: int,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(auth.get_current_user),
):
    if current_user.id == user_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "不能删除自己")
    user = db.get(models.User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "用户不存在")
    db.delete(user)
    db.commit()


# ---------- 角色分配 ----------


@router.put("/users/{user_id}/roles", response_model=schemas.UserOut, dependencies=[PermissionCheck("role:assign")])
def assign_roles(
    user_id: int,
    payload: schemas.UserRoleAssign,
    db: Session = Depends(get_db),
    _: models.User = Depends(auth.get_current_user),
):
    user = db.get(models.User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "用户不存在")

    # 校验角色名
    existing_names = {
        r.name for r in db.scalars(select(models.Role)).all()
    }
    invalid = [r for r in payload.roles if r not in existing_names]
    if invalid:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"无效角色：{invalid}")

    # 替换角色集合
    db.query(models.UserRole).filter(models.UserRole.user_id == user.id).delete()
    for role_name in payload.roles:
        role = db.scalar(select(models.Role).where(models.Role.name == role_name))
        if role:
            db.add(models.UserRole(user_id=user.id, role_id=role.id))
    db.commit()
    db.refresh(user)
    return _user_out(db, user)


# ---------- 角色 & 权限 ----------


@router.get("/roles", response_model=list[schemas.RoleOut], dependencies=[PermissionCheck("role:manage")])
def list_roles(
    db: Session = Depends(get_db),
    _: models.User = Depends(auth.get_current_user),
):
    roles = list(db.scalars(select(models.Role).order_by(models.Role.id)))
    result = []
    for role in roles:
        perms = [
            p.name
            for p in db.scalars(
                select(models.Permission)
                .join(models.RolePermission, models.RolePermission.permission_id == models.Permission.id)
                .where(models.RolePermission.role_id == role.id)
            )
        ]
        result.append(
            schemas.RoleOut(
                id=role.id,
                name=role.name,
                description=role.description,
                is_system=role.is_system,
                is_active=role.is_active,
                permissions=sorted(perms),
            )
        )
    return result


@router.post("/roles", response_model=schemas.RoleOut, status_code=status.HTTP_201_CREATED, dependencies=[PermissionCheck("role:manage")])
def create_role(
    payload: schemas.RoleCreate,
    db: Session = Depends(get_db),
    _: models.User = Depends(auth.get_current_user),
):
    if db.scalar(select(models.Role).where(models.Role.name == payload.name)):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "角色名已存在")
    role = models.Role(name=payload.name, description=payload.description, is_system=False)
    db.add(role)
    db.flush()
    for p_name in payload.permissions or []:
        perm = db.scalar(select(models.Permission).where(models.Permission.name == p_name))
        if perm:
            db.add(models.RolePermission(role_id=role.id, permission_id=perm.id))
    db.commit()
    db.refresh(role)
    return _role_out(db, role)


@router.put("/roles/{role_id}/permissions", response_model=schemas.RoleOut, dependencies=[PermissionCheck("role:manage")])
def set_role_permissions(
    role_id: int,
    payload: schemas.RolePermsUpdate,
    db: Session = Depends(get_db),
    _: models.User = Depends(auth.get_current_user),
):
    role = db.get(models.Role, role_id)
    if role is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "角色不存在")

    existing = {p.name for p in db.scalars(select(models.Permission))}
    invalid = [p for p in payload.permissions if p not in existing]
    if invalid:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"无效权限：{invalid}")

    db.query(models.RolePermission).filter(models.RolePermission.role_id == role.id).delete()
    for p_name in payload.permissions:
        perm = db.scalar(select(models.Permission).where(models.Permission.name == p_name))
        if perm:
            db.add(models.RolePermission(role_id=role.id, permission_id=perm.id))
    db.commit()
    db.refresh(role)
    return _role_out(db, role)


@router.delete("/roles/{role_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[PermissionCheck("role:manage")])
def delete_role(
    role_id: int,
    db: Session = Depends(get_db),
    _: models.User = Depends(auth.get_current_user),
):
    role = db.get(models.Role, role_id)
    if role is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "角色不存在")
    if role.is_system:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "预置角色不可删除")
    db.delete(role)
    db.commit()


@router.get("/permissions", response_model=list[schemas.PermissionOut], dependencies=[PermissionCheck("role:manage")])
def list_permissions(
    db: Session = Depends(get_db),
    _: models.User = Depends(auth.get_current_user),
):
    perms = list(db.scalars(select(models.Permission).order_by(models.Permission.name)))
    return [
        schemas.PermissionOut(
            id=p.id, name=p.name, description=p.description, is_system=p.is_system
        )
        for p in perms
    ]


# ---------- helpers ----------


def _user_out(db: Session, user: models.User) -> schemas.UserOut:
    return schemas.UserOut(
        id=user.id,
        username=user.username,
        display_name=user.display_name,
        email=user.email,
        is_active=user.is_active,
        is_superuser=user.is_superuser,
        roles=auth.user_roles(db, user),
        permissions=sorted(auth._load_user_permissions(db, user)),
    )


def _role_out(db: Session, role: models.Role) -> schemas.RoleOut:
    perms = [
        p.name
        for p in db.scalars(
            select(models.Permission)
            .join(models.RolePermission, models.RolePermission.permission_id == models.Permission.id)
            .where(models.RolePermission.role_id == role.id)
        )
    ]
    return schemas.RoleOut(
        id=role.id,
        name=role.name,
        description=role.description,
        is_system=role.is_system,
        is_active=role.is_active,
        permissions=sorted(perms),
    )


# ---------- 大模型 Provider 配置 ----------


def _provider_out(p: models.LLMProvider) -> schemas.LLMProviderOut:
    plain = llm_config.decrypt_key(p.api_key)
    return schemas.LLMProviderOut(
        id=p.id,
        name=p.name,
        type=p.type,
        base_url=p.base_url,
        default_model=p.default_model,
        is_active=p.is_active,
        is_default=p.is_default,
        sort_order=p.sort_order,
        has_key=bool(plain),
        masked_key=llm_config.mask_key(plain),
    )


def _clear_other_defaults(db: Session, except_id: int | None) -> None:
    stmt = select(models.LLMProvider).where(models.LLMProvider.is_default.is_(True))
    if except_id is not None:
        stmt = stmt.where(models.LLMProvider.id != except_id)
    for other in db.scalars(stmt):
        other.is_default = False


@router.get("/llm-providers", response_model=list[schemas.LLMProviderOut], dependencies=[PermissionCheck("llm:manage")])
def list_llm_providers(
    db: Session = Depends(get_db),
    _: models.User = Depends(auth.get_current_user),
):
    rows = list(
        db.scalars(
            select(models.LLMProvider).order_by(
                models.LLMProvider.sort_order, models.LLMProvider.id
            )
        )
    )
    return [_provider_out(p) for p in rows]


@router.post(
    "/llm-providers",
    response_model=schemas.LLMProviderOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[PermissionCheck("llm:manage")],
)
def create_llm_provider(
    payload: schemas.LLMProviderCreate,
    db: Session = Depends(get_db),
    _: models.User = Depends(auth.get_current_user),
):
    if db.scalar(select(models.LLMProvider).where(models.LLMProvider.name == payload.name)):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "provider 名称已存在")
    p = models.LLMProvider(
        name=payload.name,
        type=payload.type,
        base_url=payload.base_url,
        api_key=llm_config.encrypt_key(payload.api_key),
        default_model=payload.default_model,
        is_active=payload.is_active,
        is_default=payload.is_default,
        sort_order=payload.sort_order,
    )
    db.add(p)
    db.flush()
    if payload.is_default:
        _clear_other_defaults(db, except_id=p.id)
    db.commit()
    llm_config.invalidate_cache()
    db.refresh(p)
    return _provider_out(p)


@router.put("/llm-providers/{provider_id}", response_model=schemas.LLMProviderOut, dependencies=[PermissionCheck("llm:manage")])
def update_llm_provider(
    provider_id: int,
    payload: schemas.LLMProviderUpdate,
    db: Session = Depends(get_db),
    _: models.User = Depends(auth.get_current_user),
):
    p = db.get(models.LLMProvider, provider_id)
    if p is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "provider 不存在")
    if payload.name is not None and payload.name != p.name:
        if db.scalar(select(models.LLMProvider).where(models.LLMProvider.name == payload.name)):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "provider 名称已存在")
        p.name = payload.name
    if payload.type is not None:
        p.type = payload.type
    if payload.base_url is not None:
        p.base_url = payload.base_url
    if payload.default_model is not None:
        p.default_model = payload.default_model
    if payload.is_active is not None:
        p.is_active = payload.is_active
    if payload.sort_order is not None:
        p.sort_order = payload.sort_order
    # 空字符串 / None 表示不改 Key；非空才更新
    if payload.api_key:
        p.api_key = llm_config.encrypt_key(payload.api_key)
    if payload.is_default is True:
        p.is_default = True
        _clear_other_defaults(db, except_id=p.id)
    elif payload.is_default is False:
        p.is_default = False
    db.commit()
    llm_config.invalidate_cache()
    db.refresh(p)
    return _provider_out(p)


@router.delete("/llm-providers/{provider_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[PermissionCheck("llm:manage")])
def delete_llm_provider(
    provider_id: int,
    db: Session = Depends(get_db),
    _: models.User = Depends(auth.get_current_user),
):
    p = db.get(models.LLMProvider, provider_id)
    if p is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "provider 不存在")
    db.delete(p)
    db.commit()
    llm_config.invalidate_cache()


@router.post("/llm-providers/{provider_id}/default", response_model=schemas.LLMProviderOut, dependencies=[PermissionCheck("llm:manage")])
def set_default_provider(
    provider_id: int,
    db: Session = Depends(get_db),
    _: models.User = Depends(auth.get_current_user),
):
    p = db.get(models.LLMProvider, provider_id)
    if p is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "provider 不存在")
    _clear_other_defaults(db, except_id=p.id)
    p.is_default = True
    p.is_active = True
    db.commit()
    llm_config.invalidate_cache()
    db.refresh(p)
    return _provider_out(p)


@router.post("/llm-providers/{provider_id}/test", response_model=schemas.PingResponse, dependencies=[PermissionCheck("llm:manage")])
def test_llm_provider(
    provider_id: int,
    db: Session = Depends(get_db),
    _: models.User = Depends(auth.get_current_user),
):
    p = db.get(models.LLMProvider, provider_id)
    if p is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "provider 不存在")
    return llm.ping_provider(db, p.name)
