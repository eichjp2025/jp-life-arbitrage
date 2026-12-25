# CLAUDE.md

このリポジトリで人生設計・移住・Uターン・住宅購入の壁打ちを行う際は、まず [AGENTS.md](./AGENTS.md) のルールと推奨フローを読み、**ユーザーの条件が未指定なら最初に必ずヒアリングを行ってから** `python3 cli.py`（または `webapp/engine.py`）を実行し、**全国1,741自治体の一次統計に基づく実測結果**で回答してください。

## よく使うコマンド

```bash
# 自治体検索（同名自治体の5桁muni_code確認）
python3 cli.py search "府中"

# 住所・自治体カルテ
python3 cli.py address "<都道府県><対象自治体名>" --base "<都道府県><現在自治体名>" --no-gsi

# 全国1,741自治体ランキング（保守マクロ：運用1.0%・物価2.0%）
python3 cli.py rank --age 35 --married --children 1 --gross-p 650 --gross-s 350 \
  --base "<現在自治体>" --work-mode remote --min-sust 65 --inv-ret 1.0 --inf 2.0 --top 15

# 75歳までの人生分岐ツリー（標準＆保守の比較）
python3 cli.py tree --age 40 --married --children 1 --gross-p 700 --gross-s 300 \
  --assets 1500 --base "<現在自治体>" --cand-a "<候補自治体A>" --cand-b "<候補自治体B>" \
  --side 180 --parent-support --car max1 --inv-ret 1.0 --inf 2.0

# ローカルWeb UI起動（ブラウザで見たい場合）
python3 webapp/server.py
```

## 重要な注意点
- ユーザーの条件を聞かずにサンプル自治体や固定プロフィールで決め打ち実行しないこと。
- 推測で家賃・賃金・順位・将来の純資産を捏造しないこと。必ず `cli.py` の出力を根拠にする。
- 常に「名目純資産」だけでなく「2026年実質現在価値（インフレ調整後）」「最低現金（破綻有無）」「1日自由時間（2〜5h逆U字）」「総合幸福スコア」を並べてバランスよく議論する。
- `rent_source == "pref_est"`（小規模町村の推計家賃）やモデル外の定性リスク（配偶者のキャリア・同居ストレス・RTO・津波/洪水ハザード）は必ず明示する。
