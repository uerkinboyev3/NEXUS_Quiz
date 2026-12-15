from sqlalchemy import (
    String,
    BigInteger,
    DateTime,
    Text,
    ForeignKey,
    Index,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.database.database import Base


class ApprovalRequest(Base):
    __tablename__ = "approval_requests"

    __table_args__ = (
        Index(
            "uq_approval_pending_requester_permission",
            "requester_telegram_id",
            "permission_code",
            unique=True,
            sqlite_where=text("status = 'PENDING'"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    requester_telegram_id: Mapped[int] = mapped_column(
        BigInteger, nullable=False, index=True
    )

    role_id: Mapped[int | None] = mapped_column(
        ForeignKey("roles.id"), nullable=True
    )

    permission_code: Mapped[str] = mapped_column(
        String(100), nullable=False
    )

    details: Mapped[str | None] = mapped_column(Text, nullable=True)

    status: Mapped[str] = mapped_column(
        String(30), default="PENDING", nullable=False
    )

    reviewed_by: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True
    )

    created_at: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    reviewed_at: Mapped[DateTime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )