import pytest
from rest_framework.test import APIClient

from tests.conftest import make_user


def client_for(username, password="Budzet2026!"):
    c = APIClient()
    r = c.post("/api/auth/token/", {"username": username, "password": password}, format="json")
    assert r.status_code == 200, r.content
    c.credentials(HTTP_AUTHORIZATION="Bearer " + r.json()["access"])
    return c


def test_register_login_and_weak_password(db):
    c = APIClient()
    bad = c.post("/api/auth/register/", {"username": "x", "email": "x@x.pl", "password": "123"}, format="json")
    assert bad.status_code == 400 and bad.json()["error"]["code"] == "validation_error" and "password" in bad.json()["error"]["fields"]
    ok = c.post("/api/auth/register/", {"username": "nowy", "email": "n@x.pl", "password": "Silne-Haslo-2026"}, format="json")
    assert ok.status_code == 201
    dup = c.post("/api/auth/register/", {"username": "nowy", "email": "n2@x.pl", "password": "Silne-Haslo-2026"}, format="json")
    assert dup.status_code == 400
    assert client_for("nowy").get("/api/auth/me/").status_code == 200


def test_unauthenticated_is_401(db):
    r = APIClient().get("/api/households/")
    assert r.status_code == 401 and r.json()["error"]["code"] == "authentication_failed"


def test_t1_flow_and_error_format(world):
    w = world; c = client_for("jan"); base = f"/api/households/{w['h'].id}"
    r = c.post(f"{base}/transactions/", {"tx_type": "expense", "amount_gr": 5000, "tx_date": "2026-11-09",
                                         "account": w["a1"].id, "category": w["food"].id, "tag_ids": [w["tag"].id]}, format="json")
    assert r.status_code == 201, r.content
    body = r.json()
    assert body["transaction"]["amount"] == "50.00" and body["balances"][0]["balance_gr"] == 95000
    bad = c.post(f"{base}/transactions/", {"tx_type": "expense", "amount_gr": -5, "tx_date": "2026-13-01",
                                           "account": w["a1"].id, "category": w["food"].id}, format="json")
    err = bad.json()["error"]
    assert bad.status_code == 400 and {"amount_gr", "tx_date"} <= set(err["fields"])
    alien = c.post(f"{base}/transactions/", {"tx_type": "expense", "amount_gr": 5, "tx_date": "2026-11-09",
                                             "account": w["a1"].id, "category": w["alien_cat"].id}, format="json")
    assert alien.status_code == 400 and "category" in alien.json()["error"]["fields"]


def test_foreign_household_is_404(world):
    w = world
    c = client_for("obcy")
    assert c.get(f"/api/households/{w['h'].id}/accounts/").status_code == 404
    assert c.get(f"/api/households/{w['h'].id}/reports/balance/?date_from=2026-01-01&date_to=2026-12-31").status_code == 404


def test_transfer_update_delete_and_conflict(world):
    w = world; c = client_for("jan"); base = f"/api/households/{w['h'].id}/transactions"
    r = c.post(f"{base}/transfer/", {"account": w["a1"].id, "target_account": w["a2"].id, "amount_gr": 1000, "tx_date": "2026-11-09"}, format="json")
    assert r.status_code == 201 and len(r.json()["balances"]) == 2
    same = c.post(f"{base}/transfer/", {"account": w["a1"].id, "target_account": w["a1"].id, "amount_gr": 1, "tx_date": "2026-11-09"}, format="json")
    assert same.status_code == 400 and "target_account" in same.json()["error"]["fields"]
    tid = r.json()["transaction"]["id"]
    assert c.delete(f"{base}/{tid}/").status_code == 200
    assert c.patch(f"{base}/{tid}/", {"amount_gr": 5}, format="json").status_code == 409


def test_reports_and_validation(world):
    w = world; c = client_for("jan"); base = f"/api/households/{w['h'].id}"
    c.post(f"{base}/transactions/", {"tx_type": "expense", "amount_gr": 5000, "tx_date": "2026-11-09",
                                     "account": w["a1"].id, "category": w["food"].id}, format="json")
    r = c.get(f"{base}/reports/expenses-by-category/?date_from=2026-11-01&date_to=2026-11-30")
    assert r.status_code == 200 and r.json()[0]["total_gr"] == 5000
    assert c.get(f"{base}/reports/balance/?date_from=2026-12-01&date_to=2026-11-01").status_code == 400
    assert c.get(f"{base}/reports/monthly/?month=2026-11").status_code == 200
    assert c.get(f"{base}/reports/monthly-trend/?month_from=2026-09&month_to=2026-11").json()[0]["total_gr"] == 0
    csv = c.get(f"{base}/transactions/export/?date_from=2026-11-01&date_to=2026-11-30")
    assert csv.status_code == 200 and b"id;tx_date" in csv.content
    assert c.get(f"{base}/accounts/balance-check/").json()[0]["is_consistent"] == 1


def test_schema_generates(db):
    r = APIClient().get("/api/schema/")
    assert r.status_code == 200
