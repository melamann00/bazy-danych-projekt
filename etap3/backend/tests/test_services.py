from datetime import date
from unittest import mock
import pytest
from budget import dates, queries, services
from budget.exceptions import ServiceConflict, ServiceError, ServiceNotFound, ServicePermissionError
from budget.models import Account, GoalContribution, HouseholdMember, MonthlyLimit, RecurringRule, Tag, Transaction

pytestmark = pytest.mark.django_db
D = date(2026, 11, 5)
def balance(account):
    return Account.objects.get(pk=account.pk).balance_gr
def assert_consistent(household):
    rows = queries.balance_check(household.id)
    assert rows and all(r["is_consistent"] for r in rows), rows
def test_t1_expense_and_income_change_balance(jan, home, bank, food, salary):
    services.add_transaction(user=jan, account=bank, category=food, tx_type="expense", amount_gr=2_500, tx_date=D)
    assert balance(bank) == 97_500
    services.add_transaction(user=jan, account=bank, category=salary, tx_type="income", amount_gr=10_000, tx_date=D)
    assert balance(bank) == 107_500
    assert_consistent(home)

def test_t1_validations(jan, kacper, bank, food, salary, foreign_category, other_home, obcy):
    with pytest.raises(ServiceError, match="większa od zera"):
        services.add_transaction(user=jan, account=bank, category=food, tx_type="expense", amount_gr=0, tx_date=D)
    with pytest.raises(ServiceError, match="zgodny z typem"):
        services.add_transaction(user=jan, account=bank, category=salary, tx_type="expense", amount_gr=1, tx_date=D)
    with pytest.raises(ServiceError, match="nie należy"):
        services.add_transaction(user=jan, account=bank, category=foreign_category, tx_type="expense",amount_gr=1, tx_date=D)
    with pytest.raises(ServiceError, match="przelewu"):
        services.add_transaction(user=jan, account=bank, category=food, tx_type="transfer", amount_gr=1, tx_date=D)
    with pytest.raises(ServiceNotFound):
        services.add_transaction(user=obcy, account=bank, category=food, tx_type="expense", amount_gr=1, tx_date=D)
    with pytest.raises(ServiceError, match="Data"):
        services.add_transaction(user=jan, account=bank, category=food, tx_type="expense", amount_gr=1, tx_date=None)
    assert balance(bank) == 100000

def test_t1_inactive_account_and_foreign_tag(jan, bank, food, other_home):
    tag = Tag.objects.create(household=other_home, name="x")
    with pytest.raises(ServiceError, match="Tag"):
        services.add_transaction(user=jan, account=bank, category=food, tx_type="expense", amount_gr=1,tx_date=D, tags=[tag])
    bank.is_active = False
    bank.save()
    with pytest.raises(ServiceError, match="nieaktywne"):
        services.add_transaction(user=jan, account=bank, category=food, tx_type="expense", amount_gr=1, tx_date=D)

def test_t1_budget_warning_levels(jan, bank, food):
    services.set_monthly_limit(user=jan, category=food, month=D, limit_gr=10_000)
    _, w = services.add_transaction(user=jan, account=bank, category=food, tx_type="expense", amount_gr=7_000, tx_date=D)
    assert w is None
    _, w = services.add_transaction(user=jan, account=bank, category=food, tx_type="expense", amount_gr=1_000, tx_date=D)
    assert w["status"] == "warning" and w["usage_pct"] == 80.0
    _, w = services.add_transaction(user=jan, account=bank, category=food, tx_type="expense", amount_gr=2_001, tx_date=D)
    assert w["status"] == "exceeded" and w["remaining_gr"] == -1

def test_t1_rollback_on_db_error(jan, home, bank, food):
    with mock.patch.object(services, "_change_balance", side_effect=RuntimeError("awaria")):
        with pytest.raises(RuntimeError):
            services.add_transaction(user=jan, account=bank, category=food, tx_type="expense", amount_gr=5, tx_date=D)
    assert Transaction.objects.count() == 0
    assert balance(bank) == 100_000

def test_t2_edit_amount_and_account(jan, home, bank, cash, food, rent):
    tx, _ = services.add_transaction(user=jan, account=bank, category=food, tx_type="expense", amount_gr=1_000, tx_date=D)
    services.update_transaction(user=jan, tx=tx, amount_gr=3_000, account=cash, category=rent)
    assert balance(bank) == 100_000 and balance(cash) == -3_000
    assert_consistent(home)

