"""Pydantic-схемы запросов и ответов API.

Деньги в API передаются десятичными числами (рубли/копейки),
в базе хранятся целым числом копеек — см. main.py.
"""

from __future__ import annotations

import re
from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

CENT = Decimal("0.01")
MAX_AMOUNT = Decimal("1000000000")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]{2,}$")
PHONE_RE = re.compile(r"^\+?[\d\s()\-]{6,30}$")
CURRENCIES = {"RUB", "USD", "EUR", "KZT"}


def as_money(value) -> Decimal:
    """Приводит число/строку к Decimal с двумя знаками после точки."""
    try:
        amount = Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError("Некорректная сумма") from None
    if amount <= 0:
        raise ValueError("Сумма должна быть больше нуля")
    if amount > MAX_AMOUNT:
        raise ValueError("Сумма слишком большая")
    return amount


def _money_field(field_name: str = "amount"):
    @field_validator(field_name, mode="before")
    @classmethod
    def validate_money(cls, value):
        return as_money(value)

    return validate_money


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# --- Пользователи и токен ---

class UserCreate(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)
    email: str = Field(max_length=255)
    phone: str = Field(max_length=30)
    password: str = Field(min_length=8, max_length=128)

    @field_validator("full_name", "email", "phone")
    @classmethod
    def strip_value(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Поле не может быть пустым")
        return value

    @field_validator("email")
    @classmethod
    def validate_email(cls, value: str) -> str:
        value = value.lower()
        if not EMAIL_RE.match(value):
            raise ValueError("Некорректный email")
        return value

    @field_validator("phone")
    @classmethod
    def validate_phone(cls, value: str) -> str:
        if not PHONE_RE.match(value) or sum(ch.isdigit() for ch in value) < 6:
            raise ValueError("Некорректный номер телефона")
        return value

    @field_validator("password")
    @classmethod
    def validate_password(cls, value: str) -> str:
        if len(value.encode("utf-8")) > 72:
            raise ValueError("Пароль слишком длинный (максимум 72 байта)")
        return value


class UserLogin(BaseModel):
    email: str
    password: str

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        return value.strip().lower()


class UserOut(ORMModel):
    id: int
    full_name: str
    email: str
    phone: str
    created_at: datetime


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"


# --- Счета ---

class AccountCreate(BaseModel):
    currency: str = "RUB"

    @field_validator("currency")
    @classmethod
    def validate_currency(cls, value: str) -> str:
        value = value.strip().upper()
        if value not in CURRENCIES:
            raise ValueError("Поддерживаемые валюты: RUB, USD, EUR, KZT")
        return value


class AccountOut(ORMModel):
    id: int
    account_number: str
    balance: Decimal
    currency: str
    status: str
    created_at: datetime


class DepositRequest(BaseModel):
    account_id: int = Field(gt=0)
    amount: Decimal

    validate_amount = _money_field("amount")


class WithdrawRequest(BaseModel):
    account_id: int = Field(gt=0)
    amount: Decimal

    validate_amount = _money_field("amount")


class TransferRequest(BaseModel):
    from_account_id: int = Field(gt=0)
    to_account_number: str = Field(min_length=8, max_length=32)
    amount: Decimal
    description: str = Field(default="", max_length=255)

    validate_amount = _money_field("amount")

    @field_validator("to_account_number")
    @classmethod
    def strip_number(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Укажите номер счёта получателя")
        return value


# --- Операции ---

class TransactionOut(ORMModel):
    id: int
    from_account_id: Optional[int] = None
    to_account_id: Optional[int] = None
    amount: Decimal
    type: str
    status: str
    description: str
    created_at: datetime


# --- Кредиты ---

class CreditCreate(BaseModel):
    amount: Decimal
    term_months: int = Field(ge=3, le=60)
    account_id: Optional[int] = None

    validate_amount = _money_field("amount")


class CreditRepay(BaseModel):
    amount: Optional[Decimal] = None

    @field_validator("amount", mode="before")
    @classmethod
    def validate_amount(cls, value):
        return as_money(value) if value is not None else None


class CreditInstallment(BaseModel):
    number: int
    due_date: datetime
    payment: Decimal
    principal: Decimal
    interest: Decimal
    remaining: Decimal


class CreditOut(ORMModel):
    id: int
    user_id: int
    account_id: int
    amount: Decimal
    interest_rate: Decimal
    term_months: int
    remaining: Decimal
    status: str
    issued_at: datetime
    monthly_payment: Decimal
    schedule: list[CreditInstallment] = Field(default_factory=list)
