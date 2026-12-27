"""真人医生问诊：患者发起，医生接诊后双方通过消息交流。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import aliased
from sqlalchemy.orm import Session

from app.db import get_db
from app.consultation_events import notify, stream_updates
from app.deps import get_current_user as authenticated_user
from app.models import AppUser, Consultation, ConsultationMessage
from app.schemas import (ConsultationCreate, ConsultationMessageCreate,
                         ConsultationMessageResponse, ConsultationResponse)

router = APIRouter(prefix="/consultations", tags=["医生在线问诊"])
router.add_api_websocket_route('/events', stream_updates)


def get_current_user(user: AppUser = Depends(authenticated_user)) -> AppUser:
    if not user.can_consult:
        raise HTTPException(403, '当前账号没有问诊权限，医生须通过审核后接诊')
    return user


def _require_role(user: AppUser, role: str) -> None:
    if user.role != role:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="当前账号没有此操作权限")


def _owned_or_assigned(db: Session, user: AppUser, consultation_id: int, *, lock=False) -> Consultation:
    query = select(Consultation).where(Consultation.id == consultation_id)
    if lock:
        query = query.with_for_update()
    if user.role == "doctor":
        query = query.where(Consultation.doctor_id == user.id)
    else:
        query = query.where(Consultation.user_id == user.id)
    consultation = db.execute(query).scalar_one_or_none()
    if consultation is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail="问诊不存在或你无权查看")
    return consultation


def _summaries(db: Session, user: AppUser, condition) -> list[ConsultationResponse]:
    patient = aliased(AppUser)
    doctor = aliased(AppUser)
    message = ConsultationMessage
    latest = (select(message.content).where(message.consultation_id == Consultation.id)
              .order_by(message.id.desc()).limit(1).scalar_subquery())
    unread = (select(func.count(message.id)).where(message.consultation_id == Consultation.id,
              message.sender_id != user.id, message.read_at.is_(None)).scalar_subquery())
    rows = db.execute(select(Consultation, patient.username, doctor.username, doctor.hospital,
                             latest, unread)
                      .join(patient, patient.id == Consultation.user_id)
                      .outerjoin(doctor, doctor.id == Consultation.doctor_id)
                      .where(condition).order_by(Consultation.updated_at.desc(), Consultation.id.desc()))
    result = []
    for item, patient_name, doctor_name, hospital, preview, count in rows:
        waiting = user.role == 'doctor' and item.doctor_id is None
        result.append(ConsultationResponse(
            id=item.id, user_id=None if waiting else item.user_id, doctor_id=item.doctor_id,
            subject=f'待接诊问诊 #{item.id}' if waiting else item.subject, status=item.status,
            patient_name='待接诊' if waiting else patient_name, doctor_name=doctor_name,
            hospital=hospital, last_message=None if waiting else preview,
            unread_count=0 if waiting else count, updated_at=item.updated_at))
    return result


@router.post("", response_model=ConsultationResponse,
             status_code=status.HTTP_201_CREATED, summary="患者发起医生问诊")
def create_consultation(body: ConsultationCreate,
                        user: AppUser = Depends(get_current_user),
                        db: Session = Depends(get_db)) -> ConsultationResponse:
    _require_role(user, "user")
    consultation = Consultation(user_id=user.id, subject=body.subject.strip())
    db.add(consultation)
    db.flush()
    db.add(ConsultationMessage(consultation_id=consultation.id,
                               sender_id=user.id, content=body.content.strip()))
    db.commit()
    notify(user.id, queue_changed=True)
    return _summaries(db, user, Consultation.id == consultation.id)[0]


@router.get("", response_model=list[ConsultationResponse], summary="我的问诊 / 待接诊列表")
def list_consultations(user: AppUser = Depends(get_current_user),
                       db: Session = Depends(get_db)) -> list[ConsultationResponse]:
    if user.role == "doctor":
        condition = or_(Consultation.status == "open", Consultation.doctor_id == user.id)
    else:
        condition = Consultation.user_id == user.id
    return _summaries(db, user, condition)


@router.post("/{consultation_id}/accept", response_model=ConsultationResponse,
             summary="医生接诊")
def accept_consultation(consultation_id: int,
                        user: AppUser = Depends(get_current_user),
                        db: Session = Depends(get_db)) -> ConsultationResponse:
    _require_role(user, "doctor")
    result = db.execute(
        update(Consultation)
        .where(Consultation.id == consultation_id, Consultation.status == "open",
               Consultation.doctor_id.is_(None))
        .values(doctor_id=user.id, status="active", updated_at=func.now())
    )
    if result.rowcount != 1:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="该问诊已被其他医生接诊或已关闭")
    db.commit()
    summary = _summaries(db, user, Consultation.id == consultation_id)[0]
    notify(summary.user_id, queue_changed=True)
    return summary


@router.get("/{consultation_id}/messages",
            response_model=list[ConsultationMessageResponse], summary="查看问诊消息")
def list_messages(consultation_id: int,
                  after: int = Query(0, ge=0),
                  user: AppUser = Depends(get_current_user),
                  db: Session = Depends(get_db)) -> list[ConsultationMessageResponse]:
    consultation = _owned_or_assigned(db, user, consultation_id)
    rows = db.execute(
        select(ConsultationMessage, AppUser.username, AppUser.role)
        .join(AppUser, AppUser.id == ConsultationMessage.sender_id)
        .where(ConsultationMessage.consultation_id == consultation.id, ConsultationMessage.id > after)
        .order_by(ConsultationMessage.id).limit(500)
    ).all()
    return [ConsultationMessageResponse(
        id=message.id, consultation_id=message.consultation_id,
        sender_id=message.sender_id, sender_name=name, sender_role=role,
        content=message.content, created_at=message.created_at)
        for message, name, role in rows]


@router.post('/{consultation_id}/read', status_code=204, summary='确认已显示的消息')
def mark_read(consultation_id: int, through: int = Query(gt=0),
              user: AppUser = Depends(get_current_user), db: Session = Depends(get_db)) -> None:
    item = _owned_or_assigned(db, user, consultation_id)
    message = ConsultationMessage
    if not db.scalar(select(message.id).where(message.consultation_id == item.id, message.id == through)):
        raise HTTPException(404, '消息不存在')
    changed = db.execute(update(message).where(message.consultation_id == item.id,
                         message.id <= through, message.sender_id != user.id,
                         message.read_at.is_(None)).values(read_at=func.now())).rowcount
    db.commit()
    if changed:
        notify(user.id)


@router.post("/{consultation_id}/messages",
             response_model=ConsultationMessageResponse,
             status_code=status.HTTP_201_CREATED, summary="发送问诊消息")
def send_message(consultation_id: int, body: ConsultationMessageCreate,
                 user: AppUser = Depends(get_current_user),
                 db: Session = Depends(get_db)) -> ConsultationMessageResponse:
    consultation = _owned_or_assigned(db, user, consultation_id, lock=True)
    if consultation.status == "closed":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="问诊已结束，不能继续发送消息")
    if user.role == "doctor" and consultation.doctor_id != user.id:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="请先接诊，再回复患者")
    if user.role == "user" and consultation.status != "active":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="请等待医生接诊后再发送消息")
    message = ConsultationMessage(consultation_id=consultation.id,
                                  sender_id=user.id, content=body.content.strip())
    db.add(message)
    consultation.updated_at = func.now()
    db.commit()
    notify(consultation.user_id, consultation.doctor_id)
    return ConsultationMessageResponse(
        id=message.id, consultation_id=message.consultation_id,
        sender_id=user.id, sender_name=user.username, sender_role=user.role,
        content=message.content, created_at=message.created_at)


@router.post("/{consultation_id}/close", response_model=ConsultationResponse,
             summary="结束问诊")
def close_consultation(consultation_id: int,
                       user: AppUser = Depends(get_current_user),
                       db: Session = Depends(get_db)) -> ConsultationResponse:
    consultation = _owned_or_assigned(db, user, consultation_id, lock=True)
    if user.role == "doctor" and consultation.doctor_id != user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="只有接诊医生可以结束问诊")
    waiting = consultation.status == 'open'
    consultation.status = "closed"
    consultation.updated_at = func.now()
    db.commit()
    notify(consultation.user_id, consultation.doctor_id, queue_changed=waiting)
    return _summaries(db, user, Consultation.id == consultation.id)[0]
