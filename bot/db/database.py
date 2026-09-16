"""إنشاء اتصال قاعدة البيانات وجلسة العمل (Session)."""
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from config import settings

from .models import Base

engine = create_engine(
    settings.DATABASE_URL,
    echo=False,
    future=True,
    connect_args={"check_same_thread": False} if settings.DATABASE_URL.startswith("sqlite") else {},
)

SessionLocal = sessionmaker(bind=engine, expire_on_commit=False, future=True)


def init_db() -> None:
    """ينشئ كل الجداول إذا ما كانت موجودة. يُستدعى مرة وحدة عند تشغيل البوت."""
    Base.metadata.create_all(engine)
