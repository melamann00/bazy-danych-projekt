import pytest
from datetime import date

from budget import services as svc
from budget.models import Account, AppUser, Category, Tag, UserProfile


@pytest.fixture(autouse=True)
def _no_catchup(settings):
    settings.RECURRING_CATCHUP = False


def make_user(name):
    u = AppUser.objects.create_user(username=name, email=f"{name}@example.com", password="Budzet2026!")
    UserProfile.objects.create(user=u, display_name=name.title())
    return u


@pytest.fixture
def world(db):
    jan, kacper, obcy = make_user("jan"), make_user("kacper"), make_user("obcy")
    h = svc.create_household(user=jan, name="Dom")
    svc.accept_invitation(user=kacper, member=svc.invite_member(user=jan, household_id=h.id, identifier="kacper"))
    other = svc.create_household(user=obcy, name="Obce")
    a1 = Account.objects.create(household=h, name="Wspólne", initial_balance_gr=100000, balance_gr=100000)
    a2 = Account.objects.create(household=h, name="Oszczędności")
    food = Category.objects.create(household=h, name="Jedzenie", category_type="expense")
    pay = Category.objects.create(household=h, name="Pensja", category_type="income")
    alien_cat = Category.objects.create(household=other, name="Obca", category_type="expense")
    tag = Tag.objects.create(household=h, name="wspólne")
    return dict(jan=jan, kacper=kacper, obcy=obcy, h=h, other=other, a1=a1, a2=a2, food=food, pay=pay,
                alien_cat=alien_cat, tag=tag)
