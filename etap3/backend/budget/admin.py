from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from . import models

@admin.register(models.User)
class UserAdmin(BaseUserAdmin):
    list_display = ["username", "email", "first_name", "last_name", "is_active", "is_staff"]

class MemberInline(admin.TabularInline):
    model = models.HouseholdMember
    fk_name = "household"
    extra = 0

@admin.register(models.Household)
class HouseholdAdmin(admin.ModelAdmin):
    list_display = ["id", "name", "currency_code", "is_active", "created_at"]
    inlines = [MemberInline]

@admin.register(models.Account)
class AccountAdmin(admin.ModelAdmin):
    list_display = ["id", "name", "household", "account_type", "balance_gr", "is_active"]
    list_filter = ["household", "account_type", "is_active"]
    readonly_fields = ["balance_gr"]

@admin.register(models.Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ["id", "name", "category_type", "household", "is_active"]
    list_filter = ["household", "category_type", "is_active"]

@admin.register(models.Transaction)
class TransactionAdmin(admin.ModelAdmin):
    list_display = ["id", "tx_date", "tx_type", "amount_gr", "account", "target_account", "category", "created_by", "is_active"]
    list_filter = ["tx_type", "is_active", "account__household"]
    date_hierarchy = "tx_date"
    def has_change_permission(self, request, obj=None):
        return False
    def has_add_permission(self, request):
        return False
    def has_delete_permission(self, request, obj=None):
        return False

for model in [models.UserProfile, models.HouseholdMember, models.Tag, models.MonthlyLimit,models.RecurringRule, models.SavingsGoal, models.GoalContribution]:
    admin.site.register(model)
