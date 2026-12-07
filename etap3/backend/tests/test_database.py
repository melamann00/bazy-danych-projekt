"""Testy struktury bazy: tabele, ograniczenia CHECK/UNIQUE, wyzwalacze i widoki (rozdz. 3 Etapu 2)."""

from datetime import date

import pytest
from django.db import IntegrityError, connection, transaction

from budget import services
from budget.models import Category, Tag

pytestmark = pytest.mark.django_db

TABLES = {
    "app_user", "household", "user_profile", "household_member", "account", "category", "recurring_rule",
    "fin_transaction", "tag", "fin_transaction_tag", "monthly_limit", "savings_goal", "goal_contribution",
}


def _sql(sql, params=()):
    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        return cursor.fetchall()

def _fails(sql, params=(), expected=None):
    with pytest.raises(IntegrityError) as exc:
        with transaction.atomic():
            _sql(sql, params)
    if expected:
        assert expected in str(exc.value)

def test_all_13_tables_views_and_triggers_exist():
    names = {r[0] for r in _sql("SELECT name FROM sqlite_master WHERE type='table'")}
    assert TABLES <= names
    views = {r[0] for r in _sql("SELECT name FROM sqlite_master WHERE type='view'")}
    assert views == {"v_budget_usage", "v_goal_progress", "v_account_balance_check"}
    triggers = {r[0] for r in _sql("SELECT name FROM sqlite_master WHERE type='trigger'")}
    assert {"trg_tx_same_household", "trg_tx_category_type", "trg_tx_type_immutable"} <= triggers

def test_audit_fields_present_in_entity_tables():
    for table in TABLES - {"fin_transaction_tag"}:
        columns = {r[1] for r in _sql(f"PRAGMA table_info({table})")}
        assert {"created_at", "updated_at", "is_active"} <= columns, table

def test_foreign_keys_enabled():
    assert _sql("PRAGMA foreign_keys")[0][0] == 1

def _insert_tx(account_id, user_id, tx_type, amount, category_id=None, target_id=None, tx_date="2026-11-05"):
    _sql(
        "INSERT INTO fin_transaction (created_at, updated_at, is_active, account_id, target_account_id, category_id,"
        " created_by_id, tx_type, amount_gr, tx_date, description) "
        "VALUES (datetime('now'), datetime('now'), 1, %s, %s, %s, %s, %s, %s, %s, '')",
        [account_id, target_id, category_id, user_id, tx_type, amount, tx_date],
    )

def test_check_amount_positive(bank, food, jan):
    with pytest.raises(IntegrityError, match="ck_tx_amount_positive"):
        with transaction.atomic():
            _insert_tx(bank.id, jan.id, "expense", 0, category_id=food.id)

def test_check_transfer_shape(bank, cash, food, jan):
    with pytest.raises(IntegrityError, match="ck_tx_transfer_shape|tx_category_type_mismatch"):
        with transaction.atomic():
            _insert_tx(bank.id, jan.id, "transfer", 100, category_id=food.id, target_id=cash.id)
    with pytest.raises(IntegrityError, match="ck_tx_transfer_shape"):
        with transaction.atomic():
            _insert_tx(bank.id, jan.id, "transfer", 100, target_id=bank.id)
    with pytest.raises(IntegrityError, match="ck_tx_transfer_shape"):
        with transaction.atomic():
            _insert_tx(bank.id, jan.id, "expense", 100)

def test_trigger_same_household(bank, foreign_account, foreign_category, jan):
    with pytest.raises(IntegrityError, match="tx_household_mismatch"):
        with transaction.atomic():
            _insert_tx(bank.id, jan.id, "transfer", 100, target_id=foreign_account.id)
    with pytest.raises(IntegrityError, match="tx_household_mismatch"):
        with transaction.atomic():
            _insert_tx(bank.id, jan.id, "expense", 100, category_id=foreign_category.id)

def test_trigger_category_type(bank, salary, jan):
    with pytest.raises(IntegrityError, match="tx_category_type_mismatch"):
        with transaction.atomic():
            _insert_tx(bank.id, jan.id, "expense", 100, category_id=salary.id)

