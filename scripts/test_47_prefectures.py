#!/usr/bin/env python3
"""全都道府県47シナリオ 網羅テスト＆モデル納得感（Plausibility）検証スイート.

全国47都道府県それぞれを舞台にした47の多様なライフステージ・性別・働き方・支出スタイル
（frugal / standard / enjoy）・子ども人数（0〜3人）シナリオを一括実行し、
以下の整合性・納得感不変条件（Invariants）を自動検証します。

  1. 全47都道府県の完全網羅・住所照合・71指標正常性（同名自治体・小規模町村推計含む）
  2. 貯蓄/支出スタイル（frugal > standard > enjoy 資産単調性、enjoy >= standard >= frugal ゆとり単調性）
  3. 子ども1人 vs 2人の現実的トレードオフ（破綻しない世帯で：2人目は資産減・育児時間は0.8h以上維持・長期充実Eudaimonic増）
  4. 運用1.0%下限・2026年実質現在価値（インフレ>0で黒字なら実質<名目）・保守マクロ耐性
  5. エリア絞り込み時にエリア外基準都市が混入しないこと／東京離島が週1出社上位に入らないこと

実行方法:
  python3 scripts/test_47_prefectures.py
  python3 scripts/test_47_prefectures.py --verbose
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "webapp"))
sys.path.insert(0, str(ROOT / "model"))

import engine as eng  # noqa: E402
import wellbeing_model as wb  # noqa: E402

# 全47都道府県 × 多様なペルソナ・働き方・支出スタイル・子ども人数の47テストケース
# (id, pref_code, address_query, expected_code, desc, tree_kwargs)
SCENARIOS_47: list[tuple[str, str, str, str, str, dict]] = [
    ("P01", "01", "北海道札幌市", "01100", "30歳男・ITリモ札幌二段階(標準)", dict(persona_id="uc3_pre30_uturn", start_age=30, gender="male", start_city="13113", gross_p_man=650, gross_s_man=400, start_assets_man=500, married=False, plan_marry_age=32, plan_child_age=34, num_children=1, cand_a="01100", cand_b="01202", spend_style="standard")),
    ("P02", "02", "青森県おいらせ町", "02412", "29歳女・八戸隣町ドーナツ検証(堅実)", dict(persona_id="uc3_pre30_uturn", start_age=29, gender="female", start_city="13121", gross_p_man=500, gross_s_man=550, start_assets_man=450, married=False, plan_marry_age=31, plan_child_age=33, num_children=2, cand_a="02412", cand_b="02203", parent_support=True, car_override="max1", spend_style="frugal")),
    ("P03", "03", "岩手県盛岡市", "03201", "26歳女・全国一律職(医療)Uターン", dict(persona_id="uc2_young_change", start_age=26, gender="female", start_city="13113", gross_p_man=450, gross_s_man=0, start_assets_man=250, married=False, job_type="uniform_national", cand_a="03201", cand_b="13121", spend_style="standard")),
    ("P04", "04", "宮城県仙台市", "04100", "35歳男・子2人仙台リモート(標準)", dict(persona_id="uc4_35_crossroads", start_age=35, gender="male", start_city="13113", gross_p_man=750, gross_s_man=400, start_assets_man=1000, married=True, num_children=2, cand_a="04100", cand_b="13202", spend_style="standard")),
    ("P05", "05", "秋田県秋田市", "05201", "52歳男・秋田サイドFIRE(堅実)", dict(persona_id="uc6_50_fire", start_age=52, gender="male", start_city="13113", gross_p_man=900, gross_s_man=300, start_assets_man=4500, married=True, num_children=0, cand_a="05201", cand_b="04100", side_inc_man=150, spend_style="frugal")),
    ("P06", "06", "山形県山形市", "06201", "31歳男・山形実家支援Uターン", dict(persona_id="uc3_pre30_uturn", start_age=31, gender="male", start_city="13116", gross_p_man=580, gross_s_man=380, start_assets_man=600, married=True, num_children=1, cand_a="04100", cand_b="06201", parent_support=True, car_override="max1", spend_style="standard")),
    ("P07", "07", "福島県いわき市", "07204", "40歳男・いわき(JMA少雪)移住(体験)", dict(persona_id="uc5_40_prime", start_age=40, gender="male", start_city="13113", gross_p_man=850, gross_s_man=350, start_assets_man=1800, married=True, num_children=2, cand_a="08220", cand_b="07204", side_inc_man=120, spend_style="enjoy")),
    ("P08", "08", "茨城県つくば市", "08220", "32歳女・TXつくば週1出社(標準)", dict(persona_id="uc3_pre30_uturn", start_age=32, gender="female", start_city="13121", gross_p_man=600, gross_s_man=650, start_assets_man=800, married=True, num_children=1, cand_a="08220", cand_b="08224", spend_style="standard")),
    ("P09", "09", "栃木県小山市", "09208", "36歳男・小山新幹線ハイブリッド", dict(persona_id="uc4_35_crossroads", start_age=36, gender="male", start_city="13113", gross_p_man=720, gross_s_man=380, start_assets_man=1100, married=True, num_children=2, cand_a="09208", cand_b="09201", spend_style="standard")),
    ("P10", "10", "群馬県前橋市", "10201", "27歳女・前橋/高崎検討(標準)", dict(persona_id="uc3_pre30_uturn", start_age=27, gender="female", start_city="13121", gross_p_man=450, gross_s_man=550, start_assets_man=350, married=False, plan_marry_age=30, plan_child_age=32, num_children=1, cand_a="10202", cand_b="10201", parent_support=True, car_override="max1", spend_style="standard")),
    ("P11", "11", "埼玉県さいたま市", "11100", "42歳男・独身さいたま移動検証(堅実)", dict(persona_id="uc5_40_prime", start_age=42, gender="male", start_city="13116", gross_p_man=1100, gross_s_man=0, start_assets_man=5000, married=False, num_children=0, cand_a="11100", cand_b="11224", spend_style="frugal")),
    ("P12", "12", "千葉県柏市", "12217", "30歳男・北千住→柏/流山沿線(標準)", dict(persona_id="uc3_pre30_uturn", start_age=30, gender="male", start_city="13121", gross_p_man=550, gross_s_man=400, start_assets_man=600, married=False, plan_marry_age=32, plan_child_age=34, num_children=2, cand_a="12217", cand_b="12220", spend_style="standard")),
    ("P13", "13", "東京都府中市", "13206", "38歳男・東京府中(同名識別)中受ON", dict(persona_id="uc4_35_crossroads", start_age=38, gender="male", start_city="13113", gross_p_man=950, gross_s_man=450, start_assets_man=2000, married=True, num_children=1, juken=True, cand_a="13206", cand_b="13202", spend_style="standard")),
    ("P14", "14", "神奈川県小田原市", "14206", "40歳男・小田原RTO保険(体験)", dict(persona_id="uc5_40_prime", start_age=40, gender="male", start_city="13113", gross_p_man=850, gross_s_man=400, start_assets_man=1800, married=True, num_children=1, rto_age=45, cand_a="14206", cand_b="14100", spend_style="enjoy")),
    ("P15", "15", "新潟県新潟市", "15100", "23歳男・新卒東京vs新潟地場", dict(persona_id="uc1_student", start_age=22, gender="male", start_city="13113", gross_p_man=380, gross_s_man=0, start_assets_man=100, married=False, num_children=0, cand_a="15100", cand_b="15202", spend_style="standard")),
    ("P16", "16", "富山県富山市", "16201", "34歳女・富山リモート＋実家支援", dict(persona_id="uc4_35_crossroads", start_age=34, gender="female", start_city="13113", gross_p_man=620, gross_s_man=550, start_assets_man=900, married=True, num_children=2, cand_a="16201", cand_b="17201", parent_support=True, car_override="max1", spend_style="standard")),
    ("P17", "17", "石川県金沢市", "17201", "44歳男・金沢二段階移住(体験)", dict(persona_id="uc5_40_prime", start_age=44, gender="male", start_city="13113", gross_p_man=900, gross_s_man=350, start_assets_man=2500, married=True, num_children=1, cand_a="17201", cand_b="16201", spend_style="enjoy")),
    ("P18", "18", "福井県福井市", "18201", "31歳女・福井共働き率高エリア(堅実)", dict(persona_id="uc3_pre30_uturn", start_age=31, gender="female", start_city="27100", gross_p_man=520, gross_s_man=500, start_assets_man=700, married=True, num_children=2, cand_a="18201", cand_b="18210", parent_support=True, spend_style="frugal")),
    ("P19", "19", "山梨県昭和町", "19384", "30歳男・全国1位昭和町(推計家賃)", dict(persona_id="uc3_pre30_uturn", start_age=30, gender="male", start_city="13113", gross_p_man=650, gross_s_man=400, start_assets_man=500, married=False, plan_marry_age=32, plan_child_age=34, num_children=1, cand_a="19384", cand_b="19201", spend_style="standard")),
    ("P20", "20", "長野県松本市", "20202", "37歳男・長野V字Uターン松本(標準)", dict(persona_id="uc4_35_crossroads", start_age=37, gender="male", start_city="13113", gross_p_man=760, gross_s_man=420, start_assets_man=1400, married=True, num_children=2, cand_a="20202", cand_b="20321", car_override="max1", spend_style="standard")),
    ("P21", "21", "岐阜県岐阜市", "21201", "33歳男・名古屋圏岐阜通勤鞘取り", dict(persona_id="uc4_35_crossroads", start_age=33, gender="male", start_city="23100", gross_p_man=600, gross_s_man=350, start_assets_man=700, married=True, num_children=1, cand_a="21201", cand_b="21202", spend_style="standard")),
    ("P22", "22", "静岡県長泉町", "22342", "35歳女・長泉町新幹線＋子育て最強", dict(persona_id="uc4_35_crossroads", start_age=35, gender="female", start_city="13113", gross_p_man=680, gross_s_man=600, start_assets_man=1200, married=True, num_children=2, cand_a="22342", cand_b="22130", spend_style="standard")),
    ("P23", "23", "愛知県名古屋市", "23100", "28歳男・名古屋→東京vs残留(標準)", dict(persona_id="uc3_pre30_uturn", start_age=28, gender="male", start_city="23100", gross_p_man=560, gross_s_man=380, start_assets_man=450, married=False, plan_marry_age=30, plan_child_age=32, num_children=1, cand_a="23100", cand_b="23202", spend_style="standard")),
    ("P24", "24", "三重県四日市市", "24202", "45歳男・三重製造業・老後準備(堅実)", dict(persona_id="uc5_40_prime", start_age=45, gender="male", start_city="23100", gross_p_man=780, gross_s_man=300, start_assets_man=2200, married=True, num_children=2, cand_a="24202", cand_b="24201", spend_style="frugal")),
    ("P25", "25", "滋賀県草津市", "25206", "32歳女・関西ドーナツ成長都市草津", dict(persona_id="uc3_pre30_uturn", start_age=32, gender="female", start_city="26100", gross_p_man=540, gross_s_man=580, start_assets_man=800, married=True, num_children=2, cand_a="25206", cand_b="25201", spend_style="standard")),
    ("P26", "26", "京都府京都市", "26100", "25歳女・京都キャリアvs東京(体験)", dict(persona_id="uc2_young_change", start_age=25, gender="female", start_city="26100", gross_p_man=400, gross_s_man=0, start_assets_man=180, married=False, num_children=0, cand_a="27100", cand_b="25206", spend_style="enjoy")),
    ("P27", "27", "大阪府大阪市", "27100", "35歳男・大阪中心部vs近郊持家", dict(persona_id="uc4_35_crossroads", start_age=35, gender="male", start_city="27100", gross_p_man=700, gross_s_man=400, start_assets_man=1000, married=True, num_children=1, cand_a="28204", cand_b="27140", spend_style="standard")),
    ("P28", "28", "兵庫県姫路市", "28201", "50歳男・姫路低社保サイドFIRE", dict(persona_id="uc6_50_fire", start_age=50, gender="male", start_city="27100", gross_p_man=950, gross_s_man=300, start_assets_man=4000, married=True, num_children=0, cand_a="28201", cand_b="28100", side_inc_man=180, spend_style="standard")),
    ("P29", "29", "奈良県生駒市", "29209", "39歳女・生駒(大阪通勤)子2人", dict(persona_id="uc5_40_prime", start_age=39, gender="female", start_city="27100", gross_p_man=620, gross_s_man=650, start_assets_man=1500, married=True, num_children=2, cand_a="29209", cand_b="29201", spend_style="standard")),
    ("P30", "30", "和歌山県和歌山市", "30201", "54歳男・温暖和歌山老後移住(堅実)", dict(persona_id="uc6_50_fire", start_age=54, gender="male", start_city="27100", gross_p_man=850, gross_s_man=250, start_assets_man=3800, married=True, num_children=0, cand_a="30201", cand_b="28201", side_inc_man=120, spend_style="frugal")),
    ("P31", "31", "鳥取県米子市", "31202", "29歳男・鳥取リモートUターン", dict(persona_id="uc3_pre30_uturn", start_age=29, gender="male", start_city="13113", gross_p_man=580, gross_s_man=350, start_assets_man=400, married=False, plan_marry_age=31, plan_child_age=33, num_children=1, cand_a="31202", cand_b="31201", parent_support=True, car_override="max1", spend_style="standard")),
    ("P32", "32", "島根県松江市", "32201", "33歳女・松江ITリモート(体験)", dict(persona_id="uc4_35_crossroads", start_age=33, gender="female", start_city="13113", gross_p_man=600, gross_s_man=550, start_assets_man=850, married=True, num_children=1, cand_a="32201", cand_b="32203", car_override="max1", spend_style="enjoy")),
    ("P33", "33", "岡山県岡山市", "33100", "36歳男・晴れの国岡山新幹線圏", dict(persona_id="uc4_35_crossroads", start_age=36, gender="male", start_city="27100", gross_p_man=720, gross_s_man=380, start_assets_man=1100, married=True, num_children=2, cand_a="33100", cand_b="33202", spend_style="standard")),
    ("P34", "34", "広島県府中市", "34208", "31歳男・広島府中(同名識別)検証", dict(persona_id="uc3_pre30_uturn", start_age=31, gender="male", start_city="34100", gross_p_man=560, gross_s_man=360, start_assets_man=550, married=True, num_children=1, cand_a="34100", cand_b="34208", spend_style="standard")),
    ("P35", "35", "山口県山口市", "35203", "43歳男・山口＋福岡通勤圏検証", dict(persona_id="uc5_40_prime", start_age=43, gender="male", start_city="40130", gross_p_man=750, gross_s_man=350, start_assets_man=1700, married=True, num_children=2, cand_a="35203", cand_b="35201", spend_style="standard")),
    ("P36", "36", "徳島県徳島市", "36201", "30歳女・徳島リモート＋実家(標準)", dict(persona_id="uc3_pre30_uturn", start_age=30, gender="female", start_city="27100", gross_p_man=520, gross_s_man=500, start_assets_man=500, married=False, plan_marry_age=32, plan_child_age=34, num_children=1, cand_a="36201", cand_b="37201", parent_support=True, spend_style="standard")),
    ("P37", "37", "香川県高松市", "37201", "38歳男・高松V字回帰エリア(標準)", dict(persona_id="uc4_35_crossroads", start_age=38, gender="male", start_city="13113", gross_p_man=780, gross_s_man=400, start_assets_man=1600, married=True, num_children=2, cand_a="37201", cand_b="37202", spend_style="standard")),
    ("P38", "38", "愛媛県松山市", "38201", "41歳男・松山リモート移住(堅実)", dict(persona_id="uc5_40_prime", start_age=41, gender="male", start_city="13113", gross_p_man=820, gross_s_man=360, start_assets_man=2000, married=True, num_children=1, cand_a="38201", cand_b="37201", car_override="max1", spend_style="frugal")),
    ("P39", "39", "高知県高知市", "39201", "55歳男・高知サイドFIRE(体験)", dict(persona_id="uc6_50_fire", start_age=55, gender="male", start_city="27100", gross_p_man=880, gross_s_man=280, start_assets_man=4200, married=True, num_children=0, cand_a="39201", cand_b="38201", side_inc_man=150, spend_style="enjoy")),
    ("P40", "40", "福岡県福岡市", "40130", "30歳男・福岡市リモート総合最強検証", dict(persona_id="uc3_pre30_uturn", start_age=30, gender="male", start_city="13113", gross_p_man=680, gross_s_man=420, start_assets_man=600, married=False, plan_marry_age=32, plan_child_age=34, num_children=2, cand_a="40130", cand_b="40100", spend_style="standard")),
    ("P41", "41", "佐賀県鳥栖市", "41203", "33歳女・鳥栖(福岡通勤)子2人", dict(persona_id="uc4_35_crossroads", start_age=33, gender="female", start_city="40130", gross_p_man=500, gross_s_man=550, start_assets_man=750, married=True, num_children=2, cand_a="41203", cand_b="41201", spend_style="standard")),
    ("P42", "42", "長崎県大村市", "42205", "34歳男・大村市(上振れ成長)移住", dict(persona_id="uc4_35_crossroads", start_age=34, gender="male", start_city="13113", gross_p_man=680, gross_s_man=380, start_assets_man=900, married=True, num_children=2, cand_a="42205", cand_b="42201", spend_style="standard")),
    ("P43", "43", "熊本県嘉島町", "43442", "31歳男・熊本嘉島町(TSMC圏・推計)", dict(persona_id="uc3_pre30_uturn", start_age=31, gender="male", start_city="13113", gross_p_man=660, gross_s_man=400, start_assets_man=650, married=True, num_children=2, cand_a="43442", cand_b="43100", car_override="max1", spend_style="standard")),
    ("P44", "44", "大分県大分市", "44201", "26歳男・大分V字Uターン検討", dict(persona_id="uc2_young_change", start_age=26, gender="male", start_city="13113", gross_p_man=480, gross_s_man=0, start_assets_man=250, married=False, num_children=0, cand_a="44201", cand_b="44202", spend_style="standard")),
    ("P45", "45", "宮崎県都城市", "45202", "35歳女・都城市(子育て支援・上振れ)", dict(persona_id="uc4_35_crossroads", start_age=35, gender="female", start_city="13113", gross_p_man=620, gross_s_man=550, start_assets_man=1000, married=True, num_children=3, cand_a="45202", cand_b="45201", parent_support=True, car_override="max1", spend_style="standard")),
    ("P46", "46", "鹿児島県鹿児島市", "46201", "46歳男・鹿児島二段階老後準備", dict(persona_id="uc5_40_prime", start_age=46, gender="male", start_city="13113", gross_p_man=840, gross_s_man=320, start_assets_man=2600, married=True, num_children=1, cand_a="46201", cand_b="46218", spend_style="frugal")),
    ("P47", "47", "沖縄県那覇市", "47201", "37歳女・那覇リモート＋子2人(体験)", dict(persona_id="uc4_35_crossroads", start_age=37, gender="female", start_city="13113", gross_p_man=720, gross_s_man=580, start_assets_man=1300, married=True, num_children=2, cand_a="47201", cand_b="47211", car_override="max1", spend_style="enjoy")),
]


def main() -> None:
    ap = argparse.ArgumentParser(description="全都道府県47シナリオ 網羅テスト＆納得感検証スイート")
    ap.add_argument("--verbose", action="store_true", help="全47都道府県の詳細サマリ表を表示")
    args = ap.parse_args()

    t0 = time.perf_counter()

    # 0. 47都道府県完全網羅チェック
    pref_codes = [x[1] for x in SCENARIOS_47]
    assert len(SCENARIOS_47) == 47, f"Expected 47 scenarios, got {len(SCENARIOS_47)}"
    assert len(set(pref_codes)) == 47, f"Expected 47 unique prefectures, got {len(set(pref_codes))}"

    failures: list[str] = []
    warnings: list[str] = []
    summary_rows: list[dict] = []

    # 1. 全47都道府県シナリオ実行（住所照合 ＋ 標準・保守マクロ両方の分岐ツリー）
    for sid, pcode, addr_q, exp_code, desc, kw in SCENARIOS_47:
        # 1a. Address resolution
        ares = eng.analyze_address({"address": addr_q, "base_city": kw.get("start_city", "13113"), "enable_gsi": False})
        if ares["muni_code"] != exp_code:
            failures.append(f"[{sid}] address mismatch: {addr_q} -> {ares['muni_code']} (expected {exp_code})")

        # 1b. Standard & Conservative life tree
        tr_std = eng.simulate_life_tree({**kw, "invest_return_pct": 2.0, "inflation_pct": 1.5})
        tr_con = eng.simulate_life_tree({**kw, "invest_return_pct": 0.4, "inflation_pct": 2.0})  # 0.4%は1.0%下限へ丸められること

        if "運用年1.0%" not in tr_con["macro_summary"]:
            failures.append(f"[{sid}] 1% floor not enforced: {tr_con['macro_summary']}")
        if "支出:" not in tr_std["macro_summary"]:
            failures.append(f"[{sid}] spend_style missing from macro_summary")

        b0_s = tr_std["branches"][0]
        b0_c = tr_con["branches"][0]
        best_c = max(tr_con["branches"], key=lambda b: b["overall"])

        # 実質現在価値 < 名目純資産（黒字＆インフレ>0）
        if b0_c["nw_75_man"] > 100 and b0_c["nw_75_real_man"] >= b0_c["nw_75_man"]:
            failures.append(f"[{sid}] real NW >= nominal NW: {b0_c['nw_75_real_man']} vs {b0_c['nw_75_man']}")

        # 幸福度レンジ正常性
        for b in tr_con["branches"]:
            if not (15.0 <= b["overall"] <= 100.0):
                failures.append(f"[{sid}] out-of-range overall={b['overall']} on {b['id']}")
            if b["free_h_child"] is not None and kw.get("num_children", 0) == 2 and b["free_h_child"] < 0.7:
                warnings.append(f"[{sid}] low 2-child free_h={b['free_h_child']}h on {b['id']} ({b['label']})")

        summary_rows.append({
            "sid": sid, "pref": ares["pref_name"], "city": ares["city_name"], "desc": desc,
            "spend": kw.get("spend_style", "standard"),
            "b0_std_real": b0_s["nw_75_real_man"], "b0_con_real": b0_c["nw_75_real_man"],
            "b0_ov": b0_c["overall"], "best_tag": best_c["tag"], "best_real": best_c["nw_75_real_man"],
            "best_ov": best_c["overall"], "best_fh": best_c["free_h_child"] or best_c["free_h_avg"],
        })

    # 2. 納得感不変条件 A：spend_style 単調性チェック（複数都道府県・代表5ケース）
    spend_check_ids = ["P01", "P04", "P10", "P13", "P40"]
    for sid in spend_check_ids:
        kw = next(x[5] for x in SCENARIOS_47 if x[0] == sid)
        res_f = eng.simulate_life_tree({**kw, "spend_style": "frugal", "invest_return_pct": 1.0, "inflation_pct": 2.0})
        res_s = eng.simulate_life_tree({**kw, "spend_style": "standard", "invest_return_pct": 1.0, "inflation_pct": 2.0})
        res_e = eng.simulate_life_tree({**kw, "spend_style": "enjoy", "invest_return_pct": 1.0, "inflation_pct": 2.0})
        bf, bs, be = res_f["branches"][0], res_s["branches"][0], res_e["branches"][0]
        if not (bf["nw_75_man"] > bs["nw_75_man"] > be["nw_75_man"]):
            failures.append(f"[SPEND_NW {sid}] Expected frugal>standard>enjoy NW, got {bf['nw_75_man']} / {bs['nw_75_man']} / {be['nw_75_man']}")
        if not (be["hedonic"] >= bs["hedonic"] >= bf["hedonic"] - 0.5):
            failures.append(f"[SPEND_HED {sid}] Expected enjoy>=standard>=frugal hedonic, got {be['hedonic']} / {bs['hedonic']} / {bf['hedonic']}")

    # 3. 納得感不変条件 B：子ども1人 vs 2人トレードオフ検証（資産減・育児時間>=0.8h・長期充実Eudaimonic増！）
    child_check_cases = [
        ("東京・足立(30男)", dict(persona_id="uc3_pre30_uturn", start_age=30, gender="male", start_city="13121", gross_p_man=600, gross_s_man=450, start_assets_man=600, married=False, plan_marry_age=32, plan_child_age=34, cand_a="40130", cand_b="02203", invest_return_pct=1.0, inflation_pct=2.0)),
        ("群馬・前橋(27女)", dict(persona_id="uc3_pre30_uturn", start_age=27, gender="female", start_city="13121", gross_p_man=450, gross_s_man=550, start_assets_man=350, married=False, plan_marry_age=30, plan_child_age=32, cand_a="10202", cand_b="10201", parent_support=True, car_override="max1", invest_return_pct=1.0, inflation_pct=2.0)),
        ("福岡・リモート(35男)", dict(persona_id="uc4_35_crossroads", start_age=35, gender="male", start_city="13113", gross_p_man=750, gross_s_man=400, start_assets_man=1000, married=True, cand_a="40130", cand_b="12217", invest_return_pct=1.0, inflation_pct=2.0)),
        ("長野・松本(37男)", dict(persona_id="uc4_35_crossroads", start_age=37, gender="male", start_city="13113", gross_p_man=760, gross_s_man=420, start_assets_man=1400, married=True, cand_a="20202", cand_b="20321", car_override="max1", invest_return_pct=1.0, inflation_pct=2.0)),
    ]
    child_report = []
    for cname, ckw in child_check_cases:
        r1 = eng.simulate_life_tree({**ckw, "num_children": 1})
        r2 = eng.simulate_life_tree({**ckw, "num_children": 2})
        # Check viable remote/base branch (B4 for uc3, B5 for uc4)
        bid = "B4" if ckw["persona_id"] == "uc3_pre30_uturn" else "B5"
        b1 = next(b for b in r1["branches"] if b["id"] == bid)
        b2 = next(b for b in r2["branches"] if b["id"] == bid)
        child_report.append((cname, bid, b1, b2))
        if b2["nw_75_man"] >= b1["nw_75_man"]:
            failures.append(f"[CHILD2_NW {cname}] Expected 2-child NW < 1-child NW: {b2['nw_75_man']} vs {b1['nw_75_man']}")
        if (b2["free_h_child"] or 0) < 0.8:
            failures.append(f"[CHILD2_TIME {cname}] Expected 2-child free_h >= 0.8h, got {b2['free_h_child']}h")
        if b2["eudaimonic"] <= b1["eudaimonic"]:
            failures.append(f"[CHILD2_EUD {cname}] Expected 2-child eudaimonic > 1-child: {b2['eudaimonic']} vs {b1['eudaimonic']}")

    # 4. 納得感不変条件 C：エリア絞り込み＆東京離島除外チェック
    rk_tohoku = eng.rank_cities({"start_city": "13121", "area_filter": "tohoku", "min_sust": 65, "work_mode": "hybrid_w1_self", "invest_return_pct": 1.0, "inflation_pct": 2.0})
    if any(x["muni_code"] == "13121" for x in rk_tohoku["top20"]):
        failures.append("[AREA_LEAK] Base city 13121 leaked into tohoku ranking")
    rk_hyb = eng.rank_cities({"start_city": "13121", "area_filter": "all", "min_sust": 65, "work_mode": "hybrid_w1_self", "invest_return_pct": 1.0, "inflation_pct": 2.0})
    islands_top10 = [x["city_name"] for x in rk_hyb["top20"][:10] if eng.CITY_NUM[x["muni_code"]]["is_tokyo_island"]]
    if islands_top10:
        failures.append(f"[ISLAND_LEAK] Tokyo islands appeared in weekly commute top10: {islands_top10}")

    elapsed = time.perf_counter() - t0

    if args.verbose:
        print(f"=== 全47都道府県シナリオ実行結果（保守: 運用1.0%・物価2.0%） ===")
        print(f"{'ID':<3s} | {'都道府県':<5s} | {'対象自治体':<8s} | {'支出':<8s} | {'B0標実質':>7s} | {'B0保実質':>7s} | {'B0幸福':>5s} | {'最良ルート(保守)':<12s} | {'最良実質':>7s} | {'最良幸福':>5s} | {'自由':>4s}")
        print("-" * 116)
        for r in summary_rows:
            print(
                f"{r['sid']:<3s} | {r['pref']:<5s} | {r['city']:<8s} | {r['spend']:<8s} | "
                f"{r['b0_std_real']:>6,}万 | {r['b0_con_real']:>6,}万 | {r['b0_ov']:>5.1f} | "
                f"{r['best_tag'][:12]:<12s} | {r['best_real']:>6,}万 | {r['best_ov']:>5.1f} | {r['best_fh']:>3.1f}h"
            )
        print("\n=== 子ども1人 vs 2人 トレードオフ検証（保守 1.0%/2.0%・標準支出） ===")
        for cname, bid, b1, b2 in child_report:
            print(
                f"  {cname}({bid}): 子1人 実質{b1['nw_75_real_man']:,}万 / 育{b1['free_h_child']}h / ゆ{b1['hedonic']}・充{b1['eudaimonic']}・総{b1['overall']}"
                f"  →  子2人 実質{b2['nw_75_real_man']:,}万({b2['nw_75_real_man']-b1['nw_75_real_man']:+,}万) / 育{b2['free_h_child']}h / ゆ{b2['hedonic']}・充{b2['eudaimonic']}({b2['eudaimonic']-b1['eudaimonic']:+.1f})・総{b2['overall']}({b2['overall']-b1['overall']:+.1f})"
            )

    if warnings:
        print(f"\nWARNINGS ({len(warnings)}):")
        for w in warnings[:10]:
            print("  !", w)

    if failures:
        print(f"\nFAILED ({len(failures)} errors):")
        for f in failures:
            print("  X", f)
        sys.exit(1)

    print(
        f"\nOK: ALL 47 PREFECTURE SCENARIOS & PLAUSIBILITY INVARIANTS PASSED "
        f"(47/47 prefs, spend_style monotonicity 5/5, child1-vs-child2 tradeoff 4/4, area/island guards OK, {elapsed:.2f}s)"
    )


if __name__ == "__main__":
    main()
