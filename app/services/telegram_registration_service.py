from sqlalchemy import select

from app.database.database import AsyncSessionLocal
from app.models.user import User
from app.models.role import Role


async def register_user(
    telegram_id: int,
    full_name: str,
    username: str | None = None,
):
    if not isinstance(telegram_id, int) or telegram_id <= 0:
        raise ValueError("Telegram ID noto'g'ri!")

    full_name = full_name.strip()

    if not full_name:
        raise ValueError("Foydalanuvchi ismi bo'sh bo'lmasligi kerak!")

    async with AsyncSessionLocal() as session:
        role_result = await session.execute(
            select(Role).where(Role.name == "USER")
        )
        user_role = role_result.scalar_one_or_none()

        if user_role is None:
            raise RuntimeError("USER roli bazada topilmadi!")

        result = await session.execute(
            select(User).where(User.telegram_id == telegram_id)
        )
        user = result.scalar_one_or_none()

        if user is None:
            user = User(
                telegram_id=telegram_id,
                full_name=full_name,
                username=username,
                role="USER",
                role_id=user_role.id,
                is_active=True,
            )
            session.add(user)
            status = "created"
        else:
            # Mavjud yuqori rollarni hech qachon USER ga tushirmaymiz.
            user.full_name = full_name
            user.username = username

            if user.role == "USER":
                user.role_id = user_role.id

            # Mavjud hisobning is_active qiymati saqlanadi.
            status = "updated"

        await session.commit()
        return status
