"""管理员成分映射审核。只审核有来源的精确候选，不自动接受名称相似项。"""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import require_admin
from app.ingredient_governance import (EvidenceUnavailable, GraphUnavailable, MappingError,
                                        validate_record, verified_csv_drugs, write_to_graph)
from app.models import AppUser, IngredientReview
from app.routers.admin import Decision, Reason, audit, paged

router = APIRouter(prefix='/admin', tags=['平台管理'], dependencies=[Depends(require_admin)])
VIEW = (IngredientReview.id, IngredientReview.drug, IngredientReview.ingredient, IngredientReview.english,
        IngredientReview.ddinter_id, IngredientReview.source, IngredientReview.status, IngredientReview.reason,
        IngredientReview.proposed_by, IngredientReview.reviewed_by, IngredientReview.reviewed_at,
        IngredientReview.sync_status, IngredientReview.synced_at, IngredientReview.sync_error,
        IngredientReview.created_at)


class Proposal(Reason):
    drug: str = Field(min_length=1, max_length=160)
    ingredient: str = Field(min_length=1, max_length=120)
    english: str = Field(min_length=1, max_length=200)
    ddinter_id: str = Field(min_length=1, max_length=32)
    source: str = Field(min_length=1, max_length=500)


def as_dict(row):
    return {column.key: getattr(row, column.key) for column in VIEW}


def evidence(row):
    payload = dict(drug=row.drug, ingredient=row.ingredient, english=row.english,
                   ddinter_id=row.ddinter_id, source=row.source)
    try:
        return validate_record(payload)
    except EvidenceUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc
    except MappingError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get('/ingredients')
def ingredients(page: int = Query(1, ge=1),
                status: Literal['pending', 'approved', 'rejected'] | None = None,
                db: Session = Depends(get_db)):
    statement = select(*VIEW)
    if status:
        statement = statement.where(IngredientReview.status == status)
    return paged(db, statement.order_by(IngredientReview.id.desc()), page)


@router.post('/ingredients')
def propose(body: Proposal, db: Session = Depends(get_db), actor: AppUser = Depends(require_admin)):
    clean = evidence(body)
    try:
        if clean['drug'] in verified_csv_drugs():
            raise HTTPException(409, '该药品已在本地基线成分清单中')
    except EvidenceUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc
    if db.scalar(select(IngredientReview.id).where(IngredientReview.drug == clean['drug'])):
        raise HTTPException(409, '该药品已有审核记录，请查看现有记录')
    row = IngredientReview(**clean, status='pending', proposed_by=actor.id, reason=body.reason)
    db.add(row)
    audit(db, actor, '新增成分候选', f'成分候选：{clean["drug"]}', body.reason)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, '该药品已有审核记录，请刷新') from exc
    return as_dict(row)


@router.post('/ingredients/{identity}/review')
def review(identity: int, body: Decision, db: Session = Depends(get_db),
           actor: AppUser = Depends(require_admin)):
    row = db.get(IngredientReview, identity, with_for_update=True)
    if not row:
        raise HTTPException(404, '成分候选不存在')
    if row.status != 'pending':
        raise HTTPException(409, '该候选已审核，请刷新')
    if body.status == 'approved':
        try:
            if row.drug in verified_csv_drugs():
                raise HTTPException(409, '该药品已在本地基线成分清单中')
            write_to_graph(evidence(row), apply=False)
        except MappingError as exc:
            raise HTTPException(422, str(exc)) from exc
        except (GraphUnavailable, EvidenceUnavailable) as exc:
            raise HTTPException(503, str(exc)) from exc
        row.status = 'approved'
        row.sync_status, row.sync_error = 'not_synced', None
    else:
        row.status, row.sync_status = 'rejected', 'not_synced'
    row.reason, row.reviewed_by, row.reviewed_at = body.reason, actor.id, func.now()
    audit(db, actor, '批准成分映射' if body.status == 'approved' else '驳回成分映射',
          f'成分候选 #{identity}：{row.drug}', body.reason)
    db.commit()
    if body.status == 'rejected':
        return as_dict(row)
    return sync(identity, body.reason, db, actor)


@router.post('/ingredients/{identity}/sync')
def retry_sync(identity: int, body: Reason, db: Session = Depends(get_db),
               actor: AppUser = Depends(require_admin)):
    row = db.get(IngredientReview, identity)
    if not row:
        raise HTTPException(404, '成分候选不存在')
    if row.status != 'approved':
        raise HTTPException(409, '仅已批准的映射可以同步')
    return sync(identity, body.reason, db, actor)


def sync(identity, reason, db, actor):
    db.execute(select(func.pg_advisory_xact_lock(71656003)))
    row = db.get(IngredientReview, identity, with_for_update=True)
    if row.status != 'approved':
        raise HTTPException(409, '仅已批准的映射可以同步')
    if row.sync_status == 'synced':
        return as_dict(row)
    try:
        write_to_graph(as_dict(row))
    except (MappingError, EvidenceUnavailable, GraphUnavailable) as exc:
        message = str(exc)[:300]
        row.sync_status, row.sync_error = 'failed', message
        audit(db, actor, '成分同步失败', f'成分候选 #{identity}：{row.drug}', message[:300])
        db.commit()
        return as_dict(row)
    row.sync_status, row.synced_at, row.sync_error = 'synced', func.now(), None
    audit(db, actor, '同步成分到图谱', f'成分候选 #{identity}：{row.drug}', reason)
    db.commit()
    return as_dict(row)
