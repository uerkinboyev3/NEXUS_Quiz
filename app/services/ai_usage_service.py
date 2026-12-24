from app.database.database import AsyncSessionLocal
from app.models.ai_usage import AIUsageLog


async def record_ai_usage(
    telegram_user_id: int,
    usage_record_id: int | None,
    records: list[dict],
) -> None:
    if not records:
        return

    async with AsyncSessionLocal() as session:
        session.add_all([
            AIUsageLog(
                telegram_user_id=telegram_user_id,
                usage_record_id=usage_record_id,
                model=item["model"],
                usage_kind=item["usage_kind"],
                prompt_token_count=item["prompt_token_count"],
                candidates_token_count=item["candidates_token_count"],
                thoughts_token_count=item["thoughts_token_count"],
                total_token_count=item["total_token_count"],
            )
            for item in records
        ])
        await session.commit()
