from datetime import date
import pytest
from rest_framework.test import APIClient
from budget import services
from budget.models import Account, HouseholdMember, RecurringRule, Transaction

pytestmark = pytest.mark.django_db
def url(home, path):
    return f"/api/households/{home.id}/{path}"

def test_register_login_and_me():
    client = APIClient()
    r = client.post("/api/auth/register/", {"username": "ola", "email": "ola@example.com","password": "Bezpieczne-Haslo-1", "first_name": "Ola"}, format="json")
    assert r.status_code == 201 and r.data["profile"]["display_name"] == "Ola"
    r = client.post("/api/auth/token/", {"username": "ola", "password": "Bezpieczne-Haslo-1"}, format="json")
    assert r.status_code == 200 and "access" in r.data and "refresh" in r.data
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {r.data['access']}")
    r = client.get("/api/auth/me/")
    assert r.status_code == 200 and r.data["username"] == "ola"
    r = client.patch("/api/auth/me/", {"profile": {"display_name": "Aleksandra", "language": "en"}}, format="json")
    assert r.status_code == 200 and r.data["profile"]["display_name"] == "Aleksandra"

def test_register_validation_errors(jan):
    r = APIClient().post("/api/auth/register/", {"username": "jan", "email": "zly", "password": "123"}, format="json")
    assert r.status_code == 400
    assert r.data["error"]["code"] == "validation_error"
    assert {"email", "password"} <= set(r.data["error"]["fields"])
    r = APIClient().post("/api/auth/register/", {"username": "jan", "email": "inny@example.com","password": "Bezpieczne-Haslo-1"}, format="json")
    assert r.status_code == 400 and "username" in r.data["error"]["fields"]

def test_requires_authentication(home):
    r = APIClient().get(url(home, "accounts/"))
    assert r.status_code == 401 and r.data["error"]["code"] == "not_authenticated"

def test_household_isolation(api_obcy, home, bank, food):
    for path in ["accounts/", "transactions/", "categories/", f"accounts/{bank.id}/", "reports/balance/?date_from=2026-11-01&date_to=2026-12-01"]:
        r = api_obcy.get(url(home, path))
        assert r.status_code == 404, path
    r = api_obcy.post(url(home, "transactions/"), {"tx_type": "expense", "amount_gr": 1, "tx_date": "2026-11-05","category": food.id, "account": bank.id}, format="json")
    assert r.status_code == 404
    assert Transaction.objects.count() == 0

def test_cannot_reference_other_household_objects(api, home, bank, foreign_account, foreign_category):
    r = api.post(url(home, "transactions/"), {"tx_type": "expense", "amount_gr": 100, "tx_date": "2026-11-05","category": foreign_category.id, "account": bank.id}, format="json")
    assert r.status_code == 400 and "category" in r.data["error"]["fields"]
    r = api.post(url(home, "transactions/transfer/"), {"account": bank.id, "target_account": foreign_account.id,"amount_gr": 100, "tx_date": "2026-11-05"}, format="json")
    assert r.status_code == 400 and "target_account" in r.data["error"]["fields"]
    
