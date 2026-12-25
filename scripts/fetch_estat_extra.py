#!/usr/bin/env python3
"""総務省「統計ダッシュボードAPI」公式カタログ検索＆オンデマンド追加取得CLI（外部依存ゼロ・APIキー不要）.

同梱の data/cities_all.csv（71公式統計）以外の国内統計（市区町村1,126指標・都道府県5,000指標）を、
ローカルカタログ（data/estat_catalog.csv）から0.1秒で検索し、必要な指標だけを全国1,741自治体分
ダウンロードして data/extra/<IndicatorCode>.csv へ保存・結合できます。

使い方:
  # 1. テーマ別おすすめ追加統計メニューを見る（何があるか一覧で確認）
  python3 scripts/fetch_estat_extra.py themes

  # 2. 全5,000+公式統計カタログをキーワード検索（--rank 4 で市区町村別のみ）
  python3 scripts/fetch_estat_extra.py search "空き家" --rank 4
  python3 scripts/fetch_estat_extra.py search "課税対象所得" --rank 4

  # 3. 選んだ指標を全国1,741自治体分ダウンロードして data/extra/ へ保存
  python3 scripts/fetch_estat_extra.py fetch 1302070100000110010

  # 4. 取得済み追加データ一覧
  python3 scripts/fetch_estat_extra.py list

  # 5. 公式カタログ（data/estat_catalog.csv）自体をe-Stat APIから最新化
  python3 scripts/fetch_estat_extra.py refresh-catalog
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CITIES_CSV = ROOT / "data" / "cities_all.csv"
CATALOG_CSV = ROOT / "data" / "estat_catalog.csv"
EXTRA_DIR = ROOT / "data" / "extra"

API_DATA = "https://dashboard.e-stat.go.jp/api/1.0/Json/getData"
API_META = "https://dashboard.e-stat.go.jp/api/1.0/Json/getIndicatorInfo"
HEADERS = {"User-Agent": "jp-life-arbitrage/1.0"}

CAT_LABELS = {
    "01": "自然・気象",
    "02": "人口・世帯",
    "03": "労働・賃金",
    "04": "農林水産",
    "05": "鉱工業",
    "06": "商業・サービス",
    "07": "企業・物価・地価",
    "08": "住宅・土地・家計",
    "09": "エネルギー・インフラ",
    "10": "運輸・観光",
    "11": "情報通信",
    "12": "教育・文化・スポーツ",
    "13": "行財政・課税所得",
    "14": "司法・治安・防災",
    "15": "社会保障・医療・福祉",
}

CURATED_THEMES: list[tuple[str, list[tuple[str, str, str]]]] = [
    ("所得・自治体財政（リアルな住民所得・財政余力）", [
        ("1302070100000110010", "課税対象所得（納税義務者1人当たり）", "市区町村"),
        ("1302050000000320010", "経常収支比率（市町村財政）", "市区町村"),
    ]),
    ("住まい・空き家・持ち家（住宅市場の実態）", [
        ("0801010101000020040", "空き家比率", "市区町村"),
        ("0801010102010020000", "持ち家比率", "市区町村"),
        ("0801010101000010040", "空き家数", "市区町村"),
    ]),
    ("婚活・結婚・世帯構成", [
        ("0203070000000010010", "婚姻件数", "市区町村"),
        ("0203080100000010010", "離婚件数", "市区町村"),
        ("0202010103000010020", "単独世帯数", "市区町村"),
        ("0203070101000010010", "平均婚姻年齢（初婚の夫）", "都道府県"),
        ("0203070102000010010", "平均婚姻年齢（初婚の妻）", "都道府県"),
    ]),
    ("仕事・雇用・失業率", [
        ("0301100000020020010", "完全失業率（国勢調査）", "市区町村"),
        ("0301100001020020010", "完全失業率（男・国勢調査）", "都道府県"),
        ("0301100002020020010", "完全失業率（女・国勢調査）", "都道府県"),
    ]),
    ("子育て・教育環境", [
        ("1201010100000010000", "幼稚園数", "市区町村"),
        ("1201010300000010000", "小学校数", "市区町村"),
        ("1201010400000010000", "中学校数", "市区町村"),
        ("0801010109040010010", "最寄りの保育所まで100m未満の住宅数", "市区町村"),
        ("1201010800000010000", "大学数", "都道府県"),
    ]),
    ("老後・介護・医療インフラ", [
        ("1505030000000010000", "病院病床数", "市区町村"),
        ("1503010100000010011", "介護老人保健施設数", "市区町村"),
    ]),
    ("防災・生活インフラ", [
        ("1403020100000110010", "火災出火件数（人口10万人当たり）", "都道府県"),
        ("0904020300000010020", "下水道処理区域人口", "都道府県"),
    ]),
]


def http_get_json(url: str, retries: int = 3) -> dict:
    last_err: Exception | None = None
    for i in range(retries):
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=90) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception as e:
            last_err = e
            time.sleep(1.5 * (i + 1))
    raise RuntimeError(f"GET failed: {url}: {last_err}")


def build_catalog_from_meta(meta_json: dict) -> list[dict]:
    objs = meta_json["GET_META_INDICATOR_INF"]["METADATA_INF"]["CLASS_INF"]["CLASS_OBJ"]
    rows: list[dict] = []
    for o in objs:
        code = str(o.get("@code", "")).strip()
        name = str(o.get("@name", "")).strip()
        cls_raw = o.get("CLASS", [])
        cls_list = cls_raw if isinstance(cls_raw, list) else [cls_raw]
        ranks_set = set()
        stat_name = ""
        unit = ""
        from_date = ""
        for c in cls_list:
            rk = str(c.get("RegionalRank", {}).get("@code", ""))
            if rk in ("3", "4"):
                ranks_set.add(rk)
                if not stat_name:
                    stat_name = str(c.get("@statName", "")).strip()
                if not unit:
                    unit = str(c.get("@unit", "")).strip()
                fd = str(c.get("@fromDate", "")).strip()
                if fd and (not from_date or fd < from_date):
                    from_date = fd
        if not ranks_set:
            continue
        cat_code = code[:2]
        rows.append({
            "indicator_code": code,
            "category": CAT_LABELS.get(cat_code, f"その他({cat_code})"),
            "name": name,
            "stat_name": stat_name,
            "unit": unit,
            "ranks": ",".join(sorted(ranks_set, reverse=True)),  # "4,3" or "4" or "3"
            "from_date": from_date,
        })
    rows.sort(key=lambda r: r["indicator_code"])
    return rows


def load_catalog() -> list[dict]:
    if not CATALOG_CSV.is_file():
        raise SystemExit(
            f"カタログが見つかりません: {CATALOG_CSV}\n"
            "先に `python3 scripts/fetch_estat_extra.py refresh-catalog` を実行してください。"
        )
    with CATALOG_CSV.open(encoding="utf-8") as f:
        return list(csv.DictReader(f))


def load_base_cities() -> list[dict]:
    with CITIES_CSV.open(encoding="utf-8") as f:
        return list(csv.DictReader(f))


def fetch_rank_bulk(indicator_code: str, regional_rank: int, time_code: str | None = None) -> dict[str, dict[str, float]]:
    url = f"{API_DATA}?Lang=JP&IndicatorCode={indicator_code}&RegionalRank={regional_rank}"
    if time_code:
        url += f"&Time={time_code}"
    data = http_get_json(url)
    vals = data.get("GET_STATS", {}).get("STATISTICAL_DATA", {}).get("DATA_INF", {}).get("DATA_OBJ", [])
    out: dict[str, dict[str, float]] = {}
    for item in vals:
        v = item.get("VALUE")
        if not v:
            continue
        reg = v.get("@regionCode")
        t = v.get("@time")
        raw = v.get("$")
        if not reg or not t or raw in (None, "", "-", "…", "x", "X", "***"):
            continue
        try:
            out.setdefault(reg, {})[t] = float(raw)
        except ValueError:
            pass
    return out


def probe_latest_times(indicator_code: str, regional_rank: int, keep_years: int = 2) -> list[str]:
    if regional_rank == 4:
        probe_regs = "13113,13121,40130,01100,27100"
    else:
        probe_regs = "13000,27000,40000,01000"
    probe_url = f"{API_DATA}?Lang=JP&IndicatorCode={indicator_code}&RegionCode={probe_regs}"
    data = http_get_json(probe_url)
    vals = data.get("GET_STATS", {}).get("STATISTICAL_DATA", {}).get("DATA_INF", {}).get("DATA_OBJ", [])
    annual_times = sorted({
        item["VALUE"]["@time"]
        for item in vals
        if item.get("VALUE")
        and item["VALUE"].get("$") not in (None, "", "-", "…", "x", "X", "***")
        and re.match(r"^\d{4}(CY|FY)00$", item["VALUE"].get("@time", ""))
    })
    if annual_times:
        return annual_times[-keep_years:]
    # 年次コードがない指標は最新タイムスタンプを使用
    all_times = sorted({
        item["VALUE"]["@time"]
        for item in vals
        if item.get("VALUE") and item["VALUE"].get("$") not in (None, "", "-", "…", "x", "X", "***")
    })
    return all_times[-keep_years:]


def cmd_themes(args: argparse.Namespace) -> None:
    if args.json:
        out = [
            {"theme": th, "indicators": [{"code": c, "name": n, "granularity": g} for c, n, g in items]}
            for th, items in CURATED_THEMES
        ]
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return
    cat_rows = load_catalog() if CATALOG_CSV.is_file() else []
    r4_cnt = sum(1 for r in cat_rows if "4" in r["ranks"].split(","))
    print(f"=== e-Stat 追加ダウンロードおすすめテーマ（全カタログ: {len(cat_rows):,}指標 / 市区町村別: {r4_cnt:,}指標） ===")
    print("取得コマンド例: python3 scripts/fetch_estat_extra.py fetch <IndicatorCode>\n")
    for th, items in CURATED_THEMES:
        print(f"■ {th}")
        for code, name, gran in items:
            print(f"  {code} | [{gran}] {name}")
        print()
    print("※ 上記以外も `python3 scripts/fetch_estat_extra.py search \"<キーワード>\" --rank 4` で全カタログ検索可能です。")


def cmd_search(args: argparse.Namespace) -> None:
    rows = load_catalog()
    terms = [t.lower() for t in args.query.split() if t.strip()]
    hits = []
    for r in rows:
        rk_list = r["ranks"].split(",")
        if args.rank != "all" and args.rank not in rk_list:
            continue
        if args.category and args.category not in r["category"]:
            continue
        hay = f"{r['indicator_code']} {r['category']} {r['name']} {r['stat_name']}".lower()
        if all(t in hay for t in terms):
            hits.append(r)

    if args.json:
        print(json.dumps({"total": len(hits), "items": hits[:args.limit]}, ensure_ascii=False, indent=2))
        return

    print(f"=== カタログ検索: 「{args.query}」（該当 {len(hits):,}件 / 上位 {min(len(hits), args.limit)}件表示） ===")
    if not hits:
        print("該当なし。キーワードを短くするか `--rank all` を試してください。")
        return
    print(f"{'コード':<19s} | {'粒度':<6s} | {'単位':<10s} | {'カテゴリ':<12s} | 指標名（出典）")
    print("-" * 105)
    for r in hits[:args.limit]:
        gran = "市区町村" if "4" in r["ranks"].split(",") else "都道府県"
        print(f"{r['indicator_code']:<19s} | {gran:<6s} | {r['unit'][:10]:<10s} | {r['category'][:12]:<12s} | {r['name']}（{r['stat_name']}）")


def cmd_fetch(args: argparse.Namespace) -> None:
    code = args.indicator_code.strip()
    cat_map = {r["indicator_code"]: r for r in load_catalog()}
    meta = cat_map.get(code)
    if not meta:
        print(f"警告: {code} はローカルカタログに見つかりません（直接取得を試みます）。", file=sys.stderr)
        avail_ranks = ["4", "3"]
        name, unit, stat_name = code, "", ""
    else:
        avail_ranks = meta["ranks"].split(",")
        name, unit, stat_name = meta["name"], meta["unit"], meta["stat_name"]

    if args.rank == "auto":
        rank = 4 if "4" in avail_ranks else 3
    else:
        rank = int(args.rank)

    if args.time == "latest":
        times = probe_latest_times(code, rank, keep_years=2)
        if not times:
            raise SystemExit(f"有効な年次データが見つかりませんでした: {code} (rank={rank})")
    else:
        times = [args.time]

    print(f"取得中: {code}「{name}」(Rank={rank}, times={times})...", file=sys.stderr)
    merged_raw: dict[str, dict[str, float]] = {}
    for tc in times:
        d = fetch_rank_bulk(code, rank, tc)
        for reg, tv in d.items():
            merged_raw.setdefault(reg, {}).update(tv)

    # Rank=4取得時は欠損自治体向けにRank=3フォールバックも用意（可能な場合）
    pref_raw: dict[str, dict[str, float]] = {}
    if rank == 4 and "3" in avail_ranks and args.pref_fallback:
        p_times = probe_latest_times(code, 3, keep_years=1)
        for tc in p_times:
            d = fetch_rank_bulk(code, 3, tc)
            for reg, tv in d.items():
                pref_raw.setdefault(reg, {}).update(tv)

    def _latest(tv: dict[str, float] | None) -> tuple[str, float | None]:
        if not tv:
            return "", None
        k = sorted(tv.keys())[-1]
        return k, tv[k]

    cities = load_base_cities()
    out_rows = []
    exact_cnt = 0
    pref_cnt = 0
    missing_cnt = 0
    for c in cities:
        mc = c["muni_code"]
        pc = mc[:2] + "000"
        if rank == 4:
            yr, val = _latest(merged_raw.get(mc))
            if val is not None:
                src = "muni"
                exact_cnt += 1
            elif pref_raw:
                yr, val = _latest(pref_raw.get(pc))
                src = "pref_fb" if val is not None else "missing"
                if val is not None:
                    pref_cnt += 1
                else:
                    missing_cnt += 1
            else:
                src = "missing"
                missing_cnt += 1
        else:
            yr, val = _latest(merged_raw.get(pc))
            if val is not None:
                src = "pref"
                pref_cnt += 1
            else:
                src = "missing"
                missing_cnt += 1
        out_rows.append({
            "muni_code": mc,
            "pref_name": c["pref_name"],
            "city_name": c["city_name"],
            "indicator_code": code,
            "indicator_name": name,
            "unit": unit,
            "value": "" if val is None else val,
            "year": yr,
            "source": src,
        })

    out_path = Path(args.out) if args.out else (EXTRA_DIR / f"{code}.csv")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(out_rows[0].keys()))
        w.writeheader()
        w.writerows(out_rows)

    valid = [r for r in out_rows if r["value"] != ""]
    valid_sorted = sorted(valid, key=lambda r: float(r["value"]), reverse=True)
    summary = {
        "indicator_code": code,
        "name": name,
        "stat_name": stat_name,
        "unit": unit,
        "rank": rank,
        "saved_to": str(out_path),
        "total_cities": len(out_rows),
        "exact_muni": exact_cnt,
        "pref_mapped": pref_cnt,
        "missing": missing_cnt,
        "top5": [{"muni_code": r["muni_code"], "city": f"{r['pref_name']} {r['city_name']}", "value": r["value"], "year": r["year"]} for r in valid_sorted[:5]],
        "bottom5": [{"muni_code": r["muni_code"], "city": f"{r['pref_name']} {r['city_name']}", "value": r["value"], "year": r["year"]} for r in valid_sorted[-5:]],
    }
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return

    print(f"=== 取得完了: {name}（{code} / 単位: {unit or '—'}） ===")
    print(f"保存先: {out_path}")
    print(f"カバレッジ: 全{len(out_rows):,}自治体中 実測市区町村={exact_cnt:,} / 都道府県展開={pref_cnt:,} / 欠損={missing_cnt:,}")
    if valid_sorted:
        print("\n[上位5自治体]")
        for r in valid_sorted[:5]:
            print(f"  {r['muni_code']} {r['pref_name']} {r['city_name']}: {r['value']} {unit} ({r['year']})")
        print("[下位5自治体]")
        for r in valid_sorted[-5:]:
            print(f"  {r['muni_code']} {r['pref_name']} {r['city_name']}: {r['value']} {unit} ({r['year']})")
    print("\n※ `muni_code` をキーに `data/cities_all.csv` と1対1結合できます。")


def cmd_list(args: argparse.Namespace) -> None:
    if not EXTRA_DIR.is_dir():
        print("取得済みの追加データはまだありません（`data/extra/` 未作成）。")
        return
    files = sorted(EXTRA_DIR.glob("*.csv"))
    if not files:
        print("取得済みの追加データはまだありません。")
        return
    print(f"=== 取得済み追加データ（{len(files)}件 / {EXTRA_DIR}） ===")
    for p in files:
        with p.open(encoding="utf-8") as f:
            r = next(csv.DictReader(f), None)
        if r:
            print(f"  {p.name:<28s} | {r.get('indicator_name', '')} ({r.get('unit', '')}) [{r.get('year', '')}]")


def cmd_refresh_catalog(args: argparse.Namespace) -> None:
    if args.from_local_json:
        print(f"ローカルJSONからカタログ構築中: {args.from_local_json}", file=sys.stderr)
        meta = json.loads(Path(args.from_local_json).read_text(encoding="utf-8"))
    else:
        url = f"{API_META}?Lang=JP"
        print(f"e-Stat公式APIから最新指標カタログを取得中: {url}", file=sys.stderr)
        meta = http_get_json(url)
    rows = build_catalog_from_meta(meta)
    CATALOG_CSV.parent.mkdir(parents=True, exist_ok=True)
    with CATALOG_CSV.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    r4_cnt = sum(1 for r in rows if "4" in r["ranks"].split(","))
    print(f"OK: wrote {len(rows):,} domestic indicators (Rank4 municipal={r4_cnt:,}) -> {CATALOG_CSV}")


def main() -> None:
    ap = argparse.ArgumentParser(description="e-Stat 公式統計カタログ検索＆オンデマンド追加取得 CLI")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_th = sub.add_parser("themes", help="テーマ別おすすめ追加統計メニューを表示")
    p_th.add_argument("--json", action="store_true")
    p_th.set_defaults(func=cmd_themes)

    p_sr = sub.add_parser("search", help="全5,000+公式統計カタログをキーワード検索")
    p_sr.add_argument("query", help="検索キーワード（スペース区切りAND検索可）")
    p_sr.add_argument("--rank", default="all", choices=["all", "4", "3"], help="4=市区町村別のみ / 3=都道府県別 / all=両方")
    p_sr.add_argument("--category", default="", help="カテゴリ絞り込み（例: 住宅 / 労働 / 人口）")
    p_sr.add_argument("--limit", type=int, default=25)
    p_sr.add_argument("--json", action="store_true")
    p_sr.set_defaults(func=cmd_search)

    p_ft = sub.add_parser("fetch", help="指定したIndicatorCodeを全国1,741自治体分ダウンロード")
    p_ft.add_argument("indicator_code", help="19桁のe-Stat IndicatorCode")
    p_ft.add_argument("--rank", default="auto", choices=["auto", "4", "3"])
    p_ft.add_argument("--time", default="latest", help="latest または 2025CY00 等の年次コード")
    p_ft.add_argument("--pref-fallback", action="store_true", help="市区町村欠損時に同県値で補完する")
    p_ft.add_argument("--out", default="", help="保存先CSVパス（既定: data/extra/<IndicatorCode>.csv）")
    p_ft.add_argument("--json", action="store_true")
    p_ft.set_defaults(func=cmd_fetch)

    p_ls = sub.add_parser("list", help="取得済みの追加統計CSVを一覧表示")
    p_ls.set_defaults(func=cmd_list)

    p_rf = sub.add_parser("refresh-catalog", help="e-Stat APIから公式カタログ（data/estat_catalog.csv）を再生成")
    p_rf.add_argument("--from-local-json", default="", help="（開発用）ローカルのgetIndicatorInfo JSONから生成")
    p_rf.set_defaults(func=cmd_refresh_catalog)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
