#!/usr/bin/env python3
"""5つの客観リソース × 2つの幸福アウトカム 共通評価モデル.

構造（二重計上を排除した2層設計）:
  [客観レイヤー：5リソース（各0〜100点）]
    R1: 資産（純資産の対数飽和＋現金破綻ペナルティ）
    R2: 時間（1日自由時間のSharif 2021 逆U字カーブ：2〜5hピーク）
    R3: 街の便利さ・体力（持続力＋医師/診療所/救急＋商業/飲食/図書館/公園＋交通/出生率）
    R4: 安全・健康負荷（刑法犯＋交通事故＋日照/雪日数＋過密ストレス）
    R5: つながり・孤立耐性（市区町村転入率/多様性＋配偶者/子ども/実家/社会的役割）

  [結果レイヤー：2つの幸福アウトカム（各0〜100点）]
    A: 日々のゆとり（短期 Hedonic）
    B: 人生の充実・安心（長期 Eudaimonic）
    総合バランス = sqrt(A * B)
"""
from __future__ import annotations

import math


def clamp(v: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, v))


def lin_norm(val: float, low: float, high: float, invert: bool = False) -> float:
    if high == low:
        return 50.0
    t = (val - low) / (high - low)
    if invert:
        t = 1.0 - t
    return clamp(t * 100.0)


def city_objective_scores(row: dict) -> dict[str, float]:
    """cities_all.csv の1自治体行（dictまたは属性辞書）から都市固有の客観スコアを算出.

    返り値:
      - sust: 都市持続力（2035人口×財政力）
      - r3_infra: 街の便利さ・体力（0-100）
      - r4_safety: 安全・健康環境（0-100）
      - r5_openness: 地域の受容性・開放性（転入率＋多様性, 0-100）
      - medical_score / amenity_score / crime_score / climate_score（内訳確認用）
    """
    pop25 = float(row["pop_2025"])
    pop35 = float(row["pop_2035"])
    pop_chg = (pop35 - pop25) / pop25 * 100.0
    fiscal = float(row["fiscal_idx"])
    eff_fiscal = max(fiscal, 0.70) if row["pref_name"] == "東京都" else fiscal
    pop_score = clamp(75.0 + pop_chg * 4.5)
    fiscal_score = clamp(eff_fiscal * 90.0)
    sust = pop_score * 0.6 + fiscal_score * 0.4

    # R3: 街の便利さ・体力
    doc_s = lin_norm(math.log10(max(50.0, float(row["doctors_per_100k"]))), math.log10(100.0), math.log10(550.0))
    clinic_s = lin_norm(float(row["clinics_per_100k"]), 40.0, 150.0)
    emerg_s = lin_norm(float(row["emerg_per_100k"]), 1.5, 6.0)
    medical_s = doc_s * 0.45 + clinic_s * 0.35 + emerg_s * 0.20

    # 商業・文化・都市機能：店舗密度（小規模店偏重を避けるため都市規模log人口と併用）＋公園＋図書館
    urban_scale_s = lin_norm(math.log10(max(30_000.0, pop25)), math.log10(40_000.0), math.log10(2_500_000.0))
    retail_s = lin_norm(float(row["retail_per_1k"]), 4.0, 13.0)
    rest_s = lin_norm(float(row["restaurants_per_1k"]), 2.0, 9.0)
    lib_s = lin_norm(float(row["libraries_per_1m"]), 5.0, 45.0)
    park_s = lin_norm(float(row["park_m2_per_person"]), 4.5, 22.0)
    amenity_s = urban_scale_s * 0.40 + retail_s * 0.18 + rest_s * 0.18 + park_s * 0.16 + lib_s * 0.08

    cars_f = int(row["default_cars_family"])
    cars_s = int(row["default_cars_single"])
    transit_s = 95.0 if (cars_s == 0 and cars_f == 0) else (78.0 if (cars_s == 0 and cars_f == 1) else (62.0 if cars_f == 1 else 42.0))
    tfr_s = lin_norm(float(row["tfr_pref"]), 0.98, 1.48)
    child_transit_s = transit_s * 0.65 + tfr_s * 0.35

    r3_infra = sust * 0.30 + medical_s * 0.25 + amenity_s * 0.25 + child_transit_s * 0.20

    # R4: 安全・健康環境（日本は国際的に高治安なので下限30〜上限95の現実レンジへ較正）
    crime_s = 30.0 + lin_norm(float(row["crime_per_1k"]), 2.2, 9.5, invert=True) * 0.65
    acc_s = 30.0 + lin_norm(float(row["traffic_acc_per_100k"]), 105.0, 480.0, invert=True) * 0.65
    sun_s = 35.0 + lin_norm(float(row["sunshine_hours_yr"]), 1620.0, 2300.0) * 0.60
    snow_s = 30.0 + lin_norm(float(row["snow_days_yr"]), 0.0, 110.0, invert=True) * 0.65
    clim_energy_s = 35.0 + lin_norm(float(row["climate_energy_monthly_yen"]), 0.0, 18000.0, invert=True) * 0.60
    climate_s = sun_s * 0.40 + snow_s * 0.40 + clim_energy_s * 0.20
    # 過度な密集ストレス（可住地密度12,000人/km2超で減点）
    dens = float(row["habitable_pop_density"])
    crowd_s = 90.0 if dens <= 4000 else (lin_norm(dens, 4000.0, 17000.0, invert=True) * 0.55 + 35.0)
    r4_safety = crime_s * 0.35 + acc_s * 0.20 + climate_s * 0.30 + crowd_s * 0.15

    # R5の地域側：受容性・多様性（転入率＋外国人比率、現実レンジ25〜95）
    inmig_s = 25.0 + lin_norm(float(row["inmigration_rate_pct"]), 1.7, 6.5) * 0.70
    for_s = 25.0 + lin_norm(math.log10(max(250.0, float(row["foreign_per_100k"]))), math.log10(300.0), math.log10(5000.0)) * 0.70
    r5_openness = inmig_s * 0.70 + for_s * 0.30

    return {
        "sust": round(sust, 1),
        "r3_infra": round(r3_infra, 1),
        "r4_safety": round(r4_safety, 1),
        "r5_openness": round(r5_openness, 1),
        "medical_score": round(medical_s, 1),
        "amenity_score": round(amenity_s, 1),
        "crime_score": round(crime_s, 1),
        "climate_score": round(climate_s, 1),
    }


