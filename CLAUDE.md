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

# 5,128公式統計カタログから追加指標を検索・オンデマンド取得
python3 scripts/fetch_estat_extra.py themes
python3 scripts/fetch_estat_extra.py search "空き家" --rank 4
python3 scripts/fetch_estat_extra.py fetch 1302070100000110010
```

## 重要な注意点
- 起動時にまず `.ai/profile.md` の有無を確認する（あれば3行要約して変更点確認→続きへ、なければサンプル値で決め打ちせず最初にヒアリング）。
- ユーザーの条件・変更履歴・検討メモはローカル専用（`.gitignore` 済み）の `.ai/profile.md` / `.ai/history.md` / `.ai/notes.md` に自動蓄積し、更新時に1行で報告する。個人情報をGit追跡ファイルへ書かないこと。
- `data/cities_all.csv`（1,741自治体×71公式統計）と `data/estat_catalog.csv`（5,128公式統計カタログ）は同梱済みのため初回ダウンロード不要で即開始できる。71列にない統計（課税所得・空き家率・持ち家率・失業率・婚姻件数・保育/学校・老後施設等）が役立つ場面では、候補を提示して `scripts/fetch_estat_extra.py fetch` でオンデマンド追加取得すること。
- 推測で家賃・賃金・順位・将来の純資産を捏造しないこと。必ず `cli.py` の出力を根拠にする。
- `cli.py` の固定7分岐に収まらない固有条件（週1〜2出社継続、転職、妻だけ地場勤務、通勤沿線候補、隣町ドーナツ化、子2人耐性等）は、`webapp/engine.py` と `model/wellbeing_model.py` の関数を `import` した一時Pythonスクリプトで自由に試行錯誤して検証すること（**金額引数は必ず円単位＝万円×10,000**、基準ルートは `cli.py tree` の総合スコアと突合して単位ズレを防ぐこと。詳細は [AGENTS.md](./AGENTS.md)）。
- 常に「名目純資産」だけでなく「2026年実質現在価値（インフレ調整後）」「貯蓄・支出方針（`--spend-style frugal|standard|enjoy`）」「最低現金（破綻有無）」「1日自由時間（2〜5h逆U字）」「総合幸福スコア」「20〜34歳男女比・世代別移動」を並べてバランスよく議論する。
- `rent_source == "pref_est"`（小規模町村の推計家賃）やモデル外の定性リスク（配偶者のキャリア・同居ストレス・RTO・津波/洪水ハザード）は必ず明示する。
