#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Focused tests for the market-overview aggregation."""

from pathlib import Path
import csv
import json
import re
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from market_overview import build_market_overview


def row(year, month, brand, sales, energy="燃油", body_type="SUV"):
    return {
        "year": year,
        "month": month,
        "manufacturer": f"{brand}厂商",
        "brand": brand,
        "model": f"{brand}车型",
        "body_type": body_type,
        "energy_type": energy,
        "sales": sales,
    }


def overview_fixture(include_november):
    """Use an available prior November and add only the latest November."""
    rows = []
    for year, recurring, november in (
        (2024, (100, 80, 10), (90, 90, 10)),
        (2025, (120, 130, 20), (300, 100, 20)),
    ):
        last_month = 11 if year == 2024 or include_november else 10
        for month in range(1, last_month + 1):
            values = november if month == 11 else recurring
            for brand, sales, energy in zip("甲乙丙", values, ("燃油", "新能源", "燃油")):
                rows.append(row(year, month, brand, sales, energy))
    return rows


def extract_embedded_json(html, variable):
    match = re.search(rf"^var {variable} = (.+);$", html, re.MULTILINE)
    assert match, f"missing embedded {variable}"
    return json.loads(match.group(1))


def run_build_fixture(build_module, rows, temp_dir):
    csv_path = Path(temp_dir) / "sales.csv"
    csv_fields = [
        "year", "month", "manufacturer", "brand", "model", "body_type",
        "energy_type", "sales",
    ]
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=csv_fields)
        writer.writeheader()
        writer.writerows(rows)

    output_path = Path(temp_dir) / "docs" / "index.html"
    with patch.multiple(
        build_module,
        CSV_PATH=str(csv_path),
        NEWS_PATH=str(Path(temp_dir) / "missing-news.json"),
        PRICES_PATH=str(Path(temp_dir) / "missing-prices.json"),
        OUT_DIR=str(output_path.parent),
        OUT_PATH=str(output_path),
    ), patch.object(build_module, "get_echarts", return_value=("inline", "/* offline test ECharts */")):
        build_module.main()
    return output_path.read_text(encoding="utf-8")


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
    assert result["brands"]["top"] == [{"name": "甲", "sales": 120, "yoy": None}]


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
        {"name": "丁", "sales": 20, "yoy": None},
        {"name": "乙", "sales": 10, "yoy": 0.0},
        {"name": "甲", "sales": 10, "yoy": 0.0},
    ]
    assert result["brands"]["comparable"] == 2
    assert result["brands"]["growing"] == 0


def test_empty_rows_return_none_and_unknown_energy_follows_build_rule():
    assert build_market_overview([]) is None
    result = build_market_overview([row(2025, 1, "甲", 10, "插混")])
    assert result["energy"]["month"]["ev"]["sales"] == 10
    assert result["energy"]["month"]["fuel"]["sales"] == 0


def test_month_drivers_reconcile_and_use_canonical_body_names():
    rows = [
        row(2024, 10, "甲", 100, "燃油", "SUV"),
        row(2024, 10, "乙", 50, "新能源", "两厢车"),
        row(2025, 10, "甲", 60, "燃油", "SUV"),
        row(2025, 10, "乙", 110, "新能源", "轿车"),
    ]
    result = build_market_overview(rows)

    drivers = result["drivers"]
    assert drivers["total"] == 20
    assert {item["name"]: item["delta"] for item in drivers["energy"]} == {
        "新能源": 60,
        "燃油": -40,
    }
    assert {item["name"]: item["delta"] for item in drivers["body"]} == {
        "SUV": -40,
        "轿车": 60,
        "MPV": 0,
        "其他": 0,
        "运动汽车": 0,
    }
    assert sum(item["delta"] for item in drivers["energy"]) == drivers["total"]
    assert sum(item["delta"] for item in drivers["body"]) == drivers["total"]
    assert [item["name"] for item in drivers["energy"]] == ["新能源", "燃油"]
    assert [item["name"] for item in drivers["body"]][:2] == ["轿车", "SUV"]


def test_drivers_are_null_when_prior_month_is_missing():
    result = build_market_overview([row(2025, 10, "甲", 100)])
    assert result["drivers"] is None


