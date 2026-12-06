"""Generuje docs/postman/BudzetDomowy.postman_collection.json (scenariusz T1-T8, Q1-Q7 + przypadki negatywne).
Uruchom: python scripts/make_postman.py  |  Przebieg: npx newman run docs/postman/BudzetDomowy.postman_collection.json"""
import json, pathlib

H = "{{base}}/api/households/{{hid}}"
def js(*lines): return {"listen": "test", "script": {"type": "text/javascript", "exec": list(lines)}}
def status(code): return f"pm.test('status {code}', () => pm.response.to.have.status({code}));"
def setvar(name, expr): return f"pm.collectionVariables.set('{name}', {expr});"

def req(name, method, url, body=None, tests=(), auth=True, token="token"):
    r = {"method": method, "header": [{"key": "Content-Type", "value": "application/json"}],
         "url": {"raw": url}}
    if auth: r["auth"] = {"type": "bearer", "bearer": [{"key": "token", "value": "{{%s}}" % token}]}
    else: r["auth"] = {"type": "noauth"}
    if body is not None: r["body"] = {"mode": "raw", "raw": json.dumps(body, ensure_ascii=False, indent=1)}
    return {"name": name, "request": r, "event": [js(*tests)] if tests else []}

def folder(name, items): return {"name": name, "item": items}
tx = lambda amt, **k: {"tx_type": "expense", "amount_gr": amt, "tx_date": "2026-11-09", "account": "{{acc1}}", "category": "{{catFood}}", **k}

