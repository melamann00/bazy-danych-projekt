from datetime import date
import pytest
from rest_framework.test import APIClient
from budget import services
from budget.models import Category

PASSWORD = "SuperTajne123!"

@pytest.fixture(autouse=True)
def _no_catch_up(settings):
    settings.RECURRING_CATCH_UP_ON_REQUEST = False

@pytest.fixture
def jan(db):
    return services.register_user(username="jan", email="jan@example.com", password=PASSWORD,first_name="Jan", last_name="Nowak")

@pytest.fixture
def kacper(db):
    return services.register_user(username="kacper", email="kacper@example.com", password=PASSWORD)

@pytest.fixture
def obcy(db):
    return services.register_user(username="obcy", email="obcy@example.com", password=PASSWORD)

@pytest.fixture
def home(jan, kacper):
    household = services.create_household(user=jan, name="Dom")
    m = services.invite_member(admin=jan, household_id=household.id, identifier="kacper")
    services.accept_invitation(user=kacper, membership_id=m.id)
    return household

@pytest.fixture
def other_home(obcy):
    return services.create_household(user=obcy, name="Obcy dom")

@pytest.fixture
def bank(home, jan):
    return services.create_account(user=jan, household_id=home.id, name="Bank", account_type="bank",initial_balance_gr=100000)

@pytest.fixture
def cash(home, jan):
    return services.create_account(user=jan, household_id=home.id, name="Portfel", account_type="cash")

@pytest.fixture
def food(home):
    return Category.objects.get(household=home, name="Jedzenie")

@pytest.fixture
def rent(home):
    return Category.objects.get(household=home, name="Mieszkanie")

@pytest.fixture
def salary(home):
    return Category.objects.get(household=home, name="Wynagrodzenie")

@pytest.fixture
def foreign_account(other_home, obcy):
    return services.create_account(user=obcy, household_id=other_home.id, name="Obce", account_type="bank")

@pytest.fixture
def foreign_category(other_home):
    return Category.objects.get(household=other_home, name="Jedzenie")

@pytest.fixture
def api(jan):
    client = APIClient()
    client.force_authenticate(jan)
    return client

@pytest.fixture
def api_kacper(kacper):
    client = APIClient()
    client.force_authenticate(kacper)
    return client

@pytest.fixture
def api_obcy(obcy):
    client = APIClient()
    client.force_authenticate(obcy)
    return client

NOV = date(2026, 11, 1)