def test_t2_type_change_forbidden_and_deleted_not_editable(jan, bank, food):
    tx, _ = services.add_transaction(user=jan, account=bank, category=food, tx_type="expense", amount_gr=1_000, tx_date=D)
    with pytest.raises(ServiceError, match="typu"):
        services.update_transaction(user=jan, tx=tx, tx_type="income")
    services.delete_transaction(user=jan, tx=tx)
    with pytest.raises(ServiceConflict):
        services.update_transaction(user=jan, tx=tx, amount_gr=5)

def test_t2_invalid_change_keeps_balance(jan, bank, food, salary):
    tx, _ = services.add_transaction(user=jan, account=bank, category=food, tx_type="expense", amount_gr=1_000, tx_date=D)
    with pytest.raises(ServiceError):
        services.update_transaction(user=jan, tx=tx, amount_gr=500, category=salary)
    assert balance(bank) == 99_000
    assert Transaction.objects.get(pk=tx.pk).amount_gr == 1_000

def test_t2_edit_transfer(jan, home, bank, cash, food):
    tx = services.transfer_between_accounts(user=jan, source=bank, target=cash, amount_gr=1_000, tx_date=D)
    services.update_transaction(user=jan, tx=tx, amount_gr=2_000)
    assert balance(bank) == 98_000 and balance(cash) == 2_000
    with pytest.raises(ServiceError, match="różne"):
        services.update_transaction(user=jan, tx=tx, target_account=bank)
    with pytest.raises(ServiceError, match="kategorii"):
        services.update_transaction(user=jan, tx=tx, category=food)
    assert_consistent(home)

def test_t3_soft_delete_is_idempotent(jan, home, bank, cash, food):
    tx, _ = services.add_transaction(user=jan, account=bank, category=food, tx_type="expense", amount_gr=1_000, tx_date=D)
    services.delete_transaction(user=jan, tx=tx)
    services.delete_transaction(user=jan, tx=tx)
    assert balance(bank) == 100_000
    assert Transaction.objects.filter(pk=tx.pk, is_active=False).exists()
    tr = services.transfer_between_accounts(user=jan, source=bank, target=cash, amount_gr=500, tx_date=D)
    services.delete_transaction(user=jan, tx=tr)
    assert balance(bank) == 100_000 and balance(cash) == 0
    services.restore_transaction(user=jan, tx=tr)
    services.restore_transaction(user=jan, tx=tr)
    assert balance(bank) == 99_500 and balance(cash) == 500
    assert_consistent(home)

def test_t4_transfer(jan, home, bank, cash, foreign_account):
    services.transfer_between_accounts(user=jan, source=bank, target=cash, amount_gr=20_000, tx_date=D)
    assert balance(bank) == 80_000 and balance(cash) == 20_000
    with pytest.raises(ServiceError, match="różne"):
        services.transfer_between_accounts(user=jan, source=bank, target=bank, amount_gr=1, tx_date=D)
    with pytest.raises(ServiceError, match="nie należy"):
        services.transfer_between_accounts(user=jan, source=bank, target=foreign_account, amount_gr=1, tx_date=D)
    assert queries.period_balance(home.id, date(2026, 11, 1), date(2026, 12, 1))["tx_count"] == 0

def test_t5_membership_flow(jan, kacper, obcy, home):
    with pytest.raises(ServicePermissionError):
        services.invite_member(admin=kacper, household_id=home.id, identifier="obcy")
    with pytest.raises(ServiceNotFound):
        services.invite_member(admin=jan, household_id=home.id, identifier="nieistnieje")
    with pytest.raises(ServiceConflict):
        services.invite_member(admin=jan, household_id=home.id, identifier="kacper")
    m = services.invite_member(admin=jan, household_id=home.id, identifier="obcy@example.com")
    with pytest.raises(ServiceConflict, match="oczekujące"):
        services.invite_member(admin=jan, household_id=home.id, identifier="obcy")
    with pytest.raises(ServiceNotFound)
        services.assert_member(obcy, home.id)
    services.decline_invitation(user=obcy, membership_id=m.id)
    m = services.invite_member(admin=jan, household_id=home.id, identifier="obcy")
    services.accept_invitation(user=obcy, membership_id=m.id)
    assert services.assert_member(obcy, home.id).joined_at is not None
    with pytest.raises(ServicePermissionError):
        services.remove_member(actor=kacper, household_id=home.id, membership_id=m.id)
    services.remove_member(actor=jan, household_id=home.id, membership_id=m.id)
    with pytest.raises(ServiceNotFound):
        services.assert_member(obcy, home.id)