def test_household_crud_and_membership(api, api_kacper, api_obcy, home, jan, obcy):
    r = api.get("/api/households/")
    assert r.data["count"] == 1 and r.data["results"][0]["my_role"] == "admin"
    r = api.post("/api/households/", {"name": "Działka", "currency_code": "eur"}, format="json")
    assert r.status_code == 201 and r.data["currency_code"] == "EUR" and r.data["my_role"] == "admin"
    assert api_kacper.patch(f"/api/households/{home.id}/", {"name": "X"}, format="json").status_code == 403
    assert api.patch(f"/api/households/{home.id}/", {"name": "Dom 2"}, format="json").data["name"] == "Dom 2"
    assert api_kacper.post(url(home, "members/"), {"identifier": "obcy"}, format="json").status_code == 403
    r = api.post(url(home, "members/"), {"identifier": "obcy@example.com"}, format="json")
    assert r.status_code == 201 and r.data["status"] == "invited"
    assert api.post(url(home, "members/"), {"identifier": "obcy"}, format="json").status_code == 409
    assert api.post(url(home, "members/"), {"identifier": "nikt"}, format="json").status_code == 404
    invitations = api_obcy.get("/api/invitations/").data
    assert invitations[0]["household"]["name"] == "Dom 2"
    r = api_obcy.post(f"/api/invitations/{invitations[0]['id']}/accept/")
    assert r.status_code == 200 and r.data["status"] == "active"
    assert api_obcy.get(url(home, "accounts/")).status_code == 200
    members = api.get(url(home, "members/")).data
    assert len(members) == 3
    obcy_m = next(m for m in members if m["user"]["username"] == "obcy")
    assert api.patch(url(home, f"members/{obcy_m['id']}/"), {"role": "admin"}, format="json").data["role"] == "admin"
    assert api.delete(url(home, f"members/{obcy_m['id']}/")).status_code == 204
    jan_m = HouseholdMember.objects.get(household=home, user=jan)
    r = api.delete(url(home, f"members/{jan_m.id}/"))
    assert r.status_code == 409 and "ostatniego" in r.data["error"]["message"]

def test_decline_invitation(api, api_obcy, home):
    api.post(url(home, "members/"), {"identifier": "obcy"}, format="json")
    inv = api_obcy.get("/api/invitations/").data[0]
    assert api_obcy.post(f"/api/invitations/{inv['id']}/decline/").status_code == 204
    assert api_obcy.get("/api/invitations/").data == []
    assert api_obcy.post(f"/api/invitations/{inv['id']}/accept/").status_code == 404

def test_accounts_categories_tags(api, home):
    r = api.post(url(home, "accounts/"), {"name": "Skarbonka", "account_type": "savings", "initial_balance_gr": 5000}, format="json")
    assert r.status_code == 201 and r.data["balance_gr"] == 5000 and r.data["balance"] == "50.00"
    acc_id = r.data["id"]
    assert api.post(url(home, "accounts/"), {"name": "skarbonka", "account_type": "cash"}, format="json").status_code == 400
    assert api.post(url(home, "accounts/"), {"name": "Y", "account_type": "krypto"}, format="json").status_code == 400
    assert api.patch(url(home, f"accounts/{acc_id}/"), {"initial_balance_gr": 7000}, format="json").data["balance_gr"] == 7000
    assert api.delete(url(home, f"accounts/{acc_id}/")).status_code == 204
    assert all(a["id"] != acc_id for a in api.get(url(home, "accounts/")).data["results"])
    assert any(a["id"] == acc_id for a in api.get(url(home, "accounts/?include_inactive=true")).data["results"])
    assert api.post(url(home, f"accounts/{acc_id}/restore/")).data["is_active"] is True

    r = api.post(url(home, "categories/"), {"name": "Kot", "category_type": "expense"}, format="json")
    assert r.status_code == 201
    assert api.post(url(home, "categories/"), {"name": "kot", "category_type": "expense"}, format="json").status_code == 400
    assert len(api.get(url(home, "categories/?category_type=income")).data) == 2

    r = api.post(url(home, "tags/"), {"name": "urlop"}, format="json")
    assert r.status_code == 201
    assert api.post(url(home, "tags/"), {"name": "  "}, format="json").status_code == 400


def test_category_type_change_blocked_when_used(api, jan, home, bank, food):
    services.add_transaction(user=jan, account=bank, category=food, tx_type="expense", amount_gr=1, tx_date=date(2026, 11, 1))
    r = api.patch(url(home, f"categories/{food.id}/"), {"category_type": "income"}, format="json")
    assert r.status_code == 400 and "category_type" in r.data["error"]["fields"]

