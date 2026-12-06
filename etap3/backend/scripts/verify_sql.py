"""Weryfikacja warstwy SQL bez Django: tabele (odpowiednik migracji 0001), wyzwalacze,
widoki i zapytania Q1-Q7 na ręcznie policzonym zbiorze. Uruchom: python scripts/verify_sql.py"""
import re, sqlite3, sys, pathlib
ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from budget import sql_queries as Q

AUD = "created_at TEXT NOT NULL DEFAULT '2026-01-01', updated_at TEXT NOT NULL DEFAULT '2026-01-01', is_active INTEGER NOT NULL DEFAULT 1"
DDL = f"""
CREATE TABLE app_user(id INTEGER PRIMARY KEY, username TEXT UNIQUE, email TEXT UNIQUE, password TEXT, {AUD});
CREATE TABLE user_profile(id INTEGER PRIMARY KEY, user_id INTEGER UNIQUE REFERENCES app_user(id), display_name TEXT);
CREATE TABLE household(id INTEGER PRIMARY KEY, name TEXT, {AUD});
CREATE TABLE account(id INTEGER PRIMARY KEY, household_id INTEGER REFERENCES household(id), name TEXT,
  initial_balance_gr INTEGER NOT NULL DEFAULT 0, balance_gr INTEGER NOT NULL DEFAULT 0, {AUD});
CREATE TABLE category(id INTEGER PRIMARY KEY, household_id INTEGER REFERENCES household(id), name TEXT,
  category_type TEXT CHECK(category_type IN ('income','expense')), {AUD});
CREATE TABLE tag(id INTEGER PRIMARY KEY, household_id INTEGER REFERENCES household(id), name TEXT, {AUD});
CREATE TABLE fin_transaction(id INTEGER PRIMARY KEY, account_id INTEGER NOT NULL REFERENCES account(id),
  target_account_id INTEGER REFERENCES account(id), category_id INTEGER REFERENCES category(id),
  created_by_id INTEGER NOT NULL REFERENCES app_user(id), recurring_rule_id INTEGER,
  tx_type TEXT NOT NULL CHECK(tx_type IN ('income','expense','transfer')),
  amount_gr INTEGER NOT NULL CHECK(amount_gr > 0), tx_date TEXT NOT NULL, description TEXT NOT NULL DEFAULT '', {AUD},
  CONSTRAINT ck_tx_transfer_shape CHECK ((tx_type='transfer' AND target_account_id IS NOT NULL AND category_id IS NULL
     AND target_account_id <> account_id) OR (tx_type <> 'transfer' AND target_account_id IS NULL AND category_id IS NOT NULL)));
CREATE TABLE transaction_tag(id INTEGER PRIMARY KEY, transaction_id INTEGER REFERENCES fin_transaction(id),
  tag_id INTEGER REFERENCES tag(id), UNIQUE(transaction_id, tag_id));
CREATE TABLE recurring_rule(id INTEGER PRIMARY KEY, account_id INTEGER REFERENCES account(id),
  category_id INTEGER REFERENCES category(id), tx_type TEXT, {AUD});
CREATE TABLE monthly_limit(id INTEGER PRIMARY KEY, category_id INTEGER REFERENCES category(id), month TEXT NOT NULL,
  limit_gr INTEGER NOT NULL CHECK(limit_gr > 0), warning_pct INTEGER NOT NULL DEFAULT 80, {AUD},
  CONSTRAINT ck_limit_first_day CHECK (strftime('%d', month) = '01'), UNIQUE(category_id, month));
CREATE TABLE savings_goal(id INTEGER PRIMARY KEY, household_id INTEGER, name TEXT, target_gr INTEGER, deadline TEXT,
  status TEXT NOT NULL DEFAULT 'in_progress', {AUD});
CREATE TABLE goal_contribution(id INTEGER PRIMARY KEY, goal_id INTEGER REFERENCES savings_goal(id), amount_gr INTEGER, {AUD});
"""
db = sqlite3.connect(":memory:"); db.row_factory = sqlite3.Row
db.execute("PRAGMA foreign_keys=ON"); db.executescript(DDL)
stmts = [s.strip() for s in (ROOT/"budget/sql/schema_objects.sql").read_text().split("-- @@")]
for s in stmts: db.execute(s)
n_trg = db.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='trigger'").fetchone()[0]
n_view = db.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='view'").fetchone()[0]
assert (n_trg, n_view) == (10, 3), (n_trg, n_view)
print(f"OK  wyzwalaczy: {n_trg}, widoków: {n_view}")

