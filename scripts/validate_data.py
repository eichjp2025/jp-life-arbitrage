#!/usr/bin/env python3
"""data/cities_all.csv およびエンジン動作の品質検証スクリプト（外部依存ゼロ）.

リフレッシュ後（python3 scripts/fetch_opendata_all.py 実行後）に必ず実行し、
全国1,741自治体・47都道府県・欠損ゼロ・同名自治体識別・主要スコア正常性を自動検査する。
"""
from __future__ import annotations

import csv
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CSV_PATH = ROOT / "data" / "cities_all.csv"
sys.path.insert(0, str(ROOT / "webapp"))
sys.path.insert(0, str(ROOT / "model"))

import engine  # noqa: E402
import wellbeing_model as wb  # noqa: E402


def main() -> None:
    assert CSV_PATH.is_file(), f"CSV not found: {CSV_PATH}"
    rows = list(csv.DictReader(CSV_PATH.open(encoding="utf-8")))
    codes = [r["muni_code"] for r in rows]
    prefs = {r["pref_name"] for r in rows}

    # 1. 件数・重複・都道府県網羅
    assert len(rows) == 1741, f"Expected 1741 municipalities, got {len(rows)}"
    assert len(set(codes)) == 1741, "Duplicate muni_code found"
    assert len(prefs) == 47, f"Expected 47 prefectures, got {len(prefs)}"
    assert len(rows[0]) == 71, f"Expected 71 columns, got {len(rows[0])}"

    # 2. 政令市行政区の混入ゼロ・空セル/NaNゼロ
    ward_leaks = [r for r in rows if not r["muni_code"].startswith("131") and "区" in r["city_name"]]
    assert not ward_leaks, f"Designated city ward leaked: {ward_leaks[:3]}"
    empty = [
        (r["muni_code"], k)
        for r in rows
        for k, v in r.items()
        if k != "note" and (v is None or v == "" or str(v).lower() == "nan")
    ]
    assert not empty, f"Empty/NaN cells found: {empty[:5]}"

    # 3. 値域・スコア計算の全件正常性
    for r in rows:
        assert int(r["pop_2025"]) > 0, f"Invalid pop_2025: {r['muni_code']}"
        assert float(r["rent_per_tatami"]) > 500, f"Invalid rent: {r['muni_code']}"
        assert 40.0 <= float(r["sex_ratio_20_34"]) <= 250.0, f"Invalid sex_ratio_20_34: {r['muni_code']}"
        sc = wb.city_objective_scores(r)
        for k in ("sust", "r3_infra", "r4_safety", "r5_openness"):
            assert 0.0 <= sc[k] <= 100.0, f"Out-of-range score {k}={sc[k]} for {r['muni_code']}"

    # 4. 同名自治体・小規模町村の住所照合チェック
    addr_checks = [
        ("東京都府中市", "13206"),
        ("広島県府中市", "34208"),
        ("北海道札幌市中央区", "01100"),
        ("東京都中央区", "13102"),
        ("青森県八戸市", "02203"),
        ("長野県軽井沢町", "20321"),
        ("福島県南相馬市", "07212"),
    ]
    for q, exp in addr_checks:
        res = engine.analyze_address({"address": q, "base_city": "13113", "enable_gsi": False})
        assert res["muni_code"] == exp, f"Address mismatch for {q}: got {res['muni_code']} expected {exp}"

    # 5. ランキング性能・運用1.0%下限・全6ペルソナ検証
    t0 = time.perf_counter()
    rk = engine.rank_cities({"start_city": "13113", "work_mode": "remote", "invest_return_pct": 0.2, "inflation_pct": 2.0})
    rk_ms = (time.perf_counter() - t0) * 1000
    assert rk["total_count"] == 1741, f"Expected 1741 ranked, got {rk['total_count']}"

    for p in engine.PERSONA_PRESETS:
        tr = engine.simulate_life_tree({"persona_id": p["id"], **p["params"], "invest_return_pct": 0.5, "inflation_pct": 2.0})
        assert "運用年1.0%" in tr["macro_summary"], f"1% return floor not enforced: {tr['macro_summary']}"
        assert len(tr["branches"]) >= 6

    rent_cnt = Counter(r["rent_source"] for r in rows)
    clim_cnt = Counter(r["climate_source"] for r in rows)
    cat_path = ROOT / "data" / "estat_catalog.csv"
    assert cat_path.is_file(), f"Catalog CSV not found: {cat_path}"
    cat_rows = list(csv.DictReader(cat_path.open(encoding="utf-8")))
    cat_r4 = sum(1 for r in cat_rows if "4" in r["ranks"].split(","))
    assert len(cat_rows) >= 4500 and cat_r4 >= 1000, f"Unexpected catalog size: total={len(cat_rows)}, r4={cat_r4}"
    print(
        f"OK: validated {len(rows)} municipalities ({len(prefs)} prefs, {len(rows[0])} cols, 0 empty) | "
        f"rent_muni={rent_cnt['muni']}, rent_pref_est={rent_cnt['pref_est']} | "
        f"climate_jma={clim_cnt['jma_city']} | catalog={len(cat_rows):,}(muni={cat_r4:,}) | "
        f"rank_1741={rk_ms:.1f}ms | 6 personas & 7 addr checks PASSED"
    )


if __name__ == "__main__":
    main()
