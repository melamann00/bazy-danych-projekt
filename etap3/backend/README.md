# Budżet domowy – backend (Etap 3)

Django 5.2 + Django REST Framework, SQLite (WAL), JWT, OpenAPI (drf-spectacular).
Projekt: Bazy Danych, Jan Nowak 284138, Kacper Kobylarczyk 284167.

## Uruchomienie
```bash
cd backend
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
mv budget/migrations/0002_sql_objects.py /tmp/                 # tylko przy pierwszym uruchomieniu
python manage.py makemigrations budget                 # generuje 0001_initial z modeli
mv /tmp/0002_sql_objects.py budget/migrations/          # Windows: Move-Item
python manage.py migrate                               # tabele, ograniczenia, indeksy, wyzwalacze, widoki
python manage.py seed_demo                             # dane demonstracyjne (jan/kacper/ewa, hasło Budzet2026!)
python manage.py runserver                             # http://127.0.0.1:8000/api/docs/
```
Odsunięcie `0002` jest konieczne, bo Django odmawia pracy, gdy jej zależność (`0001_initial`) jeszcze nie istnieje. Migracja `0001_initial` jest generowana z modeli, bo migracja `0001_initial` jest generowana z `budget/models.py`
(ręczną migrację `0002_sql_objects` dostarczono w repozytorium). Wygenerowany plik należy zacommitować.

## Struktura
| Ścieżka | Zawartość |
|---|---|
| `budget/models.py` | 13 modeli tabel + 3 modele niezarządzane (widoki) |
| `budget/sql/schema_objects.sql` | 10 wyzwalaczy i 3 widoki (migracja 0002; cofanie: `drop_objects.sql`) |
| `budget/services.py`, `dates.py` | transakcje T1–T8, arytmetyka dat reguł cyklicznych |
| `budget/sql_queries.py`, `queries.py` | zapytania Q1–Q7 w czystym SQL, raport miesięczny |
| `budget/serializers.py`, `views.py`, `urls.py` | REST API |
| `budget/exceptions.py` | jednolity format błędów JSON |
| `budget/middleware.py` | nadrabianie T7 przy pierwszym żądaniu danego dnia |
| `budget/management/commands/` | `generate_recurring`, `seed_demo` |
| `tests/`, `scripts/verify_sql.py` | testy pytest; weryfikacja warstwy SQL bez Django |
| `scripts/make_postman.py` | generator kolekcji Postman (`docs/postman/`) |

## Mapowanie T/Q na endpointy
T1 `POST /transactions/` · T2 `PATCH /transactions/{id}/` · T3 `DELETE /transactions/{id}/`, `POST …/restore/` ·
T4 `POST /transactions/transfer/` · T5 `members/`, `invitations/` · T6 `POST /limits/` (upsert) ·
T7 `POST /recurring-rules/generate/`, `manage.py generate_recurring` · T8 `POST /goals/{id}/contributions/` ·
Q1 `reports/expenses-by-category/` · Q2 `reports/budget-alerts/` · Q3 `reports/balance/` ·
Q4 `reports/expenses-by-user/` · Q5 `reports/monthly-trend/` · Q6 `transactions/export/` ·
Q7 `limits/usage/`, `goals/progress/`, `accounts/balance-check/` · UC.10 `reports/monthly/`
(wszystkie pod `/api/households/{household_id}/`).

## Testy i dokumentacja
```bash
pytest                                  # testy automatyczne
pytest --cov=budget                     # pokrycie
python scripts/verify_sql.py            # schemat/wyzwalacze/widoki/Q1–Q7 na czystym SQLite
python manage.py spectacular --file docs/openapi.yaml
python scripts/make_postman.py && npx newman run docs/postman/BudzetDomowy.postman_collection.json
```
Harmonogram T7: `python manage.py generate_recurring` codziennie (cron / Harmonogram zadań Windows).
Kopia zapasowa (WNF.12): `sqlite3 db.sqlite3 ".backup backup.sqlite3"`.
