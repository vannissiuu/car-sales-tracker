"""Aggregate the market overview from canonical model-level sales rows."""

from __future__ import annotations

from collections import Counter, defaultdict


# Keep this list in the same order and vocabulary as the filter-analysis
# payload in ``build.py``.  Older snapshots may still contain the two raw
# sedan subcategories; they are already normalized to the canonical 轿车
# bucket by the sync pipeline, but accepting them here makes the overview
# defensive when it is built from such a snapshot.
_BODY_TYPES = ("SUV", "轿车", "MPV", "其他", "运动汽车")
_LEGACY_BODY_TYPES = {"两厢车", "三厢车"}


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


def _canonical_body_type(value):
    if value in _BODY_TYPES:
        return value
    if value in _LEGACY_BODY_TYPES:
        return "轿车"
    # The production normalizer uses 「其他」 for a missing/unmatched body
    # classification.  Do the same here instead of leaking an ad-hoc bucket
    # into the overview payload.
    return "其他"


def _sorted_deltas(current, previous, labels):
    """Return ``[{name, delta}]`` ordered by impact, with deterministic ties."""
    rows = [
        {"name": name, "delta": int(current.get(name, 0) - previous.get(name, 0))}
        for name in labels
    ]
    return sorted(rows, key=lambda item: (-abs(item["delta"]), item["name"]))


def _drivers(current_energy, previous_energy, current_body, previous_body):
    """Explain the latest month's YoY total change by energy and body type."""
    if (
        current_energy is None
        or previous_energy is None
        or current_body is None
        or previous_body is None
    ):
        return None
    energy = _sorted_deltas(current_energy, previous_energy, ("ev", "fuel"))
    for row in energy:
        row["name"] = "新能源" if row["name"] == "ev" else "燃油"
    return {
        "total": int(current_energy.total() - previous_energy.total()),
        "energy": energy,
        "body": _sorted_deltas(current_body, previous_body, _BODY_TYPES),
    }


def _top_brands(brands):
    if brands is None:
        return []
    return sorted(
        ((name, sales) for name, sales in brands.items() if sales > 0),
        key=lambda item: (-item[1], item[0]),
    )[:5]


def _cr5(brands, top):
    return _share(sum(sales for _, sales in top), brands.total()) if brands is not None else None


def _brand_yoy(sales, prior_brands, name):
    """Return YoY only when this brand exists in both comparable periods."""
    if (
        sales is None
        or sales <= 0
        or prior_brands is None
        or name not in prior_brands
        or prior_brands[name] <= 0
    ):
        return None
    return _change(sales, prior_brands[name])


def _share_movers(current, previous):
    """Return top share gainers/losers for two complete YTD periods.

    A brand absent from one period has a zero share for the *share delta*,
    because the period's total share is genuinely zero.  Its sales YoY is
    deliberately null: an absent row is not silently treated as a zero-sales
    observation for the rate calculation.
    """
    if current is None or previous is None:
        return [], []
    current_total = current.total()
    previous_total = previous.total()
    if not current_total or not previous_total:
        return [], []

    names = {
        name for name, sales in current.items() if sales > 0
    } | {
        name for name, sales in previous.items() if sales > 0
    }
    movers = []
    for name in names:
        sales = current.get(name, 0)
        prior_sales = previous.get(name, 0)
        delta = _share(sales, current_total) - _share(prior_sales, previous_total)
        movers.append({
            "name": name,
            "delta": delta,
            "yoy": _brand_yoy(sales, previous, name)
            if name in current and name in previous
            else None,
        })
    share_up = sorted(
        (row for row in movers if row["delta"] > 0),
        key=lambda row: (-row["delta"], row["name"]),
    )[:3]
    share_down = sorted(
        (row for row in movers if row["delta"] < 0),
        key=lambda row: (row["delta"], row["name"]),
    )[:3]
    return share_up, share_down


def build_market_overview(rows):
    """Return the latest month and comparable year-to-date market metrics.

    Missing months remain null in the trend. A cumulative period requires
    every month from January through the latest reported month.
    """
    monthly_energy = defaultdict(Counter)
    monthly_body = defaultdict(Counter)
    monthly_brands = defaultdict(Counter)
    for row in rows:
        period = int(row["year"]), int(row["month"])
        sales = int(row["sales"])
        # Same two-category convention as the existing filter analysis.
        energy = "fuel" if row["energy_type"] == "燃油" else "ev"
        monthly_energy[period][energy] += sales
        monthly_body[period][_canonical_body_type(row.get("body_type"))] += sales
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
    current_body_month = monthly_body[year, month]
    prior_body_month = monthly_body.get((previous_year, month))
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
    share_up, share_down = _share_movers(current_brands, previous_brands)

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
        "drivers": _drivers(
            current_month,
            prior_month,
            current_body_month,
            prior_body_month,
        ),
        "brands": {
            "comparable": comparable,
            "growing": growing,
            "cr5": _cr5(current_brands, current_top),
            "priorCr5": _cr5(previous_brands, previous_top),
            "shareUp": share_up,
            "shareDown": share_down,
            "top": [
                {
                    "name": name,
                    "sales": sales,
                    "yoy": _brand_yoy(sales, previous_brands, name),
                }
                for name, sales in current_top
            ],
        },
    }
