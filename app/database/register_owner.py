
import asyncio

from app.services.owner_service import register_owner
from app.database.database import engine


async def main():
    print("NEXUS Quiz — Primary Owner registration")

    full_name = input("Ismingizni kiriting: ").strip()

    if not full_name:
        print("Ism bo'sh bo'lmasligi kerak.")
        await engine.dispose()
        return

    await register_owner(
        full_name=full_name,
        username=None
    )

    print("Primary Owner muvaffaqiyatli ro'yxatdan o'tdi!")

    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
