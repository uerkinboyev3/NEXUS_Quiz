
from sqlalchemy import (
    BigInteger, String, Boolean, DateTime, ForeignKey
)
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.database.database import Base


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)

    telegram_id: Mapped[int] = mapped_column(
        BigInteger, unique=True, index=True, nullable=False
    )

    full_name: Mapped[str] = mapped_column(
        String(255), nullable=False
    )

    username: Mapped[str | None] = mapped_column(
        String(100), nullable=True
    )

    role: Mapped[str] = mapped_column(
        String(30), default="USER", nullable=False
    )

    role_id: Mapped[int | None] = mapped_column(
        ForeignKey("roles.id"), nullable=True
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True
    )

    created_at: Mapped[DateTime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now()
    )
