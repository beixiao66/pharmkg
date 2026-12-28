"""会话与消息接口——**L5 落库就靠这一组**（§6.1 第 ⑥ 步）。

L5 的每一轮要落五样东西：原问题、改写后的问题、Cypher、证据、回答。
其中"回答"是 ``role=assistant`` 那条消息的 ``content``，
其余三项挂在同一个 ``MessageCreate`` 上。

⚠️ **所有查询都带 ``user_id`` 条件**，不做"先按 id 取、再比 owner"。
后者只要有一条路径忘了比，就是越权读别人的会话；前者从 SQL 层就不可能取错。
查不到时返回 404 而不是 403——403 等于告诉对方"这个 id 是存在的"。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_current_user
from app.models import AppUser, Conversation, Message
from app.schemas import (Clarification, ConversationCreate, ConversationResponse,
                         MessageCreate, MessageResponse, TurnCreate)

router = APIRouter(prefix="/conversations", tags=["会话"])

#: 会话标题取首条问题的前 N 字（§6.2：不必额外调 LLM）。
TITLE_CHARS = 20


def _get_owned(db: Session, user: AppUser, conv_id: int, *, lock=False) -> Conversation:
    statement = select(Conversation).where(Conversation.id == conv_id, Conversation.user_id == user.id)
    conv = db.scalar(statement.with_for_update() if lock else statement)
    if conv is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND,
                            detail="会话不存在")
    return conv


def _to_response(db: Session, conv: Conversation) -> ConversationResponse:
    n = db.execute(select(func.count(Message.id))
                   .where(Message.conversation_id == conv.id)).scalar() or 0
    return ConversationResponse(id=conv.id, title=conv.title,
                                created_at=conv.created_at,
                                updated_at=conv.updated_at, message_count=n)


@router.post("", response_model=ConversationResponse,
             status_code=status.HTTP_201_CREATED, summary="新建会话")
def create_conversation(body: ConversationCreate,
                        user: AppUser = Depends(get_current_user),
                        db: Session = Depends(get_db)) -> ConversationResponse:
    conv = Conversation(user_id=user.id, title=body.title)
    db.add(conv)
    db.commit()
    db.refresh(conv)
    return _to_response(db, conv)


@router.get("", response_model=list[ConversationResponse],
            summary="我的会话列表（按最近活跃）")
def list_conversations(limit: int = Query(default=50, ge=1, le=200),
                       user: AppUser = Depends(get_current_user),
                       db: Session = Depends(get_db)) -> list[ConversationResponse]:
    rows = db.execute(
        select(Conversation).where(Conversation.user_id == user.id)
        .order_by(Conversation.updated_at.desc()).limit(limit)
    ).scalars().all()
    return [_to_response(db, c) for c in rows]


@router.get("/{conv_id}/messages", response_model=list[MessageResponse],
            summary="取会话消息（默认全部，按时间正序）")
def list_messages(conv_id: int,
                  limit: int = Query(default=200, ge=1, le=200),
                  user: AppUser = Depends(get_current_user),
                  db: Session = Depends(get_db)) -> list[MessageResponse]:
    """取消息。

    ⚠️ **默认 `limit` 从 6 改成了 200**（原来 6 = 3 轮）。原因是一起真实的
    静默截断 bug：这个默认值本来是给「L5 上下文窗口只要最近 3 轮」设计的，
    但**前端从来没用它取上下文**（上下文由页面在内存里拼好后 POST 给 /ask），
    前端复用它来**显示完整历史**——于是用户的第 4 轮之前全部消失，
    而界面上没有任何提示（会话列表里那条会话显示「(18) 条」，
    点开却只有最后 3 轮，自相矛盾）。

    教训：**一个接口的默认值若同时服务"取上下文"和"做展示"两种语义，一定会错一边**。
    现在默认取全部（上限 200 = 100 轮）；需要少数几条的调用方显式写 `limit=N`
    （`l7_selftest.py` 就有 `limit=1` 的用例）。

    返回的是**最近** N 条，但按**时间正序**排列——模型看到的顺序必须是对话顺序，
    倒着喂进去会让它把最新的一轮当成最早的一轮。
    """
    conv = _get_owned(db, user, conv_id)
    rows = db.execute(
        select(Message).where(Message.conversation_id == conv.id)
        .order_by(Message.id.desc()).limit(limit)
    ).scalars().all()
    return [MessageResponse.model_validate(m) for m in reversed(rows)]


@router.post("/{conv_id}/messages", response_model=MessageResponse,
             status_code=status.HTTP_201_CREATED, summary="追加一条消息（L5 落库）")
def append_message(conv_id: int, body: MessageCreate,
                   user: AppUser = Depends(get_current_user),
                   db: Session = Depends(get_db)) -> MessageResponse:
    """追加一条消息，并刷新会话的 ``updated_at``。

    ``updated_at`` 必须跟着动：会话列表是**按最近活跃**排的，
    不回写的话用户刚聊过的会话会沉到底下。
    """
    conv = _get_owned(db, user, conv_id, lock=True)
    msg = _append(db, conv, body)
    db.commit()
    return MessageResponse.model_validate(msg)


def _append(db: Session, conv: Conversation, body: MessageCreate) -> Message:
    msg = Message(conversation_id=conv.id, role=body.role, content=body.content,
                  rewritten_query=body.rewritten_query, cypher=body.cypher,
                  evidence=body.evidence,
                  clarification=body.clarification.model_dump()
                  if body.role == 'assistant' and body.clarification else None)
    db.add(msg)

    # 首条用户消息到达时补标题——放在这里而不是创建会话时，
    # 是因为"会话名"应该来自用户真正问的第一句话，不是占位串。
    if body.role == "user" and not conv.title.strip():
        conv.title = body.content.strip()[:TITLE_CHARS]

    conv.updated_at = func.now()
    return msg


def _matches_choice(message: Message, names: list[str], question: str) -> bool:
    prompt = Clarification.model_validate(message.clarification)
    if len(set(names)) != len(names) or set(names).intersection(prompt.entities):
        return False
    if not prompt.drug_groups:
        return (len(names) == 2 and set(names).issubset(prompt.drug_candidates)
                and question == f'{names[0]}和{names[1]}能一起吃吗？')
    if len(names) != len(prompt.drug_groups):
        return False
    text = message.rewritten_query or ''
    parts = []
    offset = 0
    for group, name in zip(prompt.drug_groups, names):
        if (name not in group.options or not offset <= group.start < group.end <= len(text)
                or text[group.start:group.end] != group.term):
            return False
        parts.extend((text[offset:group.start], name))
        offset = group.end
    return ''.join([*parts, text[offset:]]).strip() == question


@router.post('/{conv_id}/turns', response_model=MessageResponse, status_code=201,
             summary='保存一轮问答及其对应的药品确认')
def append_turn(conv_id: int, body: TurnCreate, user: AppUser = Depends(get_current_user),
                db: Session = Depends(get_db)) -> MessageResponse:
    conv = _get_owned(db, user, conv_id, lock=True)
    if body.reply.role != 'assistant':
        raise HTTPException(422, '回复必须是助手消息')
    if choice := body.confirmation:
        latest = db.scalar(select(Message).where(Message.conversation_id == conv.id)
                           .order_by(Message.id.desc()).limit(1))
        if (not latest or latest.id != choice.message_id or latest.role != 'assistant'
                or not latest.clarification or latest.confirmed_names):
            raise HTTPException(409, '本轮药品选择已结束，请查看最新对话')
        if not _matches_choice(latest, choice.names, body.question):
            raise HTTPException(422, '选择的药品与原问题不符，请重新核对')
        latest.clarification = {**latest.clarification, 'confirmed_names': choice.names}
    _append(db, conv, MessageCreate(role='user', content=body.question))
    reply = _append(db, conv, body.reply)
    db.commit()
    return MessageResponse.model_validate(reply)
