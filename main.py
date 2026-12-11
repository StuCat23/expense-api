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
    row = conn.execute("SELECT * FROM expenses WHERE id = ?", (expense_id,)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail=f"Expense {expense_id} not found")
    return row


# --- The app and endpoints ---

@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db() # runs once when the server starts
    yield


app = FastAPI(title="Expense Tracker API", version="1.0", lifespan=lifespan)


@app.post("/expenses", response_model=Expense, status_code=status.HTTP_201_CREATED)
def create_expense(expense: ExpenseIn, conn: Conn):
    cur = conn.execute(
        "INSERT INTO expenses (date, amount_cents, category, description) VALUES (?, ?, ?, ?)",
        (expense.date.isoformat(), to_cents(expense.amount), expense.category.value, expense.description),
    )
    conn.commit()
    return Expense(id=cur.lastrowid, **expense.model_dump())


@app.get("/expenses", response_model=list[Expense])
def list_expenses(
    conn: Conn,
    category: Category | None = None,
    month: MonthFilter = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    sql = "SELECT * FROM expenses WHERE 1=1"
    params = []
    if category:
        sql += " AND category = ?"
        params.append(category.value)
    if month:
        sql += " AND date LIKE ?"
        params.append(f"{month}-%")
    sql += " ORDER BY date DESC, id DESC LIMIT ? OFFSET ?"
    params += [limit, offset]
    return [row_to_expense(r) for r in conn.execute(sql, params)]


@app.get("/expenses/{expense_id}", response_model=Expense)
def get_expense(expense_id: int, conn: Conn):
    return row_to_expense(fetch_or_404(conn, expense_id))


@app.put("/expenses/{expense_id}", response_model=Expense)
def update_expense(expense_id: int, expense: ExpenseIn, conn: Conn):
    fetch_or_404(conn, expense_id)
    conn.execute(
        "UPDATE expenses SET date = ?, amount_cents = ?, category = ?, description = ? WHERE id = ?",
        (expense.date.isoformat(), to_cents(expense.amount), expense.category.value,
         expense.description, expense_id),
    )
    conn.commit()
    return Expense(id=expense_id, **expense.model_dump())


@app.delete("/expenses/{expense_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_expense(expense_id: int, conn: Conn):
    fetch_or_404(conn, expense_id)
    conn.execute("DELETE FROM expenses WHERE id = ?", (expense_id,))
    conn.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@app.get("/summary", response_model=Summary)
def summary(conn: Conn, month: MonthFilter = None):
    sql = "SELECT category, SUM(amount_cents) AS cents, COUNT(*) AS n FROM expenses"
    params = []
    if month: 
        sql += " WHERE DATE LIKE ?"
        params.append(f"{month}-%")
    sql += " GROUP BY category ORDER BY cents DESC"

    rows = conn.execute(sql, params).fetchall()
    total_cents = sum(r["cents"] for r in rows)
    return Summary(
        month=month,
        total=from_cents(total_cents),
        by_category=[
            CategoryTotal(
                category=r["category"],
                total=from_cents(r["cents"]),
                count=r["n"],
                percent=round(r["cents"] / total_cents * 100, 1),
            )
            for r in rows
        ],
    )