from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from . import models

admin.site.register(models.AppUser, UserAdmin)
for m in (models.UserProfile, models.Household, models.HouseholdMember, models.Account, models.Category,
          models.Tag, models.Transaction, models.RecurringRule, models.MonthlyLimit, models.SavingsGoal,
          models.GoalContribution):
    admin.site.register(m)
