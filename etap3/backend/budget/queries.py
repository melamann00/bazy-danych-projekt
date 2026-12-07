from __future__ import annotations
from datetime import date
from django.db import connection
from . import dates

def _fetch(sql: str, params: list) -> list[dict]:
    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        columns = [c[0] for c in cursor.description]
        return [dict(zip(columns, row)) for row in cursor.fetchall()]

def _optional_filters(user_id: int | None, account_id: int | None, alias: str = "t") -> tuple[str, list]:
    sql, params = "", []
    if user_id is not None:
        sql += f" AND {alias}.created_by_id = %s"
        params.append(user_id)
    if account_id is not None:
        sql += f" AND {alias}.account_id = %s"
        params.append(account_id)
    return sql, params

Q1_SQL = """
SELECT c.id                                   AS category_id,
       c.name                                 AS category_name,
       COUNT(t.id)                            AS tx_count,
       SUM(t.amount_gr)                       AS total_gr,
       CAST(ROUND(AVG(t.amount_gr)) AS INTEGER) AS avg_gr,
       ROUND(100.0 * SUM(t.amount_gr) / SUM(SUM(t.amount_gr)) OVER (), 2) AS share_pct
  FROM fin_transaction t
  JOIN category c ON c.id = t.category_id
  JOIN account  a ON a.id = t.account_id
 WHERE a.household_id = %s
   AND t.tx_type      = %s
   AND t.is_active    = 1
   AND t.tx_date     >= %s
   AND t.tx_date      < %s
   {filters}
 GROUP BY c.id, c.name
 ORDER BY total_gr DESC
"""

def expenses_by_category(
    household_id: int, date_from: date, date_to: date, *, tx_type="expense", user_id=None, account_id=None
) -> list[dict]:
    filters, extra = _optional_filters(user_id, account_id)
    return _fetch(Q1_SQL.format(filters=filters), [household_id, tx_type, date_from, date_to, *extra])

Q2_SQL = """
SELECT c.id                                   AS category_id,
       c.name                                 AS category_name,
       l.id                                   AS limit_id,
       l.limit_gr                             AS limit_gr,
       l.warning_pct                          AS warning_pct,
       COALESCE(SUM(t.amount_gr), 0)          AS spent_gr,
       l.limit_gr - COALESCE(SUM(t.amount_gr), 0) AS remaining_gr,
       ROUND(100.0 * COALESCE(SUM(t.amount_gr), 0) / l.limit_gr, 2) AS usage_pct,
       CASE WHEN COALESCE(SUM(t.amount_gr), 0) > l.limit_gr THEN 'exceeded'
            ELSE 'warning' END                AS status
  FROM monthly_limit l
  JOIN category c ON c.id = l.category_id
  LEFT JOIN fin_transaction t
         ON t.category_id = l.category_id
        AND t.tx_type     = 'expense'
        AND t.is_active   = 1
        AND t.tx_date    >= %s
        AND t.tx_date     < %s
 WHERE c.household_id = %s
   AND l.month        = %s
   AND l.is_active    = 1
 GROUP BY l.id, c.id, c.name, l.limit_gr, l.warning_pct
HAVING COALESCE(SUM(t.amount_gr), 0) * 100 >= l.limit_gr * l.warning_pct
 ORDER BY usage_pct DESC
"""

def budget_alerts(household_id: int, month: date) -> list[dict]:
    start, end = dates.month_range(month)
    return _fetch(Q2_SQL, [start, end, household_id, start])

Q3_SQL = """
SELECT COALESCE(SUM(CASE WHEN t.tx_type = 'income'  THEN t.amount_gr END), 0) AS income_gr,
       COALESCE(SUM(CASE WHEN t.tx_type = 'expense' THEN t.amount_gr END), 0) AS expense_gr,
       COALESCE(SUM(CASE WHEN t.tx_type = 'income'  THEN t.amount_gr
                         ELSE -t.amount_gr END), 0)                             AS balance_gr,
       COUNT(t.id)                                                              AS tx_count
  FROM fin_transaction t
  JOIN account a ON a.id = t.account_id
 WHERE a.household_id = %s
   AND t.tx_type IN ('income', 'expense')
   AND t.is_active = 1
   AND t.tx_date  >= %s
   AND t.tx_date   < %s
   {filters}
"""