def score_free_time_sharif(free_h_day: float, has_purpose: bool = True) -> float:
    """Sharif et al. (2021) の自由時間逆U字カーブ（1日2〜5hピーク、2h未満急落、5h超は目的無で低下）."""
    if free_h_day <= 0.0:
        return 10.0
    if free_h_day < 2.0:
        # 0h->10, 1h->46, 2h->82（時間貧困レッドゾーン）
        return 10.0 + (free_h_day / 2.0) * 72.0
    if free_h_day <= 3.5:
        # 2.0h->82, 3.5h->100（ピーク）
        return 82.0 + ((free_h_day - 2.0) / 1.5) * 18.0
    if free_h_day <= 5.0:
        # 3.5h->100, 5.0h->90（適正上限）
        return 100.0 - ((free_h_day - 3.5) / 1.5) * 10.0
    # 5.0h超（時間過多イエローゾーン：目的・役割の有無で傾きが変わる）
    slope = 3.8 if has_purpose else 7.6
    return clamp(90.0 - (free_h_day - 5.0) * slope, 35.0, 90.0)


def calc_daily_free_hours(
    sleep_min_day: float,
    work_min_day: float,
    commute_rt_min: float,
    office_days_wk: float,
    work_mode: str,
    age: int,
    married: bool,
    children_ages: list[int],
    has_side_business: bool = False,
    parent_support: bool = False,
) -> tuple[float, bool]:
    """年齢・世帯・働き方から (1日自由時間[週平均], 社会的役割/目的の有無) を算出."""
    sleep_h = clamp(sleep_min_day / 60.0, 6.8, 8.2)
    # 食事・入浴・身支度・買物・通院・諸手続き等（社会生活基本調査の一次＋二次雑務実測準拠）
    personal_h = 3.2 if age < 65 else 3.8

    if age >= 65:
        work_h = 1.8 if has_side_business else 0.0
        commute_h = 0.0
    elif work_mode == "side_fire":
        work_h = 3.8 if not has_side_business else 4.5
        commute_h = 0.0
    else:
        # 社会生活基本調査の有業者平均(パート含む約5.7h)をフルタイム正規(残業・休憩込約49h/週≒7.0h/日)へ補正
        work_h = (work_min_day / 60.0) * 1.24 + (0.8 if has_side_business else 0.0)
        commute_h = (commute_rt_min * office_days_wk) / 60.0 / 7.0

    # 家事・育児（1人当たり負担：夫婦共働き想定。2人目以降は食事・送迎・遊びの重複で規模の経済を反映）
    housework_h = 1.6 if not married else 1.9
    care_items: list[float] = []
    for ca in children_ages:
        if 0 <= ca <= 5:
            care_items.append(2.4)
        elif 6 <= ca <= 11:
            care_items.append(1.4)
        elif 12 <= ca <= 17:
            care_items.append(0.6)
    care_items.sort(reverse=True)
    care_weights = (1.0, 0.45, 0.30)
    childcare_h = sum(h * (care_weights[i] if i < len(care_weights) else 0.25) for i, h in enumerate(care_items))
    if parent_support:
        childcare_h *= 0.60

    used = sleep_h + personal_h + work_h + commute_h + housework_h + childcare_h
    free_h = max(0.2, 24.0 - used)
    has_purpose = (age < 65) or has_side_business or married or (len(children_ages) > 0)
    return free_h, has_purpose


