"""Мобильный банк: FastAPI + SQLAlchemy + JWT + раздача фронтенда.

Бэкенд состоит ровно из трёх файлов: database.py, schemas.py, main.py.
"""

from __future__ import annotations

import hashlib
import os
import secrets
from contextlib import asynccontextmanager, contextmanager
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from pathlib import Path
from typing import Optional

import bcrypt
import jwt
from fastapi import Depends, FastAPI, HTTPException, Query, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.security import OAuth2PasswordBearer
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from jwt.exceptions import PyJWTError
from pydantic import ValidationError
from sqlalchemy import Column, DateTime, ForeignKey, Integer, Numeric, String
from sqlalchemy.orm import Session, relationship

from database import Base, SessionLocal, engine, get_db
from schemas import (
    AccountCreate,
    AccountOut,
    CreditCreate,
    CreditInstallment,
    CreditOut,
    CreditRepay,
    DepositRequest,
    Token,
    TransactionOut,
    TransferRequest,
    UserCreate,
    UserLogin,
    UserOut,
    WithdrawRequest,
)

BASE_DIR = Path(__file__).resolve().parent
SECRET_FILE = BASE_DIR / ".secret_key"
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "60"))
CENT = Decimal("0.01")
DEMO_EMAIL = "demo@mobibank.ru"
DEMO_PASSWORD = "Demo12345"


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def load_secret_key() -> str:
    if os.getenv("SECRET_KEY"):
        return os.environ["SECRET_KEY"]
    if SECRET_FILE.exists():
        return SECRET_FILE.read_text(encoding="utf-8").strip()
    key = secrets.token_hex(32)
    SECRET_FILE.write_text(key, encoding="utf-8")
    try:
        SECRET_FILE.chmod(0o600)
    except OSError:
        pass
    return key


SECRET_KEY = load_secret_key()
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login")


# ------------------------------- Модели БД ---------------------------------

class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    full_name = Column(String(120), nullable=False)
    email = Column(String(255), nullable=False, unique=True, index=True)
    phone = Column(String(30), nullable=False, unique=True)
    hashed_password = Column(String(255), nullable=False)
    created_at = Column(DateTime, default=utcnow, nullable=False)

    accounts = relationship("Account", back_populates="user", cascade="all, delete-orphan")
    credits = relationship("Credit", back_populates="user", cascade="all, delete-orphan")


class Account(Base):
    __tablename__ = "accounts"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    account_number = Column(String(32), nullable=False, unique=True, index=True)
    balance_cents = Column(Integer, nullable=False, default=0)
    currency = Column(String(3), nullable=False, default="RUB")
    status = Column(String(16), nullable=False, default="active")
    created_at = Column(DateTime, default=utcnow, nullable=False)

    user = relationship("User", back_populates="accounts")


class Transaction(Base):
    __tablename__ = "transactions"

    id = Column(Integer, primary_key=True, index=True)
    from_account_id = Column(Integer, ForeignKey("accounts.id", ondelete="SET NULL"), nullable=True, index=True)
    to_account_id = Column(Integer, ForeignKey("accounts.id", ondelete="SET NULL"), nullable=True, index=True)
    amount_cents = Column(Integer, nullable=False)
    type = Column(String(12), nullable=False, index=True)
    status = Column(String(12), nullable=False, default="completed")
    description = Column(String(255), nullable=False, default="")
    created_at = Column(DateTime, default=utcnow, nullable=False, index=True)


class Credit(Base):
    __tablename__ = "credits"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    account_id = Column(Integer, ForeignKey("accounts.id", ondelete="RESTRICT"), nullable=False, index=True)
    amount_cents = Column(Integer, nullable=False)
    interest_rate = Column(Numeric(5, 2), nullable=False)
    term_months = Column(Integer, nullable=False)
    remaining_cents = Column(Integer, nullable=False)
    status = Column(String(12), nullable=False, default="active")
    issued_at = Column(DateTime, default=utcnow, nullable=False)

    user = relationship("User", back_populates="credits")


