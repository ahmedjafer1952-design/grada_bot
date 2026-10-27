"""جداول نظام الرسبشن: المستخدمين، الموظفين، الحضور، الفواتير."""
from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from werkzeug.security import check_password_hash, generate_password_hash


class Base(DeclarativeBase):
    pass


class User(Base):
    """حسابات الدخول للنظام. admin = المدير (كل الصلاحيات)، reception = موظف الاستقبال."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(50), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(20), default="reception")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)

    def set_password(self, password: str) -> None:
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"


class Employee(Base):
    __tablename__ = "employees"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    phone: Mapped[str] = mapped_column(String(30), default="")
    job_title: Mapped[str] = mapped_column(String(80), default="")
    salary: Mapped[int] = mapped_column(Integer, default=0)
    hire_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    # الرمز السري لتسجيل الحضور، مخزون مشفّر حتى ما أحد يشوفه حتى المدير
    pin_hash: Mapped[str] = mapped_column(String(255), default="")
    # رقم الموظف داخل جهاز البصمة (للمستقبل إذا انربط جهاز)
    device_user_id: Mapped[str] = mapped_column(String(30), default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    notes: Mapped[str] = mapped_column(Text, default="")

    attendance: Mapped[list["Attendance"]] = relationship(
        back_populates="employee", cascade="all, delete-orphan"
    )

    def set_pin(self, pin: str) -> None:
        self.pin_hash = generate_password_hash(pin)

    def check_pin(self, pin: str) -> bool:
        return bool(self.pin_hash) and check_password_hash(self.pin_hash, pin)


class Attendance(Base):
    """سجل يومي لكل موظف: وقت الحضور ووقت الانصراف."""

    __tablename__ = "attendance"
    __table_args__ = (UniqueConstraint("employee_id", "day"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"))
    day: Mapped[date] = mapped_column(Date, index=True)
    check_in: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    check_out: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # pin = سجّل برمزه، manual = سجّله المدير، device = من جهاز بصمة
    source: Mapped[str] = mapped_column(String(20), default="pin")

    employee: Mapped[Employee] = relationship(back_populates="attendance")

    @property
    def hours(self) -> float:
        if self.check_in and self.check_out:
            return round((self.check_out - self.check_in).total_seconds() / 3600, 2)
        return 0.0


class Invoice(Base):
    __tablename__ = "invoices"

    id: Mapped[int] = mapped_column(primary_key=True)
    number: Mapped[str] = mapped_column(String(30), unique=True, default="")
    customer_name: Mapped[str] = mapped_column(String(120))
    customer_phone: Mapped[str] = mapped_column(String(30), default="")
    customer_area: Mapped[str] = mapped_column(String(80), default="", server_default="", index=True)
    # الزبون من وين عرف بالمحل (فيسبوك، انستغرام، صديق...)
    ad_source: Mapped[str] = mapped_column(String(80), default="", server_default="", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, index=True)
    discount: Mapped[int] = mapped_column(Integer, default=0)
    paid: Mapped[int] = mapped_column(Integer, default=0)
    notes: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[str] = mapped_column(String(50), default="")

    items: Mapped[list["InvoiceItem"]] = relationship(
        back_populates="invoice", cascade="all, delete-orphan", order_by="InvoiceItem.id"
    )
    payments: Mapped[list["Payment"]] = relationship(
        back_populates="invoice", cascade="all, delete-orphan", order_by="Payment.id"
    )

    @property
    def subtotal(self) -> int:
        return sum(i.line_total for i in self.items)

    @property
    def total(self) -> int:
        return max(self.subtotal - self.discount, 0)

    @property
    def remaining(self) -> int:
        return max(self.total - self.paid, 0)

    @property
    def status(self) -> str:
        if self.total == 0 or self.paid >= self.total:
            return "مدفوعة"
        if self.paid > 0:
            return "مدفوعة جزئياً"
        return "غير مدفوعة"


class InvoiceItem(Base):
    __tablename__ = "invoice_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id"))
    description: Mapped[str] = mapped_column(String(200))
    quantity: Mapped[int] = mapped_column(Integer, default=1)
    unit_price: Mapped[int] = mapped_column(Integer, default=0)

    invoice: Mapped[Invoice] = relationship(back_populates="items")

    @property
    def line_total(self) -> int:
        return self.quantity * self.unit_price


class Payment(Base):
    """كل مبلغ استلمناه وتاريخه، حتى الدخل اليومي ينحسب بيوم استلام الفلوس مو بيوم الفاتورة.
    invoice.paid = مجموع هذه الدفعات (والتعديل اليدوي ينسجل كدفعة بالفرق، ممكن تكون سالبة)."""

    __tablename__ = "payments"

    id: Mapped[int] = mapped_column(primary_key=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id"))
    amount: Mapped[int] = mapped_column(Integer)
    paid_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, index=True)
    received_by: Mapped[str] = mapped_column(String(50), default="")

    invoice: Mapped[Invoice] = relationship(back_populates="payments")
