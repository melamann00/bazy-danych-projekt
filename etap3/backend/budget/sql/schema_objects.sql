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
-- ;;
CREATE TRIGGER trg_tx_same_household_upd
BEFORE UPDATE OF account_id, target_account_id, category_id ON fin_transaction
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
-- ;;
CREATE TRIGGER trg_tx_category_type
BEFORE INSERT ON fin_transaction
FOR EACH ROW
WHEN NEW.category_id IS NOT NULL AND
     (SELECT category_type FROM category WHERE id = NEW.category_id) <> NEW.tx_type
BEGIN
  SELECT RAISE(ABORT, 'tx_category_type_mismatch');
END;
-- ;;
CREATE TRIGGER trg_tx_category_type_upd
BEFORE UPDATE OF category_id, tx_type ON fin_transaction
FOR EACH ROW
WHEN NEW.category_id IS NOT NULL AND
     (SELECT category_type FROM category WHERE id = NEW.category_id) <> NEW.tx_type
BEGIN
  SELECT RAISE(ABORT, 'tx_category_type_mismatch');
END;
-- ;;
CREATE TRIGGER trg_tx_type_immutable
BEFORE UPDATE OF tx_type ON fin_transaction
FOR EACH ROW
WHEN NEW.tx_type <> OLD.tx_type
BEGIN
  SELECT RAISE(ABORT, 'tx_type_immutable');
END;
-- ;;

CREATE TRIGGER trg_tx_tag_same_household
BEFORE INSERT ON fin_transaction_tag
FOR EACH ROW
WHEN (SELECT household_id FROM tag WHERE id = NEW.tag_id) <>
     (SELECT a.household_id FROM fin_transaction t JOIN account a ON a.id = t.account_id
       WHERE t.id = NEW.transaction_id)
BEGIN
  SELECT RAISE(ABORT, 'tag_household_mismatch');
END;
-- ;;

CREATE TRIGGER trg_rule_consistency
BEFORE INSERT ON recurring_rule
FOR EACH ROW
BEGIN
  SELECT RAISE(ABORT, 'rule_household_mismatch')
   WHERE (SELECT household_id FROM category WHERE id = NEW.category_id) <>
         (SELECT household_id FROM account WHERE id = NEW.account_id);
  SELECT RAISE(ABORT, 'rule_category_type_mismatch')
   WHERE (SELECT category_type FROM category WHERE id = NEW.category_id) <> NEW.tx_type;
END;
-- ;;
CREATE TRIGGER trg_rule_consistency_upd
BEFORE UPDATE OF account_id, category_id, tx_type ON recurring_rule
FOR EACH ROW
BEGIN
  SELECT RAISE(ABORT, 'rule_household_mismatch')
   WHERE (SELECT household_id FROM category WHERE id = NEW.category_id) <>
         (SELECT household_id FROM account WHERE id = NEW.account_id);
  SELECT RAISE(ABORT, 'rule_category_type_mismatch')
   WHERE (SELECT category_type FROM category WHERE id = NEW.category_id) <> NEW.tx_type;
END;
-- ;;

CREATE TRIGGER trg_limit_expense_category
BEFORE INSERT ON monthly_limit
FOR EACH ROW
WHEN (SELECT category_type FROM category WHERE id = NEW.category_id) <> 'expense'
BEGIN
  SELECT RAISE(ABORT, 'limit_requires_expense_category');
END;
-- ;;
CREATE TRIGGER trg_limit_expense_category_upd
BEFORE UPDATE OF category_id ON monthly_limit
FOR EACH ROW
WHEN (SELECT category_type FROM category WHERE id = NEW.category_id) <> 'expense'
BEGIN
  SELECT RAISE(ABORT, 'limit_requires_expense_category');
END;
-- ;;

CREATE VIEW v_budget_usage AS
SELECT l.id                                   AS limit_id,
       c.household_id                         AS household_id,
       c.id                                   AS category_id,
       c.name                                 AS category_name,
       l.month                                AS month,
       l.limit_gr                             AS limit_gr,
       l.warning_pct                          AS warning_pct,
       COALESCE(SUM(t.amount_gr), 0)          AS spent_gr,
       l.limit_gr - COALESCE(SUM(t.amount_gr), 0) AS remaining_gr,
       ROUND(100.0 * COALESCE(SUM(t.amount_gr), 0) / l.limit_gr, 2) AS usage_pct,
       CASE
         WHEN COALESCE(SUM(t.amount_gr), 0) > l.limit_gr THEN 'exceeded'
         WHEN COALESCE(SUM(t.amount_gr), 0) * 100 >= l.limit_gr * l.warning_pct THEN 'warning'
         ELSE 'ok'
       END                                    AS status
  FROM monthly_limit l
  JOIN category c ON c.id = l.category_id
  LEFT JOIN fin_transaction t
         ON t.category_id = l.category_id
        AND t.tx_type = 'expense'
        AND t.is_active = 1
        AND t.tx_date >= l.month
        AND t.tx_date <  date(l.month, '+1 month')
 WHERE l.is_active = 1
 GROUP BY l.id, c.household_id, c.id, c.name, l.month, l.limit_gr, l.warning_pct;
-- ;;
CREATE VIEW v_goal_progress AS
SELECT g.id                                   AS goal_id,
       g.household_id                         AS household_id,
       g.name                                 AS name,
       g.target_gr                            AS target_gr,
       g.deadline                             AS deadline,
       g.status                               AS status,
       COALESCE(SUM(gc.amount_gr), 0)         AS saved_gr,
       MAX(g.target_gr - COALESCE(SUM(gc.amount_gr), 0), 0) AS missing_gr,
       MIN(ROUND(100.0 * COALESCE(SUM(gc.amount_gr), 0) / g.target_gr, 2), 100.0) AS progress_pct
  FROM savings_goal g
  LEFT JOIN goal_contribution gc
         ON gc.goal_id = g.id AND gc.is_active = 1
 WHERE g.is_active = 1
 GROUP BY g.id, g.household_id, g.name, g.target_gr, g.deadline, g.status;
-- ;;

CREATE VIEW v_account_balance_check AS
SELECT x.account_id,
       x.household_id,
       x.name,
       x.stored_balance_gr,
       x.computed_balance_gr,
       x.stored_balance_gr - x.computed_balance_gr AS difference_gr,
       (x.stored_balance_gr = x.computed_balance_gr) AS is_consistent
  FROM (
        SELECT a.id          AS account_id,
               a.household_id AS household_id,
               a.name        AS name,
               a.balance_gr  AS stored_balance_gr,
               a.initial_balance_gr
               + COALESCE((SELECT SUM(CASE WHEN t.tx_type = 'income' THEN t.amount_gr
                                           ELSE -t.amount_gr END)
                             FROM fin_transaction t
                            WHERE t.account_id = a.id AND t.is_active = 1), 0)
               + COALESCE((SELECT SUM(t.amount_gr)
                             FROM fin_transaction t
                            WHERE t.target_account_id = a.id
                              AND t.tx_type = 'transfer'
                              AND t.is_active = 1), 0) AS computed_balance_gr
          FROM account a
         WHERE a.is_active = 1
       ) x;
