"""Q1-Q7 + raport miesięczny. Surowy SQL, wykonywany jako zapytania sparametryzowane."""
import re
from datetime import timedelta

from django.db import connection

from . import dates
from . import sql_queries as S

_NAMED = re.compile(r"(?<![:\w]):([a-z_]+)")


def run(sql, params):
    """Zamienia :param na %s (Django/SQLite) zachowując kolejność wystąpień."""
    names = _NAMED.findall(sql)
    positional = _NAMED.sub("%s", sql)
    with connection.cursor() as cur:
        cur.execute(positional, [params[n] for n in names])
        cols = [c[0] for c in cur.description]
        return [dict(zip(cols, row)) for row in cur.fetchall()]


def _end(date_to):  # przedział półotwarty [start, end)
    return date_to + timedelta(days=1)


def q1_by_category(household_id, date_from, date_to, tx_type="expense", user_id=None, account_id=None):
    return run(S.Q1_BY_CATEGORY, dict(household=household_id, start=date_from.isoformat(), end=_end(date_to).isoformat(),
                                      tx_type=tx_type, user=user_id, account=account_id))


def q2_budget_alerts(household_id, month):
    return run(S.Q2_BUDGET_ALERTS, dict(household=household_id, start=month.isoformat(),
                                        end=dates.next_month_start(month).isoformat()))


def q3_balance(household_id, date_from, date_to):
    r = run(S.Q3_BALANCE, dict(household=household_id, start=date_from.isoformat(), end=_end(date_to).isoformat()))[0]
    r["net_gr"] = r["income_gr"] - r["expense_gr"]
    return r


def q4_by_user(household_id, date_from, date_to):
    return run(S.Q4_BY_USER, dict(household=household_id, start=date_from.isoformat(), end=_end(date_to).isoformat()))


def q5_monthly_trend(household_id, month_from, month_to):
    rows = run(S.Q5_MONTHLY_TREND, {"household": household_id, "from": month_from.isoformat(),
                                    "to": dates.next_month_start(month_to).isoformat()})
    for r in rows:
        prev = r["prev_total_gr"]
        r["change_pct"] = None if not prev else round(100.0 * r["diff_gr"] / prev, 2)  # prev=0/NULL -> bez dzielenia
    return rows


def q6_export(household_id, date_from, date_to, tag_id=None):
    return run(S.Q6_EXPORT, dict(household=household_id, start=date_from.isoformat(), end=_end(date_to).isoformat(),
                                 tag=tag_id))


def q7_budget_usage(household_id, month):
    return run(S.Q7_BUDGET_USAGE, dict(household=household_id, month=month.isoformat()))


def q7_goal_progress(household_id):
    return run(S.Q7_GOAL_PROGRESS, dict(household=household_id))


def q7_balance_check(household_id):
    return run(S.Q7_BALANCE_CHECK, dict(household=household_id))


def monthly_report(household_id, month):
    """UC.10: Q3 + Q1 (wydatki i przychody) + v_budget_usage + Q2; kategoria bez limitu ma limit=None."""
    start, end = month, dates.next_month_start(month) - timedelta(days=1)
    usage = {r["category_id"]: r for r in q7_budget_usage(household_id, month)}
    expenses = q1_by_category(household_id, start, end, "expense")
    for e in expenses:
        u = usage.get(e["category_id"])
        e["limit"] = None if not u else {k: u[k] for k in ("limit_gr", "remaining_gr", "usage_pct", "status")}
    return {"month": month.strftime("%Y-%m"), "balance": q3_balance(household_id, start, end),
            "expenses_by_category": expenses, "income_by_category": q1_by_category(household_id, start, end, "income"),
            "limits": list(usage.values()), "alerts": q2_budget_alerts(household_id, month)}
