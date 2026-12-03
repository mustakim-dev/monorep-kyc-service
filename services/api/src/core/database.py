from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy.orm import declarative_base
from services.api.src.config import settings

# Engine configuration with connection pooling / SQLite local support
if "sqlite" in settings.POSTGRES_URL:
    engine = create_async_engine(
        settings.POSTGRES_URL,
        echo=False,
        future=True,
        connect_args={"check_same_thread": False, "timeout": 30}
    )
else:
    is_lite = getattr(settings, "FEONK_PROFILE", "lite") == "lite"
    engine = create_async_engine(
        settings.POSTGRES_URL,
        echo=False,
        future=True,
        pool_pre_ping=True,
        pool_size=5 if is_lite else 20,
        max_overflow=5 if is_lite else 10,
        pool_timeout=settings.DB_POOL_TIMEOUT_SECONDS,
        pool_recycle=settings.DB_POOL_RECYCLE_SECONDS,
    )

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autocommit=False,
    autoflush=False
)

Base = declarative_base()

async def get_db_session():
    async with AsyncSessionLocal() as session:
        try:
            yield session
        finally:
            await session.close()
