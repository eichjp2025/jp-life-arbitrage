#!/usr/bin/env python3
"""総務省「統計ダッシュボードAPI」（APIキー不要）から全国1,741市区町村の公式統計を一括取得し、
data/cities_all.csv（66カラム）を生成する.

設計方針:
  - RegionalRank=4（全国市区町村バルク）＋最新年次指定で高速取得（約20リクエストで全1,741自治体完走）
  - 政令指定都市の行政区（例：札幌市中央区）と県合計/未分類コード（XX999）を除外し、
    基礎自治体（東京23特別区＋全国の市・町・村）を漏れなく収録
  - 同名自治体（府中市・伊達市・池田町など）を 5桁自治体コード(muni_code) で一意管理
  - 小規模町村で統計秘匿・未公表の項目は、都道府県値等でフォールバックし rent_source 等に透明記載
"""
from __future__ import annotations

import csv
import json
import statistics
import sys
import urllib.request
from pathlib import Path

OUT_CSV = Path(__file__).resolve().parent.parent / "data" / "cities_all.csv"
API_BASE = "https://dashboard.e-stat.go.jp/api/1.0/Json/getData"

PREF_META = {
    "01": ("北海道", "北海道", 15000, 32000),
    "02": ("青森県", "東北", 12000, 34000),
    "03": ("岩手県", "東北", 11000, 30000),
    "04": ("宮城県", "東北", 5000, 22800),
    "05": ("秋田県", "東北", 12000, 36000),
    "06": ("山形県", "東北", 11000, 23000),
    "07": ("福島県", "東北", 7000, 18200),
    "08": ("茨城県", "関東", 2000, 5000),
    "09": ("栃木県", "関東", 3000, 9000),
    "10": ("群馬県", "関東", 3000, 8000),
    "11": ("埼玉県", "関東", 0, 1600),
    "12": ("千葉県", "関東", 0, 1800),
    "13": ("東京都", "関東", 0, 600),
    "14": ("神奈川県", "関東", 0, 1400),
    "15": ("新潟県", "中部", 9000, 21500),
    "16": ("富山県", "中部", 8000, 25500),
    "17": ("石川県", "中部", 7000, 28700),
    "18": ("福井県", "中部", 7000, 31600),
    "19": ("山梨県", "中部", 4000, 7800),
    "20": ("長野県", "中部", 10000, 16600),
    "21": ("岐阜県", "中部", 2000, 22600),
    "22": ("静岡県", "中部", 0, 13000),
    "23": ("愛知県", "中部", 0, 22600),
    "24": ("三重県", "近畿", 0, 25000),
    "25": ("滋賀県", "近畿", 2000, 27000),
    "26": ("京都府", "近畿", 2000, 28000),
    "27": ("大阪府", "近畿", 0, 29000),
    "28": ("兵庫県", "近畿", 0, 30000),
    "29": ("奈良県", "近畿", 1000, 29000),
    "30": ("和歌山県", "近畿", 0, 32000),
    "31": ("鳥取県", "中国", 5000, 34000),
    "32": ("島根県", "中国", 5000, 34000),
    "33": ("岡山県", "中国", 0, 34000),
    "34": ("広島県", "中国", 0, 38000),
    "35": ("山口県", "中国", 2000, 40000),
    "36": ("徳島県", "四国", 0, 32000),
    "37": ("香川県", "四国", 0, 34000),
    "38": ("愛媛県", "四国", 0, 34000),
    "39": ("高知県", "四国", 0, 34000),
    "40": ("福岡県", "九州・沖縄", 0, 30000),
    "41": ("佐賀県", "九州・沖縄", 0, 34000),
    "42": ("長崎県", "九州・沖縄", 0, 36000),
    "43": ("熊本県", "九州・沖縄", 0, 34000),
    "44": ("大分県", "九州・沖縄", 0, 34000),
    "45": ("宮崎県", "九州・沖縄", 0, 34000),
    "46": ("鹿児島県", "九州・沖縄", 0, 36000),
    "47": ("沖縄県", "九州・沖縄", 4000, 38000),
}

# 東京23特別区の令和6年度財政力指数（東京都公表値）
TOKYO_WARD_FISCAL = {
    "13101": 1.48, "13102": 1.11, "13103": 1.17, "13104": 0.96, "13105": 0.67,
    "13106": 0.72, "13107": 0.61, "13108": 0.69, "13109": 0.78, "13110": 0.71,
    "13111": 0.57, "13112": 0.68, "13113": 0.97, "13114": 0.56, "13115": 0.59,
    "13116": 0.66, "13117": 0.48, "13118": 0.45, "13119": 0.51, "13120": 0.53,
    "13121": 0.38, "13122": 0.41, "13123": 0.38,
}
CORE_TOKYO_WARDS = {"13101", "13102", "13103", "13104", "13105", "13110", "13113"}