# ------------------------------ Утилиты ------------------------------------

def to_cents(amount: Decimal | int) -> int:
    return int((Decimal(amount) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def from_cents(cents: int) -> Decimal:
    return (Decimal(cents) / 100).quantize(CENT)


def hash_password(password: str) -> str:
    # bcrypt работает только с первыми 72 байтами; хешируем SHA-256 на всякий случай
    digest = hashlib.sha256(password.encode("utf-8")).digest()
    return bcrypt.hashpw(digest, bcrypt.gensalt()).decode("ascii")


def verify_password(password: str, hashed: str) -> bool:
    try:
        digest = hashlib.sha256(password.encode("utf-8")).digest()
        return bcrypt.checkpw(digest, hashed.encode("ascii"))
    except (ValueError, TypeError):
        return False


def create_access_token(user_id: int) -> str:
    expire = datetime.now(timezone.utc) + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    payload = {"sub": str(user_id), "exp": expire, "iat": datetime.now(timezone.utc)}
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


def generate_account_number(db: Session) -> str:
    while True:
        number = "40817810" + "".join(secrets.choice("0123456789") for _ in range(10))
        if not db.query(Account.id).filter(Account.account_number == number).first():
            return number


@contextmanager
def atomic(db: Session):
    """Одна транзакция на операцию: либо все изменения, либо ни одного."""
    try:
        yield
        db.commit()
    except Exception:
        db.rollback()
        raise


def locked_account(db: Session, account_id: int) -> Optional[Account]:
    query = db.query(Account).filter(Account.id == account_id)
    if engine.dialect.name != "sqlite":
        query = query.with_for_update()  # блокировка строки в PostgreSQL
    return query.first()


def get_user_account(db: Session, user_id: int, account_id: int, *, check_active: bool = True) -> Account:
    account = locked_account(db, account_id)
    if not account or account.user_id != user_id:
        raise HTTPException(status_code=404, detail="Счёт не найден")
    if check_active and account.status != "active":
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Счёт закрыт")
    return account


def account_out(account: Account) -> dict:
    return {
        "id": account.id,
        "account_number": account.account_number,
        "balance": from_cents(account.balance_cents),
        "currency": account.currency,
        "status": account.status,
        "created_at": account.created_at,
    }


def transaction_out(item: Transaction) -> dict:
    return {
        "id": item.id,
        "from_account_id": item.from_account_id,
        "to_account_id": item.to_account_id,
        "amount": from_cents(item.amount_cents),
        "type": item.type,
        "status": item.status,
        "description": item.description or "",
        "created_at": item.created_at,
    }


CREDIT_RATES = {
    3: Decimal("12.00"),
    6: Decimal("13.50"),
    12: Decimal("15.00"),
    24: Decimal("17.00"),
    36: Decimal("18.50"),
    60: Decimal("21.00"),
}


def rate_for_term(term_months: int) -> Decimal:
    if term_months in CREDIT_RATES:
        return CREDIT_RATES[term_months]
    return Decimal("15.00") + Decimal(max(0, term_months - 12)) * Decimal("0.10")


def annuity_payment(amount_cents: int, rate: Decimal, term_months: int) -> Decimal:
    amount = from_cents(amount_cents)
    monthly_rate = rate / Decimal(1200)
    if monthly_rate == 0:
        payment = amount / Decimal(term_months)
    else:
        payment = amount * monthly_rate / (1 - (1 + monthly_rate) ** (-term_months))
    return payment.quantize(CENT, rounding=ROUND_HALF_UP)


def add_months(value: datetime, months: int) -> datetime:
    total = value.year * 12 + value.month - 1 + months
    year, month_index = divmod(total, 12)
    month = month_index + 1
    leap = year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)
    days = [31, 29 if leap else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
    day = min(value.day, days[month - 1])
    return value.replace(year=year, month=month, day=day)


def credit_schedule(
    amount_cents: int, rate: Decimal, term_months: int, issued_at: datetime
) -> list[dict]:
    payment_cents = to_cents(annuity_payment(amount_cents, rate, term_months))
    monthly_rate = rate / Decimal(1200)
    remaining = amount_cents
    rows: list[dict] = []
    for number in range(1, term_months + 1):
        interest = int((Decimal(remaining) * monthly_rate).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
        principal = payment_cents - interest
        if number == term_months or principal >= remaining:
            principal = remaining
        payment = principal + interest
        remaining -= principal
        rows.append(
            {
                "number": number,
                "due_date": add_months(issued_at, number),
                "payment": from_cents(payment),
                "principal": from_cents(principal),
                "interest": from_cents(interest),
                "remaining": from_cents(remaining),
            }
        )
        if remaining <= 0:
            break
    return rows


def credit_out(credit: Credit, *, with_schedule: bool = True) -> dict:
    rate = Decimal(str(credit.interest_rate))
    result = {
        "id": credit.id,
        "user_id": credit.user_id,
        "account_id": credit.account_id,
        "amount": from_cents(credit.amount_cents),
        "interest_rate": rate,
        "term_months": credit.term_months,
        "remaining": from_cents(credit.remaining_cents),
        "status": credit.status,
        "issued_at": credit.issued_at,
        "monthly_payment": annuity_payment(credit.amount_cents, rate, credit.term_months),
    }
    if with_schedule:
        result["schedule"] = credit_schedule(
            credit.amount_cents, rate, credit.term_months, credit.issued_at
        )
    return result


def parse_date_filter(value: str, *, end: bool) -> datetime:
    try:
        result = datetime.fromisoformat(value)
    except ValueError:
        raise HTTPException(status_code=400, detail="Некорректная дата") from None
    if len(value.strip()) == 10:
        result = result.replace(
            hour=23 if end else 0, minute=59 if end else 0,
            second=59 if end else 0, microsecond=999999 if end else 0,
        )
    return result


def seed_demo(db: Session) -> None:
    if db.query(User.id).filter(User.email == DEMO_EMAIL).first():
        return
    user = User(
        full_name="Демо Пользователь",
        email=DEMO_EMAIL,
        phone="+79990000000",
        hashed_password=hash_password(DEMO_PASSWORD),
    )
    db.add(user)
    db.flush()
    account = Account(
        user_id=user.id,
        account_number=generate_account_number(db),
        balance_cents=to_cents(Decimal("150000.00")),
        currency="RUB",
        status="active",
    )
    db.add(account)
    db.flush()
    db.add(
        Transaction(
            to_account_id=account.id,
            amount_cents=account.balance_cents,
            type="deposit",
            status="completed",
            description="Начальный баланс демо-счёта",
        )
    )
    db.commit()


# --------------------------- Приложение и auth ------------------------------

@asynccontextmanager
async def lifespan(app: FastAPI):
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        seed_demo(db)
    yield


app = FastAPI(title="MobiBank API", description="Мобильный банк на FastAPI + JWT", version="1.0.0", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

UNAUTHORIZED = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="Не удалось проверить учётные данные",
    headers={"WWW-Authenticate": "Bearer"},
)


def get_current_user(token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)) -> User:
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        user_id = int(payload.get("sub", ""))
    except (PyJWTError, ValueError, TypeError):
        raise UNAUTHORIZED from None
    user = db.query(User).filter(User.id == user_id).first()
    if user is None:
        raise UNAUTHORIZED
    return user


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    return response


# -------------------------------- Auth (public) -----------------------------

@app.post("/auth/register", response_model=UserOut, status_code=201, tags=["auth"])
def register(payload: UserCreate, db: Session = Depends(get_db)):
    if db.query(User.id).filter(User.email == payload.email).first():
        raise HTTPException(status_code=409, detail="Пользователь с таким email уже существует")
    if db.query(User.id).filter(User.phone == payload.phone).first():
        raise HTTPException(status_code=409, detail="Пользователь с таким телефоном уже существует")
    user = User(
        full_name=payload.full_name,
        email=payload.email,
        phone=payload.phone,
        hashed_password=hash_password(payload.password),
    )
    db.add(user)
    db.flush()
    db.add(
        Account(
            user_id=user.id,
            account_number=generate_account_number(db),
            balance_cents=0,
            currency="RUB",
            status="active",
        )
    )
    try:
        db.commit()
    except Exception:
        db.rollback()
        raise HTTPException(status_code=409, detail="Не удалось создать пользователя") from None
    db.refresh(user)
    return user


@app.post("/auth/login", response_model=Token, tags=["auth"])
def login(payload: UserLogin, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == payload.email.lower().strip()).first()
    if not user or not verify_password(payload.password, user.hashed_password):
        raise HTTPException(status_code=401, detail="Неверный email или пароль")
    return Token(access_token=create_access_token(user.id))


@app.get("/users/me", response_model=UserOut, tags=["auth"])
def users_me(current_user: User = Depends(get_current_user)):
    return current_user


# -------------------------------- Счета ------------------------------------

@app.post("/accounts", response_model=AccountOut, status_code=201, tags=["accounts"])
def create_account(
    payload: AccountCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    account = Account(
        user_id=current_user.id,
        account_number=generate_account_number(db),
        balance_cents=0,
        currency=payload.currency,
        status="active",
    )
    with atomic(db):
        db.add(account)
        db.flush()
    db.refresh(account)
    return account_out(account)


@app.get("/accounts", response_model=list[AccountOut], tags=["accounts"])
def list_accounts(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    accounts = db.query(Account).filter(Account.user_id == current_user.id).order_by(Account.id).all()
    return [account_out(item) for item in accounts]


@app.get("/accounts/{account_id}", response_model=AccountOut, tags=["accounts"])
def get_account(
    account_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return account_out(get_user_account(db, current_user.id, account_id, check_active=False))


@app.post("/accounts/deposit", response_model=AccountOut, tags=["accounts"])
def deposit(
    payload: DepositRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    amount = to_cents(payload.amount)
    account = get_user_account(db, current_user.id, payload.account_id)
    with atomic(db):
        account.balance_cents += amount
        db.add(
            Transaction(
                to_account_id=account.id,
                amount_cents=amount,
                type="deposit",
                status="completed",
                description="Пополнение счёта",
            )
        )
    db.refresh(account)
    return account_out(account)


@app.post("/accounts/withdraw", response_model=AccountOut, tags=["accounts"])
def withdraw(
    payload: WithdrawRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    amount = to_cents(payload.amount)
    account = get_user_account(db, current_user.id, payload.account_id)
    if account.balance_cents < amount:
        raise HTTPException(status_code=400, detail="Недостаточно средств на счёте")
    with atomic(db):
        account.balance_cents -= amount
        db.add(
            Transaction(
                from_account_id=account.id,
                amount_cents=amount,
                type="withdraw",
                status="completed",
                description="Снятие со счёта",
            )
        )
    db.refresh(account)
    return account_out(account)


@app.post("/accounts/transfer", response_model=TransactionOut, tags=["accounts"])
def transfer(
    payload: TransferRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    amount = to_cents(payload.amount)
    source = get_user_account(db, current_user.id, payload.from_account_id)
    target = db.query(Account).filter(Account.account_number == payload.to_account_number).first()
    if not target:
        raise HTTPException(status_code=404, detail="Счёт получателя не найден")
    if target.id == source.id:
        raise HTTPException(status_code=400, detail="Нельзя перевести на тот же счёт")
    if target.status != "active":
        raise HTTPException(status_code=400, detail="Счёт получателя закрыт")
    if source.balance_cents < amount:
        raise HTTPException(status_code=400, detail="Недостаточно средств на счёте")

    record = Transaction(
        from_account_id=source.id,
        to_account_id=target.id,
        amount_cents=amount,
        type="transfer",
        status="completed",
        description=payload.description.strip() or "Перевод между счетами",
    )
    with atomic(db):
        source.balance_cents -= amount
        target.balance_cents += amount
        db.add(record)
    db.refresh(record)
    return transaction_out(record)


# ----------------------------- История -------------------------------------

def filtered_transactions(
    db: Session,
    user_id: int,
    type_filter: Optional[str],
    date_from: Optional[str],
    date_to: Optional[str],
    min_amount: Optional[Decimal],
    max_amount: Optional[Decimal],
):
    account_ids = [row.id for row in db.query(Account.id).filter(Account.user_id == user_id).all()]
    if not account_ids:
        return []
    query = db.query(Transaction).filter(
        (Transaction.from_account_id.in_(account_ids)) | (Transaction.to_account_id.in_(account_ids))
    )
    if type_filter:
        query = query.filter(Transaction.type == type_filter)
    if date_from:
        query = query.filter(Transaction.created_at >= parse_date_filter(date_from, end=False))
    if date_to:
        query = query.filter(Transaction.created_at <= parse_date_filter(date_to, end=True))
    if min_amount is not None:
        query = query.filter(Transaction.amount_cents >= to_cents(min_amount))
    if max_amount is not None:
        query = query.filter(Transaction.amount_cents <= to_cents(max_amount))
    return query.order_by(Transaction.created_at.desc(), Transaction.id.desc()).all()


@app.get("/transactions", response_model=list[TransactionOut], tags=["transactions"])
def list_transactions(
    type: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    min_amount: Optional[Decimal] = None,
    max_amount: Optional[Decimal] = None,
    limit: int = Query(100, ge=1, le=200),
    offset: int = Query(0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    items = filtered_transactions(
        db, current_user.id, type, date_from, date_to, min_amount, max_amount
    )[offset: offset + limit]
    return [transaction_out(item) for item in items]


@app.get("/transactions/{account_id}", response_model=list[TransactionOut], tags=["transactions"])
def account_transactions(
    account_id: int,
    type: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    min_amount: Optional[Decimal] = None,
    max_amount: Optional[Decimal] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    account = get_user_account(db, current_user.id, account_id, check_active=False)
    items = filtered_transactions(
        db, current_user.id, type, date_from, date_to, min_amount, max_amount
    )
    items = [
        item for item in items
        if account.id in (item.from_account_id, item.to_account_id)
    ]
    return [transaction_out(item) for item in items]


# ----------------------------- Кредиты -------------------------------------

@app.post("/credits", response_model=CreditOut, status_code=201, tags=["credits"])
def apply_credit(
    payload: CreditCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if payload.account_id is not None:
        account = get_user_account(db, current_user.id, payload.account_id)
    else:
        account = (
            db.query(Account)
            .filter(Account.user_id == current_user.id, Account.status == "active")
            .order_by(Account.id)
            .first()
        )
        if not account:
            raise HTTPException(status_code=400, detail="Сначала создайте счёт")
    amount = to_cents(payload.amount)
    rate = rate_for_term(payload.term_months)
    credit = Credit(
        user_id=current_user.id,
        account_id=account.id,
        amount_cents=amount,
        interest_rate=rate,
        term_months=payload.term_months,
        remaining_cents=amount,
        status="active",
        issued_at=utcnow(),
    )
    with atomic(db):
        db.add(credit)
        db.flush()
        account.balance_cents += amount
        db.add(
            Transaction(
                to_account_id=account.id,
                amount_cents=amount,
                type="deposit",
                status="completed",
                description=f"Выдача кредита №{credit.id}",
            )
        )
    db.refresh(credit)
    return credit_out(credit)


@app.get("/credits", response_model=list[CreditOut], tags=["credits"])
def list_credits(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    credits = (
        db.query(Credit)
        .filter(Credit.user_id == current_user.id)
        .order_by(Credit.issued_at.desc(), Credit.id.desc())
        .all()
    )
    return [credit_out(item) for item in credits]


@app.get("/credits/{credit_id}", response_model=CreditOut, tags=["credits"])
def get_credit(
    credit_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    credit = db.query(Credit).filter(Credit.id == credit_id, Credit.user_id == current_user.id).first()
    if not credit:
        raise HTTPException(status_code=404, detail="Кредит не найден")
    return credit_out(credit)


@app.post("/credits/{credit_id}/repay", response_model=CreditOut, tags=["credits"])
def repay_credit(
    credit_id: int,
    payload: CreditRepay,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    credit = db.query(Credit).filter(Credit.id == credit_id, Credit.user_id == current_user.id).first()
    if not credit:
        raise HTTPException(status_code=404, detail="Кредит не найден")
    if credit.status == "repaid":
        raise HTTPException(status_code=400, detail="Кредит уже погашен")
    amount = to_cents(payload.amount) if payload.amount is not None else credit.remaining_cents
    if amount > credit.remaining_cents:
        raise HTTPException(status_code=400, detail="Сумма больше остатка кредита")
    account = get_user_account(db, current_user.id, credit.account_id)
    if account.balance_cents < amount:
        raise HTTPException(status_code=400, detail="Недостаточно средств на счёте списания")
    with atomic(db):
        account.balance_cents -= amount
        credit.remaining_cents -= amount
        if credit.remaining_cents == 0:
            credit.status = "repaid"
        db.add(
            Transaction(
                from_account_id=account.id,
                amount_cents=amount,
                type="withdraw",
                status="completed",
                description=f"Погашение кредита №{credit.id}",
            )
        )
    db.refresh(credit)
    return credit_out(credit)


# --------------------------- Фронтенд (12 экранов) --------------------------

def render(request: Request, name: str, title: str, *, show_nav: bool = True, **context):
    return templates.TemplateResponse(
        request=request,
        name=name,
        context={
            "title": title,
            "show_nav": show_nav,
            "page": name.removesuffix(".html"),
            **context,
        },
    )


@app.get("/", include_in_schema=False)
def index():
    return RedirectResponse("/login", status_code=302)


@app.get("/login", response_class=HTMLResponse, include_in_schema=False)
def login_page(request: Request):
    return render(request, "login.html", "Вход", show_nav=False)


@app.get("/register", response_class=HTMLResponse, include_in_schema=False)
def register_page(request: Request):
    return render(request, "register.html", "Регистрация", show_nav=False)


@app.get("/app/dashboard", response_class=HTMLResponse, include_in_schema=False)
def dashboard_page(request: Request):
    return render(request, "dashboard.html", "Главная")


@app.get("/app/accounts", response_class=HTMLResponse, include_in_schema=False)
def accounts_page(request: Request):
    return render(request, "accounts.html", "Счета")


@app.get("/app/deposit", response_class=HTMLResponse, include_in_schema=False)
def deposit_page(request: Request):
    return render(request, "deposit.html", "Пополнение")


@app.get("/app/withdraw", response_class=HTMLResponse, include_in_schema=False)
def withdraw_page(request: Request):
    return render(request, "withdraw.html", "Снятие")


@app.get("/app/transfer", response_class=HTMLResponse, include_in_schema=False)
def transfer_page(request: Request):
    return render(request, "transfer.html", "Перевод")


@app.get("/app/history", response_class=HTMLResponse, include_in_schema=False)
def history_page(request: Request):
    return render(request, "history.html", "История")


@app.get("/app/credits", response_class=HTMLResponse, include_in_schema=False)
def credits_page(request: Request):
    return render(request, "credits.html", "Кредиты")


@app.get("/app/credits/apply", response_class=HTMLResponse, include_in_schema=False)
def credit_apply_page(request: Request):
    return render(request, "credit_apply.html", "Заявка на кредит")


@app.get("/app/credits/{credit_id}", response_class=HTMLResponse, include_in_schema=False)
def credit_detail_page(request: Request, credit_id: int):
    return render(request, "credit_detail.html", "Кредит", credit_id=credit_id)


@app.get("/app/profile", response_class=HTMLResponse, include_in_schema=False)
def profile_page(request: Request):
    return render(request, "profile.html", "Профиль")
