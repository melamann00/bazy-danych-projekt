"""Zapytania Q1-Q7 w czystym SQL (parametry nazwane :param). Bez zależności od Django."""

_TX_BASE = """
FROM fin_transaction t
JOIN account a ON a.id = t.account_id
"""

Q1_BY_CATEGORY = """
SELECT c.id AS category_id, c.name AS category_name,
       SUM(t.amount_gr) AS total_gr, COUNT(*) AS tx_count,
       CAST(ROUND(AVG(t.amount_gr)) AS INTEGER) AS avg_gr,
       ROUND(100.0 * SUM(t.amount_gr) / SUM(SUM(t.amount_gr)) OVER (), 2) AS share_pct
FROM fin_transaction t
JOIN account a ON a.id = t.account_id
JOIN category c ON c.id = t.category_id
WHERE a.household_id = :household AND t.tx_type = :tx_type AND t.is_active = 1
  AND t.tx_date >= :start AND t.tx_date < :end
  AND (:user IS NULL OR t.created_by_id = :user)
  AND (:account IS NULL OR t.account_id = :account)
GROUP BY c.id, c.name
ORDER BY total_gr DESC, c.name
"""

Q2_BUDGET_ALERTS = """
SELECT c.id AS category_id, c.name AS category_name, l.limit_gr, l.warning_pct,
       COALESCE(SUM(t.amount_gr), 0) AS spent_gr,
       ROUND(100.0 * COALESCE(SUM(t.amount_gr), 0) / l.limit_gr, 2) AS usage_pct,
       CASE WHEN COALESCE(SUM(t.amount_gr), 0) > l.limit_gr THEN 'exceeded' ELSE 'warning' END AS status
FROM monthly_limit l
JOIN category c ON c.id = l.category_id
LEFT JOIN fin_transaction t ON t.category_id = l.category_id AND t.tx_type = 'expense'
     AND t.is_active = 1 AND t.tx_date >= :start AND t.tx_date < :end
WHERE c.household_id = :household AND l.month = :start AND l.is_active = 1
GROUP BY l.id, c.id, c.name, l.limit_gr, l.warning_pct
HAVING COALESCE(SUM(t.amount_gr), 0) * 100 >= l.limit_gr * l.warning_pct
ORDER BY usage_pct DESC
"""

Q3_BALANCE = """
SELECT COALESCE(SUM(CASE WHEN t.tx_type = 'income'  THEN t.amount_gr END), 0) AS income_gr,
       COALESCE(SUM(CASE WHEN t.tx_type = 'expense' THEN t.amount_gr END), 0) AS expense_gr,
       COUNT(CASE WHEN t.tx_type = 'income'  THEN 1 END) AS income_count,
       COUNT(CASE WHEN t.tx_type = 'expense' THEN 1 END) AS expense_count
FROM fin_transaction t
JOIN account a ON a.id = t.account_id
WHERE a.household_id = :household AND t.is_active = 1 AND t.tx_type IN ('income', 'expense')
  AND t.tx_date >= :start AND t.tx_date < :end
"""

Q4_BY_USER = """
SELECT u.id AS user_id, COALESCE(NULLIF(p.display_name, ''), u.username) AS display_name,
       SUM(t.amount_gr) AS total_gr, COUNT(*) AS tx_count,
       ROUND(100.0 * SUM(t.amount_gr) / SUM(SUM(t.amount_gr)) OVER (), 2) AS share_pct
FROM fin_transaction t
JOIN account a ON a.id = t.account_id
JOIN app_user u ON u.id = t.created_by_id
LEFT JOIN user_profile p ON p.user_id = u.id
WHERE a.household_id = :household AND t.tx_type = 'expense' AND t.is_active = 1
  AND t.tx_date >= :start AND t.tx_date < :end
GROUP BY u.id, display_name
ORDER BY total_gr DESC, display_name
"""

Q5_MONTHLY_TREND = """
WITH RECURSIVE months(month_start) AS (
  SELECT date(:from) UNION ALL
  SELECT date(month_start, '+1 month') FROM months WHERE date(month_start, '+1 month') < date(:to)),
monthly AS (
  SELECT strftime('%Y-%m-01', t.tx_date) AS month_start, SUM(t.amount_gr) AS total_gr
  FROM fin_transaction t JOIN account a ON a.id = t.account_id
  WHERE a.household_id = :household AND t.tx_type = 'expense' AND t.is_active = 1
    AND t.tx_date >= :from AND t.tx_date < :to
  GROUP BY strftime('%Y-%m-01', t.tx_date))
SELECT strftime('%Y-%m', m.month_start) AS month,
       COALESCE(x.total_gr, 0) AS total_gr,
       LAG(COALESCE(x.total_gr, 0)) OVER w AS prev_total_gr,
       COALESCE(x.total_gr, 0) - LAG(COALESCE(x.total_gr, 0)) OVER w AS diff_gr
FROM months m LEFT JOIN monthly x ON x.month_start = m.month_start
WINDOW w AS (ORDER BY m.month_start)
ORDER BY m.month_start
"""

Q6_EXPORT = """
SELECT t.id, t.tx_date, t.tx_type, t.amount_gr, a.name AS account, ta.name AS target_account,
       c.name AS category, u.username AS created_by, t.description,
       (SELECT GROUP_CONCAT(g.name, ';') FROM transaction_tag tt
          JOIN tag g ON g.id = tt.tag_id WHERE tt.transaction_id = t.id) AS tags
FROM fin_transaction t
JOIN account a ON a.id = t.account_id
LEFT JOIN account ta ON ta.id = t.target_account_id
LEFT JOIN category c ON c.id = t.category_id
JOIN app_user u ON u.id = t.created_by_id
WHERE a.household_id = :household AND t.is_active = 1
  AND t.tx_date >= :start AND t.tx_date < :end
  AND (:tag IS NULL OR EXISTS (SELECT 1 FROM transaction_tag tt
                               WHERE tt.transaction_id = t.id AND tt.tag_id = :tag))
ORDER BY t.tx_date, t.id
"""

Q7_BUDGET_USAGE = """
SELECT * FROM v_budget_usage WHERE household_id = :household AND month = :month
ORDER BY usage_pct DESC, category_name
"""
Q7_GOAL_PROGRESS = "SELECT * FROM v_goal_progress WHERE household_id = :household ORDER BY goal_id"
Q7_BALANCE_CHECK = "SELECT * FROM v_account_balance_check WHERE household_id = :household ORDER BY account_id"
