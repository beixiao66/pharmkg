"""真人医生问诊：患者发起，医生接诊后双方通过消息交流。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_current_user
from app.models import AppUser, Consultation, ConsultationMessage
from app.schemas import (ConsultationCreate, ConsultationMessageCreate,
                         ConsultationMessageResponse, ConsultationResponse)

router = APIRouter(prefix="/consultations", tags=["医生在线问诊"])


def _require_role(user: AppUser, role: str) -> None:
    if user.role != role:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="当前账号没有此操作权限")


def _owned_or_assigned(db: Session, user: AppUser, consultation_id: int) -> Consultation:
    query = select(Consultation).where(Consultation.id == consultation_id)
    if user.role == "doctor":
        query = query.where(or_(Consultation.doctor_id == user.id,
                                Consultation.status == "open"))
    else:
        query = query.where(Consultation.user_id == user.id)
    consultation = db.execute(query).scalar_one_or_none()
    if consultation is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail="问诊不存在或你无权查看")
    return consultation


def _response(db: Session, consultation: Consultation) -> ConsultationResponse:
    patient = db.get(AppUser, consultation.user_id)
    doctor = db.get(AppUser, consultation.doctor_id) if consultation.doctor_id else None
    last_message = db.execute(
        select(ConsultationMessage.content)
        .where(ConsultationMessage.consultation_id == consultation.id)
        .order_by(ConsultationMessage.id.desc()).limit(1)
    ).scalar_one_or_none()
    return ConsultationResponse(
        id=consultation.id, user_id=consultation.user_id,
        doctor_id=consultation.doctor_id, subject=consultation.subject,
        status=consultation.status, patient_name=patient.username if patient else "已注销用户",
        doctor_name=doctor.username if doctor else None,
        hospital=doctor.hospital if doctor else None,
        last_message=last_message, updated_at=consultation.updated_at)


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
    db.refresh(consultation)
    return _response(db, consultation)


@router.get("", response_model=list[ConsultationResponse], summary="我的问诊 / 待接诊列表")
def list_consultations(user: AppUser = Depends(get_current_user),
                       db: Session = Depends(get_db)) -> list[ConsultationResponse]:
    if user.role == "doctor":
        query = select(Consultation).where(
            or_(Consultation.status == "open", Consultation.doctor_id == user.id))
    else:
        query = select(Consultation).where(Consultation.user_id == user.id)
    rows = db.execute(query.order_by(Consultation.updated_at.desc()).limit(100)
                      ).scalars().all()
    return [_response(db, row) for row in rows]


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
        .values(doctor_id=user.id, status="active")
    )
    if result.rowcount != 1:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="该问诊已被其他医生接诊或已关闭")
    db.commit()
    consultation = db.get(Consultation, consultation_id)
    return _response(db, consultation)


@router.get("/{consultation_id}/messages",
            response_model=list[ConsultationMessageResponse], summary="查看问诊消息")
def list_messages(consultation_id: int,
                  user: AppUser = Depends(get_current_user),
                  db: Session = Depends(get_db)) -> list[ConsultationMessageResponse]:
    consultation = _owned_or_assigned(db, user, consultation_id)
    rows = db.execute(
        select(ConsultationMessage, AppUser.username, AppUser.role)
        .join(AppUser, AppUser.id == ConsultationMessage.sender_id)
        .where(ConsultationMessage.consultation_id == consultation.id)
        .order_by(ConsultationMessage.id).limit(500)
    ).all()
    return [ConsultationMessageResponse(
        id=message.id, consultation_id=message.consultation_id,
        sender_id=message.sender_id, sender_name=name, sender_role=role,
        content=message.content, created_at=message.created_at)
        for message, name, role in rows]


@router.post("/{consultation_id}/messages",
             response_model=ConsultationMessageResponse,
             status_code=status.HTTP_201_CREATED, summary="发送问诊消息")
def send_message(consultation_id: int, body: ConsultationMessageCreate,
                 user: AppUser = Depends(get_current_user),
                 db: Session = Depends(get_db)) -> ConsultationMessageResponse:
    consultation = _owned_or_assigned(db, user, consultation_id)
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
    db.commit()
    db.refresh(message)
    consultation.updated_at = message.created_at
    db.commit()
    return ConsultationMessageResponse(
        id=message.id, consultation_id=message.consultation_id,
        sender_id=user.id, sender_name=user.username, sender_role=user.role,
        content=message.content, created_at=message.created_at)


@router.post("/{consultation_id}/close", response_model=ConsultationResponse,
             summary="结束问诊")
def close_consultation(consultation_id: int,
                       user: AppUser = Depends(get_current_user),
                       db: Session = Depends(get_db)) -> ConsultationResponse:
    consultation = _owned_or_assigned(db, user, consultation_id)
    if user.role == "doctor" and consultation.doctor_id != user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="只有接诊医生可以结束问诊")
    consultation.status = "closed"
    db.commit()
    db.refresh(consultation)
    return _response(db, consultation)
