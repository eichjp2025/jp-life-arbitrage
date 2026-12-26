#!/usr/bin/env python3
"""Cloud Run / Local WebApp 用シミュレーションエンジン（全国1,741自治体対応）.

data/cities_all.csv（全国1,741基礎自治体 × 66列）および model/wellbeing_model.py を利用し、
6つの利用者ユースケース（UC1〜UC6）に応じた
  1. 住所・街の住みやすさ詳細カルテ（ライフステージ別家賃＆5客観リソース全国1,741順位）
  2. 価値観スライダー × 全国1,741自治体ランキング（散布図・自動解説付き）
  3. 年齢タイムライン What-if 分岐ツリー（現在年齢→75歳・破綻警告・自由時間逆U字・日本語解説）
を提供する。

設計上の要点:
  - 同名自治体（府中市・伊達市・池田町など25組）の衝突を防ぐため、内部キーはすべて5桁自治体コード(muni_code)で管理
  - 1,741自治体の数値パースを起動時に事前キャッシュし、/api/rank を < 100ms で応答
  - 小規模町村で家賃が県基準推計(rent_source='pref_est')の場合は透明に明示
"""
from __future__ import annotations

import csv
import json
import math
import statistics
import sys
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
MODEL_DIR = BASE_DIR / "model"
DATA_CSV = BASE_DIR / "data" / "cities_all.csv"

if str(MODEL_DIR) not in sys.path:
    sys.path.insert(0, str(MODEL_DIR))

import wellbeing_model as wb  # noqa: E402

TOKYO_COMMUTABLE_PREFS = {"東京都", "神奈川県", "埼玉県", "千葉県"}
TOKYO_COMMUTABLE_EXTRA_CODES = {"08220", "08224", "14206", "22205"}  # つくば・守谷・小田原・熱海
DEFAULT_BASE_CODE = "13113"  # 東京都渋谷区


def _est_cap_rate(tier: str) -> float:
    return {
        "都心23区": 0.042, "23区周辺": 0.048, "首都圏政令市": 0.053,
        "大都市政令市": 0.055, "首都圏近郊": 0.058, "地方政令市": 0.062,
        "地方中核市": 0.072, "地方都市": 0.080, "地方小都市・町村": 0.085,
    }.get(tier, 0.075)


def _short_pref(pref_name: str) -> str:
    if pref_name == "北海道":
        return "北海道"
    return pref_name[:-1] if pref_name.endswith(("都", "府", "県")) else pref_name


# --- マスターデータ初期化（プロセス起動時に1回のみ） ---
RAW_ROWS: list[dict] = list(csv.DictReader(DATA_CSV.open(encoding="utf-8")))
TOTAL_CITIES: int = len(RAW_ROWS)
CITIES: dict[str, dict] = {r["muni_code"]: r for r in RAW_ROWS}
CITY_SCORES: dict[str, dict] = {r["muni_code"]: wb.city_objective_scores(r) for r in RAW_ROWS}
TOKYO_REF: dict = CITIES.get(DEFAULT_BASE_CODE) or next(r for r in RAW_ROWS if r["pref_name"] == "東京都")
NHI_NAT_AVG: float = statistics.mean(int(r["nhi_med_per_person_yen"]) for r in RAW_ROWS)

_NAME_COUNTS = Counter(r["city_name"] for r in RAW_ROWS)
DUP_NAMES: set[str] = {k for k, v in _NAME_COUNTS.items() if v > 1}
CITY_LABEL: dict[str, str] = {
    r["muni_code"]: (f"{r['city_name']}（{_short_pref(r['pref_name'])}）" if r["city_name"] in DUP_NAMES else r["city_name"])
    for r in RAW_ROWS
}

# 都道府県ごとのリスト＆代表都市（人口最大）
PREF_NAMES: list[str] = sorted({r["pref_name"] for r in RAW_ROWS}, key=len, reverse=True)
PREF_SHORT_MAP: dict[str, str] = {_short_pref(p): p for p in PREF_NAMES}
ROWS_BY_PREF: dict[str, list[dict]] = {}
for _r in RAW_ROWS:
    ROWS_BY_PREF.setdefault(_r["pref_name"], []).append(_r)
for _p in ROWS_BY_PREF:
    ROWS_BY_PREF[_p].sort(key=lambda x: (len(x["city_name"]), int(x["pop_2025"])), reverse=True)
PREF_REP: dict[str, dict] = {
    p: max(lst, key=lambda x: int(x["pop_2025"])) for p, lst in ROWS_BY_PREF.items()
}
ROWS_MATCH_ORDER: list[dict] = sorted(
    RAW_ROWS, key=lambda x: (len(x["city_name"]), int(x["pop_2025"])), reverse=True
)

# 高速計算用 事前パース済み数値キャッシュ（1,741自治体のランキングを < 80ms に最適化）
CITY_NUM: dict[str, dict] = {}
for _r in RAW_ROWS:
    _mc = _r["muni_code"]
    _p25 = int(_r["pop_2025"])
    _p35 = int(_r["pop_2035"])
    _p50 = int(_r["pop_2050"])
    _r15 = max(0.55, min(1.15, _p50 / max(1, _p35)))
    _p65 = max(1, int(round(_p50 * _r15)))
    _pop_chg = (_p35 - _p25) / max(1, _p25) * 100.0
    _pop_chg65 = (_p65 - _p25) / max(1, _p25) * 100.0
    _ipss_yr = ((_p35 / max(1, _p25)) ** 0.1 - 1.0) * 100.0
    _net_mig = float(_r.get("net_migration_rate_pct", 0.0))
    _jp_net_mig = float(_r.get("jp_net_migration_rate_pct", _net_mig))
    _nat_chg = float(_r.get("natural_change_rate_pct", -0.8))
    _actual_yr = _net_mig + _nat_chg
    _mom_gap = _actual_yr - _ipss_yr
    _depop_drag_max = min(0.06, max(0.0, (-_pop_chg65 - 35.0) * 0.002))
    _land_chg = float(_r["land_price_chg_pref_pct"])
    _is_tokyo_island = (_r["pref_name"] == "東京都") and (int(_mc) >= 13361)
    CITY_NUM[_mc] = {
        "muni_code": _mc,
        "city_name": _r["city_name"],
        "label": CITY_LABEL[_mc],
        "pref_name": _r["pref_name"],
        "region_block": _r["region_block"],
        "city_tier": _r["city_tier"],
        "rent": float(_r["rent_per_tatami"]),
        "rent_source": _r.get("rent_source", "muni"),
        "climate_source": _r.get("climate_source", "pref_cap"),
        "cap": _est_cap_rate(_r["city_tier"]),
        "pop25": _p25,
        "pop50": _p50,
        "pop65": _p65,
        "pop_chg35": _pop_chg,
        "pop_chg65": round(_pop_chg65, 1),
        "ipss_yr": round(_ipss_yr, 2),
        "net_mig": round(_net_mig, 2),
        "jp_net_mig": round(_jp_net_mig, 2),
        "nat_chg": round(_nat_chg, 2),
        "actual_yr": round(_actual_yr, 2),
        "mom_gap": round(_mom_gap, 2),
        "depop_drag_max": _depop_drag_max,
        "ret10": max(0.35, min(1.15, 0.78 + max(-0.25, min(0.15, _pop_chg * 0.015)) + max(-0.08, min(0.18, _land_chg * 0.035)))),
        "cpi_ex": float(_r["cpi_ex_housing"]) / 100.0,
        "cars_s": int(_r["default_cars_single"]),
        "cars_f": int(_r["default_cars_family"]),
        "clim_yr": float(_r["climate_energy_monthly_yen"]) * 12.0,
        "rt_yen": 30000.0 if _is_tokyo_island else float(_r["shinkansen_rt_tokyo_yen"]),
        "comm_rt": float(_r["commute_rt_min"]),
        "sleep_m": float(_r["sleep_min_day"]),
        "work_m": float(_r["work_min_day"]),
        "nhi_idx": 1.0 + (float(_r["nhi_med_per_person_yen"]) / NHI_NAT_AVG - 1.0) * 0.70,
        "ltc_m": float(_r["ltc_base_monthly_yen"]),
        "is_tokyo": (_r["pref_name"] == "東京都") and (not _is_tokyo_island),
        "is_tokyo_island": _is_tokyo_island,
        "is_juken_pref": ((_r["pref_name"] == "東京都") and (not _is_tokyo_island)) or (_r["pref_name"] == "神奈川県"),
        "is_core23": _r["city_tier"] == "都心23区",
        "m25": float(_r["wage_m25_k"]), "m35": float(_r["wage_m35_k"]), "m55": float(_r["wage_m55_k"]),
        "f25": float(_r["wage_f25_k"]), "f35": float(_r["wage_f35_k"]),
        "sex_ratio_20_34": float(_r.get("sex_ratio_20_34", 100.0)),
        "cohort_f_25to30_pct": float(_r.get("cohort_f_25to30_pct", 0.0)),
        "cohort_f_30to35_pct": float(_r.get("cohort_f_30to35_pct", 0.0)),
        "cohort_child_25to39_pct": float(_r.get("cohort_child_25to39_pct", 0.0)),
        "cohort_senior_55to60_pct": float(_r.get("cohort_senior_55to60_pct", 0.0)),
    }

TOKYO_NUM = CITY_NUM[TOKYO_REF["muni_code"]]


def _rank_map(fn, reverse: bool = True) -> dict[str, int]:
    arr = sorted([(fn(r), int(r["pop_2025"]), r["muni_code"]) for r in RAW_ROWS], reverse=reverse)
    return {mc: i for i, (_, _, mc) in enumerate(arr, 1)}


RANK_MAPS = {
    "r3_infra": _rank_map(lambda r: CITY_SCORES[r["muni_code"]]["r3_infra"]),
    "r4_safety": _rank_map(lambda r: CITY_SCORES[r["muni_code"]]["r4_safety"]),
    "r5_openness": _rank_map(lambda r: CITY_SCORES[r["muni_code"]]["r5_openness"]),
    "sust": _rank_map(lambda r: CITY_SCORES[r["muni_code"]]["sust"]),
    "rent_cheap": _rank_map(lambda r: float(r["rent_per_tatami"]), reverse=False),
    "doctors": _rank_map(lambda r: float(r["doctors_per_100k"])),
    "crime_safe": _rank_map(lambda r: float(r["crime_per_1k"]), reverse=False),
    "nhi_cheap": _rank_map(lambda r: float(r["nhi_med_per_person_yen"]), reverse=False),
}

