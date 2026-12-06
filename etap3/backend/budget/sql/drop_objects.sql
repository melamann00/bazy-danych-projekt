DROP VIEW IF EXISTS v_account_balance_check;
-- @@
DROP VIEW IF EXISTS v_goal_progress;
-- @@
DROP VIEW IF EXISTS v_budget_usage;
-- @@
DROP TRIGGER IF EXISTS trg_limit_expense_category_upd;
-- @@
DROP TRIGGER IF EXISTS trg_limit_expense_category;
-- @@
DROP TRIGGER IF EXISTS trg_rule_consistency_upd;
-- @@
DROP TRIGGER IF EXISTS trg_rule_consistency;
-- @@
DROP TRIGGER IF EXISTS trg_tx_tag_same_household;
-- @@
DROP TRIGGER IF EXISTS trg_tx_type_immutable;
-- @@
DROP TRIGGER IF EXISTS trg_tx_category_type_upd;
-- @@
DROP TRIGGER IF EXISTS trg_tx_category_type;
-- @@
DROP TRIGGER IF EXISTS trg_tx_same_household_upd;
-- @@
DROP TRIGGER IF EXISTS trg_tx_same_household;
