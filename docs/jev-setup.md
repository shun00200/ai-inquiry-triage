# Jev APIの設定・起動手順

Jevで問い合わせを分類するための設定手順です。架空データのみを使います。

## 1. キーを登録する

### 登録方法

- キーは[TypeSafeコンソール](https://console.typesafe.ai/)で取得します。
- 利用条件・保持条件・利用枠を確認してください。[公式情報](jev-research.md)
- リポジトリのルートで次を実行し、端末へ非表示入力します。

```bash
uv sync --locked
uv run python scripts/jev.py configure
uv run python scripts/jev.py status
```

### 保存先と注意点

- 保存先：`~/.config/ai-inquiry-triage/jev.env`（リポジトリ外）
- 権限：ディレクトリ700、ファイル600。Git内やシンボリックリンクは拒否します。
- キーを引数・パイプ・チャットへ渡さず、GAS・シート・GitHub Secrets・ログにも保存しません。
- .env.exampleのキー欄は空のままにします。
- モデルはjev-1.14.0です。変更時はconfigureの`--model`で固定版を指定します。

## 2. 架空データ1件で疎通を確認する

```bash
uv run python scripts/jev.py check --allow-egress --synthetic-only
```

- 組み込みの架空問い合わせを1件だけ送信します。利用枠を消費する場合があります。
- Gmail・DB・既存の問い合わせは読みません。
- 成功すると、モデル名・カテゴリ・緊急度・確率・信頼度指標をJSONで表示します。
- キーや入力本文、HTTP応答の全文は表示しません。

## 3. APIを起動してGASと接続する

### 起動前

- [DBの準備](usage.md#準備と起動)を済ませます。
- GASの定期トリガーを停止します。
- 既存APIを動かしている作業フォルダで実行します。別フォルダから同じポートへ重ねて起動しないでください。

### 起動・確認

```bash
uv run python scripts/https_demo.py stop
uv run python scripts/https_demo.py start --provider localhost-run --classifier jev
uv run python scripts/https_demo.py status
```

- キーの未登録・権限不正・形式不正があれば、起動前に停止します。
- 判定方法（Classifier）がjev、接続状態（HTTPS readiness）がreachableであることを確認します。
- トンネルの選択や復旧は[起動・復旧手順](https-demo.md)を参照してください。

### GASの設定と再開

1. .local/gas-script-properties.jsonを確認し、新しいAPI_BASE_URLをGASへ設定します。
2. 新規の架空メールで手動実行し、シートの判定方法がJevであることを確認します。
3. 5分間隔のトリガーを再開します。

対象メールの条件は[利用手順書](usage.md)を参照してください。処理済み・未判定で保存済みのメールは、自動で再判定しません。

## 送信内容とGitの検査

### Jevへ送る情報

- 送信先は公式の`https://api.typesafe.ai/v1/systemone`です。
- 架空の件名・本文と判定用の質問だけを送ります。
- リダイレクト・環境プロキシ・自動再試行は使いません。
- 入力検査は完全な個人情報検出ではありません。実データは使用しません。

### Gitへの混入防止

既存フックがなければ、次の設定で検査を有効にします。既存フックがある場合は、検査コマンドを組み込んでください。

```bash
git config --local core.hooksPath .githooks
uv run python scripts/check_repository.py --staged --history
```

- コミット・push前に、実キーと追跡ファイル・履歴を照合します。CIへ実キーは渡しません。
- 検出時はpushを中止します。キーが漏れた場合は、公式コンソールで失効させます。

## 困ったとき

| 状況 | 対処 |
| --- | --- |
| キー未登録・認証失敗 | キーの有効性を確認し、登録し直す |
| 保存先・権限が不正 | リポジトリ外の保存先と、ディレクトリ700・ファイル600を確認 |
| モデルを利用できない | アカウントの利用権限を確認 |
| 利用上限・混雑 | 利用枠を確認し、時間を空けて再実行 |
| 接続失敗・応答不正 | サービスの稼働状況・モデル・API仕様を確認 |

テスト用モックへの切り替えは[利用手順書](usage.md#テスト用プロバイダー)、確認済みの範囲は[検証記録](validation.md)を参照してください。
