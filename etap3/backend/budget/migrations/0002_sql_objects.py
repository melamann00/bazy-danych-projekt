"""
Wyzwalacze i widoki (rozdz. 3.7 Etapu 2) – SQL z pliku budget/sql/schema_objects.sql.

Uwaga: SQLite przy przebudowie tabeli przez migrację Django (ALTER TABLE niektórych
typów) usuwa wyzwalacze tej tabeli. Przy przyszłych zmianach modeli fin_transaction,
recurring_rule, monthly_limit lub fin_transaction_tag należy dodać migrację, która
odtworzy obiekty (wystarczy ponownie wykonać ten plik po DROP).
"""

from pathlib import Path

from django.db import migrations

SQL_FILE = Path(__file__).resolve().parent.parent / "sql" / "schema_objects.sql"


def _statements():
    text = SQL_FILE.read_text(encoding="utf-8")
    chunks = [c for c in text.split("\n-- ;;") if not _only_comments(c)]
    # usuwamy linie komentarzy (polskie znaki w komentarzach nie trafiają do sqlite_master)
    return ["\n".join(l for l in c.splitlines() if not l.strip().startswith("--")).strip() for c in chunks]


def _only_comments(chunk: str) -> bool:
    return all(not line.strip() or line.strip().startswith("--") for line in chunk.splitlines())


REVERSE = [
    "DROP VIEW IF EXISTS v_account_balance_check",
    "DROP VIEW IF EXISTS v_goal_progress",
    "DROP VIEW IF EXISTS v_budget_usage",
    "DROP TRIGGER IF EXISTS trg_limit_expense_category_upd",
    "DROP TRIGGER IF EXISTS trg_limit_expense_category",
    "DROP TRIGGER IF EXISTS trg_rule_consistency_upd",
    "DROP TRIGGER IF EXISTS trg_rule_consistency",
    "DROP TRIGGER IF EXISTS trg_tx_tag_same_household",
    "DROP TRIGGER IF EXISTS trg_tx_type_immutable",
    "DROP TRIGGER IF EXISTS trg_tx_category_type_upd",
    "DROP TRIGGER IF EXISTS trg_tx_category_type",
    "DROP TRIGGER IF EXISTS trg_tx_same_household_upd",
    "DROP TRIGGER IF EXISTS trg_tx_same_household",
]


class Migration(migrations.Migration):
    dependencies = [("budget", "0001_initial")]

    operations = [migrations.RunSQL(sql=_statements(), reverse_sql=REVERSE)]
