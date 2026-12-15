
import asyncio
from sqlalchemy import select

from app.database.database import AsyncSessionLocal
from app.models import Role, Permission, RolePermission
from app.permissions.permission_list import PERMISSIONS


ROLES = {
    "PRIMARY_OWNER": "Loyiha egasi",
    "CO_OWNER": "Hamkor boshqaruvchi",
    "ADMIN": "Administrator",
    "USER": "Oddiy foydalanuvchi",
}


async def seed_database():
    async with AsyncSessionLocal() as session:

        # Rollarni yaratish
        for name, description in ROLES.items():
            result = await session.execute(
                select(Role).where(Role.name == name)
            )

            if result.scalar_one_or_none() is None:
                session.add(
                    Role(
                        name=name,
                        description=description,
                        is_system=True
                    )
                )

        await session.flush()

        # Ruxsatlarni yaratish
        for code, description in PERMISSIONS.items():
            result = await session.execute(
                select(Permission).where(Permission.code == code)
            )

            if result.scalar_one_or_none() is None:
                session.add(
                    Permission(
                        code=code,
                        description=description
                    )
                )

        await session.flush()

        # Barcha rollar uchun boshlang'ich ruxsatlar OFF
        roles_result = await session.execute(select(Role))
        roles = roles_result.scalars().all()

        permissions_result = await session.execute(select(Permission))
        permissions = permissions_result.scalars().all()

        for role in roles:
            for permission in permissions:
                result = await session.execute(
                    select(RolePermission).where(
                        RolePermission.role_id == role.id,
                        RolePermission.permission_id == permission.id
                    )
                )

                if result.scalar_one_or_none() is None:
                    session.add(
                        RolePermission(
                            role_id=role.id,
                            permission_id=permission.id,
                            mode="OFF"
                        )
                    )

        await session.commit()

    print("Rollar va ruxsatlar muvaffaqiyatli yaratildi!")


if __name__ == "__main__":
    asyncio.run(seed_database())

