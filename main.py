import datetime as dt
import sqlite3
from contextlib import asynccontextmanager, closing
from decimal import Decimal
from enum import Enum
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Query, Response, status
from pydantic import BaseModel, Field

DB_PATH = Path(__file__).parent / "expenses.db"


# --- Data models ---

class Category(str, Enum):
    food = "Food"
    transport = "Transport"
    housing = "Housing"
    bills = "Bills"
    fun = "Fun"
    other = "Other"


class ExpenseIn(BaseModel):
    """What a client sends us to create or update an expense."""
    amount: Decimal = Field(gt=0, max_digits=10, decimal_places=2, examples=["12.50"])
    category: Category
    description: str = Field(default="", max_length=200)
    date: dt.date = Field(default_factory=dt.date.today)


class Expense(ExpenseIn):
    """What we send back: the same fields plus the database ID."""
    id: int


class CategoryTotal(BaseModel):
    category: Category
    total: Decimal
    count: int
    percent: float


class Summary(BaseModel):
    month: str | None
    total: Decimal
    by_category: list[CategoryTotal]


# --- Database ---

SCHEMA = """
CREATE TABLE IF NOT EXISTS expenses (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    date         TEXT    NOT NULL,
    amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
    category     TEXT    NOT NULL,
    description  TEXT    NOT NULL DEFAULT ''
)
"""


def init_db():
    with closing(sqlite3.connect(DB_PATH)) as conn:
        conn.execute(SCHEMA)
        conn.commit()


def get_conn():
    """Give each request its own database connection, and always close it afterwards."""
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row # rows behave like dictionaries: row["amount_cents"]
    try:
        yield conn
    finally: 
        conn.close()


Conn = Annotated[sqlite3.Connection, Depends(get_conn)]
MonthFilter = Annotated[str | None, Query(pattern=r"^\d{4}-\d{2}$", examples=["2026-12"])]


# Money is stored as whole cents (integers), so there are never rounding errors
def to_cents(amount: Decimal) -> int:
    return int(amount * 100)


def from_cents(cents: int) -> Decimal:
    return (Decimal(cents) / 100).quantize(Decimal("0.01"))


def row_to_expense(row) -> Expense:
    return Expense(
        id=row["id"],
        date=row["date"],
        amount=from_cents(row["amount_cents"]),
        category=row["category"],
        description=row["description"],
    )


def fetch_or_404(conn, expense_id: int):
    row = conn.execute("SELECT * FROM expenses WHERE id = ?", (expense_id)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail=f"Expense {expense_id} not found")
    return row