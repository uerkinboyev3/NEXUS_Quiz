from app.core.settings import OWNER_TELEGRAM_ID


def is_primary_owner(telegram_id: int) -> bool:
    return telegram_id == OWNER_TELEGRAM_ID


def protect_owner(target_telegram_id: int):
    if target_telegram_id == OWNER_TELEGRAM_ID:
        raise PermissionError(
            "PRIMARY OWNER hisobiga bu amalni bajarish mumkin emas!"
        )


def check_owner_access(telegram_id: int):
    if not is_primary_owner(telegram_id):
        raise PermissionError(
            "Bu amal faqat PRIMARY OWNER uchun!"
        )

    return True