def test_trigger_update_guards(bank, food, salary, foreign_category, jan):
    tx, _ = services.add_transaction(user=jan, account=bank, category=food, tx_type="expense", amount_gr=100,tx_date=date(2026, 11, 5))
    with pytest.raises(IntegrityError, match="tx_type_immutable"):
        with transaction.atomic():
            _sql("UPDATE fin_transaction SET tx_type='income', category_id=%s WHERE id=%s", [salary.id, tx.id])
    with pytest.raises(IntegrityError, match="tx_category_type_mismatch"):
        with transaction.atomic():
            _sql("UPDATE fin_transaction SET category_id=%s WHERE id=%s", [salary.id, tx.id])
    with pytest.raises(IntegrityError, match="tx_household_mismatch"):
        with transaction.atomic():
            _sql("UPDATE fin_transaction SET category_id=%s WHERE id=%s", [foreign_category.id, tx.id])

def test_trigger_tag_household(bank, food, jan, other_home):
    tx, _ = services.add_transaction(user=jan, account=bank, category=food, tx_type="expense", amount_gr=100,tx_date=date(2026, 11, 5))
    foreign_tag = Tag.objects.create(household=other_home, name="obcy")
    with pytest.raises(IntegrityError, match="tag_household_mismatch"):
        with transaction.atomic():
            _sql("INSERT INTO fin_transaction_tag (transaction_id, tag_id) VALUES (%s, %s)", [tx.id, foreign_tag.id])

def test_trigger_limit_only_for_expense(salary):
    with pytest.raises(IntegrityError, match="limit_requires_expense_category"):
        with transaction.atomic():
            _sql("INSERT INTO monthly_limit (created_at, updated_at, is_active, category_id, month, limit_gr,"
                 " warning_pct) VALUES (datetime('now'), datetime('now'), 1, %s, '2026-11-01', 100, 80)", [salary.id])

def test_check_limit_month_first_day(food):
    with pytest.raises(IntegrityError, match="ck_limit_first_day"):
        with transaction.atomic():
            _sql("INSERT INTO monthly_limit (created_at, updated_at, is_active, category_id, month, limit_gr,"
                 " warning_pct) VALUES (datetime('now'), datetime('now'), 1, %s, '2026-11-15', 100, 80)", [food.id])

def test_trigger_rule_consistency(bank, salary, foreign_category, jan):
    base = ("INSERT INTO recurring_rule (created_at, updated_at, is_active, account_id, category_id, created_by_id,"
            " tx_type, amount_gr, description, frequency, day_of_month, start_date, next_run_date, status) "
            "VALUES (datetime('now'), datetime('now'), 1, %s, %s, %s, %s, 100, '', 'monthly', 1, '2026-11-01',"
            " '2026-11-01', 'active')")
    with pytest.raises(IntegrityError, match="rule_category_type_mismatch"):
        with transaction.atomic():
            _sql(base, [bank.id, salary.id, jan.id, "expense"])
    with pytest.raises(IntegrityError, match="rule_household_mismatch"):
        with transaction.atomic():
            _sql(base, [bank.id, foreign_category.id, jan.id, "expense"])

def test_check_goal_achieved_at_consistency(home):
    with pytest.raises(IntegrityError, match="ck_goal_achieved_at"):
        with transaction.atomic():
            _sql("INSERT INTO savings_goal (created_at, updated_at, is_active, household_id, name, target_gr,"
                 " deadline, status, achieved_at) VALUES (datetime('now'), datetime('now'), 1, %s, 'X', 100,"
                 " '2027-01-01', 'achieved', NULL)", [home.id])

def test_unique_constraints(home, bank):
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            Category.objects.create(household=home, name="Jedzenie", category_type="expense")
    Category.objects.create(household=home, name="Jedzenie", category_type="income")

def test_member_check_joined_at(home, obcy):
    with pytest.raises(IntegrityError, match="ck_member_joined_at"):
        with transaction.atomic():
            _sql("INSERT INTO household_member (created_at, updated_at, is_active, household_id, user_id, role,"
                 " status, joined_at) VALUES (datetime('now'), datetime('now'), 1, %s, %s, 'member', 'active', NULL)",
                 [home.id, obcy.id])

def test_user_profile_is_one_to_one(jan):
    with pytest.raises(IntegrityError):
        with transaction.atomic():
            _sql("INSERT INTO user_profile (created_at, updated_at, is_active, user_id, display_name, language)"
                 " VALUES (datetime('now'), datetime('now'), 1, %s, 'x', 'pl')", [jan.id])

def test_migrations_match_models():
    from io import StringIO
    from django.core.management import call_command
    call_command("makemigrations", "--check", "--dry-run", stdout=StringIO())

def test_primary_keys_are_integer():
    for table in ("fin_transaction", "account", "app_user"):
        pk = [r for r in _sql(f"PRAGMA table_info({table})") if r[5] == 1][0]
        assert pk[2].lower() == "integer", table