def test_transaction_lifecycle(api, home, bank, cash, food, rent):
    tag = api.post(url(home, "tags/"), {"name": "weekend"}, format="json").data
    api.post(url(home, "limits/"), {"category": food.id, "month": "2026-11", "limit_gr": 5_000}, format="json")
    r = api.post(url(home, "transactions/"), {"tx_type": "expense", "amount_gr": 4_500, "tx_date": "2026-11-05","category": food.id, "account": bank.id, "tag_ids": [tag["id"]],"description": "Zakupy"}, format="json")
    assert r.status_code == 201
    assert r.data["balances"][0]["balance_gr"] == 95_500
    assert r.data["budget_warning"]["status"] == "warning"
    assert r.data["transaction"]["tags"][0]["name"] == "weekend"
    tx_id = r.data["transaction"]["id"]

    r = api.patch(url(home, f"transactions/{tx_id}/"), {"amount_gr": 6000, "account": cash.id}, format="json")
    assert r.status_code == 200 and r.data["budget_warning"]["status"] == "exceeded"
    balances = {b["name"]: b["balance_gr"] for b in r.data["balances"]}
    assert balances == {"Bank": 100000, "Portfel": -6000}
    r = api.patch(url(home, f"transactions/{tx_id}/"), {"tx_type": "income"}, format="json")
    assert r.status_code == 400 and r.data["error"]["fields"]["tx_type"]
    r = api.patch(url(home, f"transactions/{tx_id}/"), {"category": rent.id}, format="json")
    assert r.status_code == 200 and r.data["transaction"]["category"]["name"] == "Mieszkanie"

    r = api.delete(url(home, f"transactions/{tx_id}/"))
    assert r.status_code == 200 and r.data["transaction"]["is_active"] is False
    assert api.delete(url(home, f"transactions/{tx_id}/")).data["balances"][0]["balance_gr"] == 0
    assert api.get(url(home, "transactions/")).data["count"] == 0
    assert api.get(url(home, "transactions/?include_deleted=true")).data["count"] == 1
    assert api.post(url(home, f"transactions/{tx_id}/restore/")).data["transaction"]["is_active"] is True

    r = api.post(url(home, "transactions/transfer/"), {"account": bank.id, "target_account": cash.id,"amount_gr": 1000, "tx_date": "2026-11-06"}, format="json")
    assert r.status_code == 201 and r.data["transaction"]["tx_type"] == "transfer"
    assert {b["name"]: b["balance_gr"] for b in r.data["balances"]} == {"Bank": 99000, "Portfel": -5000}
    assert api.get(url(home, "accounts/balance-check/")).data[0]["is_consistent"] is True

def test_transaction_validation_messages(api, home, bank, food, salary):
    r = api.post(url(home, "transactions/"), {}, format="json")
    assert r.status_code == 400
    assert set(r.data["error"]["fields"]) == {"tx_type", "amount_gr", "tx_date", "category", "account"}
    r = api.post(url(home, "transactions/"), {"tx_type": "expense", "amount_gr": 0, "tx_date": "2026-13-01","category": food.id, "account": bank.id}, format="json")
    assert r.data["error"]["fields"]["amount_gr"] == ["Kwota musi być większa od zera."]
    assert "tx_date" in r.data["error"]["fields"]
    r = api.post(url(home, "transactions/"), {"tx_type": "expense", "amount_gr": 10.5, "tx_date": "2026-11-01","category": food.id, "account": bank.id}, format="json")
    assert r.status_code == 400 and "amount_gr" in r.data["error"]["fields"]
    r = api.post(url(home, "transactions/"), {"tx_type": "transfer", "amount_gr": 1, "tx_date": "2026-11-01","category": food.id, "account": bank.id}, format="json")
    assert r.status_code == 400 and "tx_type" in r.data["error"]["fields"]
    r = api.post(url(home, "transactions/"), {"tx_type": "expense", "amount_gr": 1, "tx_date": "2026-11-01","category": salary.id, "account": bank.id}, format="json")
    assert r.status_code == 400 and r.data["error"]["code"] == "business_rule_violation"

