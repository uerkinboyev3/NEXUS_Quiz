"""NEXUS Quiz obuna sozlamalari.
Limitlar subscription_seed.py bilan mos yuritiladi.
Enforcement alohida tasdiqlanmaguncha o'chiq qoladi.
"""

SUBSCRIPTION_LIMITS_ENABLED = True

# Limitlar savollar sonida belgilanadi. Hozircha qiymatlar ataylab None.
PLAN_CONFIG = {
    "FREE": {
        "monthly_generation_limit": 25,
        "monthly_quiz_limit": 0,
        "max_questions_per_quiz": 10,
        "max_source_characters": 10000,
        "price_minor_units": None,
        "currency": "UZS",
    },
    "STANDARD": {
        "monthly_generation_limit": 300,
        "monthly_quiz_limit": 0,
        "max_questions_per_quiz": 20,
        "max_source_characters": 10000,
        "price_minor_units": None,
        "currency": "UZS",
    },
    "PRO": {
        "monthly_generation_limit": 1250,
        "monthly_quiz_limit": 0,
        "max_questions_per_quiz": 50,
        "max_source_characters": 10000,
        "price_minor_units": None,
        "currency": "UZS",
    },
    "BUSINESS": {
        "monthly_generation_limit": 3500,
        "monthly_quiz_limit": 0,
        "max_questions_per_quiz": 100,
        "max_source_characters": 10000,
        "price_minor_units": None,
        "currency": "UZS",
    },
    "SUPER": {
        "monthly_generation_limit": None,
        "monthly_quiz_limit": 0,
        "max_questions_per_quiz": 100,
        "max_source_characters": 10000,
        "price_minor_units": None,
        "currency": "UZS",
    },
}

# Limit tugaganda keyinchalik ishlatiladigan reklama matni.
# Cheklov yoqilmaguncha bu xabar yuborilmaydi.
LIMIT_REACHED_MESSAGE = (
    "Sizning tarifingizdagi savollar limiti yetarli emas.\n\n"
    "Joriy tarif: {plan_name}\n"
    "Oylik limit: {monthly_limit}\n"
    "Ishlatilgan: {used}\n"
    "Qolgan: {remaining}\n"
    "Siz so'ragan: {requested}\n\n"
    "Limitni oshirish va qo'shimcha imkoniyatlardan foydalanish uchun NEXUS Quiz obuna tariflari bilan tanishing."
)

PLAN_NAMES = {"FREE": "Free", "STANDARD": "Standard", "PRO": "Pro", "BUSINESS": "Business", "SUPER": "SUPER"}
