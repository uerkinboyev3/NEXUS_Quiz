"""NEXUS Quiz generation rate va concurrency limitlari."""

RATE_LIMIT_WINDOW_SECONDS = 60

# max_concurrent: bir vaqtdagi vazifalar soni
# max_starts_per_window: 60 soniyada boshlanadigan vazifalar soni
PLAN_GENERATION_LIMITS = {
    "FREE": {
        "max_concurrent": 1,
        "max_starts_per_window": 2,
    },
    "STANDARD": {
        "max_concurrent": 1,
        "max_starts_per_window": 4,
    },
    "PRO": {
        "max_concurrent": 2,
        "max_starts_per_window": 6,
    },
    "BUSINESS": {
        "max_concurrent": 3,
        "max_starts_per_window": 10,
    },
    "SUPER": {
        "max_concurrent": 5,
        "max_starts_per_window": 15,
    },
}