# --- 6つの代表的利用者ユースケース（プリセット・すべて5桁muni_code指定） ---
PERSONA_PRESETS: list[dict] = [
    {
        "id": "uc1_student",
        "badge": "UC1 / 22歳・就活",
        "title": "大学生（就職前）",
        "subtitle": "東京就職 vs 地元就職 vs 全国一律職（公務員・医療等）の生涯差を知りたい",
        "question": "初任給は似ていても、35歳・55歳の昇給カーブや社宅の有無でどれだけ差がつく？",
        "params": {
            "start_age": 22, "gender": "female", "start_city": "13113",
            "start_assets_man": 50, "gross_p_man": 350, "gross_s_man": 0,
            "married": False, "plan_marry_age": 0, "plan_child_age": 0, "num_children": 0,
            "job_type": "standard", "work_mode": "local_job", "allowance_man_m": 2.0,
            "move_age": 23, "cand_a": "40130", "cand_b": "04100",
            "side_inc_man": 0, "juken": False, "buy_home": False, "mortgage_rate": 1.2,
            "rto_age": 0, "parent_support": False, "car_override": "auto",
            "weights": {"money": 35, "time": 20, "infra": 20, "safety": 15, "conn": 10},
        },
    },
    {
        "id": "uc2_young_change",
        "badge": "UC2 / 26歳・転職",
        "title": "入社数年目の若手（転職検討）",
        "subtitle": "年収400万で都心に住み続ける意味は？足立/多摩・リモート・地方転職を比較",
        "question": "今の年収で渋谷家賃を払い続けると老後どうなる？女性の「25→35歳の壁」も検証。",
        "params": {
            "start_age": 26, "gender": "female", "start_city": "13113",
            "start_assets_man": 150, "gross_p_man": 400, "gross_s_man": 0,
            "married": False, "plan_marry_age": 0, "plan_child_age": 0, "num_children": 0,
            "job_type": "standard", "work_mode": "remote", "allowance_man_m": 2.0,
            "move_age": 27, "cand_a": "40130", "cand_b": "13121",
            "side_inc_man": 0, "juken": False, "buy_home": False, "mortgage_rate": 1.2,
            "rto_age": 0, "parent_support": False, "car_override": "auto",
            "weights": {"money": 35, "time": 25, "infra": 20, "safety": 10, "conn": 10},
        },
    },
    {
        "id": "uc3_pre30_uturn",
        "badge": "UC3 / 29歳・Uターン",
        "title": "30歳手前（結婚・地元回帰を検討）",
        "subtitle": "今すぐ地元へUターン vs 35歳まで東京で昇給→リモート獲得の二段階移住",
        "question": "早く帰ると実は損？ 地元Uターンで「車2台＋賃金低下」をどう回避するか？",
        "params": {
            "start_age": 29, "gender": "male", "start_city": "13113",
            "start_assets_man": 300, "gross_p_man": 550, "gross_s_man": 400,
            "married": False, "plan_marry_age": 31, "plan_child_age": 33, "num_children": 1,
            "job_type": "standard", "work_mode": "remote", "allowance_man_m": 3.0,
            "move_age": 30, "cand_a": "40130", "cand_b": "02203",
            "side_inc_man": 0, "juken": False, "buy_home": False, "mortgage_rate": 1.2,
            "rto_age": 40, "parent_support": True, "car_override": "auto",
            "weights": {"money": 30, "time": 20, "infra": 20, "safety": 15, "conn": 15},
        },
    },
    {
        "id": "uc4_35_crossroads",
        "badge": "UC4 / 35歳・人生の瀬戸際",
        "title": "35歳前後（結婚・子どもの有無の瀬戸際）",
        "subtitle": "独身 vs DINKS vs 子あり（公立/中受）を「お金＋1日自由時間＋充実」で直視",
        "question": "子どもを諦めずに済む街と働き方は？ 子育て期に1日2時間以上の自由時間を守れるか？",
        "params": {
            "start_age": 35, "gender": "male", "start_city": "13113",
            "start_assets_man": 800, "gross_p_man": 650, "gross_s_man": 350,
            "married": True, "plan_marry_age": 0, "plan_child_age": 36, "num_children": 1,
            "job_type": "standard", "work_mode": "remote", "allowance_man_m": 3.0,
            "move_age": 37, "cand_a": "40130", "cand_b": "13202",
            "side_inc_man": 0, "juken": True, "buy_home": False, "mortgage_rate": 1.2,
            "rto_age": 43, "parent_support": False, "car_override": "auto",
            "weights": {"money": 25, "time": 25, "infra": 20, "safety": 15, "conn": 15},
        },
    },
    {
        "id": "uc5_40_prime",
        "badge": "UC5 / 40歳・働き盛り",
        "title": "40歳働き盛り（住宅・教育・介護・副業）",
        "subtitle": "都心マンションの現金破綻・金利上昇・地方Uターン×副業・サイドFIREを検証",
        "question": "渋谷マンションを買うと老後に現金破綻する？ 50歳サイドFIREや60歳移住と徹底比較。",
        "params": {
            "start_age": 40, "gender": "male", "start_city": "13113",
            "start_assets_man": 1500, "gross_p_man": 700, "gross_s_man": 300,
            "married": True, "plan_marry_age": 0, "plan_child_age": 34, "num_children": 1,
            "job_type": "standard", "work_mode": "hybrid_w1_self", "allowance_man_m": 3.0,
            "move_age": 42, "cand_a": "14206", "cand_b": "02203",
            "side_inc_man": 180, "juken": True, "buy_home": True, "mortgage_rate": 1.2,
            "rto_age": 0, "parent_support": True, "car_override": "auto",
            "weights": {"money": 35, "time": 20, "infra": 15, "safety": 15, "conn": 15},
        },
    },
    {
        "id": "uc6_50_fire",
        "badge": "UC6 / 50歳・老後/FIRE",
        "title": "50歳前後（サイドFIRE・親介護・老後移住）",
        "subtitle": "資産6,000万＋軽労働のサイドFIRE vs 完全FIRE（時間過多）、国保＋第9期介護の隠れ地域課税",
        "question": "老後に渋谷で資産が枯渇する？ 車1台化や国保・介護の安い街（つくば・福岡・札幌・八戸）でどう変わる？",
        "params": {
            "start_age": 50, "gender": "male", "start_city": "13113",
            "start_assets_man": 6000, "gross_p_man": 800, "gross_s_man": 250,
            "married": True, "plan_marry_age": 0, "plan_child_age": 0, "num_children": 0,
            "job_type": "standard", "work_mode": "side_fire", "allowance_man_m": 0.0,
            "move_age": 51, "cand_a": "40130", "cand_b": "08220",
            "side_inc_man": 120, "juken": False, "buy_home": False, "mortgage_rate": 1.2,
            "rto_age": 0, "parent_support": False, "car_override": "max1",
            "weights": {"money": 25, "time": 20, "infra": 25, "safety": 20, "conn": 10},
        },
    },
]

GLOSSARY: list[dict] = [
    {
        "term": "純資産の鞘（アービトラージ）",
        "short": "基準の街（例：渋谷区）に住み続けた場合と比べた、将来の純資産（現金＋不動産売却純額）の差額です。",
        "detail": "収入差（都道府県×男女×年齢のリアル賃金カーブ）から、税金・国保/介護保険料・家賃/ローン・物価・車・寒冷地光熱費・教育費・交通費をすべて差し引いた最終差額です。プラスなら「得（鞘）」、マイナスなら「損（逆鞘）」です。",
    },
    {
        "term": "30〜40年マクロ想定（運用1.0%下限・インフレ・年金/介護・2065年人口）",
        "short": "日本の今後30〜40年の人口減少・インフレ・高齢化社会保障を織り込んだ長期ストレステスト機能です。",
        "detail": "資産運用利回りは預金・国債等の保守下限1.0%から5.0%まで調整可能。将来負担増ON時は、①2024年公的年金財政検証ベースのマクロ経済スライド（年金実質-0.45%/年、最大-20%）、②厚労省2040年推計ベースの介護・国保保険料上昇（年+1.4%、最大1.55倍）、③社人研2035→2050年からの2065年（40年後）人口外挿による過疎コスト増・不動産減価を反映し、インフレ調整後の「2026年実質現在価値」も併記します。",
    },
    {
        "term": "全国1,741自治体のデータ鮮度と推計ルール",
        "short": "東京23特別区＋全国の全市町村（1,741基礎自治体）を総務省・厚労省の最新公式統計で網羅しています。",
        "detail": "815市町村は住宅・土地統計調査の市区町村実測家賃を直接採用。統計非公表の小規模926町村は、県庁所在地・23区偏重を避けるため「同県市町村実測の下位四分位×補正係数」で推計し「推計」バッジを明示しています。社人研将来推計の対象外である福島県浜通り等の13市町村は2025年国勢調査をベースに補完しています。",
    },
    {
        "term": "1日自由時間の「逆U字カーブ」（2〜5時間が最適）",
        "short": "自由時間は少なすぎても（2時間未満＝時間貧困）、多すぎても（5時間超で目的無し＝虚無感）幸福度が下がります。",
        "detail": "ペンシルベニア大ウォートン校の Sharif ら（2021年・約3.5万人分析）の実証研究に基づきます。子育て期の東京フル出社は1時間台（レッドゾーン）に陥りやすく、リモートや職住近接で2〜4時間へ戻すと日々のゆとりが劇的に改善します。逆に完全無職の老後・完全FIREは10時間超（時間過多）になりやすく、軽労働や副業（サイドFIRE）の方が幸福度が高くなります。",
    },
    {
        "term": "5つの客観リソース と 2つの幸福アウトカム",
        "short": "お金だけで測ると「子ども＝損」「安い過疎地＝1位」になる歪みを防ぐため、原因（5リソース）と結果（2アウトカム）を分けて評価します。",
        "detail": "【客観5リソース】R1 資産（破綻しない安心・対数飽和）、R2 時間（1日自由時間逆U字）、R3 街の便利さ・体力（2035人口・財政・医師/診療所・商業・公園・交通）、R4 安全・健康（治安・事故・日照・雪）、R5 つながり・受容性（転入率・多様性・家族/実家）。これらから【結果2アウトカム】「A. 日々のゆとり（短期）」と「B. 人生の充実（長期）」を算出します。",
    },
    {
        "term": "含み益破綻（キャッシュフロー破綻）",
        "short": "不動産の評価額を含めた「純資産」は黒字でも、手元の「現金」がマイナスに転落して生活が詰む現象です。",
        "detail": "たとえば40歳で渋谷マンションを購入すると、65歳純資産は黒字に見えても、売却せずに住み続けるとローン・管理修繕費・教育費で手元現金が-8,000万円超の赤字になります。都心購入は「60歳で売却→地方へダウンサイズ」等の出口戦略とセットで考える必要があります。",
    },
    {
        "term": "国保＋第9期介護保険料の「隠れ地域課税」",
        "short": "会社員を辞めてサイドFIRE・自営業・年金生活に入ると、自治体ごとの国保料と介護保険料の差が25年で最大256万円に達します。",
        "detail": "本アプリでは市区町村別の国保1人当たり診療費（地域医療費構造係数）と、厚労省・第9期介護保険料基準月額（2024〜2026年度・全国最高は大阪7,486円 vs 山口5,568円・茨城5,609円・長野5,647円）を実測反映しています。",
    },
    {
        "term": "RTO（出社回帰）リスク",
        "short": "フルリモート前提で遠方へ移住した数年後に、会社の方針変更で出社必須に戻されるリスクです。",
        "detail": "福岡や札幌など遠方だと強制的に地場転職となり、生涯資産が数千万円〜1億円規模で吹き飛びます。小田原・横須賀・多摩・千葉・つくば・守谷など「いざとなれば週1〜2回東京へ通える圏内」が最強の保険になります。",
    },
]


def est_cap_rate(tier: str) -> float:
    return _est_cap_rate(tier)


def monthly_mortgage_pmt(principal: float, annual_rate: float, months: int) -> float:
    if principal <= 0 or months <= 0:
        return 0.0
    r = annual_rate / 12.0
    if r <= 1e-9:
        return principal / months
    return principal * (r * (1 + r) ** months) / ((1 + r) ** months - 1)


def real_wage_curve_num(cn: dict, age: int, gender: str, use_tokyo_curve: bool, job_type: str = "standard") -> float:
    if age >= 65:
        return 0.0
    src = TOKYO_NUM if (use_tokyo_curve or cn["is_tokyo"]) else cn
    if gender == "female":
        f25, f35 = src["f25"], src["f35"]
        f55 = f35 * (1.08 if src is TOKYO_NUM else 1.03)
        pts = ((22, f25 * 0.88), (27, f25), (37, f35), (55, f55), (59, f55 * 0.98), (60, f55 * 0.70), (64, f55 * 0.66))
        ref27 = TOKYO_NUM["f25"]
    else:
        m25, m35, m55 = src["m25"], src["m35"], src["m55"]
        pts = ((22, m25 * 0.86), (27, m25), (37, m35), (55, m55), (59, m55 * 0.97), (60, m55 * 0.68), (64, m55 * 0.64))
        ref27 = TOKYO_NUM["m25"]
    if age <= pts[0][0]:
        val = pts[0][1]
    else:
        val = pts[-1][1]
        for i in range(len(pts) - 1):
            a1, v1 = pts[i]
            a2, v2 = pts[i + 1]
            if a1 <= age <= a2:
                val = (v1 if age == 59 else v2) if (a1 == 59 and a2 == 60) else v1 + (v2 - v1) * ((age - a1) / (a2 - a1))
                break
    idx_val = val / ref27
    if not use_tokyo_curve and not cn["is_tokyo"]:
        tok_val = real_wage_curve_num(cn, age, gender, True, "standard")
        if job_type == "uniform_national":
            return tok_val * (0.91 + (idx_val / max(0.1, tok_val) - 0.60) * 0.22)
        if job_type == "tokyo_premium":
            return idx_val * 0.90
        if job_type == "local_premium":
            return tok_val * min(1.15, 1.0 + (1.0 - idx_val / max(0.1, tok_val)) * 0.35)
    return idx_val


