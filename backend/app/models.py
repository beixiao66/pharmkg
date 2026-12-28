"""ORM 模型：会话管理最小版的三张表（基线 §6.2）。

**为什么是这三张、没有 ``medicine_box``**

§13.4 写的是"L7 会话管理（**最小版**）"，它排在 L5 前面的唯一理由是：
L5 要把每一轮的问题、改写、Cypher、回答落库，所以**数据表与写入接口必须先存在**。
药箱是 **L6** 的输入，现在建表等于为还没设计的链路写代码——需要时再加一张表，
反而更省事（决策 #38 之后本项目一律"先问再做，不做不可验证的产出"）。

**表名与列名为什么这么定**

* ``app_user`` 而不是 ``user``：后者是 SQL 保留字，不加引号会直接语法错误。
* ``population_tags`` 用 **PostgreSQL 原生数组**而不是逗号串：L6 要按标签做包含查询
  （``WHERE '孕妇' = ANY(population_tags)``），存字符串就得每次 ``LIKE``，
  既慢又容易把"孕期"误配成"孕妇"。
* ``message.evidence_json`` 用 **JSONB** 而不是 TEXT：证据子图是结构化数据，
  JSONB 能直接按字段查、能建索引；存字符串就只是块二进制。
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (ARRAY, BigInteger, DateTime, ForeignKey, Index, String,
                        Text, UniqueConstraint, func)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


class AppUser(Base):
    """用户。"""

    __tablename__ = "app_user"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    #: bcrypt 哈希**本身**就是 60 字符的字符串（``$2b$12$…``）。
    #: 留 255 是为了将来换算法（argon2 更长）时不用改表。
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False, server_default="user")
    is_active: Mapped[bool] = mapped_column(server_default="true")
    auth_version: Mapped[int] = mapped_column(server_default="0")
    doctor_status: Mapped[str | None] = mapped_column(String(16))
    review_reason: Mapped[str | None] = mapped_column(String(300))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reviewed_by: Mapped[int | None] = mapped_column(BigInteger)

    @property
    def can_consult(self) -> bool:
        return self.is_active and (self.role == 'user' or (
            self.role == 'doctor' and self.doctor_status == 'approved'))

    hospital: Mapped[str | None] = mapped_column(String(160), nullable=True)
    #: 孕妇 / 哺乳期 / 儿童 / 老年 / 肝功能不全 / 肾功能不全 …
    population_tags: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, server_default="{}")
    #: 过敏史（决策 #42）：`三环类药物过敏` / `大环内酯类药物过敏`。
    #: ⚠️ **和 population_tags 分开**：过敏史不是「人群」，原来混在一起
    #:    逼得界面只能叫「人群 / 过敏史」来打补丁。存的是**产品标签名**，
    #:    不是图节点名——标签与图节点的映射集中在 `app/population.py`。
    allergy_history: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, server_default="{}")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False)

    conversations: Mapped[list["Conversation"]] = relationship(
        back_populates="user", cascade="all, delete-orphan")


class AskMetric(Base):
    __tablename__ = 'ask_metric'

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    outcome: Mapped[str] = mapped_column(String(16))
    failed_stage: Mapped[str | None] = mapped_column(String(24))
    duration_ms: Mapped[int]
    llm_calls: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)


class AdminAudit(Base):
    __tablename__ = 'admin_audit'

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    actor_id: Mapped[int] = mapped_column(BigInteger)
    action: Mapped[str] = mapped_column(String(48))
    target: Mapped[str] = mapped_column(String(200))
    reason: Mapped[str] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class PasswordRecoveryCode(Base):
    __tablename__ = 'password_recovery_code'

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey('app_user.id', ondelete='CASCADE'), nullable=False, index=True)
    code_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(server_default='0', nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class IngredientReview(Base):
    __tablename__ = 'ingredient_review'

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    drug: Mapped[str] = mapped_column(String(200), unique=True, nullable=False)
    components: Mapped[list[dict]] = mapped_column(JSONB, server_default='[]')
    revision: Mapped[int] = mapped_column(server_default='1')
    complete: Mapped[bool] = mapped_column(server_default='false')
    ingredient: Mapped[str | None] = mapped_column(String(120))
    english: Mapped[str | None] = mapped_column(String(200))
    ddinter_id: Mapped[str | None] = mapped_column(String(32))
    source: Mapped[str | None] = mapped_column(String(500))
    status: Mapped[str] = mapped_column(String(16), server_default='pending', nullable=False)
    proposed_by: Mapped[int | None] = mapped_column(BigInteger)
    reason: Mapped[str | None] = mapped_column(String(300))
    reviewed_by: Mapped[int | None] = mapped_column(BigInteger)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sync_status: Mapped[str] = mapped_column(String(16), server_default='not_synced', nullable=False)
    synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sync_error: Mapped[str | None] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class Conversation(Base):
    """一次会话（多轮对话的容器）。"""

    __tablename__ = "conversation"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("app_user.id", ondelete="CASCADE"), nullable=False)
    #: 由首条问题自动生成（取前 20 字），不必额外调 LLM（§6.2）。
    title: Mapped[str] = mapped_column(String(120), nullable=False,
                                       server_default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False)

    user: Mapped[AppUser] = relationship(back_populates="conversations")
    messages: Mapped[list["Message"]] = relationship(
        back_populates="conversation", cascade="all, delete-orphan")

    __table_args__ = (
        # 列表页永远是"我的会话、按最近活跃排"——这条索引就是照它建的。
        Index("ix_conversation_user_updated", "user_id", "updated_at"),
    )


class Message(Base):
    """一轮消息。

    ``role`` 只有 ``user`` / ``assistant`` 两种（系统提示词不入库）。

    **三个"必须落库"的字段**——它们是 L9 评测的数据来源，缺一个都做不了消融：

    * ``rewritten_query``：改写后的自包含问题。多轮指代消解**是否成功**只能靠它判。
    * ``cypher``：实际执行的 Cypher。答错了要能分清是"生成错"还是"数据没有"。
    * ``evidence_json``：证据子图。"每条回答附证据"是本项目的核心设计，
      证据不留下来，事后就没法核对回答是不是**仅基于查询结果**。
    """

    __tablename__ = "message"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    conversation_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("conversation.id", ondelete="CASCADE"),
        nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    rewritten_query: Mapped[str | None] = mapped_column(Text, nullable=True)
    cypher: Mapped[str | None] = mapped_column(Text, nullable=True)
    #: ORM 属性叫 ``evidence``、**数据库列仍叫 ``evidence_json``**（§6.2 的写法）。
    #: 这样代码里读的是自然名字，接口字段名也自然，而表结构与基线文档一致——
    #: 反过来（属性叫 evidence_json）会让每个响应模型都要写别名。
    evidence: Mapped[dict | None] = mapped_column(
        "evidence_json", JSONB, nullable=True)
    clarification: Mapped[dict | None] = mapped_column(JSONB(none_as_null=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False)

    conversation: Mapped[Conversation] = relationship(back_populates="messages")

    @property
    def confirmed_names(self) -> list[str] | None:
        return (self.clarification or {}).get('confirmed_names')

    __table_args__ = (
        # 取"最近 N 轮"（§6.2 建议 N=3，控制 token）走这条索引。
        Index("ix_message_conv_id", "conversation_id", "id"),
    )


__all__ = ["AppUser", "Conversation", "Message", "MedicineBox",
           "Consultation", "ConsultationMessage", "MedicationRecord"]


class MedicineBox(Base):
    """用户的药箱（决策 #25）。

    ⚠️ `drug_id` 是 **VARCHAR 而不是整数**：图里 `Drug.id` 的真实格式是
    ``drug:卡维地洛片``（字符串，见 L6 开工前的实测），不是自增整数。
    照"drug_id 应该是 id"想当然写成 BigInteger，入图时会直接对不上。

    `drug_name_snapshot` 存**加药那一刻的名字**：图谱重建后 `drug_id` 可能变，
    但用户至少要还能看到"我加的是什么药"（决策 #25 的原话）。
    """

    __tablename__ = "medicine_box"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("app_user.id", ondelete="CASCADE"), nullable=False)
    drug_id: Mapped[str] = mapped_column(String(160), nullable=False)
    drug_name_snapshot: Mapped[str] = mapped_column(String(160), nullable=False)
    added_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (
        # 同一个药不能加两次——**靠唯一约束判，不靠"先查再插"**（与 L7 注册同一理由）
        UniqueConstraint("user_id", "drug_id", name="uq_medicine_box_user_drug"),
    )


class Consultation(Base):
    __tablename__ = "consultation"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("app_user.id", ondelete="CASCADE"), nullable=False)
    doctor_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("app_user.id", ondelete="SET NULL"), nullable=True)
    subject: Mapped[str] = mapped_column(String(120), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="open")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (
        Index("ix_consultation_status_updated", "status", "updated_at"),
        Index("ix_consultation_user_updated", "user_id", "updated_at"),
        Index("ix_consultation_doctor_updated", "doctor_id", "updated_at"),
    )


class ConsultationMessage(Base):
    __tablename__ = "consultation_message"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    consultation_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("consultation.id", ondelete="CASCADE"), nullable=False)
    sender_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("app_user.id", ondelete="CASCADE"), nullable=False)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    content: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (
        Index("ix_consultation_message_order", "consultation_id", "id"),
    )


class MedicationRecord(Base):
    """用户主动登记的服药记录。

    药物 id 与名称是登记时的快照：之后从药箱移除药物，也不应抹掉历史记录。
    记录只表示用户填报过，不代表实际服药行为或临床依从性。
    """

    __tablename__ = "medication_record"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("app_user.id", ondelete="CASCADE"), nullable=False)
    drug_id: Mapped[str] = mapped_column(String(160), nullable=False)
    drug_name_snapshot: Mapped[str] = mapped_column(String(160), nullable=False)
    taken_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    dosage: Mapped[str | None] = mapped_column(String(120), nullable=True)
    note: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = (
        Index("ix_medication_record_user_taken", "user_id", "taken_at"),
    )
