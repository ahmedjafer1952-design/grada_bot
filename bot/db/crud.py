"""
دوال مساعدة للتعامل مع قاعدة البيانات (Create / Read / Update).
كل الكود اللي يحتاج يقرأ أو يكتب بقاعدة البيانات يستدعي هذي الدوال
بدل ما يكتب استعلامات SQLAlchemy بكل مكان بالمشروع.
"""
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .models import Address, Answer, Order, User


def get_or_create_user(session: Session, telegram_user) -> User:
    stmt = select(User).where(User.telegram_id == telegram_user.id)
    user = session.execute(stmt).scalar_one_or_none()
    if user is None:
        user = User(
            telegram_id=telegram_user.id,
            username=telegram_user.username,
            first_name=telegram_user.first_name,
            last_name=telegram_user.last_name,
        )
        session.add(user)
        session.commit()
        session.refresh(user)
    else:
        # نحدّث اليوزرنيم والاسم إذا تغيروا بتليكرام
        user.username = telegram_user.username
        user.first_name = telegram_user.first_name
        user.last_name = telegram_user.last_name
        session.commit()
    return user


def generate_order_number(session: Session) -> str:
    year = datetime.now().year
    prefix = f"ORD-{year}-"
    count = session.execute(
        select(func.count(Order.id)).where(Order.order_number.like(f"{prefix}%"))
    ).scalar_one()
    return f"{prefix}{count + 1:04d}"


def create_draft_order(session: Session, user: User) -> Order:
    order = Order(order_number=generate_order_number(session), user_id=user.id, status="draft")
    session.add(order)
    session.commit()
    session.refresh(order)
    return order


def get_draft_order(session: Session, user: User) -> Order | None:
    stmt = (
        select(Order)
        .where(Order.user_id == user.id, Order.status == "draft")
        .order_by(Order.id.desc())
    )
    return session.execute(stmt).scalars().first()


def discard_order(session: Session, order: Order) -> None:
    order.status = "cancelled"
    session.commit()


def upsert_answer(
    session: Session,
    order: Order,
    field_key: str,
    field_label: str,
    value_text: str | None = None,
    photo_file_id: str | None = None,
) -> Answer:
    stmt = select(Answer).where(Answer.order_id == order.id, Answer.field_key == field_key)
    answer = session.execute(stmt).scalar_one_or_none()
    if answer is None:
        answer = Answer(order_id=order.id, field_key=field_key)
        session.add(answer)
    answer.field_label = field_label
    answer.value_text = value_text
    answer.photo_file_id = photo_file_id
    session.commit()
    session.refresh(answer)
    return answer


def get_answers(session: Session, order: Order) -> list[Answer]:
    stmt = select(Answer).where(Answer.order_id == order.id).order_by(Answer.id)
    return list(session.execute(stmt).scalars().all())


def save_address(session: Session, order: Order, data: dict) -> Address:
    stmt = select(Address).where(Address.order_id == order.id)
    address = session.execute(stmt).scalar_one_or_none()
    if address is None:
        address = Address(order_id=order.id)
        session.add(address)
    for key, value in data.items():
        setattr(address, key, value)
    session.commit()
    session.refresh(address)
    return address


def get_address(session: Session, order: Order) -> Address | None:
    stmt = select(Address).where(Address.order_id == order.id)
    return session.execute(stmt).scalar_one_or_none()


def confirm_order(session: Session, order: Order) -> None:
    order.status = "new"
    order.confirmed_at = datetime.now()
    session.commit()


def update_order_status(session: Session, order_id: int, status: str) -> Order | None:
    order = session.get(Order, order_id)
    if order is None:
        return None
    order.status = status
    session.commit()
    return order


def get_order_by_id(session: Session, order_id: int) -> Order | None:
    return session.get(Order, order_id)


def get_latest_active_order_for_user(session: Session, telegram_id: int) -> Order | None:
    stmt = (
        select(Order)
        .join(User)
        .where(User.telegram_id == telegram_id, Order.status != "cancelled")
        .order_by(Order.id.desc())
    )
    return session.execute(stmt).scalars().first()


def list_all_orders(session: Session) -> list[Order]:
    stmt = select(Order).order_by(Order.id.desc())
    return list(session.execute(stmt).scalars().all())