# 厚労省 第9期介護保険料基準月額（2024〜2026年度・都道府県平均、円/月）
LTC_BASE_9TH = {
    "01": 5738, "02": 6715, "03": 6093, "04": 6098, "05": 6565, "06": 6058, "07": 6340,
    "08": 5609, "09": 5773, "10": 6203, "11": 5922, "12": 5885, "13": 6320, "14": 6340,
    "15": 6412, "16": 6327, "17": 6354, "18": 6223, "19": 5744, "20": 5647, "21": 6094,
    "22": 5810, "23": 5957, "24": 6295, "25": 5979, "26": 6608, "27": 7486, "28": 6344,
    "29": 6034, "30": 6539, "31": 6219, "32": 6432, "33": 6364, "34": 6098, "35": 5568,
    "36": 6515, "37": 6219, "38": 6438, "39": 5809, "40": 6295, "41": 5983, "42": 6222,
    "43": 6190, "44": 6235, "45": 6038, "46": 6210, "47": 6955,
}

CLIMATE_OVERRIDE = {
    "01100": 15000, "01202": 12000, "01204": 18000, "01206": 14000,
    "01207": 16000, "01213": 13000, "01203": 15000, "01208": 17000, "01224": 15000,
    "02201": 14000, "02203": 9000, "02202": 14000, "07204": 2500,
}
# 気象庁1991-2020平年値による主要都市の気候補正（県庁所在地と気候が大きく異なる太平洋側・内陸都市）
# (sunshine_hours_yr, snow_days_yr)
JMA_CLIMATE_OVERRIDE: dict[str, tuple[int, int]] = {
    "02203": (1865, 65),   # 青森県八戸市（太平洋側・少雪晴天、青森市108日と大きく乖離）
    "07204": (2069, 13),   # 福島県いわき市（小名浜・太平洋側温暖少雪）
    "01207": (1893, 104),  # 北海道帯広市（十勝晴れ）
    "01206": (1914, 74),   # 北海道釧路市（太平洋側・少雪多照）
    "01202": (1745, 119),  # 北海道函館市
    "01204": (1567, 135),  # 北海道旭川市（道北内陸豪雪）
    "20202": (2135, 37),   # 長野県松本市（多照少雪）
    "20321": (2022, 52),   # 長野県軽井沢町（多照）
    "22130": (2238, 5),    # 静岡県浜松市（全国有数の多照）
}
RT_YEN_OVERRIDE = {
    "13101": 0, "13102": 0, "13103": 0, "13104": 0, "13105": 300, "13110": 300, "13113": 0,
    "13112": 500, "13115": 500, "13123": 600, "13121": 600,
    "13203": 700, "13202": 1000, "13201": 1200,
    "14100": 1200, "14130": 900, "14150": 1400, "14205": 1800, "14201": 2000, "14206": 6600,
    "08220": 2500, "08201": 7800, "08202": 9600, "22100": 11800, "22130": 15800, "22210": 9200,
}
NO_SUBSIDY_PREFS = {"13", "14", "11", "12"}
NO_SUBSIDY_CITIES = {"08220", "23100", "26100", "27100", "27140", "27227", "27203", "27205", "27207", "28100", "40130"}


def _parse_stat_objs(data: dict, meta: bool = False) -> tuple[dict[str, dict[str, float]], dict[str, str]]:
    sd = data.get("GET_STATS", {}).get("STATISTICAL_DATA", {})
    objs = sd.get("DATA_INF", {}).get("DATA_OBJ", [])
    if isinstance(objs, dict):
        objs = [objs]
    reg_names: dict[str, str] = {}
    if meta and "CLASS_INF" in sd:
        for c in sd["CLASS_INF"].get("CLASS_OBJ", []):
            if c.get("@id") == "regionCode":
                items = c.get("CLASS", [])
                if isinstance(items, dict):
                    items = [items]
                for it in items:
                    reg_names[it["@code"]] = it["@name"]
    out: dict[str, dict[str, float]] = {}
    for o in objs:
        v = o.get("VALUE", {})
        rc, tm, val = v.get("@regionCode"), v.get("@time"), v.get("$")
        if not rc or not tm or val in (None, "", "-", "…", "x", "***"):
            continue
        try:
            out.setdefault(rc, {})[tm] = float(val)
        except ValueError:
            continue
    return out, reg_names


