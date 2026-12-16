"""注册 / 登录 / 我的信息。"""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

import auth
import models
import schemas
from database import get_db

router = APIRouter(prefix="/api/auth", tags=["认证"])


@router.post("/register", response_model=schemas.UserOut, status_code=status.HTTP_201_CREATED)
def register(payload: schemas.UserRegister, db: Session = Depends(get_db)):
    """注册新用户。默认自动分配 'user' 角色。"""
    existing = auth.get_user_by_username(db, payload.username)
    if existing:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "用户名已存在")

    user = models.User(
        username=payload.username,
        display_name=payload.display_name or payload.username,
        email=payload.email,
        password_hash=auth.hash_password(payload.password),
    )
    db.add(user)
    db.flush()

    # 自动分配 user 角色
    role = db.scalar(select(models.Role).where(models.Role.name == "user"))
    if role:
        db.add(models.UserRole(user_id=user.id, role_id=role.id))

    db.commit()
    db.refresh(user)
    return _serialize_user(db, user)


@router.post("/login", response_model=schemas.Token)
def login(payload: schemas.LoginRequest, db: Session = Depends(get_db)):
    """用户名 + 密码登录，返回 JWT。"""
    user = auth.authenticate(db, payload.username, payload.password)
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "用户名或密码错误")
    return {"access_token": auth.create_token(user), "token_type": "bearer"}


@router.get("/me", response_model=schemas.UserOut)
def me(
    db: Session = Depends(get_db),
    user: models.User = Depends(auth.get_current_user),
):
    """当前登录用户自己的信息。"""
    return _serialize_user(db, user)


@router.put("/me", response_model=schemas.UserOut)
def update_me(
    payload: schemas.UserUpdateMe,
    db: Session = Depends(get_db),
    user: models.User = Depends(auth.get_current_user),
):
    """修改自己的显示名 / 邮箱 / 密码。"""
    if payload.display_name is not None:
        user.display_name = payload.display_name
    if payload.email is not None:
        user.email = payload.email
    if payload.new_password is not None:
        if payload.old_password is None or not auth.verify_password(payload.old_password, user.password_hash):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "原密码不对")
        user.password_hash = auth.hash_password(payload.new_password)
    db.commit()
    db.refresh(user)
    return _serialize_user(db, user)


def _serialize_user(db: Session, user: models.User) -> schemas.UserOut:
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