def test_transaction_filters(api, jan, kacper, home, bank, cash, food, salary):
    add = services.add_transaction
    add(user=jan, account=bank, category=food, tx_type="expense", amount_gr=100, tx_date=date(2026, 10, 1), description="mleko")
    add(user=kacper, account=cash, category=food, tx_type="expense", amount_gr=200, tx_date=date(2026, 11, 1))
    add(user=jan, account=bank, category=salary, tx_type="income", amount_gr=300, tx_date=date(2026, 11, 2))
    services.transfer_between_accounts(user=jan, source=bank, target=cash, amount_gr=50, tx_date=date(2026, 11, 3))
    count = lambda q: api.get(url(home, f"transactions/?{q}")).data["count"]  # noqa: E731
    assert count("") == 4
    assert count("date_from=2026-11-01&date_to=2026-12-01") == 3
    assert count("tx_type=income") == 1
    assert count(f"account={cash.id}") == 2
    assert count(f"created_by={kacper.id}") == 1
    assert count("search=mleko") == 1
    assert count("min_amount_gr=150") == 2
    first = api.get(url(home, "transactions/?ordering=amount_gr")).data["results"][0]
    assert first["amount_gr"] == 50

def test_csv_export(api, jan, home, bank, food):
    services.add_transaction(user=jan, account=bank, category=food, tx_type="expense", amount_gr=12345,tx_date=date(2026, 11, 5), description="Zakupy; duże")
    r = api.get(url(home, "transactions/export/?date_from=2026-11-01&date_to=2026-12-01"))
    assert r.status_code == 200 and r["Content-Type"].startswith("text/csv")
    text = r.content.decode("utf-8-sig")
    lines = text.strip().splitlines()
    assert lines[0].startswith("id;data;typ;kwota")
    assert "123,45" in lines[1] and '"Zakupy; duże"' in lines[1]
    assert api.get(url(home, "transactions/export/?date_from=2026-11-01")).status_code == 400
    r = api.get(url(home, "transactions/export/?date_from=2026-11-01&date_to=2026-12-01&format=json"))
    assert r.data[0]["amount_gr"] == 12345

def test_limits_upsert_and_usage(api, jan, home, bank, food, salary):
    r = api.post(url(home, "limits/"), {"category": food.id, "month": "2026-11", "limit_gr": 10000}, format="json")
    assert r.status_code == 201 and r.data["month"] == "2026-11" and r.data["warning_pct"] == 80
    r = api.post(url(home, "limits/"), {"category": food.id, "month": "2026-11-20", "limit_gr": 20000}, format="json")
    assert r.status_code == 200 and r.data["limit_gr"] == 20000
    limit_id = r.data["id"]
    assert api.patch(url(home, f"limits/{limit_id}/"), {"warning_pct": 50}, format="json").data["warning_pct"] == 50
    assert api.patch(url(home, f"limits/{limit_id}/"), {"warning_pct": 101}, format="json").status_code == 400
    assert api.post(url(home, "limits/"), {"category": salary.id, "month": "2026-11", "limit_gr": 1}, format="json").status_code == 400
    assert api.post(url(home, "limits/"), {"category": food.id, "month": "listopad", "limit_gr": 1}, format="json").status_code == 400
    services.add_transaction(user=jan, account=bank, category=food, tx_type="expense", amount_gr=12_000, tx_date=date(2026, 11, 3))
    usage = api.get(url(home, "limits/usage/?month=2026-11")).data
    assert usage[0]["status"] == "warning" and usage[0]["usage_pct"] == 60.0
    assert api.get(url(home, "limits/?month=2026-11")).data["count"] == 1
    assert api.delete(url(home, f"limits/{limit_id}/")).status_code == 204
    assert api.get(url(home, "limits/usage/?month=2026-11")).data == []

