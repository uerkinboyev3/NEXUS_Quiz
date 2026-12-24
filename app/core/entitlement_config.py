"""NEXUS Quiz tarif imkoniyatlari konfiguratsiyasi."""

FEATURE_CODES = frozenset({
    "BULK_GENERATION",
    "ADVANCED_ANALYTICS",
    "ADVANCED_EXPORT",
    "API_ACCESS",
    "PRIORITY_PROCESSING",
})

# Hozircha tasdiqlangan premium imkoniyatlar faqat SUPER tarifida.
# Boshqa tariflarga yangi huquqlar alohida qaror bilan qo'shiladi.
PLAN_FEATURES = {
    "FREE": frozenset(),
    "STANDARD": frozenset(),
    "PRO": frozenset(),
    "BUSINESS": frozenset(),
    "SUPER": FEATURE_CODES,
}