def estimate_net_and_social_num(gross_yen: float, nhi_idx: float, ltc_m: float, age: int, is_nhi: bool = False, is_pension: bool = False) -> tuple[float, float]:
    if gross_yen <= 0:
        return 0.0, 0.0
    ltc_annual = 0.0
    if age >= 65:
        mult = 0.85 if gross_yen < 2_000_000 else (1.25 if gross_yen < 3_500_000 else (1.70 if gross_yen < 5_500_000 else 2.20))
        ltc_annual = ltc_m * mult * 12.0
    if is_pension:
        base_tax = gross_yen * (0.04 if gross_yen <= 2_200_000 else 0.07)
        nhi_actual = min(max(60_000.0, (gross_yen - 1_100_000.0) * 0.095 + 55_000.0), 850_000.0) * nhi_idx
        return max(0.0, gross_yen - base_tax - nhi_actual - ltc_annual), (nhi_actual + ltc_annual)
    if gross_yen <= 1_625_000:
        emp_ded = 550_000.0
    elif gross_yen <= 1_800_000:
        emp_ded = gross_yen * 0.4 - 100_000.0
    elif gross_yen <= 3_600_000:
        emp_ded = gross_yen * 0.3 + 80_000.0
    elif gross_yen <= 6_600_000:
        emp_ded = gross_yen * 0.2 + 440_000.0
    elif gross_yen <= 8_500_000:
        emp_ded = gross_yen * 0.1 + 1_100_000.0
    else:
        emp_ded = 1_950_000.0
    if is_nhi:
        inc = max(0.0, gross_yen * 0.75)
        nhi_actual = min(max(60_000.0, max(0.0, inc - 430_000.0) * 0.11 + 58_000.0), 1_060_000.0) * nhi_idx
        social_ins = nhi_actual + (204_000.0 if age < 60 else 0.0) + ltc_annual
        reg_ins = nhi_actual + ltc_annual
        taxable_it, taxable_res = max(0.0, inc - social_ins - 480_000.0), max(0.0, inc - social_ins - 430_000.0)
    else:
        social_ins = min(gross_yen * 0.148, 1_950_000.0) + ltc_annual
        reg_ins = ltc_annual
        taxable_it = max(0.0, gross_yen - emp_ded - social_ins - 480_000.0)
        taxable_res = max(0.0, gross_yen - emp_ded - social_ins - 430_000.0)
    if taxable_it <= 1_950_000:
        it = taxable_it * 0.05 * 1.021
    elif taxable_it <= 3_300_000:
        it = (taxable_it * 0.10 - 97_500) * 1.021
    elif taxable_it <= 6_950_000:
        it = (taxable_it * 0.20 - 427_500) * 1.021
    elif taxable_it <= 9_000_000:
        it = (taxable_it * 0.23 - 636_000) * 1.021
    elif taxable_it <= 18_000_000:
        it = (taxable_it * 0.33 - 1_536_000) * 1.021
    elif taxable_it <= 40_000_000:
        it = (taxable_it * 0.40 - 2_796_000) * 1.021
    else:
        it = (taxable_it * 0.45 - 4_796_000) * 1.021
    res_tax = taxable_res * 0.10 + 5_000.0
    return max(0.0, gross_yen - social_ins - max(0.0, it) - res_tax), reg_ins


def resolve_city_code(val: str | None, default_code: str = DEFAULT_BASE_CODE) -> str:
    """5桁muni_code または 住所/自治体名文字列から確実に5桁muni_codeへ解決する."""
    s = str(val or "").strip()
    if s in CITIES:
        return s
    if not s:
        return default_code
    r, _, _ = match_address_to_city(s)
    return r["muni_code"]


def match_address_to_city(addr: str) -> tuple[dict, str, bool]:
    """住所文字列または自治体コードから全国1,741自治体マスターを精密照合 -> (row, match_note, exact_matched).

    - 5桁muni_codeが直接渡された場合は即一致
    - 都道府県名を先に検出してスコープを限定するため、「東京都府中市」と「広島県府中市」、
      「北海道札幌市中央区」と「東京都中央区」などを100%正確に区別する
    """
    s = (addr or "").strip().replace(" ", "").replace("　", "")
    if not s:
        return CITIES[DEFAULT_BASE_CODE], "未入力のため基準（東京都渋谷区）を表示", True
    if s in CITIES:
        r = CITIES[s]
        return r, f"市区町村一致（{r['pref_name']} {r['city_name']}）", True

    # 1. 都道府県プレフィックス検出（完全名優先、次に短縮名）
    detected_pref: str | None = None
    s_no_pref = s
    for p in PREF_NAMES:
        if s.startswith(p):
            detected_pref = p
            s_no_pref = s[len(p):]
            break
    if detected_pref is None:
        for sp, full_p in sorted(PREF_SHORT_MAP.items(), key=lambda x: len(x[0]), reverse=True):
            if s.startswith(sp) and len(s) > len(sp):
                # 例: 「青森八戸」「東京府中」「広島府中」など（ただし「青森市」自体は市区町村名なので除外）
                rest = s[len(sp):]
                if not rest.startswith(("市", "町", "村", "区")):
                    detected_pref = full_p
                    s_no_pref = rest
                    break

    def _dup_hint(r: dict, had_pref: bool) -> str:
        if had_pref or r["city_name"] not in DUP_NAMES:
            return ""
        others = [_short_pref(x["pref_name"]) for x in RAW_ROWS if x["city_name"] == r["city_name"] and x["muni_code"] != r["muni_code"]]
        return f" ※同名あり（{'/'.join(others[:3])}は県名付きで指定可）"

    # 2. 都道府県が特定できた場合はその都道府県内を最優先照合
    if detected_pref:
        pref_rows = ROWS_BY_PREF[detected_pref]
        if s_no_pref:
            # Pass 1a: 完全自治体名一致（最長一致・人口順）
            for r in pref_rows:
                if r["city_name"] in s_no_pref:
                    return r, f"市区町村一致（{r['pref_name']} {r['city_name']}）", True
            # Pass 1b: 短縮自治体名一致（末尾の市区町村を除去）
            for r in pref_rows:
                cn = r["city_name"]
                short = cn[:-1] if len(cn) >= 3 and cn[-1] in "市区町村" else cn
                if len(short) >= 2 and short in s_no_pref:
                    return r, f"市区町村一致（{r['pref_name']} {cn}）", True
        rep = PREF_REP[detected_pref]
        return rep, f"県名指定のため代表都市（{detected_pref} {rep['city_name']}）を表示", False

    # 3. 都道府県未指定：全国1,741自治体から最長一致・人口最大優先で照合
    # Pass 2a: 完全自治体名一致
    for r in ROWS_MATCH_ORDER:
        if r["city_name"] in s:
            return r, f"市区町村一致（{r['pref_name']} {r['city_name']}）{_dup_hint(r, False)}", True
    # Pass 2b: 短縮自治体名一致（例: 「八戸」「軽井沢」「渋谷」）
    for r in ROWS_MATCH_ORDER:
        cn = r["city_name"]
        short = cn[:-1] if len(cn) >= 3 and cn[-1] in "市区町村" else cn
        if len(short) >= 2 and short in s:
            return r, f"市区町村一致（{r['pref_name']} {cn}）{_dup_hint(r, False)}", True
    # Pass 2c: 都道府県名のみが含まれる場合
    for p in PREF_NAMES:
        sp = _short_pref(p)
        if p in s or sp in s:
            rep = PREF_REP[p]
            return rep, f"県名指定のため代表都市（{p} {rep['city_name']}）を表示", False

    return CITIES[DEFAULT_BASE_CODE], "一致する自治体が見つからないため渋谷区を表示", False


def lookup_gsi_pinpoint(addr: str) -> dict | None:
    """国土地理院API（無料・キー不要）でピンポイント標高と周囲150m最大勾配を取得."""
    try:
        q = urllib.parse.quote(addr)
        u1 = f"https://msearch.gsi.go.jp/address-search/AddressSearch?q={q}"
        res = json.loads(urllib.request.urlopen(u1, timeout=4).read().decode("utf-8"))
        if not res:
            return None
        lon, lat = res[0]["geometry"]["coordinates"]
        title = res[0]["properties"].get("title", addr)

        def get_elev(la: float, lo: float) -> float | None:
            u = f"https://cyberjapandata2.gsi.go.jp/general/dem/scripts/getelevation.php?lon={lo}&lat={la}&outtype=JSON"
            d = json.loads(urllib.request.urlopen(u, timeout=4).read().decode("utf-8"))
            v = d.get("elevation")
            return float(v) if isinstance(v, (int, float)) else None

        e0 = get_elev(lat, lon)
        slope = None
        if e0 is not None:
            diffs = []
            for dla, dlo in [(0.0015, 0), (-0.0015, 0), (0, 0.0018), (0, -0.0018)]:
                ei = get_elev(lat + dla, lon + dlo)
                if ei is not None:
                    diffs.append(abs(ei - e0) / 165.0 * 100.0)
            slope = round(max(diffs), 1) if diffs else 0.0
        return {
            "title": title, "lat": round(lat, 5), "lon": round(lon, 5),
            "elev_m": round(e0, 1) if e0 is not None else None,
            "slope_pct": slope,
            "hazard_url": f"https://disaportal.gsi.go.jp/maps/?ll={lat:.5f},{lon:.5f}&z=15&base=pale&vs=c1j0l0u0t0h0z0",
            "reinfolib_url": f"https://www.reinfolib.mlit.go.jp/map/?lat={lat:.5f}&lon={lon:.5f}&zoom=15",
        }
    except Exception:
        return None


