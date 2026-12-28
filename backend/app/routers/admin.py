import secrets as secure_random
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.consultation_events import notify
from app.db import get_db
from app.deps import require_admin
from app.models import AdminAudit, AppUser, PasswordRecoveryCode
from app.operations import overview
from app.security import RECOVERY_ALPHABET, RECOVERY_TTL_MINUTES, hash_recovery_code

router = APIRouter(prefix='/admin', tags=['平台管理'], dependencies=[Depends(require_admin)])


class Reason(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra='forbid')
    reason: str = Field(min_length=2, max_length=300)


class Activation(Reason):
    active: StrictBool


class Decision(Reason):
    status: Literal['approved', 'rejected']


def audit(db, actor, action, target, reason):
    db.add(AdminAudit(actor_id=actor.id, action=action, target=target, reason=reason))


def paged(db, statement, page, size=15):
    total = db.scalar(select(func.count()).select_from(statement.order_by(None).subquery()))
    rows = db.execute(statement.offset((page - 1) * size).limit(size)).mappings()
    return dict(total=total, items=[dict(row) for row in rows], size=size)


@router.get('/overview')
def dashboard(days: int = Query(7, ge=1, le=90), db: Session = Depends(get_db)):
    return overview(db, days)


@router.get('/users')
def users(page: int = Query(1, ge=1), keyword: str = Query('', max_length=64),
          role: Literal['user', 'doctor', 'admin'] | None = None, db: Session = Depends(get_db)):
    statement = select(AppUser.id, AppUser.username, AppUser.role, AppUser.hospital,
                       AppUser.created_at, AppUser.is_active).order_by(AppUser.id.desc())
    if keyword.strip():
        statement = statement.where(AppUser.username.icontains(keyword.strip(), autoescape=True))
    if role:
        statement = statement.where(AppUser.role == role)
    return paged(db, statement, page)


@router.patch('/users/{user_id}/activation')
def activate(user_id: int, body: Activation, db: Session = Depends(get_db),
             actor: AppUser = Depends(require_admin)):
    target = db.get(AppUser, user_id, with_for_update=True)
    if not target:
        raise HTTPException(404, '账号不存在')
    if target.role == 'admin' or actor.id == user_id:
        raise HTTPException(403, '管理员账号受保护')
    if target.is_active == body.active:
        raise HTTPException(409, '状态已变化，请刷新')
    target.is_active = body.active
    target.auth_version += 1
    audit(db, actor, '启用账号' if body.active else '停用账号', f'账号 #{user_id}', body.reason)
    db.commit()
    notify(user_id)
    return {'is_active': target.is_active}


@router.post('/users/{user_id}/recovery-code')
def issue_recovery_code(user_id: int, body: Reason, response: Response,
                        db: Session = Depends(get_db), actor: AppUser = Depends(require_admin)):
    target = db.get(AppUser, user_id, with_for_update=True)
    if not target:
        raise HTTPException(404, '账号不存在')
    if target.role == 'admin' or actor.id == user_id:
        raise HTTPException(403, '管理员账号不支持通过此方式找回')
    if not target.is_active:
        raise HTTPException(409, '账号已停用，请先启用账号')
    now = datetime.now(timezone.utc)
    db.execute(update(PasswordRecoveryCode).where(
        PasswordRecoveryCode.user_id == user_id, PasswordRecoveryCode.used_at.is_(None),
    ).values(used_at=now))
    code = ''.join(secure_random.choice(RECOVERY_ALPHABET) for _ in range(12))
    expires_at = now + timedelta(minutes=RECOVERY_TTL_MINUTES)
    db.add(PasswordRecoveryCode(user_id=user_id, code_hash=hash_recovery_code(code),
                                expires_at=expires_at))
    audit(db, actor, '发放密码找回码', f'账号 #{user_id}', body.reason)
    db.commit()
    response.headers['Cache-Control'] = 'no-store'
    response.headers['Pragma'] = 'no-cache'
    return {'username': target.username, 'recovery_code': code,
            'expires_at': expires_at}


@router.get('/audit')
def logs(page: int = Query(1, ge=1), db: Session = Depends(get_db)):
    return paged(db, select(AdminAudit.id, AdminAudit.created_at, AdminAudit.actor_id,
                            AdminAudit.action, AdminAudit.target, AdminAudit.reason)
                 .order_by(AdminAudit.id.desc()), page)


@router.get('/doctors')
def doctors(page: int = Query(1, ge=1), status: Literal['pending', 'approved', 'rejected'] | None = None,
            db: Session = Depends(get_db)):
    statement = select(AppUser.id, AppUser.username, AppUser.hospital, AppUser.created_at,
                       AppUser.doctor_status, AppUser.reviewed_at, AppUser.reviewed_by,
                       AppUser.review_reason, AppUser.is_active).where(AppUser.role == 'doctor')
    if status:
        statement = statement.where(AppUser.doctor_status == status)
    return paged(db, statement.order_by((AppUser.doctor_status == 'pending').desc(), AppUser.id.desc()), page)


@router.post('/doctors/{identity}/review')
def review_doctor(identity: int, body: Decision, db: Session = Depends(get_db),
                  actor: AppUser = Depends(require_admin)):
    doctor = db.get(AppUser, identity, with_for_update=True)
    if not doctor or doctor.role != 'doctor':
        raise HTTPException(404, '医生不存在')
    if not doctor.is_active or doctor.doctor_status != 'pending':
        raise HTTPException(409, '账号已停用或已审核，请刷新')
    doctor.doctor_status = body.status
    doctor.review_reason = body.reason
    doctor.reviewed_at = func.now()
    doctor.reviewed_by = actor.id
    audit(db, actor, '通过医生申请' if body.status == 'approved' else '驳回医生申请',
          f'医生 #{identity}', body.reason)
    db.commit()
    notify(identity)
    return {'doctor_status': body.status}
