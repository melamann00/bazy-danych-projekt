from datetime import date

import pytest
from django.db import IntegrityError, connection, transaction

from budget import dates, services as svc
from budget.exceptions import BusinessRuleViolation, Conflict, Forbidden, NotFound
from budget.models import Account, MonthlyLimit, RecurringRule, SavingsGoal, Transaction

D = date(2026, 11, 9)


def bal(acc):
    return Account.objects.get(pk=acc.pk).balance_gr


def consistent(household):
    return all(r["is_consistent"] for r in svc.balance_check(household.id))


def test_t1_updates_balance_and_warns(world):
    w = world
    svc.set_monthly_limit(user=w["jan"], category=w["food"], month=D, limit_gr=100000, warning_pct=80)
    tx, warning, _ = svc.add_transaction(user=w["jan"], account=w["a1"], category=w["food"], tx_type="expense",
                                         amount_gr=85000, tx_date=D, tags=[w["tag"]])
    assert bal(w["a1"]) == 15000 and warning["status"] == "warning"
    _, warning, _ = svc.add_transaction(user=w["jan"], account=w["a1"], category=w["food"], tx_type="expense",
                                        amount_gr=20000, tx_date=D)
    assert warning["status"] == "exceeded" and consistent(w["h"])


def test_t1_rejects_bad_input(world):
    w = world
    with pytest.raises(BusinessRuleViolation):
        svc.add_transaction(user=w["jan"], account=w["a1"], category=w["pay"], tx_type="expense", amount_gr=1, tx_date=D)
    with pytest.raises(BusinessRuleViolation):
        svc.add_transaction(user=w["jan"], account=w["a1"], category=w["food"], tx_type="expense", amount_gr=0, tx_date=D)
    with pytest.raises(BusinessRuleViolation):
        svc.add_transaction(user=w["jan"], account=w["a1"], category=w["alien_cat"], tx_type="expense", amount_gr=1, tx_date=D)
    with pytest.raises(NotFound):
        svc.add_transaction(user=w["obcy"], account=w["a1"], category=w["food"], tx_type="expense", amount_gr=1, tx_date=D)


def test_t2_update_and_type_immutable(world):
    w = world
    tx, *_ = svc.add_transaction(user=w["jan"], account=w["a1"], category=w["food"], tx_type="expense", amount_gr=1000, tx_date=D)
    svc.update_transaction(user=w["jan"], tx=tx, amount_gr=4000)
    assert bal(w["a1"]) == 96000 and consistent(w["h"])
    with pytest.raises(BusinessRuleViolation):
        svc.update_transaction(user=w["jan"], tx=tx, tx_type="income")
    svc.delete_transaction(user=w["jan"], tx=tx)
    with pytest.raises(Conflict):
        svc.update_transaction(user=w["jan"], tx=tx, amount_gr=1)


def test_t3_delete_is_idempotent(world):
    w = world
    tx, *_ = svc.add_transaction(user=w["jan"], account=w["a1"], category=w["food"], tx_type="expense", amount_gr=1000, tx_date=D)
    svc.delete_transaction(user=w["jan"], tx=tx); svc.delete_transaction(user=w["jan"], tx=tx)
    assert bal(w["a1"]) == 100000
    svc.restore_transaction(user=w["jan"], tx=tx)
    assert bal(w["a1"]) == 99000 and consistent(w["h"])


def test_t4_transfer_both_accounts_and_delete(world):
    w = world
    tx, _ = svc.transfer_between_accounts(user=w["jan"], source=w["a1"], target=w["a2"], amount_gr=30000, tx_date=D)
    assert (bal(w["a1"]), bal(w["a2"])) == (70000, 30000) and consistent(w["h"])
    svc.delete_transaction(user=w["jan"], tx=tx)
    assert (bal(w["a1"]), bal(w["a2"])) == (100000, 0)
    with pytest.raises(BusinessRuleViolation):
        svc.transfer_between_accounts(user=w["jan"], source=w["a1"], target=w["a1"], amount_gr=1, tx_date=D)


def test_rollback_on_failure(world):
    w = world
    with pytest.raises(IntegrityError), transaction.atomic():
        svc.add_transaction(user=w["jan"], account=w["a1"], category=w["food"], tx_type="expense", amount_gr=500, tx_date=D)
        raise IntegrityError("awaria")
    assert bal(w["a1"]) == 100000 and Transaction.objects.count() == 0


def test_db_triggers_block_raw_sql(world):
    w = world
    with pytest.raises(IntegrityError), transaction.atomic(), connection.cursor() as c:
        c.execute("INSERT INTO fin_transaction(account_id,category_id,created_by_id,tx_type,amount_gr,tx_date,description,"
                  "created_at,updated_at,is_active) VALUES (%s,%s,%s,'expense',1,'2026-11-01','','2026-01-01','2026-01-01',1)",
                  [w["a1"].id, w["alien_cat"].id, w["jan"].id])