def ex(sql, *p): return db.execute(sql, p)
def rows(sql, **p): return [dict(r) for r in db.execute(sql, p)]
def fails(sql, *p, msg):
    try: db.execute(sql, p)
    except sqlite3.DatabaseError as e:
        assert msg in str(e), (msg, str(e)); return
    raise AssertionError("brak błędu: " + msg)

ex("INSERT INTO app_user(id,username) VALUES (1,'jan'),(2,'kacper')")
ex("INSERT INTO user_profile(user_id,display_name) VALUES (1,'Jan Nowak')")
ex("INSERT INTO household(id,name) VALUES (1,'A'),(2,'B')")
ex("INSERT INTO account(id,household_id,name,initial_balance_gr,balance_gr) VALUES (1,1,'Wspolne',100000,100000),(2,1,'Oszcz',0,0),(3,2,'Obce',0,0)")
ex("INSERT INTO category(id,household_id,name,category_type) VALUES (1,1,'Jedzenie','expense'),(2,1,'Transport','expense'),(3,1,'Pensja','income'),(4,2,'Obca','expense')")
ex("INSERT INTO tag(id,household_id,name) VALUES (1,1,'wspolne'),(2,2,'obcy')")

def tx(acc, cat, typ, amt, d, user=1, target=None):
    c = ex("INSERT INTO fin_transaction(account_id,target_account_id,category_id,created_by_id,tx_type,amount_gr,tx_date) VALUES (?,?,?,?,?,?,?)",
           acc, target, cat, user, typ, amt, d); return c.lastrowid
t1 = tx(1,1,'expense',50000,'2026-10-05')
t2 = tx(1,1,'expense',46000,'2026-10-20',user=2)      # razem 96000 = 80% limitu 120000 -> warning
t3 = tx(1,2,'expense',10000,'2026-11-02')
t4 = tx(1,3,'income',300000,'2026-11-01')
t5 = tx(1,None,'transfer',20000,'2026-11-03',target=2)
t6 = tx(1,1,'expense',99999,'2026-10-10'); ex("UPDATE fin_transaction SET is_active=0 WHERE id=?", t6)  # usunięta
ex("INSERT INTO transaction_tag(transaction_id,tag_id) VALUES (?,1)", t1)
ex("INSERT INTO monthly_limit(category_id,month,limit_gr,warning_pct) VALUES (1,'2026-10-01',120000,80),(1,'2026-11-01',120000,80)")
print("OK  dane testowe wstawione")

# wyzwalacze / CHECK
fails("INSERT INTO fin_transaction(account_id,category_id,created_by_id,tx_type,amount_gr,tx_date) VALUES (1,4,1,'expense',1,'2026-11-01')", msg="tx_household_mismatch")
fails("INSERT INTO fin_transaction(account_id,category_id,created_by_id,tx_type,amount_gr,tx_date) VALUES (1,3,1,'expense',1,'2026-11-01')", msg="tx_category_type_mismatch")
fails("UPDATE fin_transaction SET tx_type='income', category_id=3 WHERE id=?", t1, msg="tx_type_immutable")
fails("UPDATE fin_transaction SET category_id=4 WHERE id=?", t1, msg="tx_household_mismatch")
fails("INSERT INTO transaction_tag(transaction_id,tag_id) VALUES (?,2)", t1, msg="tag_household_mismatch")
fails("INSERT INTO recurring_rule(account_id,category_id,tx_type) VALUES (1,4,'expense')", msg="rule_inconsistent")
fails("INSERT INTO recurring_rule(account_id,category_id,tx_type) VALUES (1,3,'expense')", msg="rule_inconsistent")
fails("INSERT INTO monthly_limit(category_id,month,limit_gr) VALUES (3,'2026-11-01',100)", msg="limit_not_expense_category")
fails("INSERT INTO monthly_limit(category_id,month,limit_gr) VALUES (2,'2026-11-15',100)", msg="ck_limit_first_day")
fails("INSERT INTO monthly_limit(category_id,month,limit_gr) VALUES (1,'2026-11-01',100)", msg="UNIQUE")
fails("INSERT INTO fin_transaction(account_id,target_account_id,created_by_id,tx_type,amount_gr,tx_date) VALUES (1,1,1,'transfer',1,'2026-11-01')", msg="ck_tx_transfer_shape")
fails("INSERT INTO fin_transaction(account_id,category_id,created_by_id,tx_type,amount_gr,tx_date) VALUES (1,1,1,'expense',0,'2026-11-01')", msg="CHECK")
print("OK  12 przypadków odrzucanych przez wyzwalacze i ograniczenia")

