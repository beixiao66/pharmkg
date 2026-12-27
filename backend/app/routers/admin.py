from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.consultation_events import notify
from app.db import get_db
from app.deps import require_admin
from app.models import AdminAudit, AppUser

router = APIRouter(prefix='/admin', tags=['平台管理'], dependencies=[Depends(require_admin)])


class Reason(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra='forbid')
    reason: str = Field(min_length=2, max_length=300)


class Activation(Reason):
    active: StrictBool


def audit(db, actor, action, target, reason):
    db.add(AdminAudit(actor_id=actor.id, action=action, target=target, reason=reason))


def paged(db, statement, page, size=15):
    total = db.scalar(select(func.count()).select_from(statement.order_by(None).subquery()))
    rows = db.execute(statement.offset((page - 1) * size).limit(size)).mappings()
    return dict(total=total, items=[dict(row) for row in rows], size=size)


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


@router.get('/audit')
def logs(page: int = Query(1, ge=1), db: Session = Depends(get_db)):
    return paged(db, select(AdminAudit.id, AdminAudit.created_at, AdminAudit.actor_id,
                            AdminAudit.action, AdminAudit.target, AdminAudit.reason)
                 .order_by(AdminAudit.id.desc()), page)
