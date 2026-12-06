"""Arytmetyka dat reguł cyklicznych (dzień miesiąca przycinany do długości miesiąca)."""
import calendar
from datetime import date, timedelta


def clamp_day(year: int, month: int, day: int) -> date:
    return date(year, month, min(day, calendar.monthrange(year, month)[1]))


def add_months(year: int, month: int, n: int):
    idx = year * 12 + (month - 1) + n
    return idx // 12, idx % 12 + 1


def first_run(frequency: str, start: date, day_of_month) -> date:
    """Pierwszy termin reguły nie wcześniejszy niż start_date."""
    if frequency == "weekly":
        return start
    if frequency == "monthly":
        cand = clamp_day(start.year, start.month, day_of_month)
        if cand >= start:
            return cand
        y, m = add_months(start.year, start.month, 1)
        return clamp_day(y, m, day_of_month)
    cand = clamp_day(start.year, start.month, day_of_month)  # yearly
    return cand if cand >= start else clamp_day(start.year + 1, start.month, day_of_month)


def next_run(frequency: str, current: date, day_of_month, start: date) -> date:
    """Termin po `current`; dzień liczony zawsze od day_of_month, nie od poprzedniej daty."""
    if frequency == "weekly":
        return current + timedelta(days=7)
    if frequency == "monthly":
        y, m = add_months(current.year, current.month, 1)
        return clamp_day(y, m, day_of_month)
    return clamp_day(current.year + 1, start.month, day_of_month)


def month_start(d: date) -> date:
    return d.replace(day=1)


def next_month_start(d: date) -> date:
    y, m = add_months(d.year, d.month, 1)
    return date(y, m, 1)