def fetch_rank_bulk(indicator_code: str, regional_rank: int, time_param: str = "", meta: bool = False):
    url = f"{API_BASE}?Lang=JP&IndicatorCode={indicator_code}&RegionalRank={regional_rank}"
    if time_param:
        url += f"&Time={time_param}"
    if meta:
        url += "&MetaGetFlg=Y"
    req = urllib.request.Request(url, headers={"User-Agent": "jpopen-all/1.0"})
    data = json.loads(urllib.request.urlopen(req, timeout=90).read().decode("utf-8"))
    return _parse_stat_objs(data, meta=meta)


def fetch_muni_latest(indicator_code: str, keep_years: int = 2) -> dict[str, dict[str, float]]:
    """代表市区町村で最新年次コード（CY00/FY00の年次データのみ）を自動検出し、RegionalRank=4 で全国一括取得する."""
    probe_url = f"{API_BASE}?Lang=JP&IndicatorCode={indicator_code}&RegionCode=13113,02203,40130,01100"
    req = urllib.request.Request(probe_url, headers={"User-Agent": "jpopen-all/1.0"})
    probe_data = json.loads(urllib.request.urlopen(req, timeout=45).read().decode("utf-8"))
    probe_out, _ = _parse_stat_objs(probe_data)
    all_times = sorted({tm for series in probe_out.values() for tm in series.keys() if tm.endswith(("CY00", "FY00"))})
    target_times = all_times[-keep_years:] if all_times else []
    merged: dict[str, dict[str, float]] = {}
    for tm in target_times:
        part, _ = fetch_rank_bulk(indicator_code, 4, tm)
        for rc, series in part.items():
            merged.setdefault(rc, {}).update(series)
    print(f"      [{indicator_code}] times={target_times} -> {len(merged)} munis", file=sys.stderr)
    return merged


def latest_val(series: dict[str, float] | None):
    if not series:
        return None, None
    t = sorted(series.keys())[-1]
    return t, series[t]


def is_basic_municipality(code: str, raw_name: str, pref_name: str) -> bool:
    """東京23特別区＋全国の市町村（政令市の行政区・未分類999・特別区合算13100を除外）を判定."""
    if len(code) != 5 or not code.isdigit():
        return False
    if code.endswith("000") or code.endswith("999"):
        return False
    if code == "13100":  # 東京都特別区部（合算）を除外
        return False
    local = raw_name[len(pref_name):] if raw_name.startswith(pref_name) else raw_name
    if not local:
        return False
    # 東京23特別区（13101〜13123）は基礎自治体として収録
    if code.startswith("131") and 13101 <= int(code) <= 13123:
        return True
    # 政令指定都市の行政区（例: 札幌市中央区, 横浜市鶴見区）を除外
    if "区" in local:
        return False
    # 郡名だけ・合算コードを除外し、市・町・村で終わるもののみ
    return local.endswith(("市", "町", "村"))


def classify_tier(code: str, pop25: int) -> str:
    if code in CORE_TOKYO_WARDS:
        return "都心23区"
    if code.startswith("131"):
        return "23区周辺"
    if code.startswith(("13", "14", "11", "12")):
        if pop25 >= 700_000:
            return "首都圏政令市"
        return "首都圏近郊" if pop25 >= 40_000 else "地方小都市・町村"
    if code in ("23100", "26100", "27100", "28100"):
        return "大都市政令市"
    if pop25 >= 700_000:
        return "地方政令市"
    if pop25 >= 200_000:
        return "地方中核市"
    if pop25 >= 50_000:
        return "地方都市"
    return "地方小都市・町村"


def estimate_cars(code: str, tier: str, pop_dens: float, pop25: int) -> tuple[int, int]:
    """可住地人口密度と都市区分から (単身車台数, 家族車台数) を客観推定."""
    if tier in ("都心23区", "23区周辺") or code in ("13203", "27100"):
        return 0, 0
    if tier in ("首都圏政令市", "大都市政令市") or pop_dens >= 5500:
        return 0, 1
    if tier == "地方政令市" or (code.startswith(("13", "14", "11", "12", "27", "28", "23")) and pop_dens >= 2500):
        return 0, 1
    if pop_dens >= 1800 or (tier == "地方中核市" and pop25 >= 350_000):
        return 1, 1
    return 1, 2


