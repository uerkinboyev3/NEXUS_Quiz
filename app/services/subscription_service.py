
from dataclasses import dataclass
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo
import hashlib
import json

from sqlalchemy import select, func, text, update, case

from app.core.settings import OWNER_TELEGRAM_ID
from app.database.database import AsyncSessionLocal
from app.models.user import User
from app.models.quiz_tracking import QuizSession, QuizQuestion
from app.models.subscription import (
    SubscriptionPlan,
    SubscriptionPlanVariant,
    UserSubscription,
    UsageRecord,
)
from app.services.subscription_periods import get_anchored_month_period


TIMEZONE = ZoneInfo("Asia/Tashkent")
OPERATION_TYPE = "QUIZ_GENERATION"
COUNTED_STATUSES = ("RESERVED", "COMPLETED")


class SubscriptionError(Exception):
    """Obuna tizimidagi umumiy xatolik."""


class SubscriptionLimitError(SubscriptionError):
    """Foydalanish limiti tugagan, strukturali ma'lumotlar bilan."""

    def __init__(
        self,
        message,
        *,
        reason=None,
        plan_code=None,
        plan_name=None,
        limit=None,
        used=None,
        remaining=None,
        requested=None,
    ):
        super().__init__(message)
        self.reason = reason
        self.plan_code = plan_code
        self.plan_name = plan_name
        self.limit = limit
        self.used = used
        self.remaining = remaining
        self.requested = requested


class SubscriptionConfigurationError(SubscriptionError):
    """Tarif yoki obuna sozlamalaridagi xatolik."""


@dataclass
class UsageReservation:
    usage_record_id: int | None
    plan_code: str
    plan_name: str
    max_questions_per_quiz: int
    max_source_characters: int
    owner_bypass: bool = False
    already_exists: bool = False


def _utc_naive(value: datetime) -> datetime:
    """Datetime qiymatini UTC va timezone'siz ko'rinishga keltiradi."""
    if value.tzinfo is None:
        return value

    return value.astimezone(timezone.utc).replace(tzinfo=None)


def _current_month_period():
    """Toshkent vaqti bo'yicha joriy oy chegaralarini UTC qaytaradi."""
    now_local = datetime.now(TIMEZONE)

    start_local = now_local.replace(
        day=1,
        hour=0,
        minute=0,
        second=0,
        microsecond=0,
    )

    if start_local.month == 12:
        next_month = start_local.replace(
            year=start_local.year + 1,
            month=1,
        )
    else:
        next_month = start_local.replace(
            month=start_local.month + 1,
        )

    return (
        _utc_naive(start_local.astimezone(timezone.utc)),
        _utc_naive(next_month.astimezone(timezone.utc)),
    )



def _get_usage_period(user, active_subscription, now):
    """
    FREE: foydalanuvchi ro'yxatdan o'tgan sanadan.
    Pullik tarif: obuna faollashgan starts_at sanasidan.
    Davr [start, end) ko'rinishida.
    """
    anchor = (
        active_subscription.starts_at
        if active_subscription is not None
        else user.created_at
    )

    if anchor is None:
        raise SubscriptionConfigurationError(
            "Hisob davri uchun boshlang'ich sana topilmadi."
        )

    try:
        return get_anchored_month_period(anchor, now)
    except ValueError as exc:
        raise SubscriptionConfigurationError(
            "Hisob davri boshlanish sanasi noto'g'ri."
        ) from exc


def _current_day_period():
    """Toshkent vaqti bo'yicha bugungi kun chegaralarini UTC qaytaradi."""
    now_local = datetime.now(TIMEZONE)

    start_local = now_local.replace(
        hour=0,
        minute=0,
        second=0,
        microsecond=0,
    )

    next_day = start_local + timedelta(days=1)

    return (
        _utc_naive(start_local.astimezone(timezone.utc)),
        _utc_naive(next_day.astimezone(timezone.utc)),
    )


