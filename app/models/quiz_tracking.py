from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import func

from app.database.database import Base


class QuizSession(Base):
    __tablename__ = "quiz_sessions"

    id: Mapped[int] = mapped_column(primary_key=True)

    creator_telegram_id: Mapped[int] = mapped_column(
        BigInteger, nullable=False, index=True
    )

    chat_id: Mapped[int] = mapped_column(
        BigInteger, nullable=False, index=True
    )

    subject: Mapped[str] = mapped_column(
        String(100), default="Aniqlanmagan", nullable=False
    )

    title: Mapped[str] = mapped_column(
        String(255), default="NEXUS Quiz", nullable=False
    )

    total_questions: Mapped[int] = mapped_column(
        Integer, default=0, nullable=False
    )

    telegram_sent_count: Mapped[int] = mapped_column(
        Integer, default=0, server_default="0", nullable=False
    )

    status: Mapped[str] = mapped_column(
        String(20), default="OPEN", nullable=False
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )


class QuizQuestion(Base):
    __tablename__ = "quiz_questions"

    id: Mapped[int] = mapped_column(primary_key=True)

    session_id: Mapped[int] = mapped_column(
        ForeignKey("quiz_sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    poll_id: Mapped[str] = mapped_column(
        String(255), unique=True, nullable=False, index=True
    )

    question_text: Mapped[str] = mapped_column(
        Text, nullable=False
    )

    options_json: Mapped[str] = mapped_column(
        Text, nullable=False
    )

    correct_option_id: Mapped[int] = mapped_column(
        Integer, nullable=False
    )

    explanation: Mapped[str | None] = mapped_column(
        Text, nullable=True
    )

    position: Mapped[int] = mapped_column(
        Integer, default=1, nullable=False
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )


class QuizAttempt(Base):
    __tablename__ = "quiz_attempts"

    __table_args__ = (
        UniqueConstraint(
            "session_id",
            "user_telegram_id",
            name="uq_quiz_attempt_user",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    session_id: Mapped[int] = mapped_column(
        ForeignKey("quiz_sessions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    user_telegram_id: Mapped[int] = mapped_column(
        BigInteger, nullable=False, index=True
    )

    user_full_name: Mapped[str] = mapped_column(
        String(255), nullable=False
    )

    correct_answers: Mapped[int] = mapped_column(
        Integer, default=0, nullable=False
    )

    incorrect_answers: Mapped[int] = mapped_column(
        Integer, default=0, nullable=False
    )

    unanswered_answers: Mapped[int] = mapped_column(
        Integer, default=0, nullable=False
    )

    score_percent: Mapped[float] = mapped_column(
        Float, default=0.0, nullable=False
    )

    status: Mapped[str] = mapped_column(
        String(20), default="IN_PROGRESS", nullable=False
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    submitted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class QuizAnswer(Base):
    __tablename__ = "quiz_answers"

    __table_args__ = (
        UniqueConstraint(
            "attempt_id",
            "question_id",
            name="uq_quiz_answer_question",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    attempt_id: Mapped[int] = mapped_column(
        ForeignKey("quiz_attempts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    question_id: Mapped[int] = mapped_column(
        ForeignKey("quiz_questions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    selected_option_id: Mapped[int | None] = mapped_column(
        Integer, nullable=True
    )

    is_correct: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )

    answered_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
