"""جداول نظام الرسبشن: المستخدمين، الموظفين، الحضور، المرضى، المواعيد، الجلسات، الخدمات، الفواتير."""
from datetime import date, datetime, timedelta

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


# الواجهات اللي المدير يكدر يعطيها لكل مستخدم (بالترتيب اللي تطلع بيه بصفحة المستخدمين)
PERMISSIONS = {
    "card": "الاستمارة",
    "money": "مبالغ الاستمارة (المدفوع والمتبقي والدفعات)",
    "appointments": "المواعيد",
    "patients": "ملفات المرضى",
    "expenses": "الفواتير (تسجيل الصرفيات)",
    "attendance": "الحضور",
    "summary": "الملخص",
    "reports": "الدخل والصافي والتقارير",
    "employees": "الموظفين",
    "services": "الخدمات والأسعار",
}
# اللي جان يشوفه موظف الاستقبال قبل نظام الصلاحيات، حتى الحسابات القديمة ما تتغير
LEGACY_RECEPTION = ["card", "money", "appointments", "patients", "expenses", "attendance", "summary"]


class Center(Base):
    """مركز من مراكز الأمير. المرضى مشتركين بين المراكز، والباقي (الفلوس، الموظفين، المواعيد) لكل مركز."""

    __tablename__ = "centers"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class DailyClose(Base):
    """قفل حسابات يوم لمركز: مسؤول المركز يقفله من البوت، والأرقام تنحفظ مثل ما كانت لحظة القفل."""

    __tablename__ = "daily_closes"
    __table_args__ = (UniqueConstraint("center_id", "day"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    center_id: Mapped[int] = mapped_column(ForeignKey("centers.id"), index=True)
    day: Mapped[date] = mapped_column(Date, index=True)
    collected: Mapped[int] = mapped_column(Integer, default=0)
    spent: Mapped[int] = mapped_column(Integer, default=0)
    sessions: Mapped[int] = mapped_column(Integer, default=0)
    patients: Mapped[int] = mapped_column(Integer, default=0)
    closed_by: Mapped[str] = mapped_column(String(80), default="")
    closed_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)

    center: Mapped[Center] = relationship()

    @property
    def net(self) -> int:
        return self.collected - self.spent


class User(Base):
    """حسابات الدخول للنظام. admin = المدير (كل الصلاحيات)، reception = موظف الاستقبال.
    center_id فارغ ويا admin = مالك يشوف كل المراكز؛ admin ويا مركز = مسؤول ذاك المركز بس."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(50), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(20), default="reception")
    # الصلاحيات مفصولة بفاصلة (المدير عنده كلشي بدون ما تنكتب)
    permissions: Mapped[str | None] = mapped_column(Text, nullable=True, default="")
    # تليكرام المدير: توصله التقارير والإشعارات من بوت المركز
    telegram_id: Mapped[str] = mapped_column(String(32), default="", server_default="")
    center_id: Mapped[int | None] = mapped_column(ForeignKey("centers.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)

    center: Mapped[Center | None] = relationship()

    def set_password(self, password: str) -> None:
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"

    @property
    def is_owner(self) -> bool:
        """المالك (هاني وشاهين): مدير بدون مركز، يشوف كل المراكز ويدير الحسابات."""
        return self.is_admin and self.center_id is None

    @property
    def permission_set(self) -> set[str]:
        return {p for p in (self.permissions or "").split(",") if p in PERMISSIONS}

    def can(self, permission: str) -> bool:
        return self.is_admin or permission in self.permission_set


class Employee(Base):
    __tablename__ = "employees"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    # المركز اللي يداوم بيه
    center_id: Mapped[int] = mapped_column(ForeignKey("centers.id"), default=1, server_default="1", index=True)
    phone: Mapped[str] = mapped_column(String(30), default="")
    job_title: Mapped[str] = mapped_column(String(80), default="")
    salary: Mapped[int] = mapped_column(Integer, default=0)
    hire_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    # الرمز السري لتسجيل الحضور، مخزون مشفّر حتى ما أحد يشوفه حتى المدير
    pin_hash: Mapped[str] = mapped_column(String(255), default="")
    # رقم الموظف داخل جهاز البصمة (للمستقبل إذا انربط جهاز)
    device_user_id: Mapped[str] = mapped_column(String(30), default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    # المعالج يطلع باختيارات المواعيد والجلسات
    is_therapist: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    # حساب التليكرام المربوط (حتى يسجّل حضوره من بوت المركز)
    telegram_id: Mapped[str] = mapped_column(String(32), default="", server_default="")
    notes: Mapped[str] = mapped_column(Text, default="")

    attendance: Mapped[list["Attendance"]] = relationship(
        back_populates="employee", cascade="all, delete-orphan"
    )
    center: Mapped[Center] = relationship()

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
    # المركز اللي سجّل بيه حضوره
    center_id: Mapped[int] = mapped_column(ForeignKey("centers.id"), default=1, server_default="1", index=True)
    check_in: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    check_out: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # pin = سجّل برمزه، manual = سجّله المدير، device = من جهاز بصمة
    source: Mapped[str] = mapped_column(String(20), default="pin")
    # صورة السيلفي لحظة الحضور والانصراف (اسم الملف داخل data/attendance_photos)
    photo_in: Mapped[str] = mapped_column(String(80), default="", server_default="")
    photo_out: Mapped[str] = mapped_column(String(80), default="", server_default="")

    employee: Mapped[Employee] = relationship(back_populates="attendance")
    center: Mapped[Center] = relationship()

    @property
    def hours(self) -> float:
        if self.check_in and self.check_out:
            return round((self.check_out - self.check_in).total_seconds() / 3600, 2)
        return 0.0


class Patient(Base):
    """ملف المريض. رقم الملف = الـ id بخمس مراتب."""

    __tablename__ = "patients"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120), index=True)
    phone: Mapped[str] = mapped_column(String(30), default="", index=True)
    gender: Mapped[str] = mapped_column(String(10), default="")
    birth_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    area: Mapped[str] = mapped_column(String(80), default="")
    ad_source: Mapped[str] = mapped_column(String(80), default="")
    referring_doctor: Mapped[str] = mapped_column(String(120), default="")
    occupation: Mapped[str] = mapped_column(String(120), default="", server_default="")
    # صورة المريض (اسم الملف بمجلد data/patient_photos)، تنلقط بكاميرا البي سي من الاستمارة
    photo: Mapped[str] = mapped_column(String(80), default="", server_default="")
    diagnosis: Mapped[str] = mapped_column(Text, default="")
    # أمراض مزمنة، حساسية، عمليات سابقة... أشياء لازم المعالج ينتبه لها
    medical_history: Mapped[str] = mapped_column(Text, default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)

    invoices: Mapped[list["Invoice"]] = relationship(back_populates="patient", order_by="Invoice.id.desc()")
    visits: Mapped[list["Visit"]] = relationship(
        back_populates="patient", cascade="all, delete-orphan", order_by="Visit.at.desc()"
    )
    appointments: Mapped[list["Appointment"]] = relationship(
        back_populates="patient", cascade="all, delete-orphan", order_by="Appointment.start"
    )
    cards: Mapped[list["TreatmentCard"]] = relationship(
        back_populates="patient", cascade="all, delete-orphan", order_by="TreatmentCard.id.desc()"
    )

    @property
    def file_number(self) -> str:
        return f"{self.id:05d}"

    @property
    def age(self) -> int | None:
        return date.today().year - self.birth_year if self.birth_year else None

    @property
    def label(self) -> str:
        """النص اللي يطلع باختيار المريض: يبدي برقم الملف حتى نعرف منو بالضبط."""
        return f"{self.file_number} - {self.name}" + (f" - {self.phone}" if self.phone else "")

    @property
    def sessions_bought(self) -> int:
        return sum(item.sessions for inv in self.invoices for item in inv.items)

    @property
    def sessions_used(self) -> int:
        return sum(1 for v in self.visits if v.counts)

    @property
    def sessions_left(self) -> int:
        """ممكن تطلع سالب: يعني المريض أخذ جلسات أكثر من اللي دافع عليها."""
        return self.sessions_bought - self.sessions_used


class Service(Base):
    """قائمة الخدمات والأسعار. sessions = كم جلسة علاج تنضاف لرصيد المريض (0 للكشفية مثلاً)."""

    __tablename__ = "services"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    price: Mapped[int] = mapped_column(Integer, default=0)
    sessions: Mapped[int] = mapped_column(Integer, default=1)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class Appointment(Base):
    __tablename__ = "appointments"

    id: Mapped[int] = mapped_column(primary_key=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id"), index=True)
    therapist_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"), nullable=True)
    center_id: Mapped[int] = mapped_column(ForeignKey("centers.id"), default=1, server_default="1", index=True)
    start: Mapped[datetime] = mapped_column(DateTime, index=True)
    duration: Mapped[int] = mapped_column(Integer, default=45)
    # booked = محجوز، done = حضر، no_show = ما حضر، cancelled = ملغي
    status: Mapped[str] = mapped_column(String(20), default="booked")
    notes: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[str] = mapped_column(String(50), default="")

    patient: Mapped[Patient] = relationship(back_populates="appointments")
    therapist: Mapped[Employee | None] = relationship()
    center: Mapped[Center] = relationship()

    STATUS_LABELS = {"booked": "محجوز", "done": "حضر", "no_show": "ما حضر", "cancelled": "ملغي"}

    @property
    def end(self) -> datetime:
        return self.start + timedelta(minutes=self.duration)

    @property
    def status_label(self) -> str:
        return self.STATUS_LABELS.get(self.status, self.status)


class Visit(Base):
    """جلسة علاج حصلت فعلاً. counts = تنخصم من رصيد جلسات المريض."""

    __tablename__ = "visits"

    id: Mapped[int] = mapped_column(primary_key=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id"), index=True)
    therapist_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"), nullable=True)
    appointment_id: Mapped[int | None] = mapped_column(ForeignKey("appointments.id"), nullable=True)
    # الاستمارة اللي تنحسب عليها الجلسة (دائرة من دوائرها)
    card_id: Mapped[int | None] = mapped_column(ForeignKey("treatment_cards.id"), nullable=True, index=True)
    # المركز اللي انعملت بيه الجلسة (المريض يكدر يكمّل بأي مركز)
    center_id: Mapped[int] = mapped_column(ForeignKey("centers.id"), default=1, server_default="1", index=True)
    at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, index=True)
    # درجة الألم من 0 إلى 10 حتى نتابع تحسّن المريض
    pain_level: Mapped[int | None] = mapped_column(Integer, nullable=True)
    notes: Mapped[str] = mapped_column(Text, default="")
    counts: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[str] = mapped_column(String(50), default="")

    patient: Mapped[Patient] = relationship(back_populates="visits")
    therapist: Mapped[Employee | None] = relationship()
    center: Mapped[Center] = relationship()


class TreatmentCard(Base):
    """استمارة المراجع (نفس الورقة): العلاجات المؤشرة، سعر الجلسة، عدد الجلسات.
    كل استمارة إلها فاتورة (للمدفوع والمتبقي والدخل)، وكل دائرة مكتملة = جلسة (Visit)."""

    __tablename__ = "treatment_cards"

    id: Mapped[int] = mapped_column(primary_key=True)
    patient_id: Mapped[int] = mapped_column(ForeignKey("patients.id"), index=True)
    invoice_id: Mapped[int | None] = mapped_column(ForeignKey("invoices.id"), nullable=True)
    center_id: Mapped[int] = mapped_column(ForeignKey("centers.id"), default=1, server_default="1", index=True)
    day: Mapped[date] = mapped_column(Date, default=date.today)
    session_price: Mapped[int] = mapped_column(Integer, default=0)
    sessions_count: Mapped[int] = mapped_column(Integer, default=0)
    # العلاجات المؤشرة، كل علاج بسطر
    treatments: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[str] = mapped_column(String(50), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    # آخر مرة الاستقبال تواصلت ويا المريض من قائمة المتابعة
    followed_up_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    patient: Mapped[Patient] = relationship(back_populates="cards")
    center: Mapped[Center] = relationship()
    invoice: Mapped["Invoice | None"] = relationship(cascade="all, delete-orphan", single_parent=True)
    visits: Mapped[list["Visit"]] = relationship(order_by="Visit.at")

    @property
    def treatment_list(self) -> list[str]:
        return [t for t in (self.treatments or "").split("\n") if t]

    @property
    def completed(self) -> int:
        return len(self.visits)


class Invoice(Base):
    __tablename__ = "invoices"

    id: Mapped[int] = mapped_column(primary_key=True)
    number: Mapped[str] = mapped_column(String(30), unique=True, default="")
    patient_id: Mapped[int | None] = mapped_column(ForeignKey("patients.id"), nullable=True, index=True)
    center_id: Mapped[int] = mapped_column(ForeignKey("centers.id"), default=1, server_default="1", index=True)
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
    patient: Mapped[Patient | None] = relationship(back_populates="invoices")
    center: Mapped[Center] = relationship()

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
    service_id: Mapped[int | None] = mapped_column(ForeignKey("services.id"), nullable=True)
    # كم جلسة تنضاف لرصيد المريض من هذا البند (العدد × جلسات الخدمة)
    sessions: Mapped[int] = mapped_column(Integer, default=0, server_default="0")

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
    # المركز اللي استلم الفلوس (ممكن غير مركز الفاتورة إذا المريض دفع بمركز ثاني)
    center_id: Mapped[int] = mapped_column(ForeignKey("centers.id"), default=1, server_default="1", index=True)
    amount: Mapped[int] = mapped_column(Integer)
    paid_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, index=True)
    received_by: Mapped[str] = mapped_column(String(50), default="")

    invoice: Mapped[Invoice] = relationship(back_populates="payments")


class Expense(Base):
    """صرفية (فاتورة مصاريف المركز): تنخصم من الدخل."""

    __tablename__ = "expenses"

    id: Mapped[int] = mapped_column(primary_key=True)
    day: Mapped[date] = mapped_column(Date, default=date.today, index=True)
    center_id: Mapped[int] = mapped_column(ForeignKey("centers.id"), default=1, server_default="1", index=True)
    category: Mapped[str] = mapped_column(String(80), default="", index=True)
    description: Mapped[str] = mapped_column(Text, default="")
    amount: Mapped[int] = mapped_column(Integer, default=0)
    created_by: Mapped[str] = mapped_column(String(50), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)

    center: Mapped[Center] = relationship()


class Setting(Base):
    """قيم عامة صغيرة يتشاركها النظام والبوت (اسم البوت، آخر إشعار انرسل...)."""

    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(50), primary_key=True)
    value: Mapped[str] = mapped_column(Text, default="")


class LinkToken(Base):
    """رابط ربط تليكرام لمرة وحدة: kind = employee أو admin."""

    __tablename__ = "link_tokens"

    token: Mapped[str] = mapped_column(String(40), primary_key=True)
    kind: Mapped[str] = mapped_column(String(20))
    target_id: Mapped[int] = mapped_column(Integer)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
