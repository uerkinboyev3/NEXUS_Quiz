from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.database.database import Base


class SubscriptionPlan(Base):
    __tablename__ = "subscription_plans"

    __table_args__ = (
        CheckConstraint(
            "monthly_quiz_limit >= 0",
            name="ck_subscription_plan_monthly_quiz_limit",
        ),
        CheckConstraint(
            "daily_quiz_limit IS NULL OR daily_quiz_limit >= 0",
            name="ck_subscription_plan_daily_quiz_limit",
        ),
        CheckConstraint(
            "monthly_generation_limit IS NULL OR monthly_generation_limit >= 0",
            name="ck_subscription_plan_monthly_generation_limit",
        ),
        CheckConstraint(
            "max_questions_per_quiz >= 1",
            name="ck_subscription_plan_max_questions",
        ),
        CheckConstraint(
            "max_source_characters >= 1",
            name="ck_subscription_plan_max_source_characters",
        ),
        CheckConstraint(
            "price_minor_units IS NULL OR price_minor_units >= 0",
            name="ck_subscription_plan_price",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    code: Mapped[str] = mapped_column(
        String(50), unique=True, nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(default=True, nullable=False)
    monthly_quiz_limit: Mapped[int] = mapped_column(
        Integer, nullable=False
    )
    daily_quiz_limit: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    monthly_generation_limit: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )
    max_questions_per_quiz: Mapped[int] = mapped_column(
        Integer, nullable=False
    )
    max_source_characters: Mapped[int] = mapped_column(
        Integer, nullable=False
    )
    price_minor_units: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True
    )
    currency: Mapped[str | None] = mapped_column(
        String(10), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )


class SubscriptionPlanVariant(Base):
    __tablename__ = "subscription_plan_variants"

    __table_args__ = (
        UniqueConstraint(
            "plan_id",
            "duration_months",
            name="uq_subscription_variant_plan_duration",
        ),
        CheckConstraint(
            "duration_months IN (1, 3, 6, 12)",
            name="ck_subscription_variant_duration",
        ),
        CheckConstraint(
            "price_minor_units IS NULL OR price_minor_units >= 0",
            name="ck_subscription_variant_price",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    plan_id: Mapped[int] = mapped_column(
        ForeignKey("subscription_plans.id"),
        nullable=False,
        index=True,
    )
    duration_months: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
    )
    price_minor_units: Mapped[int | None] = mapped_column(
        BigInteger,
        nullable=True,
    )
    currency: Mapped[str | None] = mapped_column(
        String(10),
        nullable=True,
    )
    is_active: Mapped[bool] = mapped_column(
        default=True,
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )


class UserSubscription(Base):
    __tablename__ = "user_subscriptions"

    __table_args__ = (
        CheckConstraint(
            "status IN ('ACTIVE', 'EXPIRED', 'CANCELLED', 'PENDING')",
            name="ck_user_subscription_status",
        ),
        Index(
            "uq_user_subscription_one_active",
            "user_id",
            unique=True,
            sqlite_where=text("status = 'ACTIVE'"),
        ),
        Index(
            "ix_user_subscriptions_status",
            "status",
        ),
        Index(
            "ix_user_subscriptions_period",
            "current_period_start",
            "current_period_end",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id"),
        nullable=False,
        index=True,
    )
    plan_id: Mapped[int] = mapped_column(
        ForeignKey("subscription_plans.id"),
        nullable=False,
        index=True,
    )
    status: Mapped[str] = mapped_column(
        String(20), default="PENDING", nullable=False
    )
    starts_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    cancelled_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    current_period_start: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )
    current_period_end: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )


class UsageRecord(Base):
    __tablename__ = "usage_records"

    __table_args__ = (
        CheckConstraint(
            "status IN ('RESERVED', 'COMPLETED', 'FAILED', 'RELEASED')",
            name="ck_usage_record_status",
        ),
        CheckConstraint(
            "requested_questions >= 1",
            name="ck_usage_record_requested_questions",
        ),
        Index(
            "ix_usage_records_user_period",
            "user_id",
            "period_start",
            "period_end",
        ),
        Index(
            "ix_usage_records_subscription_status",
            "subscription_id",
            "status",
        ),
        Index(
            "ix_usage_records_operation_status",
            "operation_type",
            "status",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id"),
        nullable=False,
        index=True,
    )
    subscription_id: Mapped[int | None] = mapped_column(
        ForeignKey("user_subscriptions.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    operation_type: Mapped[str] = mapped_column(
        String(50), nullable=False
    )
    status: Mapped[str] = mapped_column(
        String(20), default="RESERVED", nullable=False
    )
    period_start: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )
    period_end: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )
    quiz_session_id: Mapped[int | None] = mapped_column(
        ForeignKey("quiz_sessions.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    idempotency_key: Mapped[str] = mapped_column(
        String(255), unique=True, nullable=False, index=True
    )
    request_fingerprint: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )
    requested_questions: Mapped[int] = mapped_column(
        Integer, nullable=False
    )
    consumed_questions: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )


class PaymentTransaction(Base):
    __tablename__ = "payment_transactions"

    __table_args__ = (
        CheckConstraint(
            "amount_minor_units >= 0",
            name="ck_payment_transaction_amount",
        ),
        Index(
            "ix_payment_transactions_user_status",
            "user_id",
            "status",
        ),
        Index(
            "ix_payment_transactions_provider_reference",
            "provider",
            "provider_reference",
            unique=True,
            sqlite_where=text(
                "provider IS NOT NULL AND provider_reference IS NOT NULL"
            ),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id"),
        nullable=False,
        index=True,
    )
    subscription_id: Mapped[int | None] = mapped_column(
        ForeignKey("user_subscriptions.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    plan_id: Mapped[int] = mapped_column(
        ForeignKey("subscription_plans.id"),
        nullable=False,
        index=True,
    )
    provider: Mapped[str | None] = mapped_column(
        String(50), nullable=True
    )
    provider_reference: Mapped[str | None] = mapped_column(
        String(255), nullable=True
    )
    amount_minor_units: Mapped[int] = mapped_column(
        BigInteger, nullable=False
    )
    currency: Mapped[str] = mapped_column(
        String(10), nullable=False
    )
    status: Mapped[str] = mapped_column(
        String(30), default="PENDING", nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    failure_reason: Mapped[str | None] = mapped_column(
        Text, nullable=True
    )
