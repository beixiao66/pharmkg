"""认证接口：注册与登录（决策 #24）。"""

from __future__ import annotations

import hmac
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.consultation_events import notify
from app.db import get_db
from app.deps import get_current_user
from app.models import AppUser, PasswordRecoveryCode
from app.schemas import (LoginRequest, PasswordRecoveryRequest, RegisterRequest, TokenResponse,
                         UserResponse)
from app.security import (RECOVERY_MAX_ATTEMPTS, create_access_token, hash_password,
                          hash_recovery_code, verify_password)

router = APIRouter(prefix="/auth", tags=["认证"])


@router.post('/password-recovery', summary='使用管理员发放的一次性找回码重设密码')
def recover_password(body: PasswordRecoveryRequest, response: Response, db: Session = Depends(get_db)):
    user = db.execute(select(AppUser).where(AppUser.username == body.username)
                      .with_for_update()).scalar_one_or_none()
    now = datetime.now(timezone.utc)
    recovery = None
    if user and user.is_active and user.role in ('user', 'doctor'):
        recovery = db.execute(select(PasswordRecoveryCode).where(
            PasswordRecoveryCode.user_id == user.id,
            PasswordRecoveryCode.used_at.is_(None),
            PasswordRecoveryCode.expires_at > now,
            PasswordRecoveryCode.attempts < RECOVERY_MAX_ATTEMPTS,
        ).order_by(PasswordRecoveryCode.id.desc()).with_for_update()).scalars().first()
    if not recovery or not hmac.compare_digest(recovery.code_hash, hash_recovery_code(body.code)):
        if recovery:
            recovery.attempts += 1
            db.commit()
        raise HTTPException(400, '找回码无效或已过期，请联系管理员重新核验')
    recovery.used_at = now
    db.execute(update(PasswordRecoveryCode).where(
        PasswordRecoveryCode.user_id == user.id, PasswordRecoveryCode.used_at.is_(None),
    ).values(used_at=now))
    user.password_hash = hash_password(body.new_password)
    user.auth_version += 1
    db.commit()
    notify(user.id)
    response.headers['Cache-Control'] = 'no-store'
    return {'message': '密码已重设，请使用新密码登录'}


def _token_response(user: AppUser) -> TokenResponse:
    settings = get_settings()
    return TokenResponse(
        access_token=create_access_token(user.id, user.username, user.auth_version),
        expires_in=settings.jwt_expire_minutes * 60,
        user_id=user.id,
        username=user.username,
        role=user.role or "user",
        hospital=user.hospital,
        doctor_status=user.doctor_status, review_reason=user.review_reason,
    )


@router.post("/register", response_model=TokenResponse,
             status_code=status.HTTP_201_CREATED, summary="注册并直接登录")
def register(body: RegisterRequest, db: Session = Depends(get_db)) -> TokenResponse:
    """注册。

    ⚠️ **用户名重复靠数据库唯一约束判，不靠"先查再插"**：
    两个并发注册请求都能通过"查一下有没有"，然后一个插入成功、另一个撞约束。
    先查再插只是把竞态窗口缩小，并没有消除它。这里直接插，接住 ``IntegrityError``。
    """
    if body.role == "doctor" and not (body.hospital or "").strip():
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                            detail="医生注册需要填写所属医院")
    user = AppUser(username=body.username,
                   password_hash=hash_password(body.password),
                   role=body.role,
                   doctor_status='pending' if body.role == 'doctor' else None,
                   hospital=(body.hospital.strip() if body.role == "doctor" else None))
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail=f"用户名 {body.username!r} 已存在")
    db.refresh(user)
    return _token_response(user)


@router.post("/login", response_model=TokenResponse, summary="登录")
def login(body: LoginRequest, db: Session = Depends(get_db)) -> TokenResponse:
    """登录。

    ⚠️ 用户不存在与密码错误**返回同一句话**：分开提示等于送给攻击者一个
    "这个用户名存不存在"的探测接口。
    """
    user = db.execute(select(AppUser).where(AppUser.username == body.username)
                      ).scalar_one_or_none()
    if user is None or not verify_password(body.password, user.password_hash):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED,
                            detail="用户名或密码不正确")
    if not user.is_active:
        raise HTTPException(403, '账号已停用，请联系管理员')
    return _token_response(user)


@router.get("/me", response_model=UserResponse, summary="当前登录用户")
def me(user: AppUser = Depends(get_current_user)) -> UserResponse:
    return UserResponse(id=user.id, username=user.username, role=user.role or "user",
                        hospital=user.hospital,
                        doctor_status=user.doctor_status, review_reason=user.review_reason,
                        population_tags=list(user.population_tags or []),
                        allergy_history=list(user.allergy_history or []),
                        created_at=user.created_at)
