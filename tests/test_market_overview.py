#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Focused tests for the market-overview aggregation."""

from pathlib import Path
import csv
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from market_overview import build_market_overview


def row(year, month, brand, sales, energy="燃油"):
    return {
        "year": year,
        "month": month,
        "manufacturer": f"{brand}厂商",
        "brand": brand,
        "model": f"{brand}车型",
        "body_type": "SUV",
        "energy_type": energy,
        "sales": sales,
    }


def test_real_csv_headline_values():
    data = Path(__file__).resolve().parents[1] / "data" / "sales.csv"
    with data.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    result = build_market_overview(rows)
    latest = max((int(row["year"]), int(row["month"])) for row in rows)
    assert (result["year"], result["month"]) == latest
    month_sales = sum(
        int(row["sales"]) for row in rows
        if (int(row["year"]), int(row["month"])) == latest
    )
    assert result["monthTotal"]["sales"] == month_sales
    assert sum(result["energy"]["month"][key]["sales"] for key in ("ev", "fuel")) == month_sales


def test_incomplete_ytd_never_compares_unequal_periods():
    result = build_market_overview([
        row(2024, 1, "甲", 10),
        row(2024, 3, "甲", 20),
        row(2025, 1, "甲", 30),
        row(2025, 3, "甲", 40),
    ])
    assert result["monthTotal"]["yoy"] == 100
    assert result["ytdTotal"] == {"sales": None, "yoy": None}
    assert result["energy"]["ytd"]["share"] is None
    assert result["brands"]["comparable"] is None and result["brands"]["top"] == []

    result = build_market_overview([
        row(2024, 3, "甲", 20),
        row(2025, 1, "甲", 30),
        row(2025, 2, "甲", 40),
        row(2025, 3, "甲", 50),
    ])
    assert result["ytdTotal"] == {"sales": 120, "yoy": None}
    assert result["energy"]["ytd"]["shareDelta"] is None
    assert result["brands"]["priorCr5"] is None
    assert result["brands"]["top"] == [{"name": "甲", "sales": 120}]


def test_month_yoy_mom_and_ytd_missing_comparator():
    rows = [
        row(2024, 12, "甲", 10),
        row(2025, 1, "甲", 20, "新能源"),
        row(2025, 2, "甲", 30),
    ]
    result = build_market_overview(rows)

    assert result["year"] == 2025 and result["month"] == 2
    assert result["monthTotal"] == {"sales": 30, "yoy": None, "mom": 50.0}
    assert result["ytdTotal"] == {"sales": 50, "yoy": None}
    assert result["trend"] == {
        "months": [1, 2],
        "current": [20, 30],
        "previous": [None, None],
    }


def test_january_mom_uses_prior_december_and_energy_pp():
    rows = [
        row(2024, 12, "甲", 100, "新能源"),
        row(2025, 1, "甲", 50, "燃油"),
        row(2025, 1, "乙", 50, "新能源"),
        row(2024, 1, "甲", 80, "燃油"),
        row(2024, 1, "乙", 20, "新能源"),
    ]
    result = build_market_overview(rows)

    assert result["monthTotal"]["sales"] == 100
    assert result["monthTotal"]["yoy"] == 0.0
    assert result["monthTotal"]["mom"] == 0.0
    month_energy = result["energy"]["month"]
    assert month_energy["share"] == 50.0
    assert month_energy["shareDelta"] == 30.0
    assert month_energy["ev"]["yoy"] == 150.0
    assert month_energy["fuel"]["yoy"] == -37.5


def test_brand_ties_sort_by_name_and_only_positive_pairs_compare():
    rows = [
        row(2024, 1, "乙", 10),
        row(2024, 1, "甲", 10),
        row(2024, 1, "丙", 0),
        row(2025, 1, "乙", 10),
        row(2025, 1, "甲", 10),
        row(2025, 1, "丁", 20),
    ]
    result = build_market_overview(rows)

    assert result["brands"]["top"] == [
        {"name": "丁", "sales": 20},
        {"name": "乙", "sales": 10},
        {"name": "甲", "sales": 10},
    ]
    assert result["brands"]["comparable"] == 2
    assert result["brands"]["growing"] == 0


def test_empty_rows_return_none_and_unknown_energy_follows_build_rule():
    assert build_market_overview([]) is None
    result = build_market_overview([row(2025, 1, "甲", 10, "插混")])
    assert result["energy"]["month"]["ev"]["sales"] == 10
    assert result["energy"]["month"]["fuel"]["sales"] == 0


if __name__ == "__main__":
    tests = [
        test_real_csv_headline_values,
        test_incomplete_ytd_never_compares_unequal_periods,
        test_month_yoy_mom_and_ytd_missing_comparator,
        test_january_mom_uses_prior_december_and_energy_pp,
        test_brand_ties_sort_by_name_and_only_positive_pairs_compare,
        test_empty_rows_return_none_and_unknown_energy_follows_build_rule,
    ]
    for test in tests:
        test()
        print(f"PASS {test.__name__}")