def test_recurring_rules_api(api, home, bank, rent):
    r = api.post(url(home, "recurring-rules/"), {"account": bank.id, "category": rent.id, "amount_gr": 150_000,"frequency": "monthly", "day_of_month": 10, "start_date": "2026-08-01","description": "Czynsz"}, format="json")
    assert r.status_code == 201 and r.data["tx_type"] == "expense" and r.data["next_run_date"] == "2026-08-10"
    rule_id = r.data["id"]
    bad = api.post(url(home, "recurring-rules/"), {"account": bank.id, "category": rent.id, "amount_gr": 1,"frequency": "monthly", "start_date": "2026-08-01",end_date": "2026-01-01"}, format="json")
    assert bad.status_code == 400 and {"day_of_month", "end_date"} <= set(bad.data["error"]["fields"])
    assert api.post(url(home, f"recurring-rules/{rule_id}/pause/")).data["status"] == "paused"
    assert api.post(url(home, "recurring-rules/generate/")).data["created"] == 0
    assert api.post(url(home, f"recurring-rules/{rule_id}/resume/")).data["status"] == "active"
    result = api.post(url(home, "recurring-rules/generate/")).data
    assert result["created"] >= 3 and result["errors"] == []
    assert api.post(url(home, "recurring-rules/generate/")).data["created"] == 0
    assert api.get(url(home, f"transactions/?recurring_rule={rule_id}")).data["count"] == result["created"]
    assert api.delete(url(home, f"recurring-rules/{rule_id}/")).status_code == 204
    assert not RecurringRule.objects.get(pk=rule_id).is_active

def test_goals_api(api, api_kacper, home):
    r = api.post(url(home, "goals/"), {"name": "Wakacje", "target_gr": 10_000, "deadline": "2027-07-01"}, format="json")
    assert r.status_code == 201 and r.data["saved_gr"] == 0 and r.data["status"] == "in_progress"
    goal_id = r.data["id"]
    assert api.post(url(home, "goals/"), {"name": "", "target_gr": 0}, format="json").status_code == 400
    r = api.post(url(home, f"goals/{goal_id}/contributions/"), {"amount_gr": 4_000, "contributed_on": "2026-11-01"}, format="json")
    assert r.status_code == 201 and r.data["goal"]["progress_pct"] == 40.0
    r = api_kacper.post(url(home, f"goals/{goal_id}/contributions/"), {"amount_gr": 6_000, "contributed_on": "2026-11-02",
                                                                     "note": "premia"}, format="json")
    assert r.data["goal"]["status"] == "achieved" and r.data["goal"]["missing_gr"] == 0
    contribution_id = r.data["contribution"]["id"]
    r = api.post(url(home, f"goals/{goal_id}/contributions/"), {"amount_gr": 1, "contributed_on": "2026-11-02"}, format="json")
    assert r.status_code == 409
    assert len(api.get(url(home, f"goals/{goal_id}/contributions/")).data) == 2
    r = api.delete(url(home, f"goals/{goal_id}/contributions/{contribution_id}/"))
    assert r.status_code == 200 and r.data["status"] == "in_progress" and r.data["saved_gr"] == 4_000
    assert api.get(url(home, "goals/progress/")).data[0]["saved_gr"] == 4_000
    assert api.post(url(home, f"goals/{goal_id}/cancel/")).data["status"] == "cancelled"
    assert api.get(url(home, "goals/?status=cancelled")).data["count"] == 1


def test_reports_endpoints(api, jan, kacper, home, bank, food, salary):
    services.add_transaction(user=jan, account=bank, category=food, tx_type="expense", amount_gr=3_000, tx_date=date(2026, 11, 3))
    services.add_transaction(user=kacper, account=bank, category=food, tx_type="expense", amount_gr=1_000, tx_date=date(2026, 11, 4))
    services.add_transaction(user=jan, account=bank, category=salary, tx_type="income", amount_gr=10_000, tx_date=date(2026, 11, 1))
    services.set_monthly_limit(user=jan, category=food, month=date(2026, 11, 1), limit_gr=4_000)
    period = "date_from=2026-11-01&date_to=2026-12-01"
    assert api.get(url(home, f"reports/expenses-by-category/?{period}")).data[0]["total_gr"] == 4_000
    assert api.get(url(home, f"reports/expenses-by-category/?{period}&tx_type=income")).data[0]["total_gr"] == 10_000
    assert api.get(url(home, f"reports/balance/?{period}")).data["balance_gr"] == 6_000
    assert api.get(url(home, f"reports/balance/?{period}&user={kacper.id}")).data["expense_gr"] == 1_000
    users = api.get(url(home, f"reports/expenses-by-user/?{period}")).data
    assert [u["share_pct"] for u in users] == [75.0, 25.0]
    assert api.get(url(home, "reports/budget-alerts/?month=2026-11")).data[0]["status"] == "warning"
    trend = api.get(url(home, "reports/monthly-trend/?month_from=2026-10&month_to=2026-11")).data
    assert [t["total_gr"] for t in trend] == [0, 4_000]
    report = api.get(url(home, "reports/monthly/?month=2026-11")).data
    assert report["balance"]["income_gr"] == 10_000 and report["expenses_by_category"][0]["limit"]["limit_gr"] == 4_000

def test_report_parameter_validation(api, home):
    r = api.get(url(home, "reports/balance/?date_from=2026-12-01&date_to=2026-11-01"))
    assert r.status_code == 400 and "date_to" in r.data["error"]["fields"]
    assert api.get(url(home, "reports/balance/")).status_code == 400
    assert api.get(url(home, "reports/monthly-trend/?month_from=2026-11&month_to=2026-01")).status_code == 400
    assert api.get(url(home, "reports/budget-alerts/?month=2026-1")).status_code == 400

def test_openapi_schema_and_swagger(api):
    schema = api.get("/api/schema/?format=json")
    assert schema.status_code == 200
    paths = schema.json()["paths"]
    assert "/api/households/{household_id}/transactions/" in paths
    assert "/api/households/{household_id}/reports/monthly-trend/" in paths
    assert APIClient().get("/api/docs/").status_code == 200


def test_catch_up_middleware_generates_once_per_day(settings, api, jan, home, bank, rent):
    from budget.middleware import RecurringCatchUpMiddleware

    services.create_recurring_rule(user=jan, account=bank, category=rent, amount_gr=1_000, frequency="weekly",
                                   start_date=date(2026, 1, 5))
    settings.RECURRING_CATCH_UP_ON_REQUEST = True
    RecurringCatchUpMiddleware._last_run_date = None
    api.get("/api/households/")
    created = Transaction.objects.filter(recurring_rule__isnull=False).count()
    assert created > 0
    api.get("/api/households/")
    assert Transaction.objects.filter(recurring_rule__isnull=False).count() == created
    assert Account.objects.get(pk=bank.pk).balance_gr == 100_000 - created * 1_000


def test_docs_page_and_operation_map_point_to_real_operations(settings):
    from budget.docs_views import OPERATION_MAP

    page = APIClient().get("/api/docs/")
    html = page.content.decode()
    assert page.status_code == 200
    assert 'id="login-form"' in html and "budget/docs/docs.js" in html
    schema = APIClient().get("/api/schema/?format=json").json()
    operations = {
        (op["tags"][0], op["operationId"])
        for path in schema["paths"].values() for method, op in path.items() if isinstance(op, dict) and "operationId" in op
    }
    for code, _label, tag, operation_id in OPERATION_MAP:
        assert (tag, operation_id) in operations, code
        assert f'data-op="{operation_id}"' in html
    t1 = schema["paths"]["/api/households/{household_id}/transactions/"]["post"]
    assert "Wydatek (Jedzenie, Konto wspólne)" in str(t1["requestBody"])
    settings.DEBUG = False
    assert "Budzet2026!" not in APIClient().get("/api/docs/").content.decode()
    assert APIClient().get("/api/redoc/").status_code == 200
