
from sqlalchemy import select

from app.core.settings import OWNER_TELEGRAM_ID
from app.database.database import AsyncSessionLocal
from app.models.user import User
from app.models.role import Role


async def register_owner(full_name: str, username: str | None = None):
    async with AsyncSessionLocal() as session:

        result = await session.execute(
            select(User).where(
                User.telegram_id == OWNER_TELEGRAM_ID
            )
        )
        owner = result.scalar_one_or_none()

        role_result = await session.execute(
            select(Role).where(Role.name == "PRIMARY_OWNER")
        )
        owner_role = role_result.scalar_one_or_none()

        if owner_role is None:
            raise RuntimeError("PRIMARY_OWNER roli topilmadi.")

        if owner is None:
            owner = User(
                telegram_id=OWNER_TELEGRAM_ID,
                full_name=full_name,
                username=username,
                role="PRIMARY_OWNER",
                role_id=owner_role.id,
                is_active=True
            )
            session.add(owner)
        else:
            owner.full_name = full_name
            owner.username = username
            owner.role = "PRIMARY_OWNER"
            owner.role_id = owner_role.id
            owner.is_active = True

        await session.commit()

        return owner
