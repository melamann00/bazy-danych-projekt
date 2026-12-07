from django.urls import include, path
from rest_framework.routers import DefaultRouter, SimpleRouter
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView
from . import views


router = DefaultRouter()
router.register("households", views.HouseholdViewSet, basename="household")
router.register("invitations", views.InvitationViewSet, basename="invitation")
household_router = SimpleRouter()
household_router.register("members", views.MemberViewSet, basename="member")
household_router.register("accounts", views.AccountViewSet, basename="account")
household_router.register("categories", views.CategoryViewSet, basename="category")
household_router.register("tags", views.TagViewSet, basename="tag")
household_router.register("transactions", views.TransactionViewSet, basename="transaction")
household_router.register("limits", views.MonthlyLimitViewSet, basename="limit")
household_router.register("recurring-rules", views.RecurringRuleViewSet, basename="recurring-rule")
household_router.register("goals", views.SavingsGoalViewSet, basename="goal")

reports = [
    path("expenses-by-category/", views.ExpensesByCategoryView.as_view(), name="report-expenses-by-category"),
    path("budget-alerts/", views.BudgetAlertsView.as_view(), name="report-budget-alerts"),
    path("balance/", views.BalanceReportView.as_view(), name="report-balance"),
    path("expenses-by-user/", views.ExpensesByUserView.as_view(), name="report-expenses-by-user"),
    path("monthly-trend/", views.MonthlyTrendView.as_view(), name="report-monthly-trend"),
    path("monthly/", views.MonthlyReportView.as_view(), name="report-monthly"),
]

urlpatterns = [
    path("auth/register/", views.RegisterView.as_view(), name="register"),
    path("auth/token/", TokenObtainPairView.as_view(), name="token"),
    path("auth/token/refresh/", TokenRefreshView.as_view(), name="token-refresh"),
    path("auth/me/", views.MeView.as_view(), name="me"),
    path("households/<int:household_id>/", include(household_router.urls)),
    path("households/<int:household_id>/reports/", include(reports)),
    path("", include(router.urls)),
]
