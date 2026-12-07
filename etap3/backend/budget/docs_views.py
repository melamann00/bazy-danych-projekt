from django.conf import settings
from drf_spectacular.utils import extend_schema
from drf_spectacular.views import SpectacularRedocView, SpectacularSwaggerView
REPO_URL = "https://github.com/melamann00/bazy-danych-projekt"
OPERATION_MAP = [
    ("T1", "Rejestracja wydatku / przychodu", "transactions", "households_transactions_create"),
    ("T2", "Edycja transakcji", "transactions", "households_transactions_partial_update"),
    ("T3", "Usunięcie logiczne", "transactions", "households_transactions_destroy"),
    ("T4", "Przelew między kontami", "transactions", "households_transactions_transfer_create"),
    ("T5", "Zaproszenie członka", "households", "households_members_create"),
    ("T6", "Limit miesięczny", "limits", "households_limits_create"),
    ("T7", "Transakcje cykliczne", "recurring", "households_recurring_rules_generate_create"),
    ("T8", "Wpłata na cel", "goals", "households_goals_contributions_create"),
    ("Q1", "Wydatki wg kategorii", "reports", "households_reports_expenses_by_category_list"),
    ("Q2", "Alerty limitów (HAVING)", "reports", "households_reports_budget_alerts_list"),
    ("Q3", "Bilans okresu", "reports", "households_reports_balance_retrieve"),
    ("Q4", "Wydatki wg osoby", "reports", "households_reports_expenses_by_user_list"),
    ("Q5", "Trend miesięczny (CTE + LAG)", "reports", "households_reports_monthly_trend_list"),
    ("Q6", "Eksport CSV z tagami", "transactions", "households_transactions_export_retrieve"),
    ("Q7", "Widok: wykorzystanie limitów", "limits", "households_limits_usage_list"),
    ("Q7", "Widok: postęp celów", "goals", "households_goals_progress_list"),
    ("Q7", "Widok: kontrola sald", "accounts", "households_accounts_balance_check_list"),
    ("UC.10", "Raport miesięczny", "reports", "households_reports_monthly_retrieve"),
]

class BudgetSwaggerView(SpectacularSwaggerView):
    template_name = "budget/swagger.html"
    @extend_schema(exclude=True)
    def get(self, request, *args, **kwargs):
        response = super().get(request, *args, **kwargs)
        response.data.update({
            "title": "Budżet domowy – dokumentacja API",
            "operation_map": OPERATION_MAP,
            "repo_url": REPO_URL,
            "demo_login": {"username": "jan", "password": "Budzet2026!"} if settings.DEBUG else None,
        })
        return response

class BudgetRedocView(SpectacularRedocView):
    template_name = "budget/redoc.html"
