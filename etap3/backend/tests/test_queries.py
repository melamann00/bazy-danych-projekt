from datetime import date
import pytest
from budget import queries, services
from budget.models import Category, Tag
pytestmark = pytest.mark.django_db
NOV, DEC = date(2026, 11, 1), date(2026, 12, 1)

@pytest.fixture
def data(jan, kacper, home, bank, cash, food, rent, salary, other_home, obcy):
    transport = Category.objects.get(household=home, name="Transport")
    weekend = Tag.objects.create(household=home, name="weekend")
    shared = Tag.objects.create(household=home, name="wspólne")
    add = services.add_transaction
    add(user=jan, account=bank, category=food, tx_type="expense", amount_gr=6_000, tx_date=date(2026, 11, 3),
        tags=[weekend, shared], description="Zakupy")
    add(user=kacper, account=cash, category=food, tx_type="expense", amount_gr=3_000, tx_date=date(2026, 11, 20))
    add(user=kacper, account=bank, category=transport, tx_type="expense", amount_gr=1_000, tx_date=date(2026, 11, 30))
    add(user=jan, account=bank, category=salary, tx_type="income", amount_gr=50_000, tx_date=date(2026, 11, 1))
    add(user=jan, account=bank, category=rent, tx_type="expense", amount_gr=20_000, tx_date=date(2026, 9, 10))
    add(user=jan, account=bank, category=food, tx_type="expense", amount_gr=4_000, tx_date=date(2026, 12, 1))
    tx, _ = add(user=jan, account=bank, category=food, tx_type="expense", amount_gr=99_999, tx_date=date(2026, 11, 4))
    services.delete_transaction(user=jan, tx=tx)
    services.transfer_between_accounts(user=jan, source=bank, target=cash, amount_gr=7_777, tx_date=date(2026, 11, 5))
    services.set_monthly_limit(user=jan, category=food, month=NOV, limit_gr=10_000)
    services.set_monthly_limit(user=jan, category=transport, month=NOV, limit_gr=5_000)
    services.set_monthly_limit(user=jan, category=rent, month=NOV, limit_gr=1_000)
    acc = services.create_account(user=obcy, household_id=other_home.id, name="X", account_type="bank")
    add(user=obcy, account=acc, category=Category.objects.get(household=other_home, name="Jedzenie"),
        tx_type="expense", amount_gr=12_345, tx_date=date(2026, 11, 3))
    return {"transport": transport, "weekend": weekend}

def test_q1_expenses_by_category(home, data, food):
    rows = queries.expenses_by_category(home.id, NOV, DEC)
    assert [(r["category_name"], r["total_gr"], r["tx_count"]) for r in rows] == [("Jedzenie", 9_000, 2), ("Transport", 1_000, 1)]
    assert rows[0]["share_pct"] == 90.0 and rows[0]["avg_gr"] == 4_500
    assert queries.expenses_by_category(home.id, NOV, DEC, tx_type="income")[0]["total_gr"] == 50_000

def test_q1_filters(home, data, kacper, cash):
    assert [r["total_gr"] for r in queries.expenses_by_category(home.id, NOV, DEC, user_id=kacper.id)] == [3_000, 1_000]
    assert [r["total_gr"] for r in queries.expenses_by_category(home.id, NOV, DEC, account_id=cash.id)] == [3_000]

def test_q2_alerts_having(home, data):
    rows = queries.budget_alerts(home.id, NOV)
    assert [(r["category_name"], r["status"], r["usage_pct"]) for r in rows] == [("Jedzenie", "warning", 90.0)]

def test_q3_balance_excludes_transfers(home, data):
    assert queries.period_balance(home.id, NOV, DEC) == {
        "income_gr": 50_000, "expense_gr": 10_000, "balance_gr": 40_000, "tx_count": 4}
    
def test_q4_expenses_by_user_window(home, data):
    rows = queries.expenses_by_user(home.id, NOV, DEC)
    assert [(r["username"], r["total_gr"], r["share_pct"]) for r in rows] == [("jan", 6_000, 60.0), ("kacper", 4_000, 40.0)]
    assert rows[0]["display_name"] == "Jan Nowak"

def test_q5_trend_with_lag_and_empty_months(home, data):
    rows = queries.monthly_trend(home.id, date(2026, 9, 1), date(2026, 12, 1))
    assert [(r["month"], r["total_gr"]) for r in rows] == [("2026-09", 20_000), ("2026-10", 0), ("2026-11", 10_000), ("2026-12", 4_000)]
    assert rows[0]["prev_total_gr"] is None
    assert rows[1]["diff_gr"] == -20_000 and rows[1]["change_pct"] == -100.0
    assert rows[2]["change_pct"] is None
    assert rows[3]["diff_gr"] == -6_000 and rows[3]["change_pct"] == -60.0

def test_q6_transactions_with_tags(home, data):
    rows = queries.transactions_with_tags(home.id, NOV, DEC)
    assert len(rows) == 5
    first = next(r for r in rows if r["description"] == "Zakupy")
    assert first["tags"] == "weekend, wspólne"
    transfer = next(r for r in rows if r["tx_type"] == "transfer")
    assert transfer["target_account_name"] == "Portfel" and transfer["category_name"] is None
    assert [r["description"] for r in queries.transactions_with_tags(home.id, NOV, DEC, tag_id=data["weekend"].id)] == ["Zakupy"]

def test_q7_views(home, data, bank, cash):
    usage = {r["category_name"]: r for r in queries.budget_usage(home.id, NOV)}
    assert usage["Jedzenie"]["spent_gr"] == 9_000 and usage["Jedzenie"]["status"] == "warning"
    assert usage["Transport"]["status"] == "ok" and usage["Mieszkanie"]["spent_gr"] == 0
    checks = {r["name"]: r for r in queries.balance_check(home.id)}
    assert checks["Bank"]["stored_balance_gr"] == 100_000 - 6_000 - 1_000 + 50_000 - 20_000 - 4_000 - 7_777
    assert checks["Portfel"]["stored_balance_gr"] == -3_000 + 7_777
    assert all(r["is_consistent"] for r in checks.values())

def test_balance_check_detects_inconsistency(home, data, bank):
    from budget.models import Account
    Account.objects.filter(pk=bank.pk).update(balance_gr=1)
    row = next(r for r in queries.balance_check(home.id) if r["name"] == "Bank")
    assert row["is_consistent"] is False and row["difference_gr"] != 0

def test_monthly_report_combines_queries(home, data):
    report = queries.monthly_report(home.id, NOV)
    assert report["balance"]["balance_gr"] == 40_000
    by_name = {r["category_name"]: r for r in report["expenses_by_category"]}
    assert by_name["Jedzenie"]["limit"]["status"] == "warning"
    assert by_name["Mieszkanie"]["total_gr"] == 0 and by_name["Mieszkanie"]["limit"]["limit_gr"] == 1_000
    assert report["income_by_category"][0]["category_name"] == "Wynagrodzenie"
    assert len(report["alerts"]) == 1
