"""个人服药记录：只读写当前用户主动登记的数据。"""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_current_user
from app.models import AppUser, MedicationRecord, MedicineBox
from app.schemas import (MedicationRecordCreate, MedicationRecordList,
                         MedicationRecordResponse)

router = APIRouter(prefix="/medication-records", tags=["个人服药记录"])


def _response(record: MedicationRecord) -> MedicationRecordResponse:
    return MedicationRecordResponse(
        id=record.id, drug_id=record.drug_id, drug_name=record.drug_name_snapshot,
        taken_at=record.taken_at, dosage=record.dosage, note=record.note,
        created_at=record.created_at)


def _aware_utc(value: datetime | None, label: str) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None or value.utcoffset() is None:
        raise HTTPException(status_code=422, detail=f"{label}必须包含时区")
    return value.astimezone(timezone.utc)


@router.get("", response_model=MedicationRecordList, summary="我的服药记录")
def list_records(start: datetime | None = Query(default=None, description="起始时间（含）"),
                 end: datetime | None = Query(default=None, description="结束时间（不含）"),
                 limit: int = Query(default=20, ge=1, le=100),
                 user: AppUser = Depends(get_current_user),
                 db: Session = Depends(get_db)) -> MedicationRecordList:
    range_start = _aware_utc(start, "起始时间")
    range_end = _aware_utc(end, "结束时间")
    if range_start and range_end and range_start >= range_end:
        raise HTTPException(status_code=422, detail="起始时间必须早于结束时间")
    filters = [MedicationRecord.user_id == user.id]
    if range_start:
        filters.append(MedicationRecord.taken_at >= range_start)
    if range_end:
        filters.append(MedicationRecord.taken_at < range_end)
    total = db.scalar(select(func.count(MedicationRecord.id)).where(*filters)) or 0
    rows = db.execute(
        select(MedicationRecord).where(*filters)
        .order_by(MedicationRecord.taken_at.desc(), MedicationRecord.id.desc())
        .limit(limit)
    ).scalars().all()
    return MedicationRecordList(items=[_response(row) for row in rows], total=total)


@router.post("", response_model=MedicationRecordResponse,
             status_code=status.HTTP_201_CREATED, summary="登记一次服药")
def create_record(body: MedicationRecordCreate,
                  user: AppUser = Depends(get_current_user),
                  db: Session = Depends(get_db)) -> MedicationRecordResponse:
    item = db.execute(select(MedicineBox).where(
        MedicineBox.user_id == user.id, MedicineBox.drug_id == body.drug_id,
    )).scalar_one_or_none()
    if item is None:
        raise HTTPException(status_code=404, detail="药箱里没有这个药，请先加入药箱")
    if body.taken_at > datetime.now(timezone.utc):
        raise HTTPException(status_code=422, detail="服药时间不能晚于当前时间")
    record = MedicationRecord(
        user_id=user.id, drug_id=item.drug_id,
        drug_name_snapshot=item.drug_name_snapshot, taken_at=body.taken_at,
        dosage=body.dosage, note=body.note)
    db.add(record)
    db.commit()
    db.refresh(record)
    return _response(record)


@router.delete("/{record_id}", status_code=status.HTTP_204_NO_CONTENT,
               summary="删除我的服药记录")
def delete_record(record_id: int, user: AppUser = Depends(get_current_user),
                  db: Session = Depends(get_db)) -> None:
    result = db.execute(delete(MedicationRecord).where(
        MedicationRecord.id == record_id, MedicationRecord.user_id == user.id))
    if not result.rowcount:
        db.rollback()
        raise HTTPException(status_code=404, detail="服药记录不存在或无权删除")
    db.commit()