def period_balance(household_id: int, date_from: date, date_to: date, *, user_id=None, account_id=None) -> dict:
    filters, extra = _optional_filters(user_id, account_id)
    return _fetch(Q3_SQL.format(filters=filters), [household_id, date_from, date_to, *extra])[0]

Q4_SQL = """
SELECT u.id                                   AS user_id,
       u.username                             AS username,
       COALESCE(p.display_name, u.username)   AS display_name,
       COUNT(t.id)                            AS tx_count,
       SUM(t.amount_gr)                       AS total_gr,
       ROUND(100.0 * SUM(t.amount_gr) / SUM(SUM(t.amount_gr)) OVER (), 2) AS share_pct
  FROM fin_transaction t
  JOIN account  a ON a.id = t.account_id
  JOIN app_user u ON u.id = t.created_by_id
  LEFT JOIN user_profile p ON p.user_id = u.id
 WHERE a.household_id = %s
   AND t.tx_type   = 'expense'
   AND t.is_active = 1
   AND t.tx_date  >= %s
   AND t.tx_date   < %s
   {filters}
 GROUP BY u.id, u.username, p.display_name
 ORDER BY total_gr DESC
"""

def expenses_by_user(household_id: int, date_from: date, date_to: date, *, account_id=None) -> list[dict]:
    filters, extra = _optional_filters(None, account_id)
    return _fetch(Q4_SQL.format(filters=filters), [household_id, date_from, date_to, *extra])

Q5_SQL = """
WITH RECURSIVE months(month_start) AS (
       SELECT date(%s)
       UNION ALL
       SELECT date(month_start, '+1 month') FROM months
        WHERE date(month_start, '+1 month') < date(%s)
     ),
     monthly AS (
       SELECT strftime('%%Y-%%m-01', t.tx_date) AS month_start,
              SUM(t.amount_gr)                AS total_gr,
              COUNT(t.id)                     AS tx_count
         FROM fin_transaction t
         JOIN account a ON a.id = t.account_id
        WHERE a.household_id = %s
          AND t.tx_type   = %s
          AND t.is_active = 1
          AND t.tx_date  >= %s
          AND t.tx_date   < %s
          {filters}
        GROUP BY strftime('%%Y-%%m-01', t.tx_date)
     )
SELECT strftime('%%Y-%%m', m.month_start)          AS month,
       COALESCE(x.total_gr, 0)                    AS total_gr,
       COALESCE(x.tx_count, 0)                    AS tx_count,
       LAG(COALESCE(x.total_gr, 0)) OVER w        AS prev_total_gr,
       COALESCE(x.total_gr, 0) - LAG(COALESCE(x.total_gr, 0)) OVER w AS diff_gr,
       CASE WHEN LAG(COALESCE(x.total_gr, 0)) OVER w > 0
            THEN ROUND(100.0 * (COALESCE(x.total_gr, 0) - LAG(COALESCE(x.total_gr, 0)) OVER w)
                       / LAG(COALESCE(x.total_gr, 0)) OVER w, 2)
       END                                        AS change_pct
  FROM months m
  LEFT JOIN monthly x ON x.month_start = m.month_start
WINDOW w AS (ORDER BY m.month_start)
 ORDER BY m.month_start
"""

def monthly_trend(household_id: int, month_from: date, month_to: date, *, tx_type="expense",
                  user_id=None, account_id=None) -> list[dict]:
    """Trend dla miesięcy [month_from, month_to] włącznie."""
    start = dates.first_of_month(month_from)
    end = dates.add_months(dates.first_of_month(month_to), 1)
    filters, extra = _optional_filters(user_id, account_id)
    return _fetch(Q5_SQL.format(filters=filters), [start, end, household_id, tx_type, start, end, *extra])

