"""Tables. No phone number is ever stored; `turns` only lives while the call does."""

from datetime import UTC, datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Identity, Integer, String, Text, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


def now() -> datetime:
    return datetime.now(UTC)


class Call(Base):
    __tablename__ = "calls"

    call_sid: Mapped[str] = mapped_column(String(64), primary_key=True)
    status: Mapped[str] = mapped_column(String(32))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now, index=True)
    # Null until Twilio reports the end of the call.
    duration_seconds: Mapped[int | None] = mapped_column(Integer)


class Event(Base):
    """Append-only journal. `event_id` makes redelivered events a no-op."""

    __tablename__ = "events"

    id: Mapped[int] = mapped_column(Integer, Identity(), primary_key=True)
    event_id: Mapped[str] = mapped_column(String(160), unique=True)
    call_sid: Mapped[str] = mapped_column(String(64), index=True)
    mission_id: Mapped[str | None] = mapped_column(String(36), index=True)
    type: Mapped[str] = mapped_column(String(64))
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=now, server_default=func.now()
    )


class TurnRow(Base):
    """Working memory for resuming a dropped call. Deleted when the call ends."""

    __tablename__ = "turns"

    call_sid: Mapped[str] = mapped_column(ForeignKey("calls.call_sid", ondelete="CASCADE"), primary_key=True)
    position: Mapped[int] = mapped_column(Integer, primary_key=True)
    role: Mapped[str] = mapped_column(String(16))
    text: Mapped[str] = mapped_column(Text)


class Mission(Base):
    __tablename__ = "missions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    call_sid: Mapped[str] = mapped_column(ForeignKey("calls.call_sid"), index=True)  # the call that opened it
    domain: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(16), index=True)
    contract: Mapped[dict] = mapped_column(JSON)
    plan: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    plan_version: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Invite(Base):
    """A spoken code that lets another call join the mission under one role."""

    __tablename__ = "invites"

    code: Mapped[str] = mapped_column(String(6), primary_key=True)
    mission_id: Mapped[str] = mapped_column(ForeignKey("missions.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(64))


class Participant(Base):
    """What one call may do. No name, no number."""

    __tablename__ = "participants"

    call_sid: Mapped[str] = mapped_column(ForeignKey("calls.call_sid"), primary_key=True)
    mission_id: Mapped[str] = mapped_column(ForeignKey("missions.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(64))
    consent: Mapped[bool] = mapped_column(default=False)
    # Caller turn that last changed something. What follows needs a later turn, so the caller had a chance to object.
    changed_turn: Mapped[int] = mapped_column(Integer, default=0)


class ClaimRow(Base):
    """What one source said, never overwritten. The latest claim of each source counts."""

    __tablename__ = "claims"

    id: Mapped[int] = mapped_column(Integer, Identity(), primary_key=True)
    mission_id: Mapped[str] = mapped_column(ForeignKey("missions.id", ondelete="CASCADE"), index=True)
    subject: Mapped[str] = mapped_column(String(160))
    value: Mapped[int] = mapped_column(Integer)
    unit: Mapped[str] = mapped_column(String(16))
    source: Mapped[str] = mapped_column(String(64))  # a system or a role, never a person's name
    human: Mapped[bool]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class ResolutionRow(Base):
    """A person settled a contradiction by choosing one of the claimed values."""

    __tablename__ = "resolutions"

    mission_id: Mapped[str] = mapped_column(ForeignKey("missions.id", ondelete="CASCADE"), primary_key=True)
    subject: Mapped[str] = mapped_column(String(160), primary_key=True)
    value: Mapped[int] = mapped_column(Integer)
    decided_by: Mapped[str] = mapped_column(String(64))
    evidence: Mapped[str] = mapped_column(Text)


class ApprovalRow(Base):
    """One decision on one exact plan. Never edited."""

    __tablename__ = "approvals"

    id: Mapped[int] = mapped_column(Integer, Identity(), primary_key=True)
    mission_id: Mapped[str] = mapped_column(ForeignKey("missions.id", ondelete="CASCADE"), index=True)
    plan_hash: Mapped[str] = mapped_column(String(64))
    role: Mapped[str] = mapped_column(String(64))
    call_sid: Mapped[str] = mapped_column(String(64))
    approved: Mapped[bool]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ActionRow(Base):
    """What we tried to change elsewhere. Written before the attempt, so that a crash leaves a trace."""

    __tablename__ = "actions"

    key: Mapped[str] = mapped_column(String(160), primary_key=True)  # idempotency key, sent with the change
    mission_id: Mapped[str] = mapped_column(ForeignKey("missions.id", ondelete="CASCADE"), index=True)
    step_id: Mapped[str] = mapped_column(String(64))
    tool: Mapped[str] = mapped_column(String(80))  # key@version
    input: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(16))
    external_ref: Mapped[str | None] = mapped_column(String(64))
    error_code: Mapped[str | None] = mapped_column(String(64))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class LabDocument(Base):
    """Belongs to the fictional business system (adapters/ledger.py). Missions never read it directly."""

    __tablename__ = "lab_documents"

    key: Mapped[str] = mapped_column(String(160), primary_key=True)
    ref: Mapped[str] = mapped_column(String(64), unique=True)
    kind: Mapped[str] = mapped_column(String(16))
    place: Mapped[str] = mapped_column(String(64))
    sku: Mapped[str] = mapped_column(String(64))
    quantity: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
