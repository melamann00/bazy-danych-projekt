-- Wyzwalacze i widoki (migracja 0002). Instrukcje rozdzielone specjalnym znacznikiem w osobnej linii.

CREATE TRIGGER trg_tx_same_household
BEFORE INSERT ON fin_transaction
FOR EACH ROW
WHEN (NEW.target_account_id IS NOT NULL AND
      (SELECT household_id FROM account WHERE id = NEW.target_account_id) <>
      (SELECT household_id FROM account WHERE id = NEW.account_id))
  OR (NEW.category_id IS NOT NULL AND
      (SELECT household_id FROM category WHERE id = NEW.category_id) <>
      (SELECT household_id FROM account WHERE id = NEW.account_id))
BEGIN
  SELECT RAISE(ABORT, 'tx_household_mismatch');
END;
-- @@
CREATE TRIGGER trg_tx_same_household_upd
BEFORE UPDATE ON fin_transaction
FOR EACH ROW
WHEN (NEW.target_account_id IS NOT NULL AND
      (SELECT household_id FROM account WHERE id = NEW.target_account_id) <>
      (SELECT household_id FROM account WHERE id = NEW.account_id))
  OR (NEW.category_id IS NOT NULL AND
      (SELECT household_id FROM category WHERE id = NEW.category_id) <>
      (SELECT household_id FROM account WHERE id = NEW.account_id))
BEGIN
  SELECT RAISE(ABORT, 'tx_household_mismatch');
END;
-- @@
CREATE TRIGGER trg_tx_category_type
BEFORE INSERT ON fin_transaction
FOR EACH ROW
WHEN NEW.category_id IS NOT NULL
 AND (SELECT category_type FROM category WHERE id = NEW.category_id) <> NEW.tx_type
BEGIN
  SELECT RAISE(ABORT, 'tx_category_type_mismatch');
END;
-- @@
CREATE TRIGGER trg_tx_category_type_upd
BEFORE UPDATE ON fin_transaction
FOR EACH ROW
WHEN NEW.category_id IS NOT NULL
 AND (SELECT category_type FROM category WHERE id = NEW.category_id) <> NEW.tx_type
BEGIN
  SELECT RAISE(ABORT, 'tx_category_type_mismatch');
END;
-- @@
CREATE TRIGGER trg_tx_type_immutable
BEFORE UPDATE OF tx_type ON fin_transaction
FOR EACH ROW
WHEN NEW.tx_type <> OLD.tx_type
BEGIN
  SELECT RAISE(ABORT, 'tx_type_immutable');
END;
-- @@
CREATE TRIGGER trg_tx_tag_same_household
BEFORE INSERT ON transaction_tag
FOR EACH ROW
WHEN (SELECT household_id FROM tag WHERE id = NEW.tag_id) <>
     (SELECT a.household_id FROM fin_transaction t JOIN account a ON a.id = t.account_id
       WHERE t.id = NEW.transaction_id)
BEGIN
  SELECT RAISE(ABORT, 'tag_household_mismatch');
END;
-- @@
CREATE TRIGGER trg_rule_consistency
BEFORE INSERT ON recurring_rule
FOR EACH ROW
WHEN (SELECT household_id FROM category WHERE id = NEW.category_id) <>
     (SELECT household_id FROM account WHERE id = NEW.account_id)
  OR (SELECT category_type FROM category WHERE id = NEW.category_id) <> NEW.tx_type
BEGIN
  SELECT RAISE(ABORT, 'rule_inconsistent');
END;
-- @@
CREATE TRIGGER trg_rule_consistency_upd
BEFORE UPDATE ON recurring_rule
FOR EACH ROW
WHEN (SELECT household_id FROM category WHERE id = NEW.category_id) <>
     (SELECT household_id FROM account WHERE id = NEW.account_id)
  OR (SELECT category_type FROM category WHERE id = NEW.category_id) <> NEW.tx_type
BEGIN
  SELECT RAISE(ABORT, 'rule_inconsistent');
END;
-- @@
CREATE TRIGGER trg_limit_expense_category
BEFORE INSERT ON monthly_limit
FOR EACH ROW
WHEN (SELECT category_type FROM category WHERE id = NEW.category_id) <> 'expense'
BEGIN
  SELECT RAISE(ABORT, 'limit_not_expense_category');
END;
-- @@
CREATE TRIGGER trg_limit_expense_category_upd
BEFORE UPDATE ON monthly_limit
FOR EACH ROW
WHEN (SELECT category_type FROM category WHERE id = NEW.category_id) <> 'expense'
BEGIN
  SELECT RAISE(ABORT, 'limit_not_expense_category');
END;
-- @@
CREATE VIEW v_budget_usage AS
SELECT l.id AS limit_id, c.household_id, c.id AS category_id, c.name AS category_name,
       l.month, l.limit_gr, l.warning_pct,
       COALESCE(SUM(t.amount_gr), 0) AS spent_gr,
       l.limit_gr - COALESCE(SUM(t.amount_gr), 0) AS remaining_gr,
       ROUND(100.0 * COALESCE(SUM(t.amount_gr), 0) / l.limit_gr, 2) AS usage_pct,
       CASE WHEN COALESCE(SUM(t.amount_gr), 0) > l.limit_gr THEN 'exceeded'
            WHEN COALESCE(SUM(t.amount_gr), 0) * 100 >= l.limit_gr * l.warning_pct THEN 'warning'
            ELSE 'ok' END AS status
FROM monthly_limit l
JOIN category c ON c.id = l.category_id
LEFT JOIN fin_transaction t
  ON t.category_id = l.category_id AND t.tx_type = 'expense' AND t.is_active = 1
 AND t.tx_date >= l.month AND t.tx_date < date(l.month, '+1 month')
WHERE l.is_active = 1
GROUP BY l.id, c.household_id, c.id, c.name, l.month, l.limit_gr, l.warning_pct;
-- @@
CREATE VIEW v_goal_progress AS
SELECT g.id AS goal_id, g.household_id, g.name, g.target_gr, g.deadline, g.status,
       COALESCE(SUM(p.amount_gr), 0) AS saved_gr,
       MAX(g.target_gr - COALESCE(SUM(p.amount_gr), 0), 0) AS remaining_gr,
       ROUND(100.0 * COALESCE(SUM(p.amount_gr), 0) / g.target_gr, 2) AS progress_pct
FROM savings_goal g
LEFT JOIN goal_contribution p ON p.goal_id = g.id AND p.is_active = 1
WHERE g.is_active = 1
GROUP BY g.id, g.household_id, g.name, g.target_gr, g.deadline, g.status;
-- @@
CREATE VIEW v_account_balance_check AS
SELECT s.account_id, s.household_id, s.name, s.stored_gr, s.computed_gr,
       s.stored_gr - s.computed_gr AS diff_gr,
       CASE WHEN s.stored_gr = s.computed_gr THEN 1 ELSE 0 END AS is_consistent
FROM (
  SELECT a.id AS account_id, a.household_id, a.name, a.balance_gr AS stored_gr,
         a.initial_balance_gr
         + COALESCE((SELECT SUM(CASE t.tx_type WHEN 'income' THEN t.amount_gr ELSE -t.amount_gr END)
                       FROM fin_transaction t
                      WHERE t.account_id = a.id AND t.is_active = 1), 0)
         + COALESCE((SELECT SUM(t.amount_gr) FROM fin_transaction t
                      WHERE t.target_account_id = a.id AND t.tx_type = 'transfer'
                        AND t.is_active = 1), 0) AS computed_gr
  FROM account a WHERE a.is_active = 1
) s;