def score_money_lifetime(nw_yen: float, min_cash_yen: float, annual_cf_yen: float | None = None) -> float:
    """純資産（対数飽和）＋破綻恐怖ペナルティで資産安心スコア（0-100）を算出."""
    # 純資産ベース（0円=45点、3,000万=74点、8,000万=86点、1.5億=94点、2.5億=100点）
    if nw_yen >= 0:
        base = 45.0 + min(55.0, math.log1p(nw_yen / 10_000_000.0) * 16.8)
    else:
        # マイナス純資産は急落
        base = max(5.0, 45.0 - math.sqrt(abs(nw_yen) / 10_000.0) * 0.55)

    # 最低現金がマイナス（現金破綻）の場合の強いストレスペナルティ
    if min_cash_yen < 0:
        penalty = min(35.0, 12.0 + math.sqrt(abs(min_cash_yen) / 10_000.0) * 0.25)
        base -= penalty

    if annual_cf_yen is not None and annual_cf_yen < 0:
        base -= min(12.0, abs(annual_cf_yen) / 200_000.0)

    return round(clamp(base), 1)


def score_money_10y(nw_10y_yen: float, init_assets_yen: float, yr1_cf_yen: float) -> float:
    """10年シミュレーション（50シナリオ）用の資産安心スコア（0-100）."""
    gain = nw_10y_yen - init_assets_yen
    if nw_10y_yen >= 0:
        lvl = 40.0 + min(55.0, math.log1p(nw_10y_yen / 8_000_000.0) * 18.5)
    else:
        lvl = max(5.0, 40.0 - math.sqrt(abs(nw_10y_yen) / 10_000.0) * 0.70)
    if yr1_cf_yen < 0:
        lvl -= min(22.0, 6.0 + abs(yr1_cf_yen) / 150_000.0)
    if gain < 0:
        lvl -= min(15.0, abs(gain) / 2_500_000.0)
    return round(clamp(lvl), 1)


def score_connection(
    r5_openness: float,
    married: bool,
    num_children: int,
    age: int,
    parent_support: bool = False,
    has_work_or_role: bool = True,
) -> float:
    """R5: つながり・孤立耐性スコア（地域受容性40% ＋ 人的つながり60%）."""
    personal = 24.0  # 独身・基礎点
    if married:
        personal += 28.0
    if num_children > 0:
        # 子育て期は+14、50歳以降の長期・老後孤立防止として+22（2人目+7・3人目+4で家族の厚みを反映）
        child_base = 22.0 if age >= 50 else 14.0
        extra_ch = (7.0 if num_children >= 2 else 0.0) + (4.0 if num_children >= 3 else 0.0)
        personal += child_base + extra_ch
    if parent_support:
        personal += 14.0
    if has_work_or_role:
        personal += 10.0
    elif not married and num_children == 0 and age >= 65:
        # 単身・子なし・無職の老後孤立リスク
        personal -= 8.0
    personal = clamp(personal)
    return round(clamp(r5_openness * 0.40 + personal * 0.60), 1)


def compute_outcomes(
    r1_money_short: float,
    r1_money_long: float,
    r2_time: float,
    r3_infra: float,
    r4_safety: float,
    r5_connection: float,
    autonomy_score: float = 60.0,
    hedonic_bonus: float = 0.0,
    eudaimonic_bonus: float = 0.0,
) -> dict[str, float]:
    """5客観リソース → 2つの幸福アウトカム（日々のゆとり / 人生の充実）＆総合バランス."""
    hedonic = clamp(
        r1_money_short * 0.30
        + r2_time * 0.35
        + r3_infra * 0.15
        + r4_safety * 0.20
        + hedonic_bonus
    )
    eudaimonic = clamp(
        r1_money_long * 0.25
        + r5_connection * 0.35
        + r3_infra * 0.20
        + r4_safety * 0.10
        + autonomy_score * 0.10
        + eudaimonic_bonus
    )
    overall = math.sqrt(max(0.0, hedonic) * max(0.0, eudaimonic))
    return {
        "hedonic": round(hedonic, 1),
        "eudaimonic": round(eudaimonic, 1),
        "overall": round(overall, 1),
    }
