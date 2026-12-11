import pytest
from fastapi.testclient import TestClient

import main


@pytest.fixture
def client(tmp_path):
    """A fresh, empty database for every test, so tests never affect each other"""
    main.DB_PATH = tmp_path / "test.db"
    with TestClient(main.app) as c: # "with" runs the startup code (init_db)
        yield c


def add(client, amount="10.00", category="Food", date="2026-12-01", description=""):
    resp = client.post("/expenses", json={
        "amount": amount, "category": category, "date": date, "description": description,
    })
    assert resp.status_code == 201, resp.text
    return resp.json()


def test_create_and_fetch(client):
    created = add(client, amount="12.50", description="Lunch")
    assert created["id"] == 1
    fetched = client.get(f"/expenses/{created['id']}").json()
    assert fetched == created


def test_missing_espense_returns_404(client):
    assert client.get("/expenses/999").status_code == 404


@pytest.mark.parametrize("bad", [
    {"amount": "-5", "category": "Food"},
    {"amount": "0", "category": "Food"},
    {"amount": "1.234", "category": "Food"},
    {"amount": "10", "category": "Pizza"},
    {"category": "Food"},
])
def test_invalid_input_is_rejected(client, bad):
    assert client.post("/expenses", json=bad).status_code == 422


def test_money_math_is_exact(client):
    add(client, amount="0.10")
    add(client, amount="0.20")
    assert client.get("/summary").json()["total"] == "0.30"


def test_filter_by_month_and_category(client):
    add(client, date="2026-11-15", category="Food")
    add(client, date="2026-12-02", category="Food")
    add(client, date="2026-12-03", category="Fun")
    assert len(client.get("/expenses", params={"month": "2026-12"}).json()) == 2
    assert len(client.get("/expenses", params={"month": "2026-12", "category": "Fun"}).json()) == 1
    assert client.get("/expenses", params={"month": "December"}).status_code == 422


def test_summary_by_category(client):
    add(client, amount="30.00", category="Food")
    add(client, amount="10.00", category="Food")
    add(client, amount="60.00", category="Housing")
    data = client.get("/summary").json()
    assert data["total"] == "100.00"
    first = data["by_category"][0]
    assert (first["category"], first["percent"]) == ("Housing", 60.0)


def test_update_and_delete(client):
    e = add(client, amount="5.00")
    updated = client.put(f"/expenses/{e['id']}", json={"amount": "7.25", "category": "Fun"}).json()
    assert updated["amount"] == "7.25" and updated["category"] == "Fun"

    assert client.delete(f"/expenses/{e['id']}").status_code == 204
    assert client.get(f"/expenses/{e['id']}").status_code == 404