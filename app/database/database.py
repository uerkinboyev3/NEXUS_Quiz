
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy.orm import DeclarativeBase

DATABASE_URL = "sqlite+aiosqlite:///./nexus_quiz.db"

engine = create_async_engine(
    DATABASE_URL,
    echo=False
)

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False
)


class Base(DeclarativeBase):
    pass


async def get_db():
    async with AsyncSessionLocal() as session:
        yield session


async def init_db():
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)

        # Eski SQLite bazalariga yangi ustunni idempotent qo'shish.
        result = await connection.exec_driver_sql(
            "PRAGMA table_info(usage_records)"
        )
        columns = {row[1] for row in result.fetchall()}

        if "consumed_questions" not in columns:
            await connection.exec_driver_sql(
                "ALTER TABLE usage_records "
                "ADD COLUMN consumed_questions INTEGER NOT NULL DEFAULT 0"
            )

        if "request_fingerprint" not in columns:
            await connection.exec_driver_sql(
                "ALTER TABLE usage_records "
                "ADD COLUMN request_fingerprint VARCHAR(64)"
            )

        # Oldingi COMPLETED yozuvlar to'liq sarflangan deb hisoblanadi.
        await connection.exec_driver_sql(
            "UPDATE usage_records "
            "SET consumed_questions = requested_questions "
            "WHERE status = 'COMPLETED' AND consumed_questions = 0"
        )

        # Eski SQLite bazalariga Telegram yuborilgan poll hisoblagichini qo'shish.
        result = await connection.exec_driver_sql(
            "PRAGMA table_info(quiz_sessions)"
        )
        quiz_columns = {row[1] for row in result.fetchall()}

        if "telegram_sent_count" not in quiz_columns:
            await connection.exec_driver_sql(
                "ALTER TABLE quiz_sessions "
                "ADD COLUMN telegram_sent_count INTEGER NOT NULL DEFAULT 0"
            )