def test_t5_members_and_last_admin(world):
    w = world
    jan_m = svc.get_membership(w["jan"], w["h"].id)
    with pytest.raises(Conflict):
        svc.remove_member(user=w["jan"], household_id=w["h"].id, member=jan_m)
    with pytest.raises(Forbidden):
        svc.invite_member(user=w["kacper"], household_id=w["h"].id, identifier="obcy")
    with pytest.raises(NotFound):
        svc.invite_member(user=w["jan"], household_id=w["h"].id, identifier="nikt")
    with pytest.raises(Conflict):
        svc.invite_member(user=w["jan"], household_id=w["h"].id, identifier="kacper")
    km = svc.get_membership(w["kacper"], w["h"].id)
    svc.remove_member(user=w["jan"], household_id=w["h"].id, member=km)
    m = svc.invite_member(user=w["jan"], household_id=w["h"].id, identifier="kacper")  # reaktywacja wiersza
    assert m.pk == km.pk and m.status == "invited"


def test_t6_upsert(world):
    w = world
    a, created = svc.set_monthly_limit(user=w["jan"], category=w["food"], month=date(2026, 11, 20), limit_gr=1000)
    b, created2 = svc.set_monthly_limit(user=w["jan"], category=w["food"], month=D, limit_gr=2000)
    assert created and not created2 and a.pk == b.pk and b.month == date(2026, 11, 1)
    with pytest.raises(BusinessRuleViolation):
        svc.set_monthly_limit(user=w["jan"], category=w["pay"], month=D, limit_gr=1000)


def test_t7_generation_is_idempotent_and_clamps_days(world):
    w = world
    rule = svc.create_rule(user=w["jan"], account=w["a1"], category=w["food"], tx_type="expense", amount_gr=1000,
                           frequency="monthly", day_of_month=31, start_date=date(2026, 1, 31))
    r1 = svc.generate_recurring_transactions(today=date(2026, 4, 30))
    r2 = svc.generate_recurring_transactions(today=date(2026, 4, 30))
    got = list(Transaction.objects.filter(recurring_rule=rule).order_by("tx_date").values_list("tx_date", flat=True))
    assert r1["created"] == 4 and r2["created"] == 0
    assert got == [date(2026, 1, 31), date(2026, 2, 28), date(2026, 3, 31), date(2026, 4, 30)]
    assert consistent(w["h"])


def test_t7_error_in_one_rule_does_not_block_others(world):
    w = world
    bad = svc.create_rule(user=w["jan"], account=w["a2"], category=w["food"], tx_type="expense", amount_gr=500,
                          frequency="weekly", start_date=date(2026, 11, 1))
    ok = svc.create_rule(user=w["jan"], account=w["a1"], category=w["food"], tx_type="expense", amount_gr=500,
                         frequency="weekly", start_date=date(2026, 11, 1))
    Account.objects.filter(pk=w["a2"].pk).update(is_active=False)
    res = svc.generate_recurring_transactions(today=date(2026, 11, 9))
    assert len(res["errors"]) == 1 and res["errors"][0]["rule_id"] == bad.pk
    assert Transaction.objects.filter(recurring_rule=ok).count() == 2
    assert Transaction.objects.filter(recurring_rule=bad).count() == 0


def test_t7_rule_ends_after_end_date(world):
    w = world
    r = svc.create_rule(user=w["jan"], account=w["a1"], category=w["food"], tx_type="expense", amount_gr=500,
                        frequency="monthly", day_of_month=5, start_date=date(2026, 9, 1), end_date=date(2026, 10, 31))
    svc.generate_recurring_transactions(today=date(2026, 12, 1))
    r.refresh_from_db()
    assert r.status == "ended" and Transaction.objects.filter(recurring_rule=r).count() == 2


def test_t8_goal_lifecycle(world):
    w = world
    g = SavingsGoal.objects.create(household=w["h"], name="Rower", target_gr=10000)
    c1, g, saved = svc.add_goal_contribution(user=w["jan"], goal=g, amount_gr=6000, contributed_on=D)
    assert g.status == "in_progress"
    c2, g, saved = svc.add_goal_contribution(user=w["kacper"], goal=g, amount_gr=4000, contributed_on=D)
    assert g.status == "achieved" and g.achieved_at
    with pytest.raises(Conflict):
        svc.add_goal_contribution(user=w["jan"], goal=g, amount_gr=1, contributed_on=D)
    g, saved = svc.delete_goal_contribution(user=w["jan"], contribution=c2)
    assert g.status == "in_progress" and saved == 6000 and g.achieved_at is None


def test_dates_leap_year():
    assert dates.next_run("yearly", date(2025, 2, 28), 29, date(2024, 2, 29)) == date(2026, 2, 28)
    assert dates.next_run("yearly", date(2027, 2, 28), 29, date(2024, 2, 29)) == date(2028, 2, 29)
