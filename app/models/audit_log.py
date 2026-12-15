
from sqlalchemy import String, BigInteger, DateTime, Text
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.database.database import Base


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(primary_key=True)

    actor_telegram_id: Mapped[int] = mapped_column(
        BigInteger, nullable=False, index=True
    )

    action: Mapped[str] = mapped_column(
        String(100), nullable=False
    )

    target_telegram_id: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True
    )

    details: Mapped[str | None] = mapped_column(
        Text, nullable=True
    )

    created_at: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