def test_t5_last_admin_cannot_be_removed(jan, kacper, home):
    admin_m = HouseholdMember.objects.get(household=home, user=jan)
    kacper_m = HouseholdMember.objects.get(household=home, user=kacper)
    with pytest.raises(ServiceConflict, match="ostatniego"):
        services.remove_member(actor=jan, household_id=home.id, membership_id=admin_m.id)
    with pytest.raises(ServiceConflict):
        services.change_member_role(admin=jan, household_id=home.id, membership_id=admin_m.id, role="member")
    services.change_member_role(admin=jan, household_id=home.id, membership_id=kacper_m.id, role="admin")
    services.remove_member(actor=jan, household_id=home.id, membership_id=admin_m.id)
    assert services.assert_admin(kacper, home.id)

def test_member_can_leave_household(kacper, home):
    m = HouseholdMember.objects.get(household=home, user=kacper)
    services.remove_member(actor=kacper, household_id=home.id, membership_id=m.id)
    assert not HouseholdMember.objects.get(pk=m.pk).is_active

def test_t6_upsert_limit(jan, food, salary):
    limit, created = services.set_monthly_limit(user=jan, category=food, month=date(2026, 11, 17), limit_gr=5_000)
    assert created and limit.month == date(2026, 11, 1)
    limit2, created2 = services.set_monthly_limit(user=jan, category=food, month=date(2026, 11, 1), limit_gr=7_000,warning_pct=90)
    assert not created2 and limit2.pk == limit.pk and limit2.limit_gr == 7_000
    assert MonthlyLimit.objects.count() == 1
    services.deactivate_monthly_limit(user=jan, limit=limit2)
    limit3, created3 = services.set_monthly_limit(user=jan, category=food, month=date(2026, 11, 1), limit_gr=1)
    assert not created3 and limit3.is_active
    with pytest.raises(ServiceError, match="wydatków"):
        services.set_monthly_limit(user=jan, category=salary, month=D, limit_gr=1)
    with pytest.raises(ServiceError, match="1–100"):
        services.set_monthly_limit(user=jan, category=food, month=D, limit_gr=1, warning_pct=0)

@pytest.mark.parametrize("frequency,start,day,after,expected", [
    ("monthly", date(2026, 1, 1), 31, date(2026, 1, 31), date(2026, 2, 28)),
    ("monthly", date(2026, 1, 1), 31, date(2026, 2, 28), date(2026, 3, 31)),
    ("monthly", date(2028, 1, 1), 30, date(2028, 1, 30), date(2028, 2, 29)),
    ("monthly", date(2026, 1, 1), 10, date(2026, 12, 10), date(2027, 1, 10)),
    ("weekly", date(2026, 11, 2), None, date(2026, 11, 2), date(2026, 11, 9)),
    ("yearly", date(2024, 2, 1), 29, date(2024, 2, 29), date(2025, 2, 28)),
])
def test_next_occurrence(frequency, start, day, after, expected):
    assert dates.next_occurrence(frequency=frequency, start_date=start, day_of_month=day, after=after) == expected

def test_first_occurrence_after_start():
    assert dates.occurrence_on_or_after(frequency="monthly", start_date=date(2026, 11, 20), day_of_month=10,d=date(2026, 11, 20)) == date(2026, 12, 10)
    assert dates.occurrence_on_or_after(frequency="weekly", start_date=date(2026, 11, 2), day_of_month=None,d=date(2026, 11, 4)) == date(2026, 11, 9)

def _rule(jan, bank, rent, **kw):
    params = dict(user=jan, account=bank, category=rent, amount_gr=1_000, frequency="monthly", day_of_month=10,start_date=date(2026, 8, 1))
    params.update(kw)
    return services.create_recurring_rule(**params)

def test_t7_generation_catch_up_and_idempotency(jan, home, bank, rent):
    rule = _rule(jan, bank, rent)
    assert rule.next_run_date == date(2026, 8, 10)
    result = services.generate_recurring_transactions(today=date(2026, 11, 9))
    assert result.created == 3
    assert balance(bank) == 97000
    rule.refresh_from_db()
    assert rule.next_run_date == date(2026, 11, 10)
    again = services.generate_recurring_transactions(today=date(2026, 11, 9))
    assert again.created == 0 and balance(bank) == 97_000
    RecurringRule.objects.filter(pk=rule.pk).update(next_run_date=date(2026, 9, 10))
    again = services.generate_recurring_transactions(today=date(2026, 11, 9))
    assert again.created == 0 and again.skipped == 2 and balance(bank) == 97_000
    assert_consistent(home)

def test_t7_paused_rule_and_resume(jan, bank, rent):
    rule = _rule(jan, bank, rent)
    services.set_rule_status(user=jan, rule=rule, status="paused")
    assert services.generate_recurring_transactions(today=date(2026, 11, 9)).created == 0
    services.set_rule_status(user=jan, rule=rule, status="active")
    assert services.generate_recurring_transactions(today=date(2026, 11, 9)).created == 3