async def _get_user(session, telegram_id: int):
    user = await session.scalar(
        select(User).where(User.telegram_id == telegram_id)
    )

    if user is None:
        raise SubscriptionError(
            "Foydalanuvchi bazada ro'yxatdan o'tmagan."
        )

    if not user.is_active:
        raise SubscriptionError(
            "Foydalanuvchi hisobi faol emas."
        )

    return user


async def _get_free_plan(session):
    plan = await session.scalar(
        select(SubscriptionPlan).where(
            SubscriptionPlan.code == "FREE",
            SubscriptionPlan.is_active.is_(True),
        )
    )

    if plan is None:
        raise SubscriptionConfigurationError(
            "Faol FREE tarifi topilmadi."
        )

    return plan


async def _get_active_subscription_and_plan(session, user_id: int, now):
    result = await session.execute(
        select(UserSubscription, SubscriptionPlan)
        .join(
            SubscriptionPlan,
            SubscriptionPlan.id == UserSubscription.plan_id,
        )
        .where(
            UserSubscription.user_id == user_id,
            UserSubscription.status == "ACTIVE",
            UserSubscription.starts_at <= now,
            SubscriptionPlan.is_active.is_(True),
        )
        .order_by(UserSubscription.id.desc())
    )

    for subscription, plan in result.all():
        if (
            subscription.expires_at is None
            or _utc_naive(subscription.expires_at) > now
        ):
            return subscription, plan

    return None, None


async def get_user_subscription(telegram_id: int):
    """Foydalanuvchining faol tarifini qaytaradi."""

    async with AsyncSessionLocal() as session:
        user = await _get_user(session, telegram_id)

        now = _utc_naive(datetime.now(timezone.utc))

        subscription, plan = await _get_active_subscription_and_plan(
            session,
            user.id,
            now,
        )

        if plan is not None:
            return plan

        return await _get_free_plan(session)


async def _get_plan_for_existing_usage(session, usage):
    """Oldingi foydalanish yozuviga tegishli tarifni topadi."""

    if usage.subscription_id is not None:
        result = await session.execute(
            select(SubscriptionPlan)
            .join(
                UserSubscription,
                UserSubscription.plan_id == SubscriptionPlan.id,
            )
            .where(
                UserSubscription.id == usage.subscription_id
            )
        )

        plan = result.scalar_one_or_none()

        if plan is None:
            raise SubscriptionConfigurationError(
                "Oldingi foydalanish yozuvining tarifi topilmadi."
            )

        return plan

    return await _get_free_plan(session)


async def _get_owner_plan(session):
    """Owner uchun SUPER tarifini, zarur bo'lsa zaxira tarifni qaytaradi."""
    for plan_code in ("SUPER", "BUSINESS"):
        plan = await session.scalar(
            select(SubscriptionPlan).where(
                SubscriptionPlan.code == plan_code,
                SubscriptionPlan.is_active.is_(True),
            )
        )
        if plan is not None:
            return plan

    return await _get_free_plan(session)


