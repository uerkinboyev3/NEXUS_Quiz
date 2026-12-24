"""Obuna tariflari bo'yicha funksional imkoniyatlarni boshqarish."""

from app.core.entitlement_config import FEATURE_CODES, PLAN_FEATURES
from app.services.subscription_service import get_usage_summary


class EntitlementConfigurationError(Exception):
    """Tarif yoki imkoniyatlar konfiguratsiyasidagi xatolik."""


def _normalize_feature_code(feature_code: str) -> str:
    if not isinstance(feature_code, str):
        raise ValueError("Feature kodi matn bo'lishi kerak.")

    normalized = feature_code.strip().upper()

    if not normalized:
        raise ValueError("Feature kodi bo'sh bo'lmasligi kerak.")

    if normalized not in FEATURE_CODES:
        raise ValueError(f"Noma'lum feature kodi: {normalized}")

    return normalized


async def get_effective_plan(telegram_id: int) -> dict:
    """
    Foydalanuvchining amaldagi tarifini qaytaradi.

    telegram_id ishlatiladi, chunki subscription_service ham
    Telegram ID orqali foydalanuvchini aniqlaydi.
    """
    summary = await get_usage_summary(telegram_id)

    plan_code = summary.get("plan_code")
    plan_name = summary.get("plan_name")

    if not isinstance(plan_code, str) or plan_code not in PLAN_FEATURES:
        raise EntitlementConfigurationError(
            f"Tarif konfiguratsiyada topilmadi: {plan_code!r}"
        )

    if not isinstance(plan_name, str) or not plan_name.strip():
        raise EntitlementConfigurationError(
            "Tarif nomi mavjud emas yoki noto'g'ri."
        )

    return {
        "telegram_id": telegram_id,
        "plan_code": plan_code,
        "plan_name": plan_name,
        "owner_bypass": bool(summary.get("owner_bypass", False)),
        "monthly_generation_limit": summary.get(
            "monthly_generation_limit"
        ),
        "max_questions_per_quiz": summary.get("max_questions_per_quiz"),
        "max_source_characters": summary.get("max_source_characters"),
    }


async def get_user_entitlements(telegram_id: int) -> dict:
    """Tarifga tegishli barcha imkoniyatlarni qaytaradi."""
    plan = await get_effective_plan(telegram_id)
    allowed_features = PLAN_FEATURES[plan["plan_code"]]

    return {
        **plan,
        "features": {
            feature_code: feature_code in allowed_features
            for feature_code in sorted(FEATURE_CODES)
        },
    }


async def check_feature(
    telegram_id: int,
    feature_code: str,
) -> bool:
    """
    Foydalanuvchi muayyan premium imkoniyatdan foydalana olishini tekshiradi.

    True: imkoniyat tarifda mavjud.
    False: imkoniyat tarifda mavjud emas.
    Noto'g'ri feature kodi uchun ValueError chiqariladi.
    """
    normalized = _normalize_feature_code(feature_code)
    entitlements = await get_user_entitlements(telegram_id)

    return entitlements["features"][normalized]