def analyze_address(payload: dict) -> dict:
    addr = str(payload.get("address", "東京都渋谷区"))
    base_code = resolve_city_code(payload.get("base_city"), DEFAULT_BASE_CODE)
    mortgage_rate = float(payload.get("mortgage_rate", 1.2)) / 100.0
    enable_gsi = bool(payload.get("enable_gsi", True))

    r, match_note, exact = match_address_to_city(addr)
    br = CITIES[base_code]
    mc = r["muni_code"]
    cn = r["city_name"]
    cnum = CITY_NUM[mc]
    sc = CITY_SCORES[mc]
    pop25, pop35, pop50, pop65 = int(r["pop_2025"]), int(r["pop_2035"]), int(r["pop_2050"]), cnum["pop65"]
    pop_chg35 = round((pop35 - pop25) / max(1, pop25) * 100.0, 1)
    pop_chg50 = round((pop50 - pop25) / max(1, pop25) * 100.0, 1)
    pop_chg65 = cnum["pop_chg65"]
    cap = est_cap_rate(r["city_tier"])
    rent_source = r.get("rent_source", "muni")
    climate_source = r.get("climate_source", "pref_cap")

    stages = []
    for label, desc, tatami in [
        ("独身（1K〜1DK）", "約30㎡・単身標準", 18.0),
        ("結婚・DINKS（1LDK〜2LDK）", "約45㎡・夫婦2人", 28.0),
        ("子ども1人（2LDK〜3LDK）", "約63㎡・子育て標準", 39.0),
        ("子ども2人（3LDK〜4LDK）", "約75㎡・個室確保", 46.0),
        ("子ども3人（4LDK〜戸建）", "約86㎡・大家族", 53.0),
    ]:
        m_rent = float(r["rent_per_tatami"]) * tatami * 1.25
        b_rent = float(br["rent_per_tatami"]) * tatami * 1.25
        rent10 = m_rent * 120.0
        diff10 = (b_rent - m_rent) * 120.0
        price = (m_rent * 12.0) / cap
        pmt = monthly_mortgage_pmt(price * 0.90, mortgage_rate, 420)
        stages.append({
            "label": label, "desc": desc, "tatami": int(tatami),
            "monthly_rent_man": round(m_rent / 1e4, 1),
            "rent_10y_man": round(rent10 / 1e4),
            "base_diff_10y_man": round(diff10 / 1e4),
            "est_buy_price_man": round(price / 1e4),
            "monthly_loan_man": round(pmt / 1e4, 1),
        })

    m_slope = round(float(r["wage_m55_k"]) / float(r["wage_m25_k"]), 2)
    f_slope = round(float(r["wage_f35_k"]) / float(r["wage_f25_k"]), 2)

    top20_cut = max(30, int(TOTAL_CITIES * 0.20))
    bot25_cut = int(TOTAL_CITIES * 0.75)

    strengths, cautions = [], []
    if RANK_MAPS["rent_cheap"][mc] <= top20_cut or float(r["rent_per_tatami"]) <= 2200:
        strengths.append(f"家賃水準が全国{RANK_MAPS['rent_cheap'][mc]:,}位／{TOTAL_CITIES:,}自治体（1畳{int(float(r['rent_per_tatami'])):,}円）と低く、リモート維持・年金生活で大きな鞘を取りやすい街です。")
    if sc["sust"] >= 65:
        strengths.append(f"都市持続力スコアが{sc['sust']}点（全国{RANK_MAPS['sust'][mc]:,}位・2035年人口{pop_chg35:+.1f}%）と高く、10〜20年後も街のインフラと資産価値が保たれやすいです。")
    if RANK_MAPS["doctors"][mc] <= top20_cut:
        strengths.append(f"医療体制が充実（医師数 {r['doctors_per_100k']}人/10万人・全国{RANK_MAPS['doctors'][mc]:,}位）しており、子育て・老後とも安心感があります。")
    if sc["r4_safety"] >= 76:
        strengths.append(f"安全・健康環境が全国{RANK_MAPS['r4_safety'][mc]:,}位（治安・事故・日照・気候の総合バランスが良好）です。")
    if sc["r5_openness"] >= 70:
        strengths.append(f"転入率{r['inmigration_rate_pct']}%/年（受容性 全国{RANK_MAPS['r5_openness'][mc]:,}位）と高く、移住者・よそ者でも馴染みやすい開放的な街です。")
    if cnum["mom_gap"] >= 0.30 and cnum["jp_net_mig"] > 0:
        strengths.append(f"直近の人口動態が好調：日本人純移動 {cnum['jp_net_mig']:+.2f}%/年・実績総増減 {cnum['actual_yr']:+.2f}%/年と、社人研推計（{cnum['ipss_yr']:+.2f}%/年）を年{cnum['mom_gap']:+.2f}pt上振れしています。")

    if rent_source == "pref_est":
        cautions.append("小規模町村のため総務省「住宅・土地統計調査」の市区町村別家賃が非公表です。同県市町村実測の下位四分位から推計家賃を表示しています。")
    if cnum["mom_gap"] <= -0.35:
        cautions.append(f"人口減少の上振れリスク：直近実績の総増減 {cnum['actual_yr']:+.2f}%/年（日本人純移動 {cnum['jp_net_mig']:+.2f}%・自然 {cnum['nat_chg']:+.2f}%）が社人研推計（{cnum['ipss_yr']:+.2f}%/年）より年{abs(cnum['mom_gap']):.2f}pt下振れしています。持ち家購入は出口リスクに要注意。")
    if (cnum["net_mig"] - cnum["jp_net_mig"]) >= 0.45:
        cautions.append(f"総純移動（{cnum['net_mig']:+.2f}%）と日本人純移動（{cnum['jp_net_mig']:+.2f}%）の乖離が大きく、外国人転入が人口を下支えしている構造です。")
    if r.get("note") and "社人研" in r.get("note", ""):
        cautions.append("社人研の将来推計人口対象外地域のため、2025年国勢調査をベースに将来人口を推計しています。")
    if m_slope < 1.58 and r["pref_name"] != "東京都":
        cautions.append(f"男性の25→55歳賃金伸び率が{m_slope}倍（東京1.83倍）と緩やか。30〜40代で地場転職すると生涯収入が大きく落ちるため、リモート維持・全国一律職・副業との組み合わせが重要です。")
    if f_slope < 1.12 and r["pref_name"] != "東京都":
        cautions.append(f"女性の25→35歳賃金伸び率が{f_slope}倍（東京1.27倍）と頭打ち傾向。一般職での早期地場転職は慎重な比較が必要です。")
    if int(r["default_cars_family"]) >= 2:
        cautions.append("家族では車2台（維持費約91万円/年）が標準想定。駅近に住んで車1台以下に抑えられると、老後・子育て資金が大幅に改善します。")
    if int(r["snow_days_yr"]) >= 45:
        cautions.append(f"年間雪日数が{r['snow_days_yr']}日・寒冷光熱費{int(r['climate_energy_monthly_yen']):,}円/月と冬の負担が大きめ。除雪・暖房費を織り込んで検討してください。")
    if int(r["ltc_base_monthly_yen"]) >= 6600 or RANK_MAPS["nhi_cheap"][mc] >= bot25_cut:
        cautions.append(f"サイドFIRE・老後の国保＋第9期介護保険料（基準{int(r['ltc_base_monthly_yen']):,}円/月・国保安さ{RANK_MAPS['nhi_cheap'][mc]:,}位）がやや高めです。")
    if sc["r5_openness"] < 45:
        cautions.append(f"転入率{r['inmigration_rate_pct']}%/年と地元定着型コミュニティ。縁故（実家等）がない場合は、事前に短期滞在で相性を確かめるのが安全です。")
    if sc["sust"] < 35:
        cautions.append(f"都市持続力スコアが{sc['sust']}点（2035年人口 {pop_chg35:+.1f}%）と低水準。住宅購入は出口（売却・賃貸）が厳しくなりやすいため、賃貸・リノベ前提が安全です。")
    if not strengths:
        strengths.append(f"{r['city_tier']}として標準的な生活コストとインフラのバランスを持っています。")

    gsi_query = f"{r['pref_name']}{cn}" if (addr in CITIES) else addr
    gsi = lookup_gsi_pinpoint(gsi_query) if enable_gsi else None

    st_fam = stages[2]  # 子ども1人(2LDK〜3LDK)
    share_text = (
        f"【全国1,741自治体 診断カルテ】{r['pref_name']} {cn}（人口{pop25:,}人 → 2065年推計{pop_chg65:+.1f}%）\n"
        f"・家賃(子1人2-3LDK)：月{st_fam['monthly_rent_man']}万円（{CITY_LABEL[base_code]}比 10年で{st_fam['base_diff_10y_man']:+,}万円）\n"
        f"・街の便利さ：{sc['r3_infra']}点（全国{RANK_MAPS['r3_infra'][mc]:,}位）｜持続力：{sc['sust']}点（{RANK_MAPS['sust'][mc]:,}位）\n"
        f"・医師数：{r['doctors_per_100k']}人/10万（{RANK_MAPS['doctors'][mc]:,}位）｜安全・気候：{sc['r4_safety']}点（{RANK_MAPS['r4_safety'][mc]:,}位）\n"
        f"・第9期介護基準：{int(r['ltc_base_monthly_yen']):,}円/月｜男性賃金伸び：{m_slope}倍（東京1.83倍）\n"
        f"#地理的アービトラージ #全国1741自治体 #{cn}"
    )

    return {
        "muni_code": mc, "city_name": cn, "pref_name": r["pref_name"], "city_tier": r["city_tier"],
        "region_block": r["region_block"], "match_note": match_note, "exact_matched": exact,
        "total_cities": TOTAL_CITIES, "base_city_label": CITY_LABEL[base_code],
        "rent_per_tatami": int(float(r["rent_per_tatami"])),
        "rent_source": rent_source, "climate_source": climate_source, "note": r.get("note", ""),
        "stages": stages,
        "scores": {
            "r3_infra": sc["r3_infra"], "r3_rank": RANK_MAPS["r3_infra"][mc],
            "r4_safety": sc["r4_safety"], "r4_rank": RANK_MAPS["r4_safety"][mc],
            "r5_openness": sc["r5_openness"], "r5_rank": RANK_MAPS["r5_openness"][mc],
            "sust": sc["sust"], "sust_rank": RANK_MAPS["sust"][mc],
            "medical": sc["medical_score"], "amenity": sc["amenity_score"],
            "crime": sc["crime_score"], "climate": sc["climate_score"],
        },
        "metrics": {
            "pop_2025": pop25, "pop_2035": pop35, "pop_2050": pop50, "pop_2065": pop65,
            "pop_chg35": pop_chg35, "pop_chg50": pop_chg50, "pop_chg65": pop_chg65,
            "fiscal_idx": float(r["fiscal_idx"]),
            "doctors_per_100k": float(r["doctors_per_100k"]), "doctors_rank": RANK_MAPS["doctors"][mc],
            "clinics_per_100k": float(r["clinics_per_100k"]),
            "emerg_per_100k": float(r["emerg_per_100k"]),
            "retail_per_1k": float(r["retail_per_1k"]), "restaurants_per_1k": float(r["restaurants_per_1k"]),
            "park_m2_per_person": float(r["park_m2_per_person"]), "libraries_per_1m": float(r["libraries_per_1m"]),
            "crime_per_1k": float(r["crime_per_1k"]), "crime_rank": RANK_MAPS["crime_safe"][mc],
            "traffic_acc_per_100k": float(r["traffic_acc_per_100k"]),
            "sunshine_hours_yr": int(r["sunshine_hours_yr"]), "snow_days_yr": int(r["snow_days_yr"]),
            "avg_temp_c": float(r["avg_temp_c"]),
            "inmigration_rate_pct": float(r["inmigration_rate_pct"]),
            "outmigration_rate_pct": float(r.get("outmigration_rate_pct", r["inmigration_rate_pct"])),
            "net_migration_rate_pct": cnum["net_mig"],
            "jp_net_migration_rate_pct": cnum["jp_net_mig"],
            "natural_change_rate_pct": cnum["nat_chg"],
            "actual_pop_yr_pct": cnum["actual_yr"],
            "ipss_pop_yr_pct": cnum["ipss_yr"],
            "momentum_gap_pct": cnum["mom_gap"],
            "foreign_per_100k": int(r["foreign_per_100k"]),
            "tfr_pref": float(r["tfr_pref"]), "cpi_ex_housing": float(r["cpi_ex_housing"]),
            "cars_single": int(r["default_cars_single"]), "cars_family": int(r["default_cars_family"]),
            "climate_energy_yen": int(r["climate_energy_monthly_yen"]),
            "wage_m25_k": float(r["wage_m25_k"]), "wage_m35_k": float(r["wage_m35_k"]), "wage_m55_k": float(r["wage_m55_k"]),
            "wage_f25_k": float(r["wage_f25_k"]), "wage_f35_k": float(r["wage_f35_k"]),
            "m_slope": m_slope, "f_slope": f_slope,
            "nhi_med_man": round(int(r["nhi_med_per_person_yen"]) / 1e4, 1),
            "nhi_rank": RANK_MAPS["nhi_cheap"][mc],
            "ltc_base_yen": int(r["ltc_base_monthly_yen"]),
            "sex_ratio_20_34": cnum["sex_ratio_20_34"],
            "cohort_f_25to30_pct": cnum["cohort_f_25to30_pct"],
            "cohort_f_30to35_pct": cnum["cohort_f_30to35_pct"],
            "cohort_child_25to39_pct": cnum["cohort_child_25to39_pct"],
            "cohort_senior_55to60_pct": cnum["cohort_senior_55to60_pct"],
        },
        "strengths": strengths, "cautions": cautions, "gsi": gsi, "share_text": share_text,
    }


# 貯蓄・支出スタイル定義: (黒字余剰からのゆとり・突発費消費率, 日々のゆとり加算, 表示名)
SPEND_STYLES: dict[str, tuple[float, float, str]] = {
    "frugal": (0.10, 0.0, "堅実貯蓄(余剰10%ゆとり費)"),
    "standard": (0.25, 1.0, "標準バランス(余剰25%ゆとり費)"),
    "enjoy": (0.40, 2.8, "体験重視(余剰40%ゆとり費)"),
}