def main() -> None:
    print("1/13 全国1,741市区町村の総人口（2025国勢調査）＆将来推計人口（2025/2035/2050年）をバルク取得中...", file=sys.stderr)
    census_all, reg_names = fetch_rank_bulk("0201010000000010000", 4, "2025CY00", meta=True)
    pop_all, pop_names = fetch_rank_bulk("0201130020000010000", 4, "2025CY00", meta=True)
    reg_names.update(pop_names)
    for tm in ("2035CY00", "2050CY00"):
        part, _ = fetch_rank_bulk("0201130020000010000", 4, tm)
        for rc, series in part.items():
            pop_all.setdefault(rc, {}).update(series)

    all_candidate_codes = sorted(set(pop_all.keys()) | set(census_all.keys()))
    selected_codes = []
    for rc in all_candidate_codes:
        pref_id = rc[:2]
        if pref_id not in PREF_META:
            continue
        pref_name = PREF_META[pref_id][0]
        raw_name = reg_names.get(rc, "")
        has_pop = ("2025CY00" in pop_all.get(rc, {})) or (latest_val(census_all.get(rc))[1] is not None)
        if is_basic_municipality(rc, raw_name, pref_name) and has_pop:
            selected_codes.append(rc)

    print(f"   → 検出した基礎自治体数: {len(selected_codes)} 自治体", file=sys.stderr)

    print("2/13 市町村財政力指数（全国バルク）取得中...", file=sys.stderr)
    fiscal_muni = fetch_muni_latest("1302050000000190010", keep_years=2)
    print("3/13 専用住宅1畳当たり家賃（全国バルク ＋ 都道府県）取得中...", file=sys.stderr)
    rent_muni = fetch_muni_latest("0801050100000010000", keep_years=2)
    rent_pref, _ = fetch_rank_bulk("0801050100000010000", 3)
    print("4/13 消費者物価地域差指数（都道府県）取得中...", file=sys.stderr)
    cpi_all, _ = fetch_rank_bulk("0703019002010090000", 3)
    cpi_exh, _ = fetch_rank_bulk("0703019002010090010", 3)
    cpi_util, _ = fetch_rank_bulk("0703019002020090110", 3)
    print("5/13 男女・年齢階級別所定内給与（都道府県）取得中...", file=sys.stderr)
    wage_m, _ = fetch_rank_bulk("0302120102000010011", 3)
    wage_f, _ = fetch_rank_bulk("0302120202000010011", 3)
    wage_m25, _ = fetch_rank_bulk("0302120102000310050", 3)
    wage_m35, _ = fetch_rank_bulk("0302120102000310060", 3)
    wage_m55, _ = fetch_rank_bulk("0302120102000310070", 3)
    wage_f25, _ = fetch_rank_bulk("0302120202000310050", 3)
    wage_f35, _ = fetch_rank_bulk("0302120202000310060", 3)
    print("6/13 通勤時間・出生率・地価（都道府県）取得中...", file=sys.stderr)
    comm_m, _ = fetch_rank_bulk("1203150101010010010", 3)
    comm_f, _ = fetch_rank_bulk("1203150102010010010", 3)
    tfr, _ = fetch_rank_bulk("0203010010000020010", 3)
    land_p, _ = fetch_rank_bulk("0703020000000010010", 3)
    land_chg, _ = fetch_rank_bulk("0703020000000030010", 3)
    print("7/13 国保1人当たり診療費（全国バルク＋都道府県）取得中...", file=sys.stderr)
    nhi_muni = fetch_muni_latest("1502010204010010010", keep_years=1)
    nhi_pref, _ = fetch_rank_bulk("1502010204010010010", 3)
    print("8/13 医療インフラ（医師・診療所・病院 全国バルク ＋ 救急 都道府県）取得中...", file=sys.stderr)
    doc_muni = fetch_muni_latest("1505040000000010010", keep_years=2)
    doc_pref100k, _ = fetch_rank_bulk("1505040000000110010", 3)
    clinic_muni = fetch_muni_latest("1505020300000010010", keep_years=2)
    clinic_pref100k, _ = fetch_rank_bulk("1505020300000110010", 3)
    hosp_muni = fetch_muni_latest("1505020000000010000", keep_years=2)
    emerg_pref, _ = fetch_rank_bulk("1505020009000110020", 3)
    print("9/13 商業・文化・公園・人口密度（全国バルク＋都道府県）取得中...", file=sys.stderr)
    retail_muni = fetch_muni_latest("0601050200000110000", keep_years=2)
    retail_pref, _ = fetch_rank_bulk("0601050200000110000", 3)
    rest_muni = fetch_muni_latest("0601100100000110010", keep_years=2)
    rest_pref, _ = fetch_rank_bulk("0601100100000110010", 3)
    lib_muni = fetch_muni_latest("1202010400000110010", keep_years=2)
    lib_pref, _ = fetch_rank_bulk("1202010400000110010", 3)
    park_pref, _ = fetch_rank_bulk("1203200200000110010", 3)
    popdens_muni = fetch_muni_latest("0201300100000020010", keep_years=2)
    popdens_pref, _ = fetch_rank_bulk("0201300100000020010", 3)
    print("10/13 治安・事故・気候（都道府県）取得中...", file=sys.stderr)
    crime_pref, _ = fetch_rank_bulk("1402020000000110010", 3)
    acc_pref, _ = fetch_rank_bulk("1404020100000110010", 3)
    sun_pref, _ = fetch_rank_bulk("0102020200000010010", 3)
    snow_pref, _ = fetch_rank_bulk("0102020100000010040", 3)
    temp_pref, _ = fetch_rank_bulk("0102010000000010010", 3)
    print("11/13 つながり・人口動態（転入・転出・社会増減・出生/死亡・外国人 全国バルク）取得中...", file=sys.stderr)
    inmig_muni = fetch_muni_latest("0204010000000010020", keep_years=2)
    outmig_muni = fetch_muni_latest("0204020000000010020", keep_years=2)
    inmig_jp_muni = fetch_muni_latest("0204010000000010010", keep_years=2)
    outmig_jp_muni = fetch_muni_latest("0204020000000010010", keep_years=2)
    births_muni = fetch_muni_latest("0203010000000010000", keep_years=2)
    deaths_muni = fetch_muni_latest("0203020000000010000", keep_years=2)
    inmig_pref_r, _ = fetch_rank_bulk("0204010000000020020", 3)
    for_muni = fetch_muni_latest("0201100001000010008", keep_years=2)
    for_pref, _ = fetch_rank_bulk("0201100001000010008", 3)
    print("12/14 社会生活基本調査（仕事・睡眠時間 都道府県）取得中...", file=sys.stderr)
    work_m, _ = fetch_rank_bulk("1203150201010010010", 3)
    work_f, _ = fetch_rank_bulk("1203150202010010010", 3)
    sleep_m, _ = fetch_rank_bulk("1203140101010010010", 3)
    sleep_f, _ = fetch_rank_bulk("1203140102010010010", 3)

    print("13/14 国勢調査（2020→2025 5歳階級×男女コーホート人口移動 全国バルク）取得中...", file=sys.stderr)
    cohort_specs = [
        ("m_20", "0201010120000010050"), ("m_25", "0201010120000010060"),
        ("m_30", "0201010120000010070"), ("m_35", "0201010120000010080"),
        ("m_55", "0201010120000010120"), ("m_60", "0201010120000010130"),
        ("f_20", "0201010220000010050"), ("f_25", "0201010220000010060"),
        ("f_30", "0201010220000010070"), ("f_35", "0201010220000010080"),
        ("f_55", "0201010220000010120"), ("f_60", "0201010220000010130"),
    ]
    coh_prev: dict[str, dict[str, float]] = {}
    coh_curr: dict[str, dict[str, float]] = {}
    for key, code in cohort_specs:
        d20, _ = fetch_rank_bulk(code, 4, "2020CY00")
        d25, _ = fetch_rank_bulk(code, 4, "2025CY00")
        coh_prev[key] = {k: v.get("2020CY00", 0.0) for k, v in d20.items()}
        coh_curr[key] = {k: v.get("2025CY00", 0.0) for k, v in d25.items()}

    # 都道府県ごとの財政力中央値・下位25%市町村家賃（小規模町村フォールバック用）
    pref_fiscal_med: dict[str, float] = {}
    pref_rent_q25: dict[str, float] = {}
    for pref_id in PREF_META:
        vals = [latest_val(fiscal_muni.get(c))[1] for c in selected_codes if c.startswith(pref_id)]
        vals = [v for v in vals if v is not None]
        pref_fiscal_med[pref_id] = statistics.median(vals) if vals else 0.45

        rvals = sorted(
            v for c in selected_codes if c.startswith(pref_id)
            for v in [latest_val(rent_muni.get(c))[1]] if v is not None
        )
        if rvals:
            pref_rent_q25[pref_id] = rvals[max(0, len(rvals) // 4)]
        else:
            pref_rent_q25[pref_id] = latest_val(rent_pref.get(pref_id + "000"))[1] or 2400.0

    print("14/14 全国マスターCSV（cities_all.csv）を生成中...", file=sys.stderr)
    rows = []
    rent_exact_cnt = 0
    rent_fallback_cnt = 0
    fiscal_fallback_cnt = 0
    pop_census_fallback_cnt = 0

    for mc in selected_codes:
        pref_id = mc[:2]
        pc = pref_id + "000"
        pref_name, block, def_clim, def_rt = PREF_META[pref_id]
        raw_name = reg_names.get(mc, mc)
        city_name = raw_name[len(pref_name):] if raw_name.startswith(pref_name) else raw_name

        pf = pop_all.get(mc, {})
        notes = []
        if "2025CY00" in pf:
            p25 = max(1, int(round(pf["2025CY00"])))
            p35 = max(1, int(round(pf.get("2035CY00", p25 * 0.88))))
            p50 = max(1, int(round(pf.get("2050CY00", p35 * 0.80))))
        else:
            _, c25 = latest_val(census_all.get(mc))
            p25 = max(1, int(round(c25 or 1000.0)))
            p35 = max(1, int(round(p25 * 0.86)))
            p50 = max(1, int(round(p25 * 0.68)))
            pop_census_fallback_cnt += 1
            notes.append("社人研将来推計対象外地域のため2025国勢調査基準推計")

        if mc in TOKYO_WARD_FISCAL:
            f_yr, f_val = "2024FY_ward", TOKYO_WARD_FISCAL[mc]
        else:
            f_yr, f_val = latest_val(fiscal_muni.get(mc))
            if f_val is None:
                f_yr, f_val = "pref_med", pref_fiscal_med[pref_id]
                fiscal_fallback_cnt += 1

        r_yr, r_val = latest_val(rent_muni.get(mc))
        if r_val is not None:
            rent_src = "muni"
            rent_exact_cnt += 1
        else:
            r_yr, _ = latest_val(rent_pref.get(pc))
            # 小規模町村は県庁所在地/23区偏重を避け、同県市町村実測の下位四分位を基準に推計
            scale = 0.88 if p25 < 30_000 else 0.96
            r_val = pref_rent_q25[pref_id] * scale
            rent_src = "pref_est"
            rent_fallback_cnt += 1
            notes.append("家賃は小規模町村のため同県市町村基準推計")

        _, ca_val = latest_val(cpi_all.get(pc))
        cx_yr, cx_val = latest_val(cpi_exh.get(pc))
        _, cu_val = latest_val(cpi_util.get(pc))
        wm_yr, wm_val = latest_val(wage_m.get(pc))
        _, wf_val = latest_val(wage_f.get(pc))
        w_avg_man = round((wm_val * 0.63 + wf_val * 0.37) / 10.0, 2)
        cm_yr, cm_val = latest_val(comm_m.get(pc))
        _, cf_val = latest_val(comm_f.get(pc))
        comm_rt_wk = int(round(((cm_val * 0.55 + cf_val * 0.45) * 7.0) / 5.0))
        tfr_yr, tfr_val = latest_val(tfr.get(pc))
        lp_yr, lp_val = latest_val(land_p.get(pc))
        _, lc_val = latest_val(land_chg.get(pc))

        _, pd_v = latest_val(popdens_muni.get(mc))
        if pd_v is None:
            _, pd_v = latest_val(popdens_pref.get(pc))
        pd_v = pd_v or 300.0

        tier = classify_tier(mc, p25)
        cars_s, cars_f = estimate_cars(mc, tier, pd_v, p25)
        clim = CLIMATE_OVERRIDE.get(mc, def_clim)
        rt_yen = RT_YEN_OVERRIDE.get(mc, def_rt)
        sub = 0 if (pref_id in NO_SUBSIDY_PREFS or mc in NO_SUBSIDY_CITIES) else 1_000_000

        _, wm25 = latest_val(wage_m25.get(pc))
        _, wm35 = latest_val(wage_m35.get(pc))
        _, wm55 = latest_val(wage_m55.get(pc))
        _, wf25 = latest_val(wage_f25.get(pc))
        _, wf35 = latest_val(wage_f35.get(pc))

        nhi_yr, nhi_val = latest_val(nhi_muni.get(mc))
        if nhi_val is None:
            nhi_yr, nhi_val = latest_val(nhi_pref.get(pc))
        ltc_m = LTC_BASE_9TH[pref_id]

        _, doc_c = latest_val(doc_muni.get(mc))
        doc_100k = (doc_c / p25 * 100_000.0) if doc_c is not None else (latest_val(doc_pref100k.get(pc))[1] or 180.0)
        _, cl_c = latest_val(clinic_muni.get(mc))
        cl_100k = (cl_c / p25 * 100_000.0) if cl_c is not None else (latest_val(clinic_pref100k.get(pc))[1] or 70.0)
        _, hp_c = latest_val(hosp_muni.get(mc))
        hp_100k = (hp_c / p25 * 100_000.0) if hp_c is not None else 0.0
        _, em_100k = latest_val(emerg_pref.get(pc))

        _, ret_1k = latest_val(retail_muni.get(mc))
        if ret_1k is None:
            _, ret_1k = latest_val(retail_pref.get(pc))
        _, rst_1k = latest_val(rest_muni.get(mc))
        if rst_1k is None:
            _, rst_1k = latest_val(rest_pref.get(pc))
        _, lib_1m = latest_val(lib_muni.get(mc))
        if lib_1m is None:
            _, lib_1m = latest_val(lib_pref.get(pc))
        _, pk_pp = latest_val(park_pref.get(pc))

        _, cr_1k = latest_val(crime_pref.get(pc))
        _, ac_100k = latest_val(acc_pref.get(pc))
        _, sun_h = latest_val(sun_pref.get(pc))
        _, snw_d = latest_val(snow_pref.get(pc))
        _, tmp_c = latest_val(temp_pref.get(pc))
        clim_src = "pref_cap"
        if mc in JMA_CLIMATE_OVERRIDE:
            sun_h, snw_d = JMA_CLIMATE_OVERRIDE[mc]
            clim_src = "jma_city"

        mig_yr, inm_c = latest_val(inmig_muni.get(mc))
        _, outm_c = latest_val(outmig_muni.get(mc))
        inm_r = (inm_c / p25 * 100.0) if inm_c is not None else (latest_val(inmig_pref_r.get(pc))[1] or 2.5)
        outm_r = (outm_c / p25 * 100.0) if outm_c is not None else inm_r
        net_mig_r = ((inm_c - outm_c) / p25 * 100.0) if (inm_c is not None and outm_c is not None) else 0.0
        _, inm_jp = latest_val(inmig_jp_muni.get(mc))
        _, outm_jp = latest_val(outmig_jp_muni.get(mc))
        jp_net_mig_r = ((inm_jp - outm_jp) / p25 * 100.0) if (inm_jp is not None and outm_jp is not None) else net_mig_r
        _, b_c = latest_val(births_muni.get(mc))
        _, d_c = latest_val(deaths_muni.get(mc))
        nat_chg_r = ((b_c - d_c) / p25 * 100.0) if (b_c is not None and d_c is not None) else -0.8
        _, for_v = latest_val(for_muni.get(mc))
        if for_v is None:
            _, for_v = latest_val(for_pref.get(pc))

        _, wm_t = latest_val(work_m.get(pc))
        _, wf_t = latest_val(work_f.get(pc))
        _, sm_t = latest_val(sleep_m.get(pc))
        _, sf_t = latest_val(sleep_f.get(pc))

        def _coh_pct(pv: float, cv: float) -> float:
            if pv <= 0:
                return 0.0
            return round(max(-60.0, min(150.0, (cv - pv) / pv * 100.0)), 1)

        m2034 = sum(coh_curr[k].get(mc, 0.0) for k in ("m_20", "m_25", "m_30"))
        f2034 = sum(coh_curr[k].get(mc, 0.0) for k in ("f_20", "f_25", "f_30"))
        sex_r_2034 = round(max(40.0, min(250.0, m2034 / f2034 * 100.0)), 1) if f2034 > 0 else 100.0
        coh_f25_30 = _coh_pct(coh_prev["f_25"].get(mc, 0.0), coh_curr["f_30"].get(mc, 0.0))
        coh_f30_35 = _coh_pct(coh_prev["f_30"].get(mc, 0.0), coh_curr["f_35"].get(mc, 0.0))
        ch_prev = sum(coh_prev[k].get(mc, 0.0) for k in ("m_20", "m_25", "m_30", "f_20", "f_25", "f_30"))
        ch_curr = sum(coh_curr[k].get(mc, 0.0) for k in ("m_25", "m_30", "m_35", "f_25", "f_30", "f_35"))
        coh_child = _coh_pct(ch_prev, ch_curr)
        coh_sen = _coh_pct(
            coh_prev["m_55"].get(mc, 0.0) + coh_prev["f_55"].get(mc, 0.0),
            coh_curr["m_60"].get(mc, 0.0) + coh_curr["f_60"].get(mc, 0.0),
        )

        rows.append({
            "muni_code": mc, "pref_name": pref_name, "city_name": city_name,
            "region_block": block, "city_tier": tier,
            "pop_2025": p25, "pop_2035": p35, "pop_2050": p50,
            "fiscal_idx": round(f_val, 2), "fiscal_year": f_yr,
            "cpi_all": round(ca_val, 1), "cpi_ex_housing": round(cx_val, 1),
            "cpi_utilities": round(cu_val, 1), "cpi_year": cx_yr,
            "rent_per_tatami": int(round(r_val)), "rent_year": r_yr, "rent_source": rent_src,
            "wage_male_k": round(wm_val, 1), "wage_female_k": round(wf_val, 1),
            "wage_m25_k": round(wm25, 1), "wage_m35_k": round(wm35, 1), "wage_m55_k": round(wm55, 1),
            "wage_f25_k": round(wf25, 1), "wage_f35_k": round(wf35, 1),
            "wage_monthly_man": w_avg_man, "wage_year": wm_yr,
            "commute_rt_min": comm_rt_wk, "commute_year": cm_yr,
            "tfr_pref": round(tfr_val, 2), "tfr_year": tfr_yr,
            "land_price_pref_m2": int(round(lp_val)),
            "land_price_chg_pref_pct": round(lc_val, 2), "land_price_year": lp_yr,
            "nhi_med_per_person_yen": int(round(nhi_val or 270000)), "nhi_year": nhi_yr or "pref",
            "ltc_base_monthly_yen": ltc_m,
            "doctors_per_100k": round(min(2500.0, doc_100k), 1),
            "clinics_per_100k": round(min(600.0, cl_100k), 1),
            "hospitals_per_100k": round(min(100.0, hp_100k), 1),
            "emerg_per_100k": round(em_100k or 3.5, 2),
            "retail_per_1k": round(ret_1k or 6.0, 2),
            "restaurants_per_1k": round(rst_1k or 4.0, 2),
            "libraries_per_1m": round(lib_1m or 20.0, 1),
            "park_m2_per_person": round(pk_pp or 10.0, 1),
            "habitable_pop_density": int(round(pd_v)),
            "crime_per_1k": round(cr_1k or 5.0, 2),
            "traffic_acc_per_100k": round(ac_100k or 230.0, 1),
            "sunshine_hours_yr": int(round(sun_h or 1900)),
            "snow_days_yr": int(round(snw_d if snw_d is not None else 10)),
            "avg_temp_c": round(tmp_c or 15.0, 1),
            "climate_source": clim_src,
            "inmigration_rate_pct": round(min(25.0, inm_r), 2),
            "outmigration_rate_pct": round(min(25.0, outm_r), 2),
            "net_migration_rate_pct": round(max(-15.0, min(15.0, net_mig_r)), 2),
            "jp_net_migration_rate_pct": round(max(-15.0, min(15.0, jp_net_mig_r)), 2),
            "natural_change_rate_pct": round(max(-10.0, min(5.0, nat_chg_r)), 2),
            "migration_year": mig_yr or "2024CY00",
            "foreign_per_100k": int(round(for_v or 800)),
            "work_min_day": round(wm_t * 0.55 + wf_t * 0.45, 1),
            "sleep_min_day": round(sm_t * 0.55 + sf_t * 0.45, 1),
            "default_cars_single": cars_s, "default_cars_family": cars_f,
            "climate_energy_monthly_yen": clim, "migration_subsidy_family_yen": sub,
            "shinkansen_rt_tokyo_yen": rt_yen,
            "sex_ratio_20_34": sex_r_2034,
            "cohort_f_25to30_pct": coh_f25_30,
            "cohort_f_30to35_pct": coh_f30_35,
            "cohort_child_25to39_pct": coh_child,
            "cohort_senior_55to60_pct": coh_sen,
            "note": " / ".join(notes),
        })

    OUT_CSV.parent.mkdir(parents=True, exist_ok=True)
    with OUT_CSV.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)

    prefs_cnt = len({r["pref_name"] for r in rows})
    print(
        f"OK: wrote {len(rows)} municipalities ({prefs_cnt} prefs, "
        f"rent_muni={rent_exact_cnt}, rent_pref_est={rent_fallback_cnt}, "
        f"fiscal_fb={fiscal_fallback_cnt}, pop_census_fb={pop_census_fallback_cnt}) -> {OUT_CSV}"
    )


if __name__ == "__main__":
    main()
