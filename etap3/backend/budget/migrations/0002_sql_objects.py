from pathlib import Path
from django.db import migrations

SQL_DIR = Path(__file__).resolve().parent.parent / "sql"
SEP = "-- @@"


def statements(filename):
    text = (SQL_DIR / filename).read_text(encoding="utf-8")
    return [s.strip() for s in text.split(SEP) if s.strip()]


class Migration(migrations.Migration):
    dependencies = [("budget", "0001_initial")]
    operations = [
        migrations.RunSQL(sql=statements("schema_objects.sql"), reverse_sql=statements("drop_objects.sql")),
    ]
