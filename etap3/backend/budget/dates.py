import calendar
from datetime import date, timedelta

def first_of_month(d: date) -> date:
    return d.replace(day=1)
    
def add_months(d: date, months: int) -> date:
    index = d.year * 12 + (d.month - 1) + months
    return date(index // 12, index % 12 + 1, 1)

def clamped(year: int, month: int, day: int) -> date:
    return date(year, month, min(day, calendar.monthrange(year, month)[1]))

def month_range(month: date) -> tuple[date, date]:
    start = first_of_month(month)
    return start, add_months(start, 1)

def occurrence_on_or_after(*, frequency: str, start_date: date, day_of_month: int | None, d: date) -> date:
    d = max(d, start_date)
    if frequency == "weekly":
        weeks, rest = divmod((d - start_date).days, 7)
        return start_date + timedelta(weeks=weeks + (1 if rest else 0))
    if frequency == "monthly":
        candidate = clamped(d.year, d.month, day_of_month)
        if candidate < d:
            nxt = add_months(d, 1)
            candidate = clamped(nxt.year, nxt.month, day_of_month)
        return candidate
    if frequency == "yearly":
        month = start_date.month
        candidate = clamped(d.year, month, day_of_month)
        if candidate < d:
            candidate = clamped(d.year + 1, month, day_of_month)
        return candidate
    raise ValueError(f"Nieznana częstotliwość: {frequency}")

def next_occurrence(*, frequency: str, start_date: date, day_of_month: int | None, after: date) -> date:
    return occurrence_on_or_after(
        frequency=frequency, start_date=start_date, day_of_month=day_of_month, d=after + timedelta(days=1)
    )
