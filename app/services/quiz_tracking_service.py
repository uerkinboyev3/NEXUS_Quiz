import json
from datetime import datetime, timezone

from sqlalchemy import select, func, update

from app.database.database import AsyncSessionLocal
from app.models.quiz_tracking import (
    QuizSession,
    QuizQuestion,
    QuizAttempt,
    QuizAnswer,
)


def _attempt_data(attempt, quiz):
    return {
        "attempt_id": attempt.id,
        "session_id": quiz.id,
        "subject": quiz.subject,
        "title": quiz.title,
        "total_questions": quiz.total_questions,
        "correct_answers": attempt.correct_answers,
        "incorrect_answers": attempt.incorrect_answers,
        "unanswered_answers": attempt.unanswered_answers,
        "score_percent": attempt.score_percent,
        "status": attempt.status,
        "created_at": attempt.created_at,
        "submitted_at": attempt.submitted_at,
    }


async def create_quiz_session(
    creator_telegram_id: int,
    chat_id: int,
    subject: str,
    title: str,
) -> int:
    async with AsyncSessionLocal() as session:
        quiz = QuizSession(
            creator_telegram_id=creator_telegram_id,
            chat_id=chat_id,
            subject=(subject or "Aniqlanmagan")[:100],
            title=(title or "NEXUS Quiz")[:255],
            total_questions=0,
            status="OPEN",
        )

        session.add(quiz)
        await session.flush()
        quiz_id = quiz.id
        await session.commit()

        return quiz_id


async def record_telegram_sent_count(quiz_session_id: int) -> bool:
    """Telegramga yuborilgan bitta pollni bazada hisobga oladi."""
    async with AsyncSessionLocal() as session:
        result = await session.execute(
            update(QuizSession)
            .where(
                QuizSession.id == quiz_session_id,
                QuizSession.status == "OPEN",
            )
            .values(
                telegram_sent_count=QuizSession.telegram_sent_count + 1
            )
        )
        await session.commit()
        return result.rowcount == 1


async def add_quiz_question(
    quiz_session_id: int,
    poll_id: str,
    question_text: str,
    options: list[str],
    correct_option_id: int,
    explanation: str,
    position: int,
):
    async with AsyncSessionLocal() as session:
        quiz = await session.scalar(
            select(QuizSession).where(
                QuizSession.id == quiz_session_id
            )
        )

        if quiz is None:
            raise ValueError("Quiz sessiyasi topilmadi.")

        question = QuizQuestion(
            session_id=quiz_session_id,
            poll_id=str(poll_id),
            question_text=question_text,
            options_json=json.dumps(options, ensure_ascii=False),
            correct_option_id=correct_option_id,
            explanation=explanation or None,
            position=position,
        )

        session.add(question)
        quiz.total_questions += 1

        await session.commit()


async def record_poll_answer(
    poll_id: str,
    user_telegram_id: int,
    user_full_name: str,
    option_ids: list[int],
) -> bool:
    if len(option_ids) > 1:
        return False

    selected_option = option_ids[0] if option_ids else None

    async with AsyncSessionLocal() as session:
        question = await session.scalar(
            select(QuizQuestion).where(
                QuizQuestion.poll_id == str(poll_id)
            )
        )

        if question is None:
            return False

        quiz = await session.scalar(
            select(QuizSession).where(
                QuizSession.id == question.session_id
            )
        )

        if quiz is None or quiz.status not in ("OPEN", "READY"):
            return False

        attempt = await session.scalar(
            select(QuizAttempt).where(
                QuizAttempt.session_id == quiz.id,
                QuizAttempt.user_telegram_id == user_telegram_id,
            )
        )

        if attempt is None:
            attempt = QuizAttempt(
                session_id=quiz.id,
                user_telegram_id=user_telegram_id,
                user_full_name=(user_full_name or "Foydalanuvchi")[:255],
                status="IN_PROGRESS",
            )
            session.add(attempt)
            await session.flush()
        else:
            # Yakunlangan natija o'zgartirilmaydi.
            if attempt.status == "SUBMITTED":
                return False

            attempt.user_full_name = (
                user_full_name or attempt.user_full_name
            )[:255]

        attempt.status = "IN_PROGRESS"
        attempt.submitted_at = None

        answer = await session.scalar(
            select(QuizAnswer).where(
                QuizAnswer.attempt_id == attempt.id,
                QuizAnswer.question_id == question.id,
            )
        )

        if answer is None:
            answer = QuizAnswer(
                attempt_id=attempt.id,
                question_id=question.id,
            )
            session.add(answer)

        answer.selected_option_id = selected_option
        answer.is_correct = (
            selected_option is not None
            and selected_option == question.correct_option_id
        )
        answer.answered_at = (
            datetime.now(timezone.utc)
            if selected_option is not None
            else None
        )

        await session.commit()
        return quiz.id


