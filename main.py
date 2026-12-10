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