def test_t7_end_date_deactivates_rule(jan, bank, rent):
    rule = _rule(jan, bank, rent, end_date=date(2026, 9, 15))
    result = services.generate_recurring_transactions(today=date(2026, 11, 9))
    assert result.created == 2 and result.rules_finished == 1
    assert not RecurringRule.objects.get(pk=rule.pk).is_active

def test_t7_error_in_one_rule_does_not_stop_others(jan, home, bank, cash, rent):
    broken = _rule(jan, cash, rent)
    ok = _rule(jan, bank, rent)
    Account.objects.filter(pk=cash.pk).update(is_active=False)
    result = services.generate_recurring_transactions(today=date(2026, 11, 9))
    assert result.created == 3 and len(result.errors) == 1 and result.errors[0]["rule_id"] == broken.id
    assert Transaction.objects.filter(recurring_rule=broken).count() == 0
    assert Transaction.objects.filter(recurring_rule=ok).count() == 3

def test_rule_validation_and_update(jan, bank, rent, salary):
    with pytest.raises(ServiceError, match="Dzień miesiąca"):
        _rule(jan, bank, rent, day_of_month=None)
    with pytest.raises(ServiceError, match="końca"):
        _rule(jan, bank, rent, end_date=date(2026, 1, 1))
    rule = _rule(jan, bank, rent)
    services.generate_recurring_transactions(today=date(2026, 9, 1))
    rule = services.update_recurring_rule(user=jan, rule=rule, day_of_month=5)
    assert rule.next_run_date == date(2026, 9, 5)
    rule = services.update_recurring_rule(user=jan, rule=rule, category=salary)
    assert rule.tx_type == "income"
    weekly = _rule(jan, bank, rent, frequency="weekly", day_of_month=15)
    assert weekly.day_of_month is None
    services.deactivate_rule(user=jan, rule=weekly)
    with pytest.raises(ServiceConflict):
        services.set_rule_status(user=jan, rule=RecurringRule.objects.get(pk=weekly.pk), status="paused")

def test_t8_contributions_and_status(jan, kacper, home):
    goal = services.create_goal(user=jan, household_id=home.id, name="Wakacje", target_gr=10_000, deadline=date(2027, 6, 1))
    services.add_goal_contribution(user=jan, goal=goal, amount_gr=6_000, contributed_on=D)
    c2, goal = services.add_goal_contribution(user=kacper, goal=goal, amount_gr=4_000, contributed_on=D)
    assert goal.status == "achieved" and goal.achieved_at is not None
    with pytest.raises(ServiceConflict):
        services.add_goal_contribution(user=jan, goal=goal, amount_gr=1, contributed_on=D)
    goal = services.delete_goal_contribution(user=jan, contribution=c2)
    assert goal.status == "in_progress" and goal.achieved_at is None
    goal = services.update_goal(user=jan, goal=goal, target_gr=6_000)
    assert goal.status == "achieved"
    progress = queries.goal_progress(home.id)[0]
    assert progress["saved_gr"] == 6_000 and progress["missing_gr"] == 0 and progress["progress_pct"] == 100.0

def test_goal_cancel(jan, home):
    goal = services.create_goal(user=jan, household_id=home.id, name="Kanapa", target_gr=1_000, deadline=D)
    goal = services.cancel_goal(user=jan, goal=goal)
    assert goal.status == "cancelled"
    with pytest.raises(ServiceConflict):
        services.add_goal_contribution(user=jan, goal=goal, amount_gr=1, contributed_on=D)
    with pytest.raises(ServiceConflict):
        services.cancel_goal(user=jan, goal=goal)
    assert GoalContribution.objects.count() == 0

def test_account_initial_balance_change_adjusts_balance(jan, home, bank, food):
    services.add_transaction(user=jan, account=bank, category=food, tx_type="expense", amount_gr=1_000, tx_date=D)
    services.update_account(user=jan, account=bank, initial_balance_gr=150_000)
    assert balance(bank) == 149_000
    assert_consistent(home)

def test_register_and_household_defaults(db):
    user = services.register_user(username="nowy", email="Nowy@Example.com", password="Dobre-Haslo-42")
    assert user.email == "nowy@example.com" and user.profile.display_name == "nowy"
    with pytest.raises(ServiceError, match="zajęty"):
        services.register_user(username="NOWY", email="x@example.com", password="Dobre-Haslo-42")
    household = services.create_household(user=user, name="Mój dom")
    user.profile.refresh_from_db()
    assert user.profile.default_household_id == household.id
    assert household.categories.count() == len(services.DEFAULT_CATEGORIES)