Q6_SQL = """
SELECT t.id                                   AS id,
       t.tx_date                              AS tx_date,
       t.tx_type                              AS tx_type,
       t.amount_gr                            AS amount_gr,
       a.name                                 AS account_name,
       ta.name                                AS target_account_name,
       c.name                                 AS category_name,
       u.username                             AS created_by,
       t.description                          AS description,
       COALESCE(tg.tags, '')                  AS tags
  FROM fin_transaction t
  JOIN account  a  ON a.id  = t.account_id
  LEFT JOIN account  ta ON ta.id = t.target_account_id
  LEFT JOIN category c  ON c.id  = t.category_id
  JOIN app_user u  ON u.id  = t.created_by_id
  LEFT JOIN (
        SELECT s.transaction_id, GROUP_CONCAT(s.name, ', ') AS tags
          FROM (SELECT tt.transaction_id, g.name
                  FROM fin_transaction_tag tt
                  JOIN tag g ON g.id = tt.tag_id AND g.is_active = 1
                 ORDER BY tt.transaction_id, g.name) s
         GROUP BY s.transaction_id
       ) tg ON tg.transaction_id = t.id
 WHERE a.household_id = %s
   AND t.is_active = 1
   AND t.tx_date  >= %s
   AND t.tx_date   < %s
   {filters}
 ORDER BY t.tx_date, t.id
"""

def transactions_with_tags(household_id: int, date_from: date, date_to: date, *, tag_id=None,
                           tx_type=None, user_id=None, account_id=None) -> list[dict]:
    filters, extra = _optional_filters(user_id, account_id)
    if tx_type:
        filters += " AND t.tx_type = %s"
        extra.append(tx_type)
    if tag_id is not None:
        filters += " AND EXISTS (SELECT 1 FROM fin_transaction_tag x WHERE x.transaction_id = t.id AND x.tag_id = %s)"
        extra.append(tag_id)
    return _fetch(Q6_SQL.format(filters=filters), [household_id, date_from, date_to, *extra])

Q7_BUDGET_USAGE_SQL = """
SELECT limit_id, category_id, category_name, month, limit_gr, warning_pct,
       spent_gr, remaining_gr, usage_pct, status
  FROM v_budget_usage
 WHERE household_id = %s AND month = %s
 ORDER BY usage_pct DESC, category_name
"""

Q7_GOAL_PROGRESS_SQL = """
SELECT goal_id, name, target_gr, deadline, status, saved_gr, missing_gr, progress_pct
  FROM v_goal_progress
 WHERE household_id = %s
 ORDER BY CASE status WHEN 'in_progress' THEN 0 WHEN 'achieved' THEN 1 ELSE 2 END, deadline
"""

Q7_BALANCE_CHECK_SQL = """
SELECT account_id, name, stored_balance_gr, computed_balance_gr, difference_gr, is_consistent
  FROM v_account_balance_check
 WHERE household_id = %s
 ORDER BY is_consistent, name
"""

def budget_usage(household_id: int, month: date) -> list[dict]:
    return _fetch(Q7_BUDGET_USAGE_SQL, [household_id, dates.first_of_month(month)])

def goal_progress(household_id: int) -> list[dict]:
    return _fetch(Q7_GOAL_PROGRESS_SQL, [household_id])

def balance_check(household_id: int) -> list[dict]:
    rows = _fetch(Q7_BALANCE_CHECK_SQL, [household_id])
    for row in rows:
        row["is_consistent"] = bool(row["is_consistent"])
    return rows

def monthly_report(household_id: int, month: date, *, user_id=None, account_id=None) -> dict:
    start, end = dates.month_range(month)
    usage = {row["category_id"]: row for row in budget_usage(household_id, start)}
    expenses = expenses_by_category(household_id, start, end, user_id=user_id, account_id=account_id)
    for row in expenses:
        limit = usage.pop(row["category_id"], None)
        row["limit"] = _limit_summary(limit)
    for limit in usage.values():
        expenses.append({
            "category_id": limit["category_id"], "category_name": limit["category_name"], "tx_count": 0,
            "total_gr": 0, "avg_gr": 0, "share_pct": 0.0, "limit": _limit_summary(limit),
        })
    return {
        "month": start.strftime("%Y-%m"),
        "date_from": start.isoformat(),
        "date_to": end.isoformat(),
        "filters": {"user_id": user_id, "account_id": account_id},
        "balance": period_balance(household_id, start, end, user_id=user_id, account_id=account_id),
        "expenses_by_category": expenses,
        "income_by_category": expenses_by_category(
            household_id, start, end, tx_type="income", user_id=user_id, account_id=account_id
        ),
        "alerts": budget_alerts(household_id, start),
    }

def _limit_summary(limit: dict | None) -> dict | None:
    if limit is None:
        return None
    return {k: limit[k] for k in ("limit_id", "limit_gr", "warning_pct", "spent_gr", "remaining_gr", "usage_pct", "status")}
