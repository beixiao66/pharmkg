"""管理员成分映射审核。只审核有来源的精确候选，不自动接受名称相似项。"""
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import require_admin
from app.ingredient_governance import (EvidenceUnavailable, GraphUnavailable, MappingError,
                                        baseline_rows, validate_record, verified_csv_drugs, write_to_graph)
from app.models import AppUser, IngredientReview
from app.routers.admin import Decision, Reason, audit, paged

router = APIRouter(prefix='/admin', tags=['平台管理'], dependencies=[Depends(require_admin)])
VIEW = (IngredientReview.id, IngredientReview.drug, IngredientReview.ingredient, IngredientReview.english,
        IngredientReview.ddinter_id, IngredientReview.source, IngredientReview.status, IngredientReview.reason,
        IngredientReview.proposed_by, IngredientReview.reviewed_by, IngredientReview.reviewed_at,
        IngredientReview.sync_status, IngredientReview.synced_at, IngredientReview.sync_error,
        IngredientReview.created_at, IngredientReview.components, IngredientReview.revision, IngredientReview.complete)


class Component(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra='forbid')
    ingredient: str = Field('', max_length=120)
    english: str = Field('', max_length=200)
    ddinter_id: str = Field('', max_length=32)


class Proposal(Component):
    drug: str = Field(min_length=1, max_length=160)
    source: str = Field('', max_length=500)
    components: list[Component] | None = Field(None, max_length=32)
    reason: str = Field('', max_length=300)
    status: Literal['draft', 'pending'] = 'pending'
    complete: StrictBool = False
    revision: int = Field(1, ge=1)


class ReviewDecision(Decision):
    revision: int = Field(1, ge=1)


def as_dict(row):
    return {column.key: getattr(row, column.key) for column in VIEW}


def evidence(payload):
    try:
        return validate_record(payload)
    except EvidenceUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc
    except MappingError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get('/ingredients')
def ingredients(page: int = Query(1, ge=1),
                status: Literal['draft', 'pending', 'approved', 'rejected', 'baseline'] | None = None,
                db: Session = Depends(get_db)):
    if status == 'baseline':
        try:
            rows = baseline_rows()
        except EvidenceUnavailable as exc:
            raise HTTPException(503, str(exc)) from exc
        items = [dict(id='B'+str(index), drug=item['drug'], status='baseline', source=item['source'],
                      components=[{key: item[key] for key in Component.model_fields}])
                 for index, item in enumerate(rows, 1)]
        return dict(total=len(items), size=15, items=items[(page-1)*15:page*15])
    statement = select(*VIEW)
    if status:
        statement = statement.where(IngredientReview.status == status)
    return paged(db, statement.order_by(IngredientReview.id.desc()), page)


@router.post('/ingredients')
def propose(body: Proposal, db: Session = Depends(get_db), actor: AppUser = Depends(require_admin)):
    return save(body, db, actor)


@router.put('/ingredients/{identity}')
def amend(identity: int, body: Proposal, db: Session = Depends(get_db), actor: AppUser = Depends(require_admin)):
    row = db.get(IngredientReview, identity, with_for_update=True)
    if not row:
        raise HTTPException(404, '成分候选不存在')
    if row.drug != body.drug or row.status == 'approved' or body.revision != row.revision:
        raise HTTPException(409, '药品不可更名、已批准或资料已更新，请刷新')
    return save(body, db, actor, row)


def save(body, db, actor, row=None):
    if body.components is not None and any(getattr(body, key) for key in Component.model_fields):
        raise HTTPException(422, '请勿混用单项和列表字段')
    parts = ([part.model_dump() for part in body.components] if body.components is not None
             else [body.model_dump(include=set(Component.model_fields))])
    if body.status == 'pending':
        if not parts or len(body.reason) < 2:
            raise HTTPException(422, '请补全成分并填写至少两字的登记理由')
        evidence(dict(drug=body.drug, components=parts, source=body.source, complete=body.complete))
    try:
        if body.drug in verified_csv_drugs():
            raise HTTPException(409, '该药品已在本地基线成分清单中')
    except EvidenceUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc
    action = '新增成分候选' if row is None else '更新成分候选'
    if row is None:
        row = IngredientReview(drug=body.drug)
        db.add(row)
    else:
        row.revision += 1
    row.components, row.source, row.reason = parts, body.source, body.reason
    row.proposed_by, row.status = actor.id, body.status
    row.complete = body.complete
    row.reviewed_by = row.reviewed_at = None
    for field in Component.model_fields:
        setattr(row, field, parts[0][field] if len(parts) == 1 else None)
    audit(db, actor, '保存成分草稿' if row.status == 'draft' else action,
          f'成分候选：{row.drug}', body.reason or '暂存资料')
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, '该药品已有记录，请在原记录点击「补充资料」') from exc
    return as_dict(row)


@router.post('/ingredients/{identity}/review')
def review(identity: int, body: ReviewDecision, db: Session = Depends(get_db),
           actor: AppUser = Depends(require_admin)):
    row = db.get(IngredientReview, identity, with_for_update=True)
    if not row:
        raise HTTPException(404, '成分候选不存在')
    if row.status != 'pending' or row.revision != body.revision:
        raise HTTPException(409, '候选状态或版本已变更，请刷新后复核')
    if body.status == 'approved':
        try:
            if row.drug in verified_csv_drugs():
                raise HTTPException(409, '该药品已在本地基线成分清单中')
            evidence(as_dict(row))
            write_to_graph(as_dict(row), apply=False)
        except MappingError as exc:
            raise HTTPException(422, str(exc)) from exc
        except (GraphUnavailable, EvidenceUnavailable) as exc:
            raise HTTPException(503, str(exc)) from exc
        row.status = 'approved'
        row.sync_status, row.sync_error = 'not_synced', None
    else:
        row.status, row.sync_status = 'rejected', 'not_synced'
    row.reason, row.reviewed_by, row.reviewed_at = body.reason, actor.id, func.now()
    row.revision += 1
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
