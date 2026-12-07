# Aplikacja do zarządzania budżetem domowym

Projekt z przedmiotu **Bazy Danych** (Politechnika Wrocławska), prowadzący: mgr inż. Michał Jaroszczuk.
Zespół: **Jan Nowak (284138), Kacper Kobylarczyk (284167)**.

Aplikacja pozwala domownikom prowadzić wspólny budżet: rejestrować przychody, wydatki i przelewy,
ustalać miesięczne limity kategorii, generować transakcje cykliczne, odkładać na cele oszczędnościowe
i analizować wydatki w raportach.

| Etap | Zakres | Dokumentacja |
|------|--------|--------------|
| 1 | Temat i zakres | [`etap1/`](etap1/) |
| 2 | Projektowanie (ERD, transakcje, SQL, UML) | [`etap2/`](etap2/) |
| 3 | **Implementacja bazy danych i backendu** | [`etap3/`](etap3/), ten plik, Swagger UI |

## Spis treści

1. [Struktura repozytorium](#struktura-repozytorium)
2. [Technologie](#technologie)
3. [Uruchomienie](#uruchomienie)
4. [Korzystanie z API](#korzystanie-z-api)
5. [Mapowanie transakcji T1–T8 i zapytań Q1–Q7 na API](#mapowanie-transakcji-t1t8-i-zapytań-q1q7-na-api)
6. [Baza danych](#baza-danych)
7. [Walidacja i obsługa błędów](#walidacja-i-obsługa-błędów)
8. [Testy](#testy)
9. [Transakcje cykliczne (harmonogram)](#transakcje-cykliczne-harmonogram)
10. [Kopia zapasowa bazy](#kopia-zapasowa-bazy)
11. [Różnice względem projektu z Etapu 2](#różnice-względem-projektu-z-etapu-2)

## Struktura repozytorium

```
backend/
├── config/                 ustawienia Django (SQLite WAL, JWT, Swagger), główne URL-e
├── budget/                 aplikacja
│   ├── models.py           13 tabel + 3 modele niezarządzane dla widoków
│   ├── sql/schema_objects.sql   wyzwalacze i widoki (wykonywane przez migrację 0002)
│   ├── migrations/         0001 – tabele, ograniczenia, indeksy; 0002 – wyzwalacze, widoki
│   ├── services.py         warstwa serwisowa – transakcje T1–T8 (odpowiednik procedur)
│   ├── queries.py          zapytania Q1–Q7 w czystym SQL
│   ├── serializers.py      walidacja danych wejściowych
│   ├── views.py, urls.py   REST API
│   ├── exceptions.py       jednolity format błędów JSON
│   ├── middleware.py       nadrabianie transakcji cyklicznych przy starcie
│   └── management/commands/  generate_recurring, seed_demo
├── tests/                  80 testów pytest (baza, serwisy, zapytania, API)
├── tools/build_postman.py  generator kolekcji Postman
├── requirements.txt, requirements-dev.txt, pytest.ini, manage.py
docs/
├── openapi.yaml            specyfikacja OpenAPI 3 (eksport ze Swaggera)
└── postman/BudzetDomowy.postman_collection.json   scenariusz prezentacji z testami
etap1/, etap2/, etap3/      dokumentacja PDF kolejnych etapów
```

## Technologie

| Warstwa | Technologia |
|---------|-------------|
| Baza danych | SQLite 3 (tryb WAL, klucze obce, transakcje `BEGIN IMMEDIATE`) |
| Backend | Python 3.12+, Django 5.2 LTS, Django REST Framework |
| Uwierzytelnienie | JWT (`djangorestframework-simplejwt`), hasła PBKDF2 |
| Dokumentacja API | OpenAPI 3 / Swagger UI / ReDoc (`drf-spectacular`), kolekcja Postman |
| Testy | pytest, pytest-django, pytest-cov, Newman (Postman CLI) |

## Uruchomienie

Wymagany Python 3.12 lub nowszy.

```bash
cd backend
python -m venv .venv
# Linux/macOS:
source .venv/bin/activate
# Windows (cmd):
.venv\Scripts\activate.bat
# Windows (PowerShell):
.venv\Scripts\Activate.ps1

pip install -r requirements-dev.txt
python manage.py migrate            # tabele, ograniczenia, indeksy, wyzwalacze, widoki
python manage.py seed_demo          # dane demonstracyjne (opcjonalnie)
python manage.py runserver
```

| Adres | Opis |
|-------|------|
| http://127.0.0.1:8000/api/docs/ | **Swagger UI** – interaktywna dokumentacja i testowanie API (szybkie logowanie, mapa T1–T8/Q1–Q7) |
| http://127.0.0.1:8000/api/redoc/ | ReDoc – dokumentacja w formie czytelnej strony |
| http://127.0.0.1:8000/api/schema/ | schemat OpenAPI (YAML) |
| http://127.0.0.1:8000/admin/ | panel administracyjny Django |

**Konta demonstracyjne** (`seed_demo`), hasło dla wszystkich: `Budzet2026!`

| Login | Rola |
|-------|------|
| `jan` | administrator gospodarstwa „Wspólne mieszkanie” |
| `kacper` | członek gospodarstwa „Wspólne mieszkanie” |
| `ewa` | zaproszona do „Wspólnego mieszkania” (zaproszenie oczekuje), administrator „Budżetu Ewy” |
| `admin` | superużytkownik panelu `/admin/` |

Dane demo obejmują ok. 6 miesięcy historii: ok. 150 transakcji jednorazowych, transakcje
z 5 reguł cyklicznych, przelewy, tagi, limity (część przekroczona), 3 cele w różnych stanach,
jedną transakcję edytowaną i jedną usuniętą logicznie. `python manage.py seed_demo --reset`
czyści bazę i tworzy dane od nowa.

Zmienne środowiskowe (opcjonalne): `DJANGO_SECRET_KEY`, `DJANGO_DEBUG` (domyślnie `true`),
`DJANGO_ALLOWED_HOSTS`, `DJANGO_DB_PATH`, `JWT_ACCESS_MINUTES` (domyślnie 30),
`RECURRING_CATCH_UP_ON_REQUEST` (domyślnie `true`).

## Korzystanie z API

### Uwierzytelnienie

```bash
curl -X POST http://127.0.0.1:8000/api/auth/token/ \
     -H "Content-Type: application/json" \
     -d '{"username": "jan", "password": "Budzet2026!"}'
# → {"access": "eyJ...", "refresh": "eyJ..."}

curl http://127.0.0.1:8000/api/households/ -H "Authorization: Bearer eyJ..."
```

Najprościej w Swagger UI (`/api/docs/`): formularz **Zaloguj się** na górze strony pobiera token i od razu
autoryzuje wszystkie operacje (konto `jan` jest podpowiadane w trybie DEBUG). Przyciski **T1–T8 / Q1–Q7**
rozwijają odpowiednią operację, a przykładowe żądania są zgodne z danymi `seed_demo`, więc
„Try it out → Execute” działa bez wpisywania danych. Alternatywnie: przycisk **Authorize** → wklej token `access`.
Token dostępowy jest ważny 30 minut, odświeżany przez `POST /api/auth/token/refresh/`.

### Konwencje

* **Kwoty w groszach** – pola `*_gr` to liczby całkowite (`12345` = 123,45 zł), tak jak w bazie.
  Odpowiedzi zawierają też pole tekstowe (np. `"amount": "123.45"`).
* **Zasoby gospodarstwa** są zagnieżdżone: `/api/households/{household_id}/accounts/`, `…/transactions/` itd.
  Dostęp ma wyłącznie **aktywny członek** gospodarstwa. Dla pozostałych użytkowników API zwraca 404
  i nie ujawnia, czy gospodarstwo istnieje (WNF.03).
* **Usuwanie jest logiczne** (`is_active = false`). Listy domyślnie pomijają rekordy nieaktywne
  (`?include_inactive=true` / `?include_deleted=true` je pokazuje). Rekordy można przywrócić (`POST …/restore/`).
* **Daty** w formacie `RRRR-MM-DD`, miesiące `RRRR-MM`. Okresy raportów to przedziały półotwarte
  `[date_from, date_to)`.
* **Paginacja** list: `?page=2&page_size=100` (domyślnie 50).
* **Filtrowanie i sortowanie** transakcji: `date_from`, `date_to`, `tx_type`, `account`, `category`, `tag`,
  `created_by`, `recurring_rule`, `min_amount_gr`, `max_amount_gr`, `search` (opis), `ordering` (np. `-amount_gr`).

### Przykład: rejestracja wydatku (T1)

```http
POST /api/households/1/transactions/
Authorization: Bearer …
Content-Type: application/json

{"tx_type": "expense", "amount_gr": 4599, "tx_date": "2026-11-09",
 "category": 1, "account": 2, "description": "Zakupy", "tag_ids": [1]}
```

```json
{
  "transaction": {"id": 198, "tx_type": "expense", "amount_gr": 4599, "amount": "45.99", "...": "..."},
  "balances": [{"account_id": 2, "name": "Konto wspólne", "balance_gr": 2231627}],
  "budget_warning": {"status": "warning", "message": "Wykorzystano 88% limitu kategorii „Jedzenie”",
                     "limit_gr": 120000, "spent_gr": 105509, "usage_pct": 87.92, "...": "..."}
}
```

## Mapowanie transakcji T1–T8 i zapytań Q1–Q7 na API

Prefiks `H` = `/api/households/{household_id}`.

| Id | Operacja | Endpoint | Implementacja |
|----|----------|----------|---------------|
| T1 | Rejestracja wydatku / przychodu | `POST H/transactions/` | `services.add_transaction` |
| T2 | Edycja transakcji | `PATCH H/transactions/{id}/` | `services.update_transaction` |
| T3 | Usunięcie logiczne | `DELETE H/transactions/{id}/` (+ `POST …/restore/`) | `services.delete_transaction` |
| T4 | Przelew między kontami | `POST H/transactions/transfer/` | `services.transfer_between_accounts` |
| T5 | Zaproszenie / akceptacja / usunięcie członka | `POST H/members/`, `POST /api/invitations/{id}/accept/`, `DELETE H/members/{id}/` | `services.invite_member`, `accept_invitation`, `remove_member` |
| T6 | Ustawienie limitu (upsert) | `POST H/limits/`, `PATCH H/limits/{id}/` | `services.set_monthly_limit` |
| T7 | Generowanie transakcji cyklicznych | `POST H/recurring-rules/generate/`, `manage.py generate_recurring` | `services.generate_recurring_transactions` |
| T8 | Wpłata na cel | `POST H/goals/{id}/contributions/` | `services.add_goal_contribution` |
| Q1 | Wydatki wg kategorii | `GET H/reports/expenses-by-category/` | `queries.expenses_by_category` |
| Q2 | Kategorie w strefie ostrzeżenia (HAVING) | `GET H/reports/budget-alerts/?month=` | `queries.budget_alerts` |
| Q3 | Bilans okresu | `GET H/reports/balance/` | `queries.period_balance` |
| Q4 | Wydatki wg osoby (`SUM() OVER ()`) | `GET H/reports/expenses-by-user/` | `queries.expenses_by_user` |
| Q5 | Trend miesięczny (CTE + `LAG`) | `GET H/reports/monthly-trend/` | `queries.monthly_trend` |
| Q6 | Transakcje z tagami → CSV | `GET H/transactions/export/` | `queries.transactions_with_tags` |
| Q7 | Widoki: limity, cele, salda | `GET H/limits/usage/`, `H/goals/progress/`, `H/accounts/balance-check/` | `queries.budget_usage`, `goal_progress`, `balance_check` |
| UC.10 | Raport miesięczny | `GET H/reports/monthly/?month=` | `queries.monthly_report` |

Pozostałe zasoby (CRUD): `H/accounts/`, `H/categories/`, `H/tags/`, `H/recurring-rules/`
(+ `pause`, `resume`), `H/goals/` (+ `cancel`), `/api/households/`, `/api/auth/register/`, `/api/auth/me/`.
Pełna lista 46 ścieżek jest w Swagger UI i w [`docs/openapi.yaml`](docs/openapi.yaml).

## Baza danych

Schemat jest zgodny ze słownikiem danych z Etapu 2 (rozdz. 3.4):

* **13 tabel** o nazwach z dokumentacji (`app_user`, `household`, `user_profile`, `household_member`, `account`,
  `category`, `recurring_rule`, `fin_transaction`, `tag`, `fin_transaction_tag`, `monthly_limit`, `savings_goal`,
  `goal_contribution`). Każda tabela encji ma pola audytowe `created_at`, `updated_at`, `is_active`.
* **Ograniczenia** `NOT NULL`, `UNIQUE` i `CHECK` są nazwane (`ck_…`, `uq_…`) i tworzone przez migrację `0001`.
* **Indeksy** dla raportów: `(account_id, tx_date)`, `(category_id, tx_date)`, `(target_account_id, tx_date)`,
  `(created_by_id, tx_date)`, `(status, next_run_date)`.
* **Wyzwalacze** (`budget/sql/schema_objects.sql`) pilnują niezmienników międzytabelowych:
  `trg_tx_same_household`, `trg_tx_category_type` (wersje `INSERT` i `UPDATE`), `trg_tx_type_immutable`,
  `trg_tx_tag_same_household`, `trg_rule_consistency`, `trg_limit_expense_category`.
* **Widoki**: `v_budget_usage`, `v_goal_progress`, `v_account_balance_check`.
* **Procedury** – SQLite ich nie obsługuje. Ich rolę pełnią funkcje `services.py` wykonywane w jednej transakcji
  (`transaction.atomic` → `BEGIN IMMEDIATE … COMMIT/ROLLBACK`).

Podgląd struktury: `python manage.py dbshell` (wymaga programu `sqlite3`), `python manage.py sqlmigrate budget 0001`
albo dowolny klient SQLite (np. DB Browser for SQLite) otwierający `backend/db.sqlite3`.

## Walidacja i obsługa błędów

Walidacja działa na trzech poziomach:

1. **Serializery** (format danych): typy, wymagane pola, zakresy (`amount_gr > 0`, `warning_pct` 1–100,
   `day_of_month` 1–31), formaty dat i miesięcy, unikalność nazw, obiekty z innego gospodarstwa.
2. **Warstwa serwisowa** (reguły biznesowe): zgodność typu kategorii, konto/kategoria nieaktywne,
   zakaz zmiany typu transakcji, ostatni administrator, wpłata na zrealizowany cel, limity tylko dla wydatków.
3. **Baza danych** (ostatnia linia obrony): `CHECK`, `UNIQUE`, klucze obce, wyzwalacze.

Każdy błąd ma ten sam format JSON (WNF.13):

```json
{
  "error": {
    "code": "validation_error",
    "message": "Kwota musi być większa od zera.",
    "fields": {"amount_gr": ["Kwota musi być większa od zera."], "tx_date": ["To pole jest wymagane."]}
  }
}
```

| Kod HTTP | `error.code` | Kiedy |
|----------|--------------|-------|
| 400 | `validation_error`, `business_rule_violation`, `integrity_error` | błędne dane, naruszona reguła lub ograniczenie bazy |
| 401 | `not_authenticated`, `token_not_valid` | brak lub nieważny token |
| 403 | `permission_denied` | operacja wymaga roli administratora |
| 404 | `not_found` | zasób nie istnieje lub należy do cudzego gospodarstwa |
| 409 | `conflict` | konflikt stanu (np. zaproszenie już istnieje, cel zrealizowany) |
| 500 | `server_error` | nieoczekiwany błąd – transakcja wycofana, dane bez zmian |

## Testy

```bash
cd backend
pytest                       # 80 testów
pytest --cov=budget          # z raportem pokrycia (services.py ≈ 94%, całość ≈ 89%)
```

| Plik | Zakres |
|------|--------|
| `tests/test_database.py` | zgodność migracji z modelami; istnienie tabel, widoków i wyzwalaczy; pola audytowe; `CHECK`/`UNIQUE`; działanie wyzwalaczy na surowym SQL |
| `tests/test_services.py` | T1–T8, spójność sald po każdej operacji, `ROLLBACK`, idempotentność T3/T7, arytmetyka dat (31. dzień, rok przestępny) |
| `tests/test_queries.py` | Q1–Q7 na ręcznie policzonym zbiorze (przelewy i usunięte transakcje pominięte, izolacja gospodarstw) |
| `tests/test_api.py` | uwierzytelnienie, autoryzacja, format błędów, endpointy, filtry, CSV, Swagger |

**Postman / Newman** – [`docs/postman/BudzetDomowy.postman_collection.json`](docs/postman/BudzetDomowy.postman_collection.json)
to scenariusz prezentacji (52 żądania, 61 asercji) przechodzący przez T1–T8 i Q1–Q7.
Identyfikatory zapisuje do zmiennych automatycznie:

```bash
python manage.py seed_demo --reset && python manage.py runserver
# w drugim terminalu:
npx newman run ../docs/postman/BudzetDomowy.postman_collection.json
```

Kolekcję można też zaimportować do Postmana (*Import* → plik) i uruchomić w *Runnerze*.

## Transakcje cykliczne (harmonogram)

T7 uruchamia się na trzy sposoby:

* **codziennie z harmonogramu systemowego**: `python manage.py generate_recurring`
  (cron: `5 0 * * * cd …/backend && .venv/bin/python manage.py generate_recurring`,
  w Windows: Harmonogram zadań). Opcje: `--date RRRR-MM-DD`, `--household ID`;
* **przy starcie aplikacji**: middleware przy pierwszym żądaniu danego dnia nadrabia zaległe terminy;
* **ręcznie przez API**: `POST H/recurring-rules/generate/`.

Generowanie jest idempotentne dzięki `UNIQUE (recurring_rule_id, tx_date)`. Błąd w jednej regule wycofuje
tylko tę regułę, a pozostałe są przetwarzane dalej.

## Kopia zapasowa bazy

Spełnia WNF.12. Kopia spójna także podczas pracy serwera (tryb WAL):

```bash
python -c "import sqlite3; s=sqlite3.connect('db.sqlite3'); d=sqlite3.connect('backup.sqlite3'); s.backup(d); d.close()"
# lub: sqlite3 db.sqlite3 ".backup backup.sqlite3"
```

Odtworzenie: zatrzymać serwer, zastąpić `db.sqlite3` kopią (usunąć pliki `db.sqlite3-wal`/`-shm`), uruchomić serwer.

## Różnice względem projektu z Etapu 2

Drobne modyfikacje wprowadzone podczas implementacji:

* `app_user` rozszerza wbudowany model użytkownika Django. Ma więc dodatkowe kolumny `is_staff`, `is_superuser`,
  `date_joined` oraz tabele łączące uprawnień (`app_user_groups`, `app_user_user_permissions`), potrzebne do panelu
  administracyjnego.
* Dodano wyzwalacze ponad dwa opisane w Etapie 2: zakaz zmiany typu transakcji, tag z gospodarstwa transakcji,
  spójność reguły cyklicznej, limit tylko dla kategorii wydatków.
* Status `exceeded` w `v_budget_usage` oznacza wydatki **powyżej** 100% limitu. Osiągnięcie dokładnie 100% to
  `warning`.
* Zapytanie Q5 używa rekurencyjnego CTE generującego wszystkie miesiące okresu, więc miesiące bez wydatków mają
  wartość 0, a `LAG` porównuje kolejne miesiące kalendarzowe.
* Nadrabianie T7 „przy starcie aplikacji” zrealizowano middlewarem przy pierwszym żądaniu danego dnia, bo Django
  odradza zapytania do bazy w trakcie inicjalizacji aplikacji.
* Dodano operacje pomocnicze: przywracanie usuniętych rekordów, opuszczenie gospodarstwa, zmianę roli członka,
  odrzucenie zaproszenia, anulowanie celu i usunięcie wpłaty z ponownym przeliczeniem statusu celu.