items = [
 folder("0 Auth", [
  req("Rejestracja jan", "POST", "{{base}}/api/auth/register/", {"username": "pm_jan_{{run}}", "email": "pm_jan_{{run}}@example.com", "password": "Haslo321"}, [status(201)], auth=False),
  req("Rejestracja kacper", "POST", "{{base}}/api/auth/register/", {"username": "pm_kacper_{{run}}", "email": "pm_kacper_{{run}}@example.com", "password": "Haslo123"}, [status(201)], auth=False),
  req("Słabe hasło -> 400", "POST", "{{base}}/api/auth/register/", {"username": "x", "email": "x@example.com", "password": "123"}, [status(400), "pm.test('format błędu', () => pm.expect(pm.response.json().error.code).to.eql('validation_error'));"], auth=False),
  req("Logowanie jan", "POST", "{{base}}/api/auth/token/", {"username": "pm_jan_{{run}}", "password": "Silne-Haslo-2026"}, [status(200), setvar("token", "pm.response.json().access")], auth=False),
  req("Logowanie kacper", "POST", "{{base}}/api/auth/token/", {"username": "pm_kacper_{{run}}", "password": "Silne-Haslo-2026"}, [status(200), setvar("token2", "pm.response.json().access")], auth=False),
  req("Brak tokenu -> 401", "GET", "{{base}}/api/households/", tests=[status(401)], auth=False),
 ]),
 folder("Przygotowanie", [
  req("Gospodarstwo", "POST", "{{base}}/api/households/", {"name": "Dom Postman"}, [status(201), setvar("hid", "pm.response.json().id")]),
  req("Konto 1", "POST", H + "/accounts/", {"name": "Wspólne", "initial_balance_gr": 100000}, [status(201), setvar("acc1", "pm.response.json().id")]),
  req("Konto 2", "POST", H + "/accounts/", {"name": "Oszczędności"}, [status(201), setvar("acc2", "pm.response.json().id")]),
  req("Kategoria wydatków", "POST", H + "/categories/", {"name": "Jedzenie", "category_type": "expense"}, [status(201), setvar("catFood", "pm.response.json().id")]),
  req("Kategoria przychodów", "POST", H + "/categories/", {"name": "Pensja", "category_type": "income"}, [status(201), setvar("catPay", "pm.response.json().id")]),
  req("Duplikat nazwy (inna wielkość liter) -> 400", "POST", H + "/categories/", {"name": "JEDZENIE", "category_type": "expense"}, [status(400)]),
  req("Tag", "POST", H + "/tags/", {"name": "wspólne"}, [status(201), setvar("tag1", "pm.response.json().id")]),
 ]),
 folder("T6 Limity", [
  req("T6 limit (upsert)", "POST", H + "/limits/", {"category": "{{catFood}}", "month": "2026-11-01", "limit_gr": 100000, "warning_pct": 80}, [status(201)]),
  req("T6 ten sam limit -> 200 (upsert)", "POST", H + "/limits/", {"category": "{{catFood}}", "month": "2026-11-01", "limit_gr": 100000, "warning_pct": 80}, [status(200)]),
  req("Limit dla przychodów -> 400", "POST", H + "/limits/", {"category": "{{catPay}}", "month": "2026-11-01", "limit_gr": 1000}, [status(400)]),
  req("Miesiąc nie jest 1. dniem -> 400", "POST", H + "/limits/", {"category": "{{catFood}}", "month": "2026-11-15", "limit_gr": 1000}, [status(400)]),
 ]),
 folder("T1-T4 Transakcje", [
  req("T1 wydatek", "POST", H + "/transactions/", tx(50000, tag_ids=["{{tag1}}"]), [status(201), setvar("tx1", "pm.response.json().transaction.id"), "pm.test('saldo 500,00', () => pm.expect(pm.response.json().balances[0].balance_gr).to.eql(50000));"]),
  req("T1 wydatek z ostrzeżeniem o limicie", "POST", H + "/transactions/", tx(35000), [status(201), setvar("tx2", "pm.response.json().transaction.id"), "pm.test('ostrzeżenie', () => pm.expect(pm.response.json().budget_warning.status).to.eql('warning'));"]),
  req("T1 przychód", "POST", H + "/transactions/", {"tx_type": "income", "amount_gr": 300000, "tx_date": "2026-11-01", "account": "{{acc1}}", "category": "{{catPay}}"}, [status(201)]),
  req("T1 kwota ≤ 0 -> 400", "POST", H + "/transactions/", tx(-5), [status(400)]),
  req("T1 zła data -> 400", "POST", H + "/transactions/", tx(5, tx_date="2026-13-01"), [status(400)]),
  req("T1 kategoria niezgodna z typem -> 400", "POST", H + "/transactions/", tx(5, category="{{catPay}}"), [status(400)]),
  req("T2 edycja kwoty", "PATCH", H + "/transactions/{{tx1}}/", {"amount_gr": 40000}, [status(200)]),
  req("T2 zmiana typu -> 400", "PATCH", H + "/transactions/{{tx1}}/", {"tx_type": "income"}, [status(400)]),
  req("T4 przelew", "POST", H + "/transactions/transfer/", {"account": "{{acc1}}", "target_account": "{{acc2}}", "amount_gr": 20000, "tx_date": "2026-11-09"}, [status(201), "pm.test('2 salda', () => pm.expect(pm.response.json().balances.length).to.eql(2));"]),
  req("T4 przelew na to samo konto -> 400", "POST", H + "/transactions/transfer/", {"account": "{{acc1}}", "target_account": "{{acc1}}", "amount_gr": 1, "tx_date": "2026-11-09"}, [status(400)]),
  req("T3 usunięcie", "DELETE", H + "/transactions/{{tx2}}/", tests=[status(200)]),
  req("T3 usunięcie ponowne (idempotentne)", "DELETE", H + "/transactions/{{tx2}}/", tests=[status(200)]),
  req("T2 edycja usuniętej -> 409", "PATCH", H + "/transactions/{{tx2}}/", {"amount_gr": 1}, [status(409)]),
  req("Lista z filtrem", "GET", H + "/transactions/?tx_type=expense&ordering=-amount_gr", tests=[status(200)]),
 ]),
 folder("T5 Członkowie", [
  req("Zaproszenie kacper", "POST", H + "/members/", {"identifier": "pm_kacper_{{run}}"}, [status(201), setvar("mid", "pm.response.json().id")]),
  req("Duplikat zaproszenia -> 409", "POST", H + "/members/", {"identifier": "pm_kacper_{{run}}"}, [status(409)]),
  req("Obcy przed akceptacją -> 404", "GET", H + "/accounts/", tests=[status(404)], token="token2"),
  req("Kacper akceptuje", "POST", "{{base}}/api/invitations/{{mid}}/accept/", tests=[status(200)], token="token2"),
  req("Kacper widzi konta", "GET", H + "/accounts/", tests=[status(200)], token="token2"),
  req("Nie-admin zaprasza -> 403", "POST", H + "/members/", {"identifier": "pm_jan_{{run}}"}, [status(403)], token="token2"),
 ]),
 folder("T7 Reguły cykliczne", [
  req("Reguła miesięczna dzień 31", "POST", H + "/recurring-rules/", {"account": "{{acc1}}", "category": "{{catFood}}", "tx_type": "expense", "amount_gr": 1000, "frequency": "monthly", "day_of_month": 31, "start_date": "2026-01-31"}, [status(201)]),
  req("Reguła miesięczna bez dnia -> 400", "POST", H + "/recurring-rules/", {"account": "{{acc1}}", "category": "{{catFood}}", "tx_type": "expense", "amount_gr": 1000, "frequency": "monthly", "start_date": "2026-01-31"}, [status(400)]),
  req("T7 generuj", "POST", H + "/recurring-rules/generate/", tests=[status(200), "pm.test('utworzono', () => pm.expect(pm.response.json().created).to.be.above(0));"]),
  req("T7 generuj ponownie (idempotentnie)", "POST", H + "/recurring-rules/generate/", tests=[status(200), "pm.test('0 nowych', () => pm.expect(pm.response.json().created).to.eql(0));"]),
 ]),
 folder("T8 Cele", [
  req("Cel", "POST", H + "/goals/", {"name": "Rower", "target_gr": 10000}, [status(201), setvar("gid", "pm.response.json().id")]),
  req("T8 wpłata częściowa", "POST", H + "/goals/{{gid}}/contributions/", {"amount_gr": 6000, "contributed_on": "2026-11-09"}, [status(201)]),
  req("T8 wpłata domykająca", "POST", H + "/goals/{{gid}}/contributions/", {"amount_gr": 4000, "contributed_on": "2026-11-09"}, [status(201), "pm.test('achieved', () => pm.expect(pm.response.json().goal.status).to.eql('achieved'));"]),
  req("T8 wpłata na zrealizowany -> 409", "POST", H + "/goals/{{gid}}/contributions/", {"amount_gr": 1, "contributed_on": "2026-11-09"}, [status(409)]),
 ]),
 folder("Q1-Q7 Raporty", [
  req("Q1 wydatki wg kategorii", "GET", H + "/reports/expenses-by-category/?date_from=2026-11-01&date_to=2026-11-30", tests=[status(200)]),
  req("Q2 alerty limitów", "GET", H + "/reports/budget-alerts/?month=2026-11", tests=[status(200)]),
  req("Q3 bilans", "GET", H + "/reports/balance/?date_from=2026-11-01&date_to=2026-11-30", tests=[status(200)]),
  req("Q3 odwrócony okres -> 400", "GET", H + "/reports/balance/?date_from=2026-12-01&date_to=2026-11-01", tests=[status(400)]),
  req("Q4 wydatki wg osoby", "GET", H + "/reports/expenses-by-user/?date_from=2026-11-01&date_to=2026-11-30", tests=[status(200)]),
  req("Q5 trend miesięczny", "GET", H + "/reports/monthly-trend/?month_from=2026-09&month_to=2026-11", tests=[status(200)]),
  req("Q6 eksport CSV", "GET", H + "/transactions/export/?date_from=2026-11-01&date_to=2026-11-30", tests=[status(200)]),
  req("Q7 wykorzystanie limitów", "GET", H + "/limits/usage/?month=2026-11", tests=[status(200)]),
  req("Q7 postęp celów", "GET", H + "/goals/progress/", tests=[status(200)]),
  req("Q7 kontrola sald", "GET", H + "/accounts/balance-check/", tests=[status(200), "pm.test('salda spójne', () => pm.response.json().forEach(r => pm.expect(r.is_consistent).to.eql(1)));"]),
  req("UC.10 raport miesięczny", "GET", H + "/reports/monthly/?month=2026-11", tests=[status(200)]),
 ]),
]
n = sum(len(f["item"]) for f in items)
col = {"info": {"name": "Budżet domowy – scenariusz Etapu 3", "schema": "https://schema.getpostman.com/json/collection/v2.1.0/collection.json"},
       "variable": [{"key": "base", "value": "http://127.0.0.1:8000"}, {"key": "run", "value": "1"}],
       "event": [{"listen": "prerequest", "script": {"type": "text/javascript", "exec": ["if (!pm.collectionVariables.get('runset')) { pm.collectionVariables.set('run', Date.now()); pm.collectionVariables.set('runset', '1'); }"]}}],
       "item": items}
out = pathlib.Path(__file__).resolve().parent.parent / "docs/postman/BudzetDomowy.postman_collection.json"
out.parent.mkdir(parents=True, exist_ok=True)
out.write_text(json.dumps(col, ensure_ascii=False, indent=1), encoding="utf-8")
print(f"zapisano {out} ({n} żądań)")