async def mark_quiz_session_ready(
    quiz_session_id: int,
    expected_questions: int | None = None,
) -> bool:
    async with AsyncSessionLocal() as session:
        quiz = await session.scalar(
            select(QuizSession).where(QuizSession.id == quiz_session_id)
        )
        if quiz is None:
            return False

        if quiz.status not in ("OPEN", "READY"):
            return False

        actual_questions = await session.scalar(
            select(func.count(QuizQuestion.id)).where(
                QuizQuestion.session_id == quiz_session_id
            )
        )
        actual_questions = int(actual_questions or 0)

        expected = (
            expected_questions
            if expected_questions is not None
            else quiz.total_questions
        )

        if (
            not isinstance(expected, int)
            or isinstance(expected, bool)
            or expected <= 0
            or actual_questions != expected
            or quiz.total_questions != actual_questions
        ):
            return False

        quiz.status = "READY"
        await session.commit()
        return True


async def mark_quiz_session_failed(
    quiz_session_id: int,
    telegram_sent_count: int = 0,
) -> bool:
    async with AsyncSessionLocal() as session:
        quiz = await session.scalar(
            select(QuizSession).where(QuizSession.id == quiz_session_id)
        )
        if quiz is None or quiz.status == "READY":
            return False

        stored_questions = await session.scalar(
            select(func.count(QuizQuestion.id)).where(
                QuizQuestion.session_id == quiz_session_id
            )
        )
        stored_questions = int(stored_questions or 0)

        quiz.telegram_sent_count = max(
            int(quiz.telegram_sent_count or 0),
            int(telegram_sent_count or 0),
            stored_questions,
        )

        quiz.status = (
            "PARTIAL"
            if quiz.telegram_sent_count > 0
            else "FAILED"
        )

        await session.commit()
        return True


async def get_attempt_progress(
    quiz_session_id: int,
    user_telegram_id: int,
):
    async with AsyncSessionLocal() as session:
        quiz = await session.scalar(
            select(QuizSession).where(QuizSession.id == quiz_session_id)
        )
        attempt = await session.scalar(
            select(QuizAttempt).where(
                QuizAttempt.session_id == quiz_session_id,
                QuizAttempt.user_telegram_id == user_telegram_id,
            )
        )
        if quiz is None or attempt is None:
            return None

        answered = await session.scalar(
            select(func.count(QuizAnswer.id)).where(
                QuizAnswer.attempt_id == attempt.id,
                QuizAnswer.selected_option_id.is_not(None),
            )
        )

        return {
            "total": quiz.total_questions,
            "answered": int(answered or 0),
            "status": attempt.status,
            "quiz_status": quiz.status,
        }


async def get_completed_attempt_users(quiz_session_id: int) -> list[int]:
    async with AsyncSessionLocal() as session:
        quiz = await session.scalar(
            select(QuizSession).where(QuizSession.id == quiz_session_id)
        )
        if quiz is None or quiz.total_questions <= 0:
            return []

        attempts_result = await session.execute(
            select(QuizAttempt).where(
                QuizAttempt.session_id == quiz_session_id,
                QuizAttempt.status == "IN_PROGRESS",
            )
        )

        completed = []
        for attempt in attempts_result.scalars().all():
            answered = await session.scalar(
                select(func.count(QuizAnswer.id)).where(
                    QuizAnswer.attempt_id == attempt.id,
                    QuizAnswer.selected_option_id.is_not(None),
                )
            )
            if int(answered or 0) >= quiz.total_questions:
                completed.append(attempt.user_telegram_id)

        return completed