# Q1: październik, wydatki wg kategorii
P = dict(household=1, start='2026-10-01', end='2026-11-01', tx_type='expense', user=None, account=None)
r = rows(Q.Q1_BY_CATEGORY, **P); assert r == [dict(category_id=1, category_name='Jedzenie', total_gr=96000, tx_count=2, avg_gr=48000, share_pct=100.0)], r
r = rows(Q.Q1_BY_CATEGORY, **{**P, 'user': 2}); assert r[0]['total_gr'] == 46000
print("OK  Q1")
# Q2: limit 120000, wydano 96000 = 80% -> warning (próg włącznie); w listopadzie 0
r = rows(Q.Q2_BUDGET_ALERTS, household=1, start='2026-10-01', end='2026-11-01'); assert len(r) == 1 and r[0]['status'] == 'warning' and r[0]['usage_pct'] == 80.0, r
assert rows(Q.Q2_BUDGET_ALERTS, household=1, start='2026-11-01', end='2026-12-01') == []
print("OK  Q2")
# Q3: listopad: przychód 300000, wydatek 10000, przelew pominięty
r = rows(Q.Q3_BALANCE, household=1, start='2026-11-01', end='2026-12-01')[0]; assert (r['income_gr'], r['expense_gr']) == (300000, 10000), r
print("OK  Q3 (przelew nie wliczony)")
# Q4
r = rows(Q.Q4_BY_USER, household=1, start='2026-10-01', end='2026-11-01'); assert [(x['display_name'], x['total_gr']) for x in r] == [('Jan Nowak', 50000), ('kacper', 46000)], r
assert abs(sum(x['share_pct'] for x in r) - 100) < 0.02
print("OK  Q4")
# Q5: sierpień..grudzień, miesiące bez danych = 0, LAG po miesiącach kalendarzowych
r = rows(Q.Q5_MONTHLY_TREND, household=1, **{'from': '2026-08-01', 'to': '2026-12-01'})
assert [(x['month'], x['total_gr']) for x in r] == [('2026-08',0),('2026-09',0),('2026-10',96000),('2026-11',10000)], r
assert r[2]['prev_total_gr'] == 0 and r[3]['diff_gr'] == -86000
print("OK  Q5")
# Q6
r = rows(Q.Q6_EXPORT, household=1, start='2026-10-01', end='2026-12-01', tag=None); assert len(r) == 5 and r[0]['tags'] == 'wspolne', r
assert [x['id'] for x in rows(Q.Q6_EXPORT, household=1, start='2026-10-01', end='2026-12-01', tag=1)] == [t1]
print("OK  Q6 (usunięta transakcja pominięta)")
# Q7: widoki
r = rows(Q.Q7_BUDGET_USAGE, household=1, month='2026-10-01')[0]; assert r['spent_gr'] == 96000 and r['status'] == 'warning' and r['remaining_gr'] == 24000, r
tx(1,1,'expense',30000,'2026-10-25'); r = rows(Q.Q7_BUDGET_USAGE, household=1, month='2026-10-01')[0]; assert r['status'] == 'exceeded'
# saldo zapisane vs wyliczone: aktualizujemy jak serwis
ex("UPDATE account SET balance_gr = 100000 -50000-46000-10000+300000-20000-30000 WHERE id=1")
ex("UPDATE account SET balance_gr = 20000 WHERE id=2")
r = rows(Q.Q7_BALANCE_CHECK, household=1); assert all(x['is_consistent'] for x in r), r
ex("UPDATE account SET balance_gr = balance_gr + 1 WHERE id=2"); assert rows(Q.Q7_BALANCE_CHECK, household=1)[1]['diff_gr'] == 1
ex("INSERT INTO savings_goal(id,household_id,name,target_gr) VALUES (1,1,'Wakacje',100000)")
ex("INSERT INTO goal_contribution(goal_id,amount_gr) VALUES (1,25000),(1,25000)")
r = rows(Q.Q7_GOAL_PROGRESS, household=1)[0]; assert (r['saved_gr'], r['remaining_gr'], r['progress_pct']) == (50000, 50000, 50.0), r
print("OK  Q7 (limity, cele, kontrola sald)")
print("\nWSZYSTKO OK")
