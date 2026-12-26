#!/usr/bin/env python3
"""AIエージェント壁打ち・ターミナル検証用 CLI（外部依存ゼロ・Python標準ライブラリのみ）.

使い方例:
  # 1. 住所・自治体カルテ（家賃・35年ローン・5客観リソース全国1,741順位）
  python3 cli.py address "<都道府県><自治体名>" --base "<基準自治体>" --no-gsi

  # 2. 全国1,741自治体ランキング（価値観スライダー・30〜40年マクロ対応）
  python3 cli.py rank --age 35 --married --children 1 --gross-p 650 --gross-s 350 \
      --work-mode remote --min-sust 65 --inv-ret 1.0 --inf 2.0 --top 15

  # 3. 人生の分岐ツリー（現在年齢→75歳・名目＆2026年実質現在価値・要因内訳）
  python3 cli.py tree --age 40 --married --children 1 --gross-p 700 --gross-s 300 \
      --assets 1500 --base "<現在自治体>" --cand-a "<移住候補A>" --cand-b "<移住候補B>" \
      --side 180 --inv-ret 1.0 --inf 2.0

  # 4. プリセット一覧・自治体検索
  python3 cli.py search "府中"
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "webapp"))
import engine  # noqa: E402


def cmd_address(args: argparse.Namespace) -> None:
    res = engine.analyze_address({
        "address": args.address,
        "base_city": args.base,
        "mortgage_rate": args.mortgage_rate,
        "enable_gsi": not args.no_gsi,
    })
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return
    m, sc = res["metrics"], res["scores"]
    print(f"=== {res['pref_name']} {res['city_name']}（{res['muni_code']} / {res['city_tier']}） ===")
    print(f"照合: {res['match_note']}")
    print(f"人口推移: {m['pop_2025']:,}人 → 2035年 {m['pop_2035']:,}人({m['pop_chg35']:+.1f}%) → 2065年外挿 {m['pop_2065']:,}人({m['pop_chg65']:+.1f}%)")
    print(f"人口動態実績: 日本人純移動 {m['jp_net_migration_rate_pct']:+.2f}% / 総純移動 {m['net_migration_rate_pct']:+.2f}% / 自然増減 {m['natural_change_rate_pct']:+.2f}% → 実績年率 {m['actual_pop_yr_pct']:+.2f}% vs 社人研 {m['ipss_pop_yr_pct']:+.2f}%（乖離 {m['momentum_gap_pct']:+.2f}pt）")
    print(f"世代別動態(2020→2025): 20〜34歳男女比 {m['sex_ratio_20_34']} / 25→30女 {m['cohort_f_25to30_pct']:+.1f}% / 30→35女 {m['cohort_f_30to35_pct']:+.1f}% / 子育て層(25-39) {m['cohort_child_25to39_pct']:+.1f}% / 定年期(55-60) {m['cohort_senior_55to60_pct']:+.1f}%")
    print(f"1畳家賃: {res['rent_per_tatami']:,}円 ({'実測' if res['rent_source']=='muni' else '同県基準推計'}) / 財政力: {m['fiscal_idx']}")
    print(f"5客観スコア(全国{res['total_cities']:,}自治体中): 街便利さ {sc['r3_infra']}({sc['r3_rank']:,}位) / 安全・気候 {sc['r4_safety']}({sc['r4_rank']:,}位) / 受容性 {sc['r5_openness']}({sc['r5_rank']:,}位) / 持続力 {sc['sust']}({sc['sust_rank']:,}位)")
    print(f"医療・社保: 医師 {m['doctors_per_100k']}/10万人({m['doctors_rank']:,}位) / 国保医療費 {m['nhi_med_man']}万円({m['nhi_rank']:,}位) / 第9期介護 {m['ltc_base_yen']:,}円/月")
    print(f"気候({res['climate_source']}): 日照 {m['sunshine_hours_yr']}h / 雪 {m['snow_days_yr']}日 / 寒冷光熱費 {m['climate_energy_yen']:,}円/月")
    print(f"賃金伸び: 男性25→55歳 {m['m_slope']}倍(東京1.83倍) / 女性25→35歳 {m['f_slope']}倍(東京1.27倍)")
    print("\n[ライフステージ別 推定家賃・購入価格]")
    for st in res["stages"]:
        print(f"  {st['label']:22s}: 月{st['monthly_rent_man']:>4.1f}万円 / 10年{st['rent_10y_man']:>5,}万円 ({res['base_city_label']}比 {st['base_diff_10y_man']:+,}万円) / 購入目安 {st['est_buy_price_man']:,}万円")
    print("\n[強み]")
    for s in res["strengths"]:
        print(f"  + {s}")
    print("[注意点]")
    for c in res["cautions"]:
        print(f"  ! {c}")
    if res.get("gsi"):
        g = res["gsi"]
        print(f"\n[国土地理院ピンポイント] {g['title']} | 標高 {g['elev_m']}m | 周囲150m最大勾配 {g['slope_pct']}%")
        print(f"  ハザードマップ: {g['hazard_url']}")


def cmd_rank(args: argparse.Namespace) -> None:
    payload = {
        "start_city": args.base,
        "area_filter": args.area,
        "start_age": args.age,
        "gender": args.gender,
        "married": args.married,
        "num_children": args.children if args.married else 0,
        "work_mode": args.work_mode,
        "job_type": args.job_type,
        "gross_p_man": args.gross_p,
        "gross_s_man": args.gross_s if args.married else 0,
        "start_assets_man": args.assets,
        "allowance_man_m": args.allowance,
        "juken": args.juken,
        "buy_home": args.buy_home,
        "mortgage_rate": args.mortgage_rate,
        "car_override": args.car,
        "min_sust": args.min_sust,
        "invest_return_pct": args.inv_ret,
        "inflation_pct": args.inf,
        "macro_aging_pressure": not args.no_aging,
        "spend_style": args.spend_style,
        "weights": {
            "money": args.w_money, "time": args.w_time, "infra": args.w_infra,
            "safety": args.w_safety, "conn": args.w_conn,
        },
    }
    res = engine.rank_cities(payload)
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return
    print(f"=== 全国ランキング（対象 {res['total_count']:,}自治体 / 基準: {res['base']['label']} / 鞘プラス: {res['wins_money']:,}自治体） ===")
    for c in res["commentary"]:
        print("・" + c.replace("**", ""))
    print("\n順位 | 自治体(都道府県)          | 総合 | 10年鞘(基準比) | 月家賃  | 自由時間 | R1  R2  R3  R4  R5 | 持続")
    print("-" * 100)
    for x in res["top20"][:args.top]:
        est = "*" if x["rent_source"] == "pref_est" else " "
        nm = f"{x['city_name']}({x['pref_name']})"
        print(f"{x['rank']:>4d} | {nm:<22s} | {x['custom_score']:>4.1f} | {x['delta_nw_man']:>+10,}万円 | {x['rent_monthly_man']:>4.1f}万{est} | {x['free_h']:>5.1f}h/日 | {x['r1']:>3.0f} {x['r2']:>3.0f} {x['r3']:>3.0f} {x['r4']:>3.0f} {x['r5']:>3.0f} | {x['sust']:>4.1f}")
    print("※ 月家賃の * は小規模町村のため同県市町村実測の下位四分位から推計")


def cmd_tree(args: argparse.Namespace) -> None:
    p_marry = args.plan_marry_age
    if not args.married and p_marry == 0 and args.persona == "uc3_pre30_uturn":
        p_marry = args.age + 2
    has_fam_plan = args.married or p_marry > 0
    n_ch = args.children if has_fam_plan else 0
    p_child = args.plan_child_age
    if p_child == 0 and n_ch > 0:
        p_child = max(args.age + 1, (p_marry + 2) if p_marry > 0 else (args.age + 1))
    payload = {
        "persona_id": args.persona or "",
        "start_age": args.age,
        "gender": args.gender,
        "start_city": args.base,
        "start_assets_man": args.assets,
        "gross_p_man": args.gross_p,
        "gross_s_man": args.gross_s if has_fam_plan else 0,
        "married": args.married,
        "plan_marry_age": p_marry,
        "plan_child_age": p_child,
        "num_children": n_ch,
        "job_type": args.job_type,
        "allowance_man_m": args.allowance,
        "move_age": args.move_age or (args.age + 2),
        "cand_a": args.cand_a,
        "cand_b": args.cand_b,
        "side_inc_man": args.side,
        "juken": args.juken,
        "mortgage_rate": args.mortgage_rate,
        "rto_age": args.rto_age,
        "parent_support": args.parent_support,
        "car_override": args.car,
        "invest_return_pct": args.inv_ret,
        "inflation_pct": args.inf,
        "macro_aging_pressure": not args.no_aging,
        "spend_style": args.spend_style,
    }
    res = engine.simulate_life_tree(payload)
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return
    print(f"=== 人生分岐ツリー（{res['start_age']}歳→75歳 / 基準: {res['start_city']}） ===")
    print(f"マクロ前提: {res['macro_summary']}\n")
    for s in res["insights"]:
        print("・" + s.replace("**", ""))
    print("\nID | ルート                                             | 65歳純資産 | 75歳名目(2026実質)      | 最低現金   | 自由時 | ゆとり/充実/総合")
    print("-" * 128)
    for b in res["branches"]:
        bk = "⚠️" if b["cash_bankrupt"] else "  "
        fh = f"育{b['free_h_child']}h" if b["free_h_child"] is not None else f"{b['free_h_avg']}h"
        print(f"{b['id']:2s} | {b['label'][:46]:<46s} | {b['nw_65_man']:>8,}万 | {b['nw_75_man']:>8,}万({b['nw_75_real_man']:>7,}万) | {bk}{b['min_cash_man']:>7,}万 | {fh:>5s} | {b['hedonic']:>4.1f}/{b['eudaimonic']:>4.1f}/{b['overall']:>4.1f}")


def cmd_search(args: argparse.Namespace) -> None:
    q = args.query.strip()
    hits = [r for r in engine.RAW_ROWS if q in r["city_name"] or q in r["pref_name"] or q == r["muni_code"]]
    if args.json:
        print(json.dumps(hits[:30], ensure_ascii=False, indent=2))
        return
    print(f"一致: {len(hits)}件（最大30件表示）")
    for r in hits[:30]:
        sc = engine.CITY_SCORES[r["muni_code"]]
        print(f"  {r['muni_code']} | {r['pref_name']} {r['city_name']} ({r['city_tier']}) | 人口{int(r['pop_2025']):,} | 家賃{r['rent_per_tatami']}円({r['rent_source']}) | 持続力{sc['sust']}")


def main() -> None:
    ap = argparse.ArgumentParser(description="全国1,741自治体 × 人生分岐・地理的アービトラージ CLI")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_addr = sub.add_parser("address", help="住所・自治体の詳細カルテを診断")
    p_addr.add_argument("address", help="住所または自治体名/5桁コード（例: 東京都府中市 / 広島県府中市）")
    p_addr.add_argument("--base", default="13113", help="比較基準の自治体（既定: 13113 渋谷区）")
    p_addr.add_argument("--mortgage-rate", type=float, default=1.2)
    p_addr.add_argument("--no-gsi", action="store_true", help="国土地理院APIへのオンライン照会をスキップ")
    p_addr.add_argument("--json", action="store_true", help="JSON形式で出力（AIエージェント処理向け）")
    p_addr.set_defaults(func=cmd_address)

    p_rk = sub.add_parser("rank", help="全国1,741自治体ランキング")
    p_rk.add_argument("--base", default="13113")
    p_rk.add_argument("--area", default="all", choices=["all", "tokyo", "kanagawa", "osaka", "hokkaido", "kanto", "chubu", "kinki", "tohoku", "chugoku_shikoku", "kyushu"])
    p_rk.add_argument("--age", type=int, default=35)
    p_rk.add_argument("--gender", default="male", choices=["male", "female"])
    p_rk.add_argument("--married", action="store_true")
    p_rk.add_argument("--children", type=int, default=1)
    p_rk.add_argument("--work-mode", default="remote", choices=["remote", "hybrid_w1_self", "local_job", "side_fire"])
    p_rk.add_argument("--job-type", default="standard", choices=["standard", "tokyo_premium", "uniform_national", "local_premium"])
    p_rk.add_argument("--gross-p", type=float, default=650)
    p_rk.add_argument("--gross-s", type=float, default=350)
    p_rk.add_argument("--assets", type=float, default=800)
    p_rk.add_argument("--allowance", type=float, default=3.0)
    p_rk.add_argument("--juken", action="store_true")
    p_rk.add_argument("--buy-home", action="store_true")
    p_rk.add_argument("--mortgage-rate", type=float, default=1.2)
    p_rk.add_argument("--car", default="auto", choices=["auto", "max1", "zero"])
    p_rk.add_argument("--min-sust", type=float, default=0)
    p_rk.add_argument("--inv-ret", type=float, default=2.0, help="資産運用利回り%%（下限1.0%%）")
    p_rk.add_argument("--inf", type=float, default=1.5, help="インフレ率%%")
    p_rk.add_argument("--spend-style", default="standard", choices=["frugal", "standard", "enjoy"], help="貯蓄・支出方針（frugal=余剰10%%ゆとり/standard=25%%/enjoy=40%%）")
    p_rk.add_argument("--no-aging", action="store_true", help="30〜40年人口減少・年金目減り・介護1.5倍を無効化")
    p_rk.add_argument("--w-money", type=float, default=30)
    p_rk.add_argument("--w-time", type=float, default=20)
    p_rk.add_argument("--w-infra", type=float, default=20)
    p_rk.add_argument("--w-safety", type=float, default=15)
    p_rk.add_argument("--w-conn", type=float, default=15)
    p_rk.add_argument("--top", type=int, default=20)
    p_rk.add_argument("--json", action="store_true")
    p_rk.set_defaults(func=cmd_rank)

    p_tr = sub.add_parser("tree", help="現在年齢→75歳の人生分岐ツリーを算出")
    p_tr.add_argument("--persona", default="", help="uc1_student/uc2_young_change/uc3_pre30_uturn/uc4_35_crossroads/uc5_40_prime/uc6_50_fire")
    p_tr.add_argument("--age", type=int, default=35)
    p_tr.add_argument("--gender", default="male", choices=["male", "female"])
    p_tr.add_argument("--base", default="13113")
    p_tr.add_argument("--assets", type=float, default=800)
    p_tr.add_argument("--gross-p", type=float, default=650)
    p_tr.add_argument("--gross-s", type=float, default=350)
    p_tr.add_argument("--married", action="store_true")
    p_tr.add_argument("--plan-marry-age", type=int, default=0, help="独身者が将来結婚を想定する年齢（例: 32）")
    p_tr.add_argument("--plan-child-age", type=int, default=0, help="第1子誕生を想定する年齢（例: 34）")
    p_tr.add_argument("--children", type=int, default=1)
    p_tr.add_argument("--job-type", default="standard", choices=["standard", "tokyo_premium", "uniform_national", "local_premium"])
    p_tr.add_argument("--allowance", type=float, default=3.0)
    p_tr.add_argument("--move-age", type=int, default=0)
    p_tr.add_argument("--cand-a", default="40130", help="移住候補A（自治体名または5桁コード）")
    p_tr.add_argument("--cand-b", default="02203", help="移住候補B（自治体名または5桁コード）")
    p_tr.add_argument("--side", type=float, default=0, help="副業年収（万円）")
    p_tr.add_argument("--juken", action="store_true")
    p_tr.add_argument("--mortgage-rate", type=float, default=1.2)
    p_tr.add_argument("--rto-age", type=int, default=0)
    p_tr.add_argument("--parent-support", action="store_true")
    p_tr.add_argument("--car", default="auto", choices=["auto", "max1", "zero"])
    p_tr.add_argument("--inv-ret", type=float, default=2.0)
    p_tr.add_argument("--inf", type=float, default=1.5)
    p_tr.add_argument("--spend-style", default="standard", choices=["frugal", "standard", "enjoy"], help="貯蓄・支出方針（frugal=堅実貯蓄/standard=標準/enjoy=体験重視）")
    p_tr.add_argument("--no-aging", action="store_true")
    p_tr.add_argument("--json", action="store_true")
    p_tr.set_defaults(func=cmd_tree)

    p_sr = sub.add_parser("search", help="自治体名・都道府県・5桁コードで検索")
    p_sr.add_argument("query")
    p_sr.add_argument("--json", action="store_true")
    p_sr.set_defaults(func=cmd_search)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