def test_brand_yoy_and_share_movers_use_complete_ytd_union_without_fake_zero_yoy():
    rows = [
        row(2024, 1, "甲", 100),
        row(2024, 1, "乙", 50),
        row(2024, 1, "退出", 20),
        row(2025, 1, "甲", 120),
        row(2025, 1, "乙", 30),
        row(2025, 1, "新增", 40),
    ]
    result = build_market_overview(rows)
    brands = result["brands"]

    assert [item["name"] for item in brands["top"]] == ["甲", "新增", "乙"]
    assert brands["top"][0]["sales"] == 120
    assert abs(brands["top"][0]["yoy"] - 20.0) < 1e-9
    assert brands["top"][1] == {"name": "新增", "sales": 40, "yoy": None}
    assert brands["top"][2] == {"name": "乙", "sales": 30, "yoy": -40.0}
    assert [item["name"] for item in brands["shareUp"]] == ["新增", "甲"]
    assert [item["name"] for item in brands["shareDown"]] == ["乙", "退出"]
    assert brands["shareUp"][0]["yoy"] is None
    assert brands["shareDown"][1]["yoy"] is None
    assert abs(brands["shareUp"][0]["delta"] - 21.0526315789) < 1e-9
    assert abs(brands["shareDown"][0]["delta"] + 13.6222910217) < 1e-9


def test_build_entrypoint_refreshes_overview_and_raw_when_new_month_arrives():
    """The real builder must move every embedded payload with the source coverage."""
    import build as build_module

    with tempfile.TemporaryDirectory() as temp_dir:
        html_october = run_build_fixture(
            build_module, overview_fixture(include_november=False), temp_dir
        )
        overview_october = extract_embedded_json(html_october, "OVERVIEW")
        raw_october = extract_embedded_json(html_october, "RAW")
        meta_october = extract_embedded_json(html_october, "META")

        # Reuse the same temporary output path for the next actual build run.
        # The prior-year comparison is available before the new month arrives.
        html_november = run_build_fixture(
            build_module, overview_fixture(include_november=True), temp_dir
        )
        overview_november = extract_embedded_json(html_november, "OVERVIEW")
        raw_november = extract_embedded_json(html_november, "RAW")
        meta_november = extract_embedded_json(html_november, "META")

    assert (overview_october["year"], overview_october["month"]) == (2025, 10)
    assert overview_october["trend"]["months"] == list(range(1, 11))
    assert overview_october["monthTotal"]["sales"] == 270
    assert overview_october["ytdTotal"]["sales"] == 2700
    assert [item["name"] for item in overview_october["brands"]["top"][:2]] == ["乙", "甲"]
    assert overview_october["brands"]["comparable"] == 3

    assert (overview_november["year"], overview_november["month"]) == (2025, 11)
    assert overview_november["trend"]["months"] == list(range(1, 12))
    assert overview_november["monthTotal"]["sales"] == 420
    assert overview_november["ytdTotal"]["sales"] == 3120
    assert overview_november["trend"]["previous"][-1] == 190
    assert overview_november["energy"]["month"]["ev"]["sales"] == 100
    assert overview_november["energy"]["ytd"]["ev"]["sales"] == 1400
    for bucket, key in (("ev", "e"), ("fuel", "f")):
        assert sum(series[-1] for series in raw_november["brand"][key]) == overview_november["energy"]["month"][bucket]["sales"]
    assert [item["name"] for item in overview_november["brands"]["top"][:2]] == ["甲", "乙"]
    assert overview_november["brands"]["comparable"] == 3
    assert overview_november["brands"]["growing"] == 3

    assert meta_october["coverageEndMonth"] == 10
    assert meta_november["coverageEndMonth"] == 11
    assert meta_november["rows"] == meta_october["rows"] + 3
    assert "至 2025年11月" in html_november
    assert raw_october["nMonths"] == 22
    assert raw_november["nMonths"] == 23
    assert "/* offline test ECharts */" in html_november


if __name__ == "__main__":
    tests = [
        test_real_csv_headline_values,
        test_incomplete_ytd_never_compares_unequal_periods,
        test_month_yoy_mom_and_ytd_missing_comparator,
        test_january_mom_uses_prior_december_and_energy_pp,
        test_brand_ties_sort_by_name_and_only_positive_pairs_compare,
        test_empty_rows_return_none_and_unknown_energy_follows_build_rule,
        test_month_drivers_reconcile_and_use_canonical_body_names,
        test_drivers_are_null_when_prior_month_is_missing,
        test_brand_yoy_and_share_movers_use_complete_ytd_union_without_fake_zero_yoy,
        test_build_entrypoint_refreshes_overview_and_raw_when_new_month_arrives,
    ]
    for test in tests:
        test()
        print(f"PASS {test.__name__}")