def rank_cities(payload: dict) -> dict:
    base_code = resolve_city_code(payload.get("start_city"), DEFAULT_BASE_CODE)
    area = str(payload.get("area_filter", "all"))
    age0 = int(payload.get("start_age", 35))
    gender = str(payload.get("gender", "male"))
    s_gen = "male" if gender == "female" else "female"
    married = bool(payload.get("married", True))
    n_ch = int(payload.get("num_children", 1)) if married else 0
    work_mode = str(payload.get("work_mode", "remote"))
    job_type = str(payload.get("job_type", "standard"))
    gp_man = float(payload.get("gross_p_man", 650))
    gs_man = float(payload.get("gross_s_man", 350)) if married else 0.0
    init_man = float(payload.get("start_assets_man", 800))
    allow_m = float(payload.get("allowance_man_m", 3.0)) * 10_000.0
    juken = bool(payload.get("juken", False))
    buy_home = bool(payload.get("buy_home", False))
    m_rate = float(payload.get("mortgage_rate", 1.2)) / 100.0
    car_override = str(payload.get("car_override", "auto"))
    min_sust = float(payload.get("min_sust", 0))
    inv_ret = max(0.01, min(0.06, float(payload.get("invest_return_pct", 2.0)) / 100.0))
    inf_rate = max(0.0, min(0.04, float(payload.get("inflation_pct", 1.5)) / 100.0))
    aging_on = bool(payload.get("macro_aging_pressure", True))
    spend_style = str(payload.get("spend_style", "standard"))
    surplus_spend_rate, spend_hed_bonus, _ = SPEND_STYLES.get(spend_style, SPEND_STYLES["standard"])
    weights = payload.get("weights") or {"money": 35, "time": 20, "infra": 20, "safety": 15, "conn": 10}
    wm_w = float(weights.get("money", 35))
    wt_w = float(weights.get("time", 20))
    wi_w = float(weights.get("infra", 20))
    ws_w = float(weights.get("safety", 15))
    wc_w = float(weights.get("conn", 10))
    w_sum = max(1.0, wm_w + wt_w + wi_w + ws_w + wc_w)

    is_senior = age0 >= 65
    is_fire = work_mode == "side_fire"
    tatami = 18.0 if not married else (28.0 if n_ch == 0 else 32.0 + n_ch * 7.0)
    base_liv_yr = (130_000.0 if not married else (190_000.0 if n_ch == 0 else 195_000.0 + n_ch * 42_000.0)) * 12.0
    ch_ages_5 = [5] * n_ch
    inf_arr = [(1.0 + inf_rate) ** t for t in range(10)]
    rinf_arr = [(1.0 + inf_rate * 0.55) ** t for t in range(10)]
    w_inf_tok = [(1.0 + max(0.005, inf_rate * 0.65)) ** t for t in range(10)]
    w_inf_loc = [(1.0 + max(0.003, inf_rate * 0.45)) ** t for t in range(10)]
    pen_slide_arr = [max(0.80, 1.0 - 0.0045 * t) if aging_on else 1.0 for t in range(10)]
    ins_age_arr = [min(1.55, 1.014 ** t) if aging_on else 1.0 for t in range(10)]
    tok_p_arr = [max(0.2, real_wage_curve_num(TOKYO_NUM, age0 + t, gender, True, "standard")) for t in range(10)]
    tok_s_arr = [max(0.2, real_wage_curve_num(TOKYO_NUM, age0 + t, s_gen, True, "standard")) for t in range(10)]
    # 住宅ローン10年残債係数（金利のみ依存・全自治体共通で1回だけ計算）
    loan_unit_pmt_yr = monthly_mortgage_pmt(1.0, m_rate, 420) * 12.0 if buy_home else 0.0
    loan_rem_factor = 1.0
    if buy_home:
        pmt_m_u = loan_unit_pmt_yr / 12.0
        for _ in range(120):
            loan_rem_factor = max(0.0, loan_rem_factor * (1.0 + m_rate / 12.0) - pmt_m_u)

    # 都道府県×10年の手取り収入をキャッシュ（47都道府県分のみ計算し1,741自治体で再利用 → 超高速化）
    net_inc_cache: dict[tuple[str, bool, bool], list[tuple[float, float]]] = {}

    def get_yearly_inc(cn: dict, use_tok: bool) -> list[tuple[float, float]]:
        # 国保/年金は市区町村固有のnhi_idxを使うため、会社員(age<65かつ非FIRE)のみ県単位キャッシュ可
        if (not is_fire) and (age0 + 9 < 65):
            key = (cn["pref_name"], use_tok, False)
            cached = net_inc_cache.get(key)
            if cached is not None:
                return cached
        else:
            key = None

        nhi_i, ltc_m = cn["nhi_idx"], cn["ltc_m"]
        out_inc: list[tuple[float, float]] = []
        w_arr = w_inf_tok if use_tok else w_inf_loc
        for t in range(10):
            age = age0 + t
            ins_m = ins_age_arr[t]
            if age >= 65:
                pen_m = inf_arr[t] * pen_slide_arr[t]
                gp, gs = (2_000_000.0 if married else 2_100_000.0) * pen_m, (1_200_000.0 if married else 0.0) * pen_m
                np_, _ = estimate_net_and_social_num(gp, nhi_i * ins_m, ltc_m * ins_m, age, is_pension=True)
                ns_, _ = estimate_net_and_social_num(gs, nhi_i * ins_m, ltc_m * ins_m, age, is_pension=True) if married else (0.0, 0.0)
                out_inc.append((np_ + ns_, 0.0))
            elif is_fire:
                gp, gs = 2_500_000.0 * w_arr[t], (1_000_000.0 * w_arr[t] if married else 0.0)
                np_, _ = estimate_net_and_social_num(gp, nhi_i * ins_m, ltc_m * ins_m, age, is_nhi=True)
                ns_, _ = estimate_net_and_social_num(gs, nhi_i * ins_m, ltc_m * ins_m, age, is_nhi=True) if married else (0.0, 0.0)
                out_inc.append((np_ + ns_, 0.0))
            else:
                if use_tok:
                    p_rat, s_rat = 1.0, 1.0
                else:
                    p_rat = real_wage_curve_num(cn, age, gender, False, job_type) / tok_p_arr[t]
                    s_rat = (real_wage_curve_num(cn, age, s_gen, False, "standard") / tok_s_arr[t]) * 0.85
                gp = gp_man * 10_000.0 * p_rat * w_arr[t]
                gs = (gs_man * 10_000.0 * s_rat * w_arr[t]) if married else 0.0
                np_, _ = estimate_net_and_social_num(gp, nhi_i * ins_m, ltc_m * ins_m, age, is_nhi=False)
                ns_, _ = estimate_net_and_social_num(gs, nhi_i * ins_m, ltc_m * ins_m, age, is_nhi=False) if married else (0.0, 0.0)
                ben = allow_m * 12.0 if (use_tok and age < 60) else 0.0
                out_inc.append((np_ + ns_, ben))
        if key is not None:
            net_inc_cache[key] = out_inc
        return out_inc

    def eval_one(cn: dict, is_base: bool) -> dict:
        mc = cn["muni_code"]
        cars = cn["cars_s"] if (not married or is_senior) else cn["cars_f"]
        if car_override == "max1":
            cars = min(1, cars)
        elif car_override == "zero":
            cars = 0
        use_tok = is_base or is_fire or is_senior or work_mode in ("remote", "hybrid_w1_self") or cn["is_tokyo"]
        nw = init_man * 10_000.0
        m_rent = cn["rent"] * tatami * 1.25
        prop_p = (m_rent * 12.0) / cn["cap"]
        pmt_yr = prop_p * 0.90 * loan_unit_pmt_yr if buy_home else 0.0
        if buy_home:
            nw -= prop_p * 0.16

        inc_series = get_yearly_inc(cn, use_tok)
        liv0 = base_liv_yr * cn["cpi_ex"]
        car0 = cars * 456_000.0
        clim0 = cn["clim_yr"]
        trav0 = (cn["rt_yen"] * 48.0) if ((not is_base) and work_mode == "hybrid_w1_self") else 0.0
        juk = (1_200_000.0 * n_ch) if (juken and n_ch > 0 and cn["is_juken_pref"]) else 0.0
        rent_yr0 = m_rent * 12.0
        y1_cf = 0.0

        for t in range(10):
            inf = inf_arr[t]
            rinf = rinf_arr[t]
            net_inc, ben = inc_series[t]
            depop_m = 1.0 + (cn["depop_drag_max"] * (t / 30.0) if aging_on else 0.0)
            housing = (pmt_yr + prop_p * 0.014 * inf) if buy_home else (rent_yr0 * rinf)
            cf = net_inc + ben - (housing + (liv0 * depop_m + car0 + clim0) * inf + trav0 * rinf + juk)
            if cf > 0:
                cf *= (1.0 - surplus_spend_rate)
            if t == 0:
                y1_cf = cf
            nw = nw * (1.0 + inv_ret) + cf if nw > 0 else nw + cf

        if buy_home:
            nw += prop_p * cn["ret10"] * 0.97 - (prop_p * 0.90 * loan_rem_factor)

        sc = CITY_SCORES[mc]
        days = 0.0 if (is_senior or is_fire or ((not is_base) and work_mode == "remote")) else (1.0 if ((not is_base) and work_mode == "hybrid_w1_self") else (3.0 if is_base else 4.0))
        eff_c = cn["comm_rt"] * (0.65 if cn["is_core23"] else 1.0)
        if (not is_base) and work_mode == "hybrid_w1_self" and not cn["is_tokyo"]:
            if cn["is_tokyo_island"]:
                eff_c = max(eff_c, 360.0)
            elif cn["rt_yen"] >= 15000.0:
                eff_c = max(eff_c, 220.0)
            else:
                eff_c = max(eff_c, 110.0)
        fh, has_p = wb.calc_daily_free_hours(
            cn["sleep_m"], cn["work_m"], eff_c, days,
            "side_fire" if is_fire else work_mode, age0, married, ch_ages_5,
        )
        r1 = wb.score_money_10y(nw, init_man * 10_000.0, y1_cf)
        r2 = wb.score_free_time_sharif(fh, has_p)
        r3, r4 = sc["r3_infra"], sc["r4_safety"]
        r5 = wb.score_connection(sc["r5_openness"], married, n_ch, age0, False, not is_senior)
        custom = (wm_w * r1 + wt_w * r2 + wi_w * r3 + ws_w * r4 + wc_w * r5) / w_sum
        ch_eud_b = (3.0 if n_ch == 2 else (4.5 if n_ch >= 3 else 0.0)) if nw > 0 else 0.0
        outs = wb.compute_outcomes(
            r1, r1, r2, r3, r4, r5,
            autonomy_score=86.0 if (work_mode == "remote" or is_fire) else 62.0,
            hedonic_bonus=spend_hed_bonus if y1_cf > 0 else 0.0,
            eudaimonic_bonus=ch_eud_b,
        )
        return {
            "muni_code": mc, "city_name": cn["city_name"], "label": cn["label"],
            "pref_name": cn["pref_name"], "region_block": cn["region_block"],
            "city_tier": cn["city_tier"], "rent_source": cn["rent_source"],
            "pop_2025": cn["pop25"], "is_base": is_base,
            "nw_10y_man": round(nw / 1e4), "y1_cf_man": round(y1_cf / 1e4),
            "rent_monthly_man": round(m_rent / 1e4, 1), "cars": cars,
            "free_h": round(fh, 1), "sust": sc["sust"],
            "r1": round(r1, 1), "r2": round(r2, 1), "r3": r3, "r4": r4, "r5": r5,
            "hedonic": outs["hedonic"], "eudaimonic": outs["eudaimonic"],
            "overall": outs["overall"], "custom_score": round(custom, 1),
        }

    base_ev = eval_one(CITY_NUM[base_code], True)
    results = []
    for cn in CITY_NUM.values():
        mc = cn["muni_code"]
        if area != "all":
            if area == "tokyo" and cn["pref_name"] != "東京都":
                continue
            elif area == "kanagawa" and cn["pref_name"] != "神奈川県":
                continue
            elif area == "osaka" and cn["pref_name"] != "大阪府":
                continue
            elif area == "hokkaido" and cn["pref_name"] != "北海道":
                continue
            elif area == "tohoku" and cn["region_block"] != "東北":
                continue
            elif area == "kanto" and cn["region_block"] != "関東":
                continue
            elif area == "chubu" and cn["region_block"] != "中部":
                continue
            elif area == "kinki" and cn["region_block"] != "近畿":
                continue
            elif area == "chugoku_shikoku" and cn["region_block"] not in ("中国", "四国"):
                continue
            elif area == "kyushu" and cn["region_block"] != "九州・沖縄":
                continue
        if mc != base_code and CITY_SCORES[mc]["sust"] < min_sust:
            continue
        ev = base_ev if mc == base_code else eval_one(cn, False)
        ev = {**ev, "delta_nw_man": ev["nw_10y_man"] - base_ev["nw_10y_man"]}
        results.append(ev)

    if wm_w > 0 and (wt_w + wi_w + ws_w + wc_w) == 0:
        results.sort(key=lambda x: (x["delta_nw_man"], x["custom_score"]), reverse=True)
    else:
        results.sort(key=lambda x: (x["custom_score"], x["delta_nw_man"]), reverse=True)

    for idx, item in enumerate(results, 1):
        item["rank"] = idx

    top = results[0] if results else base_ev
    best_money = max(results, key=lambda x: x["delta_nw_man"]) if results else base_ev
    wins_money = sum(1 for x in results if not x["is_base"] and x["delta_nw_man"] > 0)
    total_other = sum(1 for x in results if not x["is_base"])
    base_label = CITY_LABEL[base_code]

    commentary = [
        f"対象 {len(results):,}自治体中の1位は **{top['city_name']}（{top['pref_name']}）**（スコア {top['custom_score']}点・{base_label}比 {top['delta_nw_man']:+,}万円・1日自由時間 {top['free_h']}h）です。",
        f"純粋なお金（10年純資産）の最大鞘は **{best_money['city_name']}（{best_money['pref_name']}・{best_money['delta_nw_man']:+,}万円）**。対象{total_other:,}自治体中、**{wins_money:,}自治体**が{base_label}よりお金が残ります。",
    ]
    if work_mode == "local_job" and wins_money < max(1, total_other * 0.25):
        commentary.append("地場転職では地方の賃金低下が家賃安を上回りやすく、大半の地方が「逆鞘」になります。フルリモート・全国一律職・または都内近郊への移動を検討すると結果が劇的に変わります。")
    if top["muni_code"] != best_money["muni_code"]:
        commentary.append(f"お金1位の{best_money['city_name']}（街{best_money['r3']}・安全{best_money['r4']}）より、{top['city_name']}（街{top['r3']}・安全{top['r4']}）が上位に入ったのは、価値観スライダーがインフラ・時間・安全のバランスを評価したためです。")

    # 散布図用：1,741点をそのままSVGに描くと重くなるため、上位30＋基準＋主要都市＋均等間引きで約240点に代表抽出
    scatter_codes: set[str] = set()
    scatter_items: list[dict] = []
    landmark_codes = {
        "13113", "13203", "13121", "27100", "23100", "40130", "34100",
        "01100", "08220", "02203", "14206", "04100", "20321", "47201",
    }

    def _add_sc(item: dict) -> None:
        if item["muni_code"] not in scatter_codes:
            scatter_codes.add(item["muni_code"])
            scatter_items.append({
                "muni_code": item["muni_code"], "city_name": item["city_name"],
                "label": item["label"], "pref_name": item["pref_name"],
                "delta_nw_man": item["delta_nw_man"], "custom_score": item["custom_score"],
                "overall": item["overall"], "sust": item["sust"], "is_base": item["is_base"],
            })

    for x in results[:30]:
        _add_sc(x)
    _add_sc({**base_ev, "delta_nw_man": 0})
    for x in results:
        if x["is_base"] or x["muni_code"] == best_money["muni_code"] or x["muni_code"] in landmark_codes or x["pop_2025"] >= 350_000:
            _add_sc(x)
    if len(results) <= 240:
        for x in results:
            _add_sc(x)
    else:
        remain = [x for x in results if x["muni_code"] not in scatter_codes]
        budget = max(40, 240 - len(scatter_items))
        step = max(1, len(remain) // budget)
        for i in range(0, len(remain), step):
            _add_sc(remain[i])

    return {
        "base": {**base_ev, "delta_nw_man": 0},
        "total_count": len(results),
        "wins_money": wins_money,
        "top20": results[:25],
        "scatter": scatter_items,
        "scatter_sampled": len(scatter_items) < len(results),
        "commentary": commentary,
    }


def simulate_life_tree(payload: dict) -> dict:
    persona_id = str(payload.get("persona_id", ""))
    start_age = max(20, min(64, int(payload.get("start_age", 35))))
    gender = str(payload.get("gender", "male"))
    s_gen = "male" if gender == "female" else "female"
    start_code = resolve_city_code(payload.get("start_city"), DEFAULT_BASE_CODE)
    start_label = CITY_LABEL[start_code]
    start_assets = float(payload.get("start_assets_man", 800)) * 10_000.0
    gp0 = float(payload.get("gross_p_man", 650)) * 10_000.0
    gs0 = float(payload.get("gross_s_man", 350)) * 10_000.0
    married_now = bool(payload.get("married", True))
    plan_marry_age = int(payload.get("plan_marry_age", 0))
    plan_child_age = int(payload.get("plan_child_age", 0))
    num_ch_plan = max(0, min(3, int(payload.get("num_children", 1))))
    if plan_child_age == 0 and num_ch_plan > 0:
        if married_now:
            plan_child_age = (start_age - 4) if start_age >= 38 else (start_age + 1)
        elif plan_marry_age > start_age:
            plan_child_age = plan_marry_age + 2
    job_type = str(payload.get("job_type", "standard"))
    allow_m = float(payload.get("allowance_man_m", 3.0)) * 10_000.0
    move_age = max(start_age, min(65, int(payload.get("move_age", start_age + 2))))
    cand_a_code = resolve_city_code(payload.get("cand_a"), "40130")
    cand_b_code = resolve_city_code(payload.get("cand_b"), "02203")
    cand_a_lbl = CITY_LABEL[cand_a_code]
    cand_b_lbl = CITY_LABEL[cand_b_code]
    side_inc_yr = float(payload.get("side_inc_man", 0)) * 10_000.0
    juken_on = bool(payload.get("juken", False))
    m_rate = float(payload.get("mortgage_rate", 1.2)) / 100.0
    rto_age = int(payload.get("rto_age", 0))
    parent_sup = bool(payload.get("parent_support", False))
    car_override = str(payload.get("car_override", "auto"))
    # 30〜40年マクロ前提（運用利回りは1.0%下限を厳格適用）
    inv_ret = max(0.01, min(0.06, float(payload.get("invest_return_pct", 2.0)) / 100.0))
    inf_rate = max(0.0, min(0.04, float(payload.get("inflation_pct", 1.5)) / 100.0))
    aging_on = bool(payload.get("macro_aging_pressure", True))
    spend_style = str(payload.get("spend_style", "standard"))
    surplus_spend_rate, spend_hed_bonus, spend_lbl = SPEND_STYLES.get(spend_style, SPEND_STYLES["standard"])
    w_tok_rate = max(0.005, inf_rate * 0.65)
    w_loc_rate = max(0.003, inf_rate * 0.45)
    yrs_to_75 = max(1, 75 - start_age)
    deflator_75 = (1.0 + inf_rate) ** yrs_to_75

    def run_branch(
        bid: str, label: str, tag: str,
        to_code: str | None = None, wm: str = "office_tokyo", mv_age: int = 99,
        branch_job: str = job_type, juken: bool = juken_on,
        buy: bool = False, buy_mult: float = 1.0, buy_age: int = 0, rate_hike_age: int = 99,
        side_yr: float = 0.0, p_sup: bool = False, rto_a: int = 99,
        fire_age: int = 99, full_fire_age: int = 99,
        care_quit_age: int = 99, allow_override_m: float | None = None,
        force_single: bool = False, force_no_child: bool = False,
        force_married_child: bool = False, override_num_children: int | None = None,
        custom_marry_age: int = 0, custom_child_age: int = 0,
    ) -> dict:
        cn = CITY_NUM[start_code]
        p_scale = gp0 / max(0.3, real_wage_curve_num(cn, start_age, gender, True))
        married = (not force_single) and married_now
        s_scale = (gs0 / max(0.3, real_wage_curve_num(cn, start_age, s_gen, True))) if (married and gs0 > 0) else 0.0
        n_ch_eff = override_num_children if override_num_children is not None else max(1, num_ch_plan)
        children: list[int] = []
        if not force_single and not force_no_child:
            if married and plan_child_age > 0 and plan_child_age <= start_age and custom_child_age == 0:
                for k in range(n_ch_eff):
                    children.append(plan_child_age + k * 2)

        cur_wm = "office_tokyo"
        cur_job = branch_job
        cur_rate = m_rate
        cur_allow = allow_override_m if allow_override_m is not None else allow_m
        cash = float(start_assets)
        min_cash, min_cash_age = cash, start_age
        owns, h_val, l_bal, l_rem, h_cn = False, 0.0, 0.0, 0, None
        side_active = 0.0
        total_commute_h = 0.0
        total_reg_ins = 0.0
        cum_income = 0.0
        cum_housing = 0.0
        cum_edu = 0.0
        cum_car_clim = 0.0
        yr_r2, yr_r3, yr_r4, yr_r5, yr_hed, yr_eud, yr_fh, yr_ch_fh = [], [], [], [], [], [], [], []
        series: list[dict] = []
        snaps: dict[int, float] = {}

        eff_marry_age = 0 if force_single else (custom_marry_age if custom_marry_age > start_age else (plan_marry_age if (not married and plan_marry_age > start_age) else (start_age + 2 if (force_married_child and not married) else 0)))
        eff_child_age = 0 if (force_single or force_no_child) else (custom_child_age if custom_child_age > start_age else (plan_child_age if plan_child_age > start_age else (max(start_age + 1, eff_marry_age + 2) if (force_married_child and not children) else (start_age + 1 if (override_num_children and married and not children) else 0))))

        for idx, age in enumerate(range(start_age, 76)):
            inf = (1.0 + inf_rate) ** idx
            rinf = (1.0 + inf_rate * 0.55) ** idx
            ins_age_m = min(1.55, 1.014 ** idx) if aging_on else 1.0
            pen_slide = max(0.80, 1.0 - 0.0045 * idx) if aging_on else 1.0
            depop_m = 1.0 + (cn["depop_drag_max"] * min(1.0, idx / 30.0) if aging_on else 0.0)
            ot = 0.0
            if eff_marry_age and age == eff_marry_age and not married:
                married = True
                sg_init = gs0 if gs0 > 0 else 3_500_000.0
                s_scale = sg_init / max(0.3, real_wage_curve_num(cn, age, s_gen, True))
                ot -= 1_500_000.0
            if eff_child_age and age == eff_child_age and married and not children:
                for k in range(n_ch_eff):
                    children.append(age + k * 2)
            if to_code and age == mv_age:
                if owns:
                    ot += h_val * 0.97 - l_bal
                    owns, h_val, l_bal, l_rem, h_cn = False, 0.0, 0.0, 0, None
                cn = CITY_NUM[to_code]
                cur_wm = wm
                ot -= 350_000.0 if start_age <= 27 else 500_000.0
                side_active = side_yr
                if wm == "local_job":
                    cur_allow = 0.0
                if buy and (buy_age == 0 or buy_age == age):
                    tat = 40.0
                    pr = (cn["rent"] * tat * 1.25 * rinf * 12.0) / cn["cap"] * buy_mult
                    ot -= pr * 0.16
                    owns, h_val, l_bal, l_rem, h_cn = True, pr, pr * 0.90, 420, cn
            elif buy and buy_age > 0 and age == buy_age and not owns:
                tat = 40.0
                pr = (cn["rent"] * tat * 1.25 * rinf * 12.0) / cn["cap"] * buy_mult
                ot -= pr * 0.16
                owns, h_val, l_bal, l_rem, h_cn = True, pr, pr * 0.90, 420, cn
            elif buy and buy_age == 0 and to_code is None and age == start_age + 1 and not owns:
                tat = 38.0
                pr = (cn["rent"] * tat * 1.25 * rinf * 12.0) / cn["cap"] * buy_mult
                ot -= pr * 0.16
                owns, h_val, l_bal, l_rem, h_cn = True, pr, pr * 0.90, 420, cn
            if age == rate_hike_age:
                cur_rate = 0.025
            if age == care_quit_age:
                p_scale *= 0.60
            if rto_a and age == rto_a and cur_wm == "remote":
                if cn["pref_name"] in TOKYO_COMMUTABLE_PREFS or cn["muni_code"] in TOKYO_COMMUTABLE_EXTRA_CODES:
                    cur_wm = "hybrid_w2_self"
                else:
                    cur_wm = "local_job"
                    cur_allow = 0.0
                    ot -= 500_000.0
            if full_fire_age and age == full_fire_age:
                cur_wm = "full_fire"
                cur_allow = 0.0
                side_active = 0.0
            elif fire_age and age == fire_age:
                cur_wm = "side_fire"
                cur_allow = 0.0

            nhi_i, ltc_m = cn["nhi_idx"] * ins_age_m, cn["ltc_m"] * ins_age_m
            if age < 65:
                if cur_wm == "full_fire":
                    base_nhi = 120_000.0 * nhi_i * (2 if married else 1)
                    base_pen = (204_000.0 if age < 60 else 0.0) * (2 if married else 1)
                    net_inc, reg_i, ben = -(base_nhi + base_pen), base_nhi, 0.0
                elif cur_wm == "side_fire":
                    sf_inf = (1.0 + w_loc_rate) ** idx
                    np_, rp = estimate_net_and_social_num((2_500_000.0 + side_active) * sf_inf, nhi_i, ltc_m, age, is_nhi=True)
                    ns_, rs = estimate_net_and_social_num(1_000_000.0 * sf_inf, nhi_i, ltc_m, age, is_nhi=True) if married else (0.0, 0.0)
                    net_inc, reg_i, ben = np_ + ns_, rp + rs, 0.0
                else:
                    ut = cur_wm in ("office_tokyo", "remote", "hybrid_w1_self", "hybrid_w2_self")
                    w_growth = (1.0 + (w_tok_rate if ut else w_loc_rate)) ** idx
                    gp = p_scale * real_wage_curve_num(cn, age, gender, ut, cur_job) * w_growth
                    gs = (s_scale * real_wage_curve_num(cn, age, s_gen, ut, "standard") * (1.0 if ut else 0.85) * w_growth) if married else 0.0
                    np_, rp = estimate_net_and_social_num(gp + side_active * w_growth, nhi_i, ltc_m, age, is_nhi=False)
                    ns_, rs = estimate_net_and_social_num(gs, nhi_i, ltc_m, age, is_nhi=False) if married else (0.0, 0.0)
                    net_inc, reg_i = np_ + ns_, rp + rs
                    ben = cur_allow * 12.0 if age < 60 else 0.0
            else:
                pen_m = inf * pen_slide
                np_, rp = estimate_net_and_social_num((2_000_000.0 if married else 2_100_000.0) * pen_m + side_active * 0.5 * ((1.0 + w_loc_rate) ** idx), nhi_i, ltc_m, age, is_pension=True)
                ns_, rs = estimate_net_and_social_num(1_200_000.0 * pen_m, nhi_i, ltc_m, age, is_pension=True) if married else (0.0, 0.0)
                net_inc, reg_i, ben = np_ + ns_, rp + rs, 0.0
            total_reg_ins += reg_i

            dep = sum(1 for ba in children if 0 <= (age - ba) <= 22)
            tat = 18.0 if (not married and dep == 0) else (28.0 if dep == 0 else 32.0 + dep * 7.0)
            bliv = 130_000.0 if (not married and dep == 0) else (190_000.0 if dep == 0 else 195_000.0 + dep * 42_000.0)
            cars = cn["cars_s"] if (not married or age >= 68) else cn["cars_f"]
            if car_override == "max1":
                cars = min(1, cars)
            elif car_override == "zero":
                cars = 0

            if owns and h_cn is not None:
                myr = 0.0
                if l_rem > 0 and l_bal > 0:
                    pm = monthly_mortgage_pmt(l_bal, cur_rate, l_rem)
                    for _ in range(min(12, l_rem)):
                        l_bal = max(0.0, l_bal - min(l_bal, pm - l_bal * (cur_rate / 12.0)))
                        myr += pm
                        l_rem -= 1
                hous = myr + h_val * 0.014
                h_raw = CITIES[h_cn["muni_code"]]
                depop_h_drag = -0.004 if (aging_on and h_cn["pop_chg65"] < -40.0) else 0.0
                drift = max(-0.048, min(0.015, -0.022 + depop_h_drag + max(-0.025, min(0.015, h_cn["pop_chg35"] * 0.0015)) + max(-0.008, min(0.018, float(h_raw["land_price_chg_pref_pct"]) * 0.0035))))
                h_val = max(0.0, h_val * (1.0 + drift))
            else:
                hous = cn["rent"] * tat * 1.25 * 12.0 * rinf

            edu = 0.0
            for ba in children:
                ca = age - ba
                if 10 <= ca <= 11 and juken and cn["is_juken_pref"]:
                    edu += 1_000_000.0
                elif 12 <= ca <= 17:
                    edu += 1_400_000.0 if (juken and cn["is_juken_pref"]) else 450_000.0
                elif 18 <= ca <= 21:
                    edu += 1_200_000.0

            trav = (cn["rt_yen"] * (96.0 if cur_wm == "hybrid_w2_self" else 48.0) * rinf) if (age < 65 and cur_wm in ("hybrid_w1_self", "hybrid_w2_self")) else 0.0
            s_care = 450_000.0 * inf if (age >= 70 and not married and len(children) == 0) else 0.0
            car_clim_yr = cars * 456_000.0 * inf + cn["clim_yr"] * inf + trav
            cum_income += (net_inc + ben)
            cum_housing += hous
            cum_edu += edu
            cum_car_clim += car_clim_yr
            op_cf = net_inc + ben - (hous + bliv * 12.0 * cn["cpi_ex"] * depop_m * inf + car_clim_yr + edu + s_care)
            lifestyle_extra = op_cf * surplus_spend_rate if op_cf > 0 else 0.0
            cf = op_cf - lifestyle_extra + ot
            cash = cash * (1.0 + inv_ret) + cf if cash > 0 else cash + cf
            if cash < min_cash:
                min_cash, min_cash_age = cash, age
            nw = cash + (h_val * 0.97 - l_bal if owns else 0.0)
            if age in (30, 35, 40, 50, 55, 60, 65, 75):
                snaps[age] = nw
            if age % 5 == 0 or age in (start_age, 75):
                series.append({
                    "age": age, "nw_man": round(nw / 1e4),
                    "nw_real_man": round((nw / inf) / 1e4),
                    "cash_man": round(cash / 1e4),
                })

            sc = CITY_SCORES[cn["muni_code"]]
            days = 0.0 if (age >= 65 or cur_wm in ("remote", "side_fire", "full_fire")) else (2.0 if cur_wm == "hybrid_w2_self" else (1.0 if cur_wm == "hybrid_w1_self" else (3.0 if cur_wm == "office_tokyo" else 4.0)))
            if cur_wm in ("hybrid_w1_self", "hybrid_w2_self") and not cn["is_tokyo"]:
                eff_c = max(cn["comm_rt"], 110.0 if cn["muni_code"] in ("14206", "08220") else 95.0)
            else:
                eff_c = cn["comm_rt"] * (0.65 if cn["is_core23"] else 1.0)
            if age < 65:
                total_commute_h += (eff_c * days * 48.0) / 60.0
            c_ages = [age - ba for ba in children if 0 <= (age - ba) <= 17]
            fh, hp = wb.calc_daily_free_hours(
                cn["sleep_m"], cn["work_m"], eff_c, days,
                cur_wm, age if cur_wm != "full_fire" else 65, married, c_ages,
                side_active > 0, p_sup and age >= mv_age,
            )
            r1s = wb.score_money_lifetime(nw, min_cash, cf)
            r2s = wb.score_free_time_sharif(fh, hp)
            r5s = wb.score_connection(sc["r5_openness"], married, len(children), age, p_sup and age >= mv_age, (age < 65 and cur_wm != "full_fire") or (side_active > 0))
            aut = 86.0 if (cur_wm in ("remote", "side_fire") or side_active > 0) else (50.0 if cur_wm == "full_fire" else 58.0)
            n_ch_tot = len(children)
            ch_eud_b = 0.0
            if cash >= 0 and n_ch_tot >= 2:
                ch_eud_b = (5.0 if age >= 50 else 3.2) if n_ch_tot == 2 else (6.8 if age >= 50 else 4.5)
            hed_b = spend_hed_bonus if op_cf > 0 else 0.0
            outs = wb.compute_outcomes(
                r1s, r1s, r2s, sc["r3_infra"], sc["r4_safety"], r5s, aut,
                hedonic_bonus=hed_b, eudaimonic_bonus=ch_eud_b,
            )
            yr_r2.append(r2s); yr_r3.append(sc["r3_infra"]); yr_r4.append(sc["r4_safety"]); yr_r5.append(r5s)
            yr_hed.append(outs["hedonic"]); yr_eud.append(outs["eudaimonic"]); yr_fh.append(fh)
            if any(0 <= ca <= 11 for ca in c_ages):
                yr_ch_fh.append(fh)

        is_bankrupt = (cash < 0) or (min_cash < 0 and min_cash_age >= 45) or (min_cash < -15_000_000.0)
        is_short_dip = (min_cash < 0) and (not is_bankrupt)
        eff_min_cash = min_cash if is_bankrupt else max(0.0, min_cash)
        r1f = wb.score_money_lifetime(snaps.get(75, 0.0), eff_min_cash)
        hed = statistics.mean(yr_hed)
        end_ch_eud = (5.0 if len(children) == 2 else (6.8 if len(children) >= 3 else 0.0)) if (not is_bankrupt) else 0.0
        eud = statistics.mean(yr_eud) * 0.70 + wb.compute_outcomes(
            r1f, r1f, statistics.mean(yr_r2), statistics.mean(yr_r3), statistics.mean(yr_r4), statistics.mean(yr_r5),
            eudaimonic_bonus=end_ch_eud,
        )["eudaimonic"] * 0.30
        overall = math.sqrt(max(0.0, hed) * max(0.0, eud))
        return {
            "id": bid, "label": label, "tag": tag, "end_city": cn["label"],
            "nw_35_man": round(snaps.get(35, 0.0) / 1e4) if 35 in snaps else None,
            "nw_55_man": round(snaps.get(55, 0.0) / 1e4) if 55 in snaps else None,
            "nw_65_man": round(snaps.get(65, 0.0) / 1e4),
            "nw_75_man": round(snaps.get(75, 0.0) / 1e4),
            "nw_75_real_man": round((snaps.get(75, 0.0) / deflator_75) / 1e4),
            "min_cash_man": round(min_cash / 1e4), "min_cash_age": min_cash_age,
            "cash_bankrupt": is_bankrupt, "short_term_dip": is_short_dip,
            "commute_h": round(total_commute_h), "reg_ins_man": round(total_reg_ins / 1e4),
            "free_h_avg": round(statistics.mean(yr_fh), 1),
            "free_h_child": round(statistics.mean(yr_ch_fh), 1) if yr_ch_fh else None,
            "r1": round(r1f, 1), "r2": round(statistics.mean(yr_r2), 1), "r3": round(statistics.mean(yr_r3), 1),
            "r4": round(statistics.mean(yr_r4), 1), "r5": round(statistics.mean(yr_r5), 1),
            "hedonic": round(hed, 1), "eudaimonic": round(eud, 1), "overall": round(overall, 1),
            "cum_income_man": round(cum_income / 1e4),
            "cum_housing_man": round(cum_housing / 1e4),
            "cum_edu_man": round(cum_edu / 1e4),
            "cum_car_clim_man": round(cum_car_clim / 1e4),
            "series": series,
        }

    side_lbl = f"＋副業{int(side_inc_yr/1e4)}万" if side_inc_yr > 0 else ""
    sup_lbl = "＋実家支援" if parent_sup else ""
    branches: list[dict] = []

    if persona_id == "uc1_student" or start_age <= 24:
        branches = [
            run_branch("B0", f"【基準】{start_label}就職・賃貸継続", "基準"),
            run_branch("B1", "if 東京大手・社宅あり（月8万円相当の福利厚生）", "社宅の威力", allow_override_m=80_000.0),
            run_branch("B2", "if 23歳で「足立区」居住（東京就職のまま家賃圧縮）", "都内鞘取り", to_code="13121", wm="office_tokyo", mv_age=max(start_age + 1, 23)),
            run_branch("B3", f"if 23歳で「{cand_a_lbl}」へ地元・地場就職（一般職）", "地元就職", to_code=cand_a_code, wm="local_job", mv_age=max(start_age + 1, 23)),
            run_branch("B4", f"if 23歳で「{cand_a_lbl}」へ全国一律職（公務員・医療系）", "全国一律職", to_code=cand_a_code, wm="local_job", mv_age=max(start_age + 1, 23), branch_job="uniform_national"),
            run_branch("B5", f"if 23歳で「{cand_b_lbl}」へ地場就職（女性の壁・伸び率比較）", "地方地場B", to_code=cand_b_code, wm="local_job", mv_age=max(start_age + 1, 23)),
            run_branch("B6", f"if【二段階】30歳まで東京で昇給→「{cand_a_lbl}」リモート移住", "二段階リモート", to_code=cand_a_code, wm="remote", mv_age=30),
        ]
    elif persona_id == "uc2_young_change" or (start_age <= 27 and not married_now):
        branches = [
            run_branch("B0", f"【基準】{start_label}継続（東京キャリア・賃貸）", "基準"),
            run_branch("B1", f"if {move_age}歳で「{cand_b_lbl}（賃貸）」へ引越し（東京キャリア維持）", "都内家賃圧縮", to_code=cand_b_code, wm="office_tokyo", mv_age=move_age),
            run_branch("B2", f"if【女性の壁】{move_age}歳で「{cand_a_lbl}」へ地場転職", "地方・地場", to_code=cand_a_code, wm="local_job", mv_age=move_age),
            run_branch("B3", f"if【全国一律職】{move_age}歳で公務員・医療系→「{cand_a_lbl}」移住", "全国一律職", to_code=cand_a_code, wm="local_job", mv_age=move_age, branch_job="uniform_national"),
            run_branch("B4", f"if【二段階】33歳まで東京で昇給→リモート獲得し「{cand_a_lbl}」移住", "二段階リモート", to_code=cand_a_code, wm="remote", mv_age=max(start_age + 4, 33)),
            run_branch("B5", f"if 31歳結婚→33歳子1人→34歳で「{cand_a_lbl}」へ（両方リモート）", "結婚＋リモート", to_code=cand_a_code, wm="remote", mv_age=34, custom_marry_age=31, custom_child_age=33, override_num_children=1),
        ]
    elif persona_id == "uc3_pre30_uturn" or (28 <= start_age <= 32):
        edu_lbl = "中受" if juken_on else "公立"
        fam_lbl = f"結婚・子あり・{edu_lbl}" if (married_now or plan_marry_age > start_age) else "独身継続"
        branches = [
            run_branch("B0", f"【基準】{start_label}継続（{fam_lbl}）", "基準", juken=juken_on),
            run_branch("B1", f"if ずっと{start_label}・独身継続（結婚・子どもなし比較）", "独身比較", force_single=True, juken=False) if (married_now or plan_marry_age > start_age) else run_branch("B1", f"if {start_age + 2}歳結婚→{start_age + 4}歳子1人（{start_label}継続）", "結婚・子あり比較", custom_marry_age=start_age + 2, custom_child_age=start_age + 4, override_num_children=1, juken=juken_on),
            run_branch("B2", f"if {move_age}歳で即「{cand_b_lbl}」へ地場転職Uターン{sup_lbl}", "早期・地元B", to_code=cand_b_code, wm="local_job", mv_age=move_age, p_sup=parent_sup, juken=False),
            run_branch("B3", f"if【二段階移住】35歳まで東京で昇給→「{cand_a_lbl}」リモート移住", "35歳二段階", to_code=cand_a_code, wm="remote", mv_age=max(start_age + 3, 35), juken=False),
            run_branch("B4", f"if【二段階Uターン】35歳で「{cand_b_lbl}」リモート＋リノベ{side_lbl}{sup_lbl}", "複合コンボ", to_code=cand_b_code, wm="remote", mv_age=max(start_age + 3, 35), buy=True, buy_mult=0.60, side_yr=side_inc_yr, p_sup=parent_sup, juken=False),
            run_branch("B5", f"if 足立区継続→{max(start_age + 2, 36)}歳持家（東京1.83倍カーブ維持）", "都内持家", to_code=None, wm="office_tokyo", buy=True, buy_age=max(start_age + 2, 36), juken=juken_on) if start_code == "13121" else run_branch("B5", f"if {max(start_age + 1, 31)}歳で「足立区」移動→{max(start_age + 2, 36)}歳持家（東京1.83倍カーブ維持）", "都内持家", to_code="13121", wm="office_tokyo", mv_age=max(start_age + 1, 31), buy=True, buy_age=max(start_age + 2, 36), juken=juken_on),
            run_branch("B6", f"if 35歳「小田原市」リモート＋{max(40, rto_age or 40)}歳RTO→週2新幹線", "RTO保険", to_code="14206", wm="remote", mv_age=max(start_age + 3, 35), rto_a=max(40, rto_age or 40), juken=False),
        ]
    elif persona_id == "uc4_35_crossroads" or (33 <= start_age <= 38):
        branches = [
            run_branch("B0", f"【基準】{start_label}・結婚＋子1人（中学受験あり）", "基準・中受", juken=True),
            run_branch("B1", f"if ずっと{start_label}・独身（70歳以降単身外注費あり）", "独身比較", force_single=True),
            run_branch("B2", f"if {start_label}・夫婦DINKS（子どもなし）", "DINKS比較", force_no_child=True),
            run_branch("B3", f"if {start_label}・結婚＋子1人（公立ルート）", "公立比較", juken=False),
            run_branch("B4", f"if {start_label}・結婚＋子2人（公立ルート）", "子2人比較", override_num_children=2, juken=False),
            run_branch("B5", f"if {move_age}歳で「{cand_a_lbl}」へフルリモート移住（子あり・公立）", "リモート鞘取り", to_code=cand_a_code, wm="remote", mv_age=move_age, juken=False),
            run_branch("B6", f"if {move_age}歳で「{cand_a_lbl}」へ地場転職移住（子あり・公立）", "地方・地場", to_code=cand_a_code, wm="local_job", mv_age=move_age, juken=False),
            run_branch("B7", f"if {move_age}歳で「{cand_b_lbl}」へ都内近郊移動（東京通勤維持）", "近郊バランス", to_code=cand_b_code, wm="office_tokyo", mv_age=move_age, juken=False),
            run_branch("B8", f"if {move_age}歳「小田原市」リモート＋{max(move_age + 5, rto_age or 43)}歳RTO(週2新幹線)", "RTO保険", to_code="14206", wm="remote", mv_age=move_age, rto_a=max(move_age + 5, rto_age or 43), juken=False),
        ]
    elif persona_id == "uc6_50_fire" or start_age >= 48:
        branches = [
            run_branch("B0", f"【基準】{start_label}継続（65歳まで就労→老後も渋谷賃貸）", "基準"),
            run_branch("B1", f"if【親介護離職】{start_label}継続で52歳介護離職（収入60%へ低下）", "介護リスク", care_quit_age=max(start_age + 1, 52)),
            run_branch("B2", f"if【完全FIRE（無職）】{move_age}歳で「{cand_a_lbl}」完全無職（時間過多検証）", "完全FIRE", to_code=cand_a_code, wm="full_fire", mv_age=move_age, full_fire_age=move_age),
            run_branch("B3", f"if【サイドFIRE】{move_age}歳で「{cand_a_lbl}」軽労働350万{side_lbl}", "サイドFIRE", to_code=cand_a_code, wm="side_fire", mv_age=move_age, fire_age=move_age, side_yr=side_inc_yr),
            run_branch("B4", f"if【低社保ベスト】{move_age}歳で「{cand_b_lbl}」サイドFIRE（国保・介護最安級）", "低社保FIRE", to_code=cand_b_code, wm="side_fire", mv_age=move_age, fire_age=move_age, side_yr=side_inc_yr),
            run_branch("B5", f"if {move_age}歳で「八戸市」サイドFIRE（車1台化{side_lbl}）", "地方低家賃", to_code="02203", wm="side_fire", mv_age=move_age, fire_age=move_age, side_yr=side_inc_yr),
            run_branch("B6", f"if 60歳定年まで{start_label}で稼ぎ、60歳で「{cand_a_lbl}」老後移住", "60歳老後移住", to_code=cand_a_code, wm="local_job", mv_age=max(start_age + 2, 60)),
        ]
    else:
        branches = [
            run_branch("B0", f"【基準】{start_label}賃貸継続（中学受験あり）", "基準", juken=juken_on),
            run_branch("B1", f"if {start_label}マンション購入（金利{m_rate*100:.1f}%→45歳2.5%上昇）", "含み益破綻検証", buy=True, rate_hike_age=max(start_age + 4, 45), juken=juken_on),
            run_branch("B2", f"if【親介護離職】{start_label}継続で50歳介護離職（収入60%へ低下）", "介護リスク", care_quit_age=max(start_age + 4, 50), juken=juken_on),
            run_branch("B3", f"if {move_age}歳で「{cand_a_lbl}」へ週1東京出社移住＋公立", "週1出社鞘取り", to_code=cand_a_code, wm="hybrid_w1_self", mv_age=move_age, juken=False),
            run_branch("B4", f"if {move_age}歳で「{cand_b_lbl}」へ地場転職Uターン{sup_lbl}", "地元地場単発", to_code=cand_b_code, wm="local_job", mv_age=move_age, p_sup=parent_sup, juken=False),
            run_branch("B5", f"if {move_age}歳で「{cand_b_lbl}」リモート＋リノベ{side_lbl}{sup_lbl}", "複合コンボ", to_code=cand_b_code, wm="remote", mv_age=move_age, buy=True, buy_mult=0.60, side_yr=side_inc_yr, p_sup=parent_sup, juken=False),
            run_branch("B6", f"if 60歳定年まで{start_label}で稼ぎ、60歳で「福岡市」へ老後移住", "60歳二段階", to_code="40130", wm="local_job", mv_age=60, juken=juken_on),
            run_branch("B7", f"if {move_age}歳で「姫路市」リノベ→50歳サイドFIRE（国保350万）", "サイドFIRE", to_code="28201", wm="remote", mv_age=move_age, buy=True, buy_mult=0.60, fire_age=max(start_age + 6, 50), juken=False),
        ]

    base = branches[0]
    for b in branches:
        b["diff_65_man"] = b["nw_65_man"] - base["nw_65_man"]
        b["diff_75_man"] = b["nw_75_man"] - base["nw_75_man"]
        b["diff_75_real_man"] = b["nw_75_real_man"] - base["nw_75_real_man"]
        inc_d = b["cum_income_man"] - base["cum_income_man"]
        hou_d = base["cum_housing_man"] - b["cum_housing_man"]
        edu_d = base["cum_edu_man"] - b["cum_edu_man"]
        car_d = base["cum_car_clim_man"] - b["cum_car_clim_man"]
        ins_d = base["reg_ins_man"] - b["reg_ins_man"]
        b["breakdown"] = {
            "income_diff_man": inc_d, "housing_save_man": hou_d,
            "edu_save_man": edu_d, "car_climate_save_man": car_d, "ins_save_man": ins_d,
        }
        reasons = []
        if b["id"] == "B0":
            reasons.append(f"比較の基準となる「{start_label}継続」ルートです。他ルートのプラス・マイナスはこの基準との差で表示されます。")
        else:
            if hou_d >= 300: reasons.append(f"住居費の圧縮で累計 +{hou_d:,}万円のプラス効果")
            elif hou_d <= -300: reasons.append(f"住居費（ローン・維持費含む）が累計 {hou_d:,}万円増加")
            if inc_d >= 300: reasons.append(f"手取り収入（昇給・共働き・副業・社宅）が累計 +{inc_d:,}万円増加")
            elif inc_d <= -300: reasons.append(f"地方賃金カーブや減収・離職で累計手取りが {inc_d:,}万円減少")
            if edu_d >= 200: reasons.append(f"公立ルート選択で教育費を +{edu_d:,}万円圧縮")
            if car_d <= -200: reasons.append(f"車維持費・寒冷光熱費・交通費で {car_d:,}万円の追加コスト")
            if ins_d <= -100: reasons.append(f"国保・介護保険料の負担が基準より {abs(ins_d):,}万円増加")
            elif ins_d >= 100: reasons.append(f"国保・介護保険料を基準より +{ins_d:,}万円節約")
            if b["cash_bankrupt"]:
                reasons.append(f"⚠️ {b['min_cash_age']}歳時点で手元現金が {b['min_cash_man']:,}万円へ赤字転落（資金ショート注意）")
            elif b["short_term_dip"]:
                reasons.append(f"💡 {b['min_cash_age']}歳に引越し等で一時的に {b['min_cash_man']:,}万円不足（事前に貯蓄を積んでから動けば安全）")
        b["reasons"] = reasons or ["基準ルートと収支バランスが近い推移です。"]

    best_wb = max(branches, key=lambda x: x["overall"])
    best_nw = max(branches, key=lambda x: x["nw_75_man"])
    bankrupts = [b for b in branches if b["cash_bankrupt"]]

    insights = [
        f"総合幸福（ゆとり×充実）の1位は **{best_wb['label']}**（総合 **{best_wb['overall']}点**・75歳純資産 {best_wb['nw_75_man']:,}万円）。",
        f"お金（75歳純資産）の最大は **{best_nw['label']}**（**{best_nw['nw_75_man']:,}万円**・基準比 {best_nw['diff_75_man']:+,}万円）。",
    ]
    ra = CITIES[cand_a_code]
    if gender == "female" and start_age <= 32:
        f_sl = float(ra["wage_f35_k"]) / float(ra["wage_f25_k"])
        insights.append(f"👩 女性の25→35歳の壁：東京都の女性賃金伸び率は **1.27倍** なのに対し、{ra['pref_name']}は **{f_sl:.2f}倍**。一般職の早期地場転職より「都内家賃圧縮」「全国一律職」「30代前半リモート獲得」が圧倒的に有利です。")
    if persona_id == "uc1_student" and base["nw_35_man"] is not None:
        b1 = branches[1]
        insights.append(f"📊 中間時点の差：東京社宅あり（35歳 {b1['nw_35_man']:,}万 → 55歳 {b1['nw_55_man']:,}万）vs 渋谷賃貸（35歳 {base['nw_35_man']:,}万 → 55歳 {base['nw_55_man']:,}万）で福利厚生の差が複利で拡大します。")
    if persona_id == "uc6_50_fire":
        b_full = next((x for x in branches if x["tag"] == "完全FIRE"), None)
        b_side = next((x for x in branches if x["tag"] == "サイドFIRE"), None)
        if b_full and b_side:
            insights.append(f"⏰ 完全FIRE vs サイドFIRE：完全無職（自由時間 **{b_full['free_h_avg']}h/日**＝時間過多）は総合 **{b_full['overall']}点** に留まるのに対し、軽労働ありのサイドFIREは総合 **{b_side['overall']}点** で逆転します。")
    if base["cash_bankrupt"]:
        insights.append(f"⚠️ 警告：現在の基準ルート（{base['label']}）は **{base['min_cash_age']}歳時点で手元現金が {base['min_cash_man']:,}万円へ赤字転落**します。早めの住居費圧縮または働き方転換が必要です。")
    elif bankrupts:
        names = "・".join(b["tag"] for b in bankrupts[:2])
        insights.append(f"⚠️ 注意：{names}ルートは老後または途中で手元現金がマイナス（資金ショート）に陥るため、売却出口や収入維持策が必須です。")
    low_free = [b for b in branches if b["free_h_child"] is not None and b["free_h_child"] < 2.0]
    if low_free:
        insights.append(f"⏰ 子育て時間の注意：{low_free[0]['label']}は子育て期の1日自由時間が **{low_free[0]['free_h_child']}時間（時間貧困レッドゾーン）**に落ち込みます。")

    macro_summary = (
        f"運用年{inv_ret*100:.1f}%（下限1.0%）／物価年{inf_rate*100:.1f}%／支出: {spend_lbl}／"
        f"{'30〜40年人口減少・年金目減り・介護1.5倍反映' if aging_on else '現行制度固定'}"
    )
    if inv_ret <= inf_rate:
        insights.append(f"📉 実質目減り注意：運用利回り（年{inv_ret*100:.1f}%）≦ 物価上昇（年{inf_rate*100:.1f}%）のため、現金保有は毎年実質目減りします。75歳純資産の現在価値（2026年換算）は名目の約{round(100/deflator_75)}%です。")
    share_text = (
        f"【全国1,741自治体 × 人生分岐シミュレーター】\n"
        f"条件：{start_age}歳・{start_label}基準（{macro_summary}）\n"
        f"・基準そのまま：75歳 {base['nw_75_man']:,}万円（実質 {base['nw_75_real_man']:,}万円）／総合幸福 {base['overall']}点\n"
        f"・総合幸福1位：{best_wb['label']} → 75歳 {best_wb['nw_75_man']:,}万円（実質 {best_wb['nw_75_real_man']:,}万円）／幸福 {best_wb['overall']}点\n"
        f"・資産最大1位：{best_nw['label']} → 基準比 {best_nw['diff_75_man']:+,}万円\n"
        f"#地理的アービトラージ #全国1741自治体"
    )

    return {
        "start_age": start_age, "start_city": start_label, "start_code": start_code,
        "cand_a": cand_a_lbl, "cand_b": cand_b_lbl,
        "macro_summary": macro_summary, "yrs_to_75": yrs_to_75,
        "deflator_75": round(deflator_75, 2),
        "branches": branches, "insights": insights,
        "best_wb_id": best_wb["id"], "best_nw_id": best_nw["id"],
        "share_text": share_text,
    }


def get_meta() -> dict:
    return {
        "city_count": TOTAL_CITIES,
        "column_count": len(RAW_ROWS[0]),
        "rent_muni_count": sum(1 for r in RAW_ROWS if r.get("rent_source", "muni") == "muni"),
        "cities": [
            {
                "muni_code": r["muni_code"], "city_name": r["city_name"],
                "pref_name": r["pref_name"], "region_block": r["region_block"],
                "city_tier": r["city_tier"], "pop_2025": int(r["pop_2025"]),
                "is_dup": r["city_name"] in DUP_NAMES,
            }
            for r in RAW_ROWS
        ],
        "personas": PERSONA_PRESETS,
        "glossary": GLOSSARY,
    }