async def finish_quiz_attempt(
    quiz_session_id: int,
    user_telegram_id: int,
):
    async with AsyncSessionLocal() as session:
        quiz = await session.scalar(
            select(QuizSession).where(
                QuizSession.id == quiz_session_id
            )
        )

        if quiz is None or quiz.status not in ("OPEN", "READY"):
            return None

        attempt = await session.scalar(
            select(QuizAttempt).where(
                QuizAttempt.session_id == quiz_session_id,
                QuizAttempt.user_telegram_id == user_telegram_id,
            )
        )

        if attempt is None:
            return None

        # Ikkinchi marta finish yuborilsa, natijani qayta hisoblamaymiz.
        if attempt.status == "SUBMITTED":
            return _attempt_data(attempt, quiz)

        questions_result = await session.execute(
            select(QuizQuestion.id).where(
                QuizQuestion.session_id == quiz_session_id
            )
        )
        question_ids = questions_result.scalars().all()
        total = len(question_ids)

        if total == 0:
            return None

        answers_result = await session.execute(
            select(QuizAnswer).where(
                QuizAnswer.attempt_id == attempt.id
            )
        )
        answers = answers_result.scalars().all()

        answered = sum(
            1 for answer in answers
            if answer.selected_option_id is not None
            and answer.question_id in question_ids
        )

        correct = sum(
            1 for answer in answers
            if answer.selected_option_id is not None
            and answer.question_id in question_ids
            and answer.is_correct
        )

        incorrect = answered - correct
        unanswered = total - answered

        attempt.correct_answers = correct
        attempt.incorrect_answers = incorrect
        attempt.unanswered_answers = unanswered
        attempt.score_percent = round(correct / total * 100, 2)
        attempt.status = "SUBMITTED"
        attempt.submitted_at = datetime.now(timezone.utc)

        await session.commit()

        return _attempt_data(attempt, quiz)


async def get_user_results(user_telegram_id: int, limit: int = 5):
    limit = max(1, min(limit, 20))

    async with AsyncSessionLocal() as session:
        result = await session.execute(
            select(QuizAttempt, QuizSession)
            .join(
                QuizSession,
                QuizSession.id == QuizAttempt.session_id,
            )
            .where(
                QuizAttempt.user_telegram_id == user_telegram_id,
                QuizAttempt.status == "SUBMITTED",
            )
            .order_by(QuizAttempt.submitted_at.desc())
            .limit(limit)
        )

        return [
            _attempt_data(attempt, quiz)
            for attempt, quiz in result.all()
        ]


async def get_user_history(user_telegram_id: int, limit: int = 10):
    limit = max(1, min(limit, 30))

    async with AsyncSessionLocal() as session:
        result = await session.execute(
            select(QuizAttempt, QuizSession)
            .join(
                QuizSession,
                QuizSession.id == QuizAttempt.session_id,
            )
            .where(
                QuizAttempt.user_telegram_id == user_telegram_id
            )
            .order_by(QuizAttempt.created_at.desc())
            .limit(limit)
        )

        return [
            _attempt_data(attempt, quiz)
            for attempt, quiz in result.all()
        ]


async def get_leaderboard(limit: int = 10):
    limit = max(1, min(limit, 20))

    async with AsyncSessionLocal() as session:
        result = await session.execute(
            select(
                QuizAttempt.user_telegram_id,
                func.avg(QuizAttempt.score_percent),
                func.count(QuizAttempt.id),
            )
            .where(QuizAttempt.status == "SUBMITTED")
            .group_by(QuizAttempt.user_telegram_id)
            .order_by(
                func.avg(QuizAttempt.score_percent).desc(),
                func.count(QuizAttempt.id).desc(),
            )
            .limit(limit)
        )

        rows = result.all()

        return [
            {
                "average_score": round(float(row[1] or 0), 2),
                "attempt_count": int(row[2] or 0),
            }
            for row in rows
        ]
