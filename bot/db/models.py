"""
تصميم قاعدة البيانات (SQLite عبر SQLAlchemy).

لماذا SQLAlchemy وليس sqlite3 المباشر؟
- بيسمح لنا نكتب الجداول كـ Python classes نظيفة وسهلة التوسعة (بدون كتابة CREATE TABLE يدويًا).
- إذا حبينا مستقبلاً ننتقل من SQLite إلى PostgreSQL/MySQL (مثلاً عند الاستضافة بحجم أكبر)،
  نغيّر سطر DATABASE_URL بس، وباقي الكود ما يتغير.
- يعطينا علاقات (relationships) واضحة بين الجداول (Order -> Answers -> Address)
  بدل ما نكتب JOIN يدوي بكل مكان.

الجداول:
- users: بيانات حساب تليكرام للطالب.
- orders: كل طلب حجز (رقم الطلب، الحالة، التواريخ).
- answers: كل جواب من أجوبة فورم المستلزمات (نص و/أو صورة).
- addresses: بيانات التوصيل المرتبطة بكل طلب.
"""
from datetime import datetime

from sqlalchemy import DateTime, Float, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    telegram_id: Mapped[int] = mapped_column(Integer, unique=True, index=True)
    username: Mapped[str | None] = mapped_column(String(64), nullable=True)
    first_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    last_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    orders: Mapped[list["Order"]] = relationship(back_populates="user")


class Order(Base):
    __tablename__ = "orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    order_number: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    # draft -> new -> contacted -> confirmed -> shipped -> completed / cancelled
    status: Mapped[str] = mapped_column(String(32), default="draft")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    user: Mapped["User"] = relationship(back_populates="orders")
    answers: Mapped[list["Answer"]] = relationship(
        back_populates="order", cascade="all, delete-orphan"
    )
    address: Mapped["Address"] = relationship(
        back_populates="order", uselist=False, cascade="all, delete-orphan"
    )


class Answer(Base):
    __tablename__ = "answers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"))
    field_key: Mapped[str] = mapped_column(String(64))
    field_label: Mapped[str] = mapped_column(String(128))
    value_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    # نخزن file_id الخاص بتليكرام وليس الصورة نفسها - تليكرام يحتفظ بالملف على سيرفراته
    photo_file_id: Mapped[str | None] = mapped_column(String(256), nullable=True)

    order: Mapped["Order"] = relationship(back_populates="answers")


class Address(Base):
    __tablename__ = "addresses"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), unique=True)
    full_name: Mapped[str] = mapped_column(String(128))
    phone: Mapped[str] = mapped_column(String(32))
    governorate: Mapped[str] = mapped_column(String(64))
    area: Mapped[str] = mapped_column(String(128))
    nearest_landmark: Mapped[str] = mapped_column(String(256))
    # صار اختياري ومو مطلوب بالأسئلة حاليًا (شيلناه من ADDRESS_FIELDS بناءً على
    # طلب صاحب المتجر)، خليناه بقاعدة البيانات nullable بدل ما نحذف العمود
    # كليًا، عشان ما نكسر أي بيانات قديمة أو نحتاج نعمل migration لو رجّعناه.
    detailed_address: Mapped[str | None] = mapped_column(Text, nullable=True)
    location_lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    location_lng: Mapped[float | None] = mapped_column(Float, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    order: Mapped["Order"] = relationship(back_populates="address")
