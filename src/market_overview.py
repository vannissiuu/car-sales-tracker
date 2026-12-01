"""Aggregate the market overview from canonical model-level sales rows."""

from __future__ import annotations

from collections import Counter, defaultdict


def _change(current, previous):
    if current is None or not previous:
        return None
    return (current / previous - 1) * 100


def _share(value, total):
    return value / total * 100 if total else None


def _energy_snapshot(current, previous):
    now_share = _share(current["ev"], current.total()) if current is not None else None
    then_share = _share(previous["ev"], previous.total()) if previous is not None else None
    result = {
        "share": now_share,
        "shareDelta": now_share - then_share if now_share is not None and then_share is not None else None,
    }
    for key in ("ev", "fuel"):
        sales = current[key] if current is not None else None
        prior_sales = previous[key] if previous is not None else None
        result[key] = {"sales": sales, "yoy": _change(sales, prior_sales)}
    return result


def _cumulative(monthly, year, months):
    if any((year, month) not in monthly for month in months):
        return None
    totals = Counter()
    for month in months:
        totals.update(monthly[year, month])
    return totals


def _top_brands(brands):
    if brands is None:
        return []
    return sorted(
        ((name, sales) for name, sales in brands.items() if sales > 0),
        key=lambda item: (-item[1], item[0]),
    )[:5]


def _cr5(brands, top):
    return _share(sum(sales for _, sales in top), brands.total()) if brands is not None else None


def build_market_overview(rows):
    """Return the latest month and comparable year-to-date market metrics.

    Missing months remain null in the trend. A cumulative period requires
    every month from January through the latest reported month.
    """
    monthly_energy = defaultdict(Counter)
    monthly_brands = defaultdict(Counter)
    for row in rows:
        period = int(row["year"]), int(row["month"])
        sales = int(row["sales"])
        # Same two-category convention as the existing filter analysis.
        energy = "fuel" if row["energy_type"] == "燃油" else "ev"
        monthly_energy[period][energy] += sales
        monthly_brands[period][row["brand"]] += sales

    if not monthly_energy:
        return None

    year, month = max(monthly_energy)
    previous_year = year - 1
    previous_month = (year, month - 1) if month > 1 else (previous_year, 12)
    months = list(range(1, month + 1))
    month_totals = {period: counts.total() for period, counts in monthly_energy.items()}

    current_month = monthly_energy[year, month]
    prior_month = monthly_energy.get((previous_year, month))
    current_ytd = _cumulative(monthly_energy, year, months)
    previous_ytd = _cumulative(monthly_energy, previous_year, months)
    current_ytd_sales = current_ytd.total() if current_ytd is not None else None
    previous_ytd_sales = previous_ytd.total() if previous_ytd is not None else None
    current_brands = _cumulative(monthly_brands, year, months)
    previous_brands = _cumulative(monthly_brands, previous_year, months)
    current_top = _top_brands(current_brands)
    previous_top = _top_brands(previous_brands)
    comparable = growing = None
    if current_brands is not None and previous_brands is not None:
        both = [
            name for name in current_brands.keys() & previous_brands.keys()
            if current_brands[name] > 0 and previous_brands[name] > 0
        ]
        comparable = len(both)
        growing = sum(current_brands[name] > previous_brands[name] for name in both)

    return {
        "year": year,
        "month": month,
        "monthTotal": {
            "sales": current_month.total(),
            "yoy": _change(current_month.total(), month_totals.get((previous_year, month))),
            "mom": _change(current_month.total(), month_totals.get(previous_month)),
        },
        "ytdTotal": {"sales": current_ytd_sales, "yoy": _change(current_ytd_sales, previous_ytd_sales)},
        "trend": {
            "months": months,
            "current": [month_totals.get((year, i)) for i in months],
            "previous": [month_totals.get((previous_year, i)) for i in months],
        },
        "energy": {
            "month": _energy_snapshot(current_month, prior_month),
            "ytd": _energy_snapshot(current_ytd, previous_ytd),
        },
        "brands": {
            "comparable": comparable,
            "growing": growing,
            "cr5": _cr5(current_brands, current_top),
            "priorCr5": _cr5(previous_brands, previous_top),
            "top": [{"name": name, "sales": sales} for name, sales in current_top],
        },
    }