async def reserve_quiz_generation(
    telegram_id: int,
    requested_questions: int,
    source_characters: int,
    idempotency_key: str,
) -> UsageReservation:
    """
    Test yaratishdan oldin limitni band qiladi.

    SQLite BEGIN IMMEDIATE parallel so'rovlar vaqtida
    ortiqcha band qilish xavfini kamaytiradi.
    """

    if (
        not isinstance(requested_questions, int)
        or isinstance(requested_questions, bool)
    ):
        raise ValueError("Savollar soni butun son bo'lishi kerak.")

    if requested_questions < 1:
        raise ValueError("Savollar soni kamida 1 bo'lishi kerak.")

    if (
        not isinstance(source_characters, int)
        or isinstance(source_characters, bool)
    ):
        raise ValueError("Matn uzunligi butun son bo'lishi kerak.")

    if source_characters < 0:
        raise ValueError("Matn uzunligi manfiy bo'lishi mumkin emas.")

    if (
        not isinstance(idempotency_key, str)
        or not idempotency_key.strip()
        or len(idempotency_key) > 255
    ):
        raise ValueError("Idempotency kaliti noto'g'ri.")

    fingerprint_payload = json.dumps(
        {
            "operation_type": OPERATION_TYPE,
            "requested_questions": requested_questions,
            "source_characters": source_characters,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    request_fingerprint = hashlib.sha256(
        fingerprint_payload.encode("utf-8")
    ).hexdigest()

    async with AsyncSessionLocal() as session:
        await session.execute(text("BEGIN IMMEDIATE"))

        try:
            user = await _get_user(session, telegram_id)

            # Owner uchun limitlar qo'llanmaydi.
            if (
                telegram_id == OWNER_TELEGRAM_ID
                and user.role == "PRIMARY_OWNER"
            ):
                plan = await _get_owner_plan(session)

                await session.commit()

                return UsageReservation(
                    usage_record_id=None,
                    plan_code=plan.code,
                    plan_name=plan.name,
                    max_questions_per_quiz=plan.max_questions_per_quiz,
                    max_source_characters=plan.max_source_characters,
                    owner_bypass=True,
                )

            # Idempotency tekshiruvi.
            existing = await session.scalar(
                select(UsageRecord).where(
                    UsageRecord.idempotency_key == idempotency_key
                )
            )

            if existing is not None:
                if existing.user_id != user.id:
                    raise SubscriptionError(
                        "Idempotency kaliti boshqa foydalanuvchiga tegishli."
                    )

                if existing.operation_type != OPERATION_TYPE:
                    raise SubscriptionError(
                        "Idempotency kaliti boshqa operatsiya uchun ishlatilgan."
                    )

                if existing.request_fingerprint is None:
                    raise SubscriptionError(
                        "Eski rezervatsiyada fingerprint mavjud emas. "
                        "Yangi idempotency kaliti yarating."
                    )

                if existing.request_fingerprint != request_fingerprint:
                    raise SubscriptionError(
                        "Bir xil idempotency kaliti boshqa parametrlar bilan "
                        "ishlatilmoqda. Yangi kalit yarating."
                    )

                if existing.status in ("FAILED", "RELEASED"):
                    raise SubscriptionError(
                        "Bu so'rov avval bekor qilingan. "
                        "Qayta urinish uchun yangi idempotency kaliti yarating."
                    )

                plan = await _get_plan_for_existing_usage(
                    session,
                    existing,
                )

                result = UsageReservation(
                    usage_record_id=existing.id,
                    plan_code=plan.code,
                    plan_name=plan.name,
                    max_questions_per_quiz=plan.max_questions_per_quiz,
                    max_source_characters=plan.max_source_characters,
                    already_exists=True,
                )

                await session.commit()
                return result

            now = _utc_naive(datetime.now(timezone.utc))

            active_subscription, plan = (
                await _get_active_subscription_and_plan(
                    session,
                    user.id,
                    now,
                )
            )

            if plan is None:
                plan = await _get_free_plan(session)

            # Bitta test uchun chegaralar.
            if requested_questions > plan.max_questions_per_quiz:
                raise SubscriptionLimitError(
                    f"Tarifingizda bitta test uchun maksimal "
                    f"{plan.max_questions_per_quiz} ta savol ruxsat etilgan."
                )

            if source_characters > plan.max_source_characters:
                raise SubscriptionLimitError(
                    f"Manba matni juda uzun. Tarifingiz chegarasi: "
                    f"{plan.max_source_characters} ta belgi."
                )

            # FREE va pullik tariflar uchun anchor-based davr.
            period_start, period_end = _get_usage_period(
                user,
                active_subscription,
                now,
            )

            if not (period_start <= now < period_end):
                raise SubscriptionConfigurationError(
                    "Obuna hisob davri noto'g'ri sozlangan."
                )

            # Oylik ishlatilgan testlar soni.
            monthly_count = await session.scalar(
                select(func.count(UsageRecord.id)).where(
                    UsageRecord.user_id == user.id,
                    UsageRecord.operation_type == OPERATION_TYPE,
                    UsageRecord.status.in_(COUNTED_STATUSES),
                    UsageRecord.created_at >= period_start,
                    UsageRecord.created_at < period_end,
                )
            )

            monthly_count = monthly_count or 0

            if (
                plan.monthly_quiz_limit is not None
                and plan.monthly_quiz_limit > 0
                and monthly_count >= plan.monthly_quiz_limit
            ):
                raise SubscriptionLimitError(
                    "Oylik test yaratish limitingiz tugagan."
                )

            # Oylik savollar limiti: testlar emas, savollarning jami soni.
            monthly_questions_used = await session.scalar(
                select(func.coalesce(func.sum(
                    case(
                        (UsageRecord.status == "RESERVED",
                         UsageRecord.requested_questions),
                        (UsageRecord.status == "COMPLETED",
                         UsageRecord.consumed_questions),
                        else_=0,
                    )
                ), 0)).where(
                    UsageRecord.user_id == user.id,
                    UsageRecord.operation_type == OPERATION_TYPE,
                    UsageRecord.status.in_(COUNTED_STATUSES),
                    UsageRecord.created_at >= period_start,
                    UsageRecord.created_at < period_end,
                )
            )
            monthly_questions_used = monthly_questions_used or 0

            if plan.monthly_generation_limit is not None:
                if (
                    monthly_questions_used + requested_questions
                    > plan.monthly_generation_limit
                ):
                    limit = plan.monthly_generation_limit
                    remaining = max(0, limit - monthly_questions_used)

                    raise SubscriptionLimitError(
                        "Oylik savollar limitingiz yetarli emas.",
                        reason="monthly_questions",
                        plan_code=plan.code,
                        plan_name=plan.name,
                        limit=limit,
                        used=monthly_questions_used,
                        remaining=remaining,
                        requested=requested_questions,
                    )

            # Kunlik limit.
            if plan.daily_quiz_limit is not None:
                day_start, day_end = _current_day_period()

                daily_count = await session.scalar(
                    select(func.count(UsageRecord.id)).where(
                        UsageRecord.user_id == user.id,
                        UsageRecord.operation_type == OPERATION_TYPE,
                        UsageRecord.status.in_(COUNTED_STATUSES),
                        UsageRecord.created_at >= day_start,
                        UsageRecord.created_at < day_end,
                    )
                )

                daily_count = daily_count or 0

                if daily_count >= plan.daily_quiz_limit:
                    raise SubscriptionLimitError(
                        "Kunlik test yaratish limitingiz tugagan."
                    )

            # Limit band qilinadi.
            usage = UsageRecord(
                user_id=user.id,
                subscription_id=(
                    active_subscription.id
                    if active_subscription is not None
                    else None
                ),
                operation_type=OPERATION_TYPE,
                status="RESERVED",
                period_start=period_start,
                period_end=period_end,
                idempotency_key=idempotency_key,
                request_fingerprint=request_fingerprint,
                requested_questions=requested_questions,
            )

            session.add(usage)
            await session.flush()

            usage_id = usage.id

            result = UsageReservation(
                usage_record_id=usage_id,
                plan_code=plan.code,
                plan_name=plan.name,
                max_questions_per_quiz=plan.max_questions_per_quiz,
                max_source_characters=plan.max_source_characters,
            )

            await session.commit()
            return result

        except Exception:
            await session.rollback()
            raise


async def bind_usage_to_quiz_session(
    usage_record_id: int | None,
    quiz_session_id: int,
):
    """RESERVED usage yozuvini yaratilgan test sessiyasiga bog'laydi."""

    if usage_record_id is None:
        return False

    async with AsyncSessionLocal() as session:
        usage = await session.get(UsageRecord, usage_record_id)

        if usage is None:
            raise SubscriptionError("Foydalanish yozuvi topilmadi.")

        if usage.status != "RESERVED":
            raise SubscriptionError(
                "Faqat RESERVED foydalanish yozuvini bog'lash mumkin."
            )

        if usage.quiz_session_id is not None:
            if usage.quiz_session_id == quiz_session_id:
                return False

            raise SubscriptionError(
                "Foydalanish yozuvi boshqa test sessiyasiga bog'langan."
            )

        usage.quiz_session_id = quiz_session_id
        await session.commit()
        return True


async def recover_reserved_usage_records() -> int:
    """READY va PARTIAL sessiyalarga bog'langan RESERVED yozuvlarni tiklaydi."""

    recovered = 0
    async with AsyncSessionLocal() as session:
        await session.execute(text("BEGIN IMMEDIATE"))

        result = await session.execute(
            select(UsageRecord, QuizSession)
            .join(
                QuizSession,
                UsageRecord.quiz_session_id == QuizSession.id,
            )
            .where(
                UsageRecord.status == "RESERVED",
                UsageRecord.quiz_session_id.is_not(None),
                QuizSession.status.in_(("READY", "PARTIAL")),
            )
        )

        records = result.all()
        now = _utc_naive(datetime.now(timezone.utc))

        for usage, quiz_session in records:
            if quiz_session.status == "READY":
                consumed = usage.requested_questions
            else:
                # PARTIAL uchun faqat DBda saqlangan poll savollar sanaladi.
                stored_count = await session.scalar(
                    select(func.count(QuizQuestion.id)).where(
                        QuizQuestion.session_id == quiz_session.id
                    )
                )
                consumed = min(
                    usage.requested_questions,
                    max(
                        int(quiz_session.telegram_sent_count or 0),
                        int(stored_count or 0),
                    ),
                )

            usage.consumed_questions = consumed
            usage.status = "COMPLETED" if consumed > 0 else "FAILED"
            usage.completed_at = now
            recovered += 1

        await session.commit()

    return recovered




async def recover_stale_open_usage_records(
    stale_after_minutes: int = 10,
) -> int:
    """Faqat startupda eskirgan OPEN sessiyalarni tiklaydi."""
    if (
        not isinstance(stale_after_minutes, int)
        or isinstance(stale_after_minutes, bool)
        or stale_after_minutes < 1
    ):
        raise ValueError("stale_after_minutes kamida 1 bo'lishi kerak.")

    recovered = 0
    now = _utc_naive(datetime.now(timezone.utc))
    cutoff = now - timedelta(minutes=stale_after_minutes)

    async with AsyncSessionLocal() as session:
        await session.execute(text("BEGIN IMMEDIATE"))

        result = await session.execute(
            select(UsageRecord, QuizSession)
            .join(
                QuizSession,
                UsageRecord.quiz_session_id == QuizSession.id,
            )
            .where(
                UsageRecord.status == "RESERVED",
                UsageRecord.quiz_session_id.is_not(None),
                QuizSession.status == "OPEN",
                QuizSession.created_at <= cutoff,
            )
        )

        for usage, quiz_session in result.all():
            stored_count = await session.scalar(
                select(func.count(QuizQuestion.id)).where(
                    QuizQuestion.session_id == quiz_session.id
                )
            )

            consumed = min(
                usage.requested_questions,
                max(
                    int(quiz_session.telegram_sent_count or 0),
                    int(stored_count or 0),
                ),
            )

            quiz_session.telegram_sent_count = max(
                int(quiz_session.telegram_sent_count or 0),
                int(stored_count or 0),
            )
            quiz_session.status = "PARTIAL" if consumed > 0 else "FAILED"

            usage.consumed_questions = consumed
            usage.status = "COMPLETED" if consumed > 0 else "FAILED"
            usage.completed_at = now
            recovered += 1

        await session.commit()

    return recovered


async def complete_usage(
    usage_record_id: int | None,
    quiz_session_id: int | None = None,
):
    """Test muvaffaqiyatli yaratilganda foydalanishni yakunlaydi."""

    if usage_record_id is None:
        return

    async with AsyncSessionLocal() as session:
        result = await session.execute(
            update(UsageRecord)
            .where(
                UsageRecord.id == usage_record_id,
                UsageRecord.status == "RESERVED",
            )
            .values(
                status="COMPLETED",
                consumed_questions=UsageRecord.requested_questions,
                quiz_session_id=quiz_session_id,
                completed_at=_utc_naive(
                    datetime.now(timezone.utc)
                ),
            )
        )

        if result.rowcount == 1:
            await session.commit()
            return

        await session.rollback()

        current = await session.get(UsageRecord, usage_record_id)

        if current is None:
            raise SubscriptionError(
                "Foydalanish yozuvi topilmadi."
            )

        if current.status == "COMPLETED":
            return

        raise SubscriptionError(
            "Foydalanish yozuvini yakunlash mumkin emas."
        )


async def finalize_usage_with_consumption(
    usage_record_id: int | None,
    quiz_session_id: int | None,
    consumed_questions: int,
):
    """Yuborilgan savollar soniga qarab usage yozuvini yakunlaydi."""

    if usage_record_id is None:
        return

    if (
        isinstance(consumed_questions, bool)
        or not isinstance(consumed_questions, int)
        or consumed_questions < 0
    ):
        raise SubscriptionError("Sarflangan savollar soni noto'g'ri.")

    async with AsyncSessionLocal() as session:
        await session.execute(text("BEGIN IMMEDIATE"))
        usage = await session.get(UsageRecord, usage_record_id)

        if usage is None:
            raise SubscriptionError("Foydalanish yozuvi topilmadi.")

        if consumed_questions > usage.requested_questions:
            raise SubscriptionError(
                "Sarflangan savollar soni so'ralgan sondan oshib ketdi."
            )

        target_status = "COMPLETED" if consumed_questions > 0 else "FAILED"

        if usage.status != "RESERVED":
            if (
                usage.status == target_status
                and usage.consumed_questions == consumed_questions
            ):
                await session.commit()
                return
            raise SubscriptionError(
                "Foydalanish yozuvi avval boshqa holatda yakunlangan."
            )

        usage.status = target_status
        usage.consumed_questions = consumed_questions
        if quiz_session_id is not None:
            usage.quiz_session_id = quiz_session_id
        usage.completed_at = _utc_naive(datetime.now(timezone.utc))

        await session.commit()


async def fail_usage(usage_record_id: int | None):
    """Xatolik yuz berganda band qilingan limitni bekor qiladi."""

    if usage_record_id is None:
        return

    async with AsyncSessionLocal() as session:
        await session.execute(
            update(UsageRecord)
            .where(
                UsageRecord.id == usage_record_id,
                UsageRecord.status == "RESERVED",
            )
            .values(status="FAILED")
        )

        await session.commit()


async def release_usage(usage_record_id: int | None):
    """Band qilingan limitni bo'shatadi."""

    if usage_record_id is None:
        return

    async with AsyncSessionLocal() as session:
        await session.execute(
            update(UsageRecord)
            .where(
                UsageRecord.id == usage_record_id,
                UsageRecord.status == "RESERVED",
            )
            .values(status="RELEASED")
        )

        await session.commit()


async def get_usage_summary(telegram_id: int):
    """Foydalanuvchining joriy hisob davri statistikasini qaytaradi."""

    async with AsyncSessionLocal() as session:
        user = await _get_user(session, telegram_id)

        now = _utc_naive(datetime.now(timezone.utc))

        is_primary_owner = (
            telegram_id == OWNER_TELEGRAM_ID
            and user.role == "PRIMARY_OWNER"
        )

        if is_primary_owner:
            subscription = None
            plan = await _get_owner_plan(session)
        else:
            subscription, plan = (
                await _get_active_subscription_and_plan(
                    session,
                    user.id,
                    now,
                )
            )

            if plan is None:
                plan = await _get_free_plan(session)

        period_start, period_end = _get_usage_period(
            user,
            subscription,
            now,
        )

        monthly_quiz_used = await session.scalar(
            select(func.count(UsageRecord.id)).where(
                UsageRecord.user_id == user.id,
                UsageRecord.operation_type == OPERATION_TYPE,
                UsageRecord.status.in_(COUNTED_STATUSES),
                UsageRecord.created_at >= period_start,
                UsageRecord.created_at < period_end,
            )
        )

        monthly_questions_used = await session.scalar(
            select(func.coalesce(func.sum(
                    case(
                        (UsageRecord.status == "RESERVED",
                         UsageRecord.requested_questions),
                        (UsageRecord.status == "COMPLETED",
                         UsageRecord.consumed_questions),
                        else_=0,
                    )
                ), 0)).where(
                UsageRecord.user_id == user.id,
                UsageRecord.operation_type == OPERATION_TYPE,
                UsageRecord.status.in_(COUNTED_STATUSES),
                UsageRecord.created_at >= period_start,
                UsageRecord.created_at < period_end,
            )
        )

        return {
            "plan_code": plan.code,
            "owner_bypass": is_primary_owner,
            "plan_name": plan.name,
            "monthly_quiz_limit": plan.monthly_quiz_limit,
            "monthly_generation_limit": plan.monthly_generation_limit,
            "monthly_used": monthly_questions_used or 0,
            "monthly_quiz_used": monthly_quiz_used or 0,
            "monthly_questions_used": monthly_questions_used or 0,
            "monthly_remaining": (
                max(
                    0,
                    plan.monthly_generation_limit
                    - (monthly_questions_used or 0),
                )
                if plan.monthly_generation_limit is not None
                else None
            ),
            "period_start": period_start,
            "period_end": period_end,
            "daily_quiz_limit": plan.daily_quiz_limit,
            "max_questions_per_quiz": plan.max_questions_per_quiz,
            "max_source_characters": plan.max_source_characters,
        }



async def get_active_subscription_plans():
    """Oddiy foydalanuvchilar uchun faol tariflar va muddatlarni qaytaradi."""

    public_codes = ("FREE", "STANDARD", "PRO", "BUSINESS", "SUPER")

    async with AsyncSessionLocal() as session:
        result = await session.execute(
            select(SubscriptionPlan)
            .where(
                SubscriptionPlan.is_active.is_(True),
                SubscriptionPlan.code.in_(public_codes),
            )
            .order_by(SubscriptionPlan.id)
        )
        plans = result.scalars().all()

        plan_ids = [plan.id for plan in plans]
        variants_by_plan = {plan_id: [] for plan_id in plan_ids}

        if plan_ids:
            variant_result = await session.execute(
                select(SubscriptionPlanVariant)
                .where(
                    SubscriptionPlanVariant.plan_id.in_(plan_ids),
                    SubscriptionPlanVariant.is_active.is_(True),
                )
                .order_by(
                    SubscriptionPlanVariant.plan_id,
                    SubscriptionPlanVariant.duration_months,
                )
            )

            for variant in variant_result.scalars().all():
                variants_by_plan[variant.plan_id].append({
                    "duration_months": variant.duration_months,
                    "price_minor_units": variant.price_minor_units,
                    "currency": variant.currency,
                })

        return [
            {
                "code": plan.code,
                "name": plan.name,
                "description": plan.description,
                "monthly_generation_limit": plan.monthly_generation_limit,
                "max_questions_per_quiz": plan.max_questions_per_quiz,
                "max_source_characters": plan.max_source_characters,
                "price_minor_units": plan.price_minor_units,
                "currency": plan.currency,
                "variants": variants_by_plan[plan.id],
            }
            for plan in plans
        ]
