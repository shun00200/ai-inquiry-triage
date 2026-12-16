# AI問い合わせ自動仕分けシステム

ECサイト・Webサービスを運営する中小企業の一次対応を支援するポートフォリオMVPです。6カテゴリ・3段階の緊急度を判定し、担当部署または人による確認窓口へ振り分けます。

**Docker不要。Python仮想環境とローカルPostgreSQLで動作します。現在の検証環境ではJev実API（jev-1.14.0）を使用し、外部AI通信が有効です。**

2026-12-16に実接続を確認しました。対象は架空の問い合わせに限定し、件名・本文をTypeSafeの公式APIへ送信して分類します。APIキーはリポジトリ外の非公開設定で管理します。

新規インストール時の安全な初期値は`mock`で、外部AI通信は無効です。実際の検証環境では、キー登録後に`--classifier jev`を明示してJevモードを有効化しています。[Jevの設定・切替手順](docs/jev-setup.md)を参照してください。

## 実装状況

| 機能 | 状態 |
| --- | --- |
| FastAPI受付・認証・入力検証 | 実装・ローカル検証済み |
| PostgreSQL保存・migration・重複防止 | 実装・実DBテスト済み |
| 部署決定・要確認・人の確定 | 実装・モックで検証済み |
| GASのGmail取得・Sheets同期 | 非公開Google環境で架空メール3件をDB・シートまで検証済み。5分間隔の自動同期も確認 |
| Jev公式API接続 | 実キーでの疎通と、新規架空メールのGmail→Jev→DB・シート保存を確認。モデルjev-1.14.0。統計的な精度評価は未実施 |
| GitHub Actions | Dockerを使わない静的検査・PostgreSQL統合テストを定義 |

任意のモックモードはキーワードに反応するデモ用処理です。モックが返す確率は固定値で、AIの精度・確信を示しません。Jevモードでは実APIの返却確率・confidenceを使用します。返信生成、返金・注文操作、部署への通知、本番デプロイは対象外です。

新規架空メールを実APIで分類し、シートのprovider=jevを確認しました。通常の再送では保存済み結果を再利用します。指定された既存のモック結果2件も、元結果を非公開バックアップに残してJevで再判定し、同じUUIDの結果を更新しました。

## システム構成

```mermaid
flowchart LR
    Gmail[専用Gmail / 架空メール] --> GAS[GAS / 定期取得]
    GAS -->|HTTPS + API認証| API[FastAPI / Python venv]
    API --> Logic[Python / 判定・部署ルール]
    Logic --> Jev[Jev実API / 現在の検証環境]
    Logic -. 新規導入時の初期値 .-> Mock[モック / 外部AI通信なし]
    API --> DB[(ローカルPostgreSQL)]
    API -->|保存済み結果| GAS
    GAS --> Sheets[非公開Sheets / 一覧・要確認]
```

DBを正本とし、GASが保存済み結果をIDでシートへupsertします。再送・同時受付で判定の二重実行を防ぎ、シート書き込み失敗後も復旧できます。高緊急度・その他・低確率・AI障害は確認窓口へ回します。

## ローカルで試す（モック・外部AI通信なし）

必要環境：Python 3.13、uv、PostgreSQL 16または17、Node.js 22（GASテスト用）。ローカル検証環境はPython 3.13.5 / PostgreSQL 17.12 / Node.js 22.22.3です。

macOSでPostgreSQLがない場合は `brew install postgresql@17` を使用できます。常駐サービスの登録は不要です。WindowsではWSL2を想定し、ネイティブWindowsは未検証です。

```bash
uv sync --locked
uv run python scripts/local_postgres.py start
uv run alembic upgrade head
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-access-log --no-proxy-headers
```

別ターミナルで同じリポジトリへ移動して実行します。

```bash
uv run python scripts/demo.py
```

8件の架空データを投入します。再実行しても同じUUIDと保存済み結果が返ります。API用キーとDBパスワードはセットアップ時に生成され、権限600のローカル設定へ保存されます。画面には出力しません。

停止時はAPIをCtrl+Cで終了し、次を実行します。

```bash
uv run python scripts/local_postgres.py stop
```

## 無料の検証用HTTPS

Cloudflare Quick Tunnelまたはlocalhost.runで、このPCのAPIを認証付きHTTPSへ接続できます。常時稼働のホスティングではありません。検証時はlocalhost.runを使用しました。現在の検証環境と同じJev構成を起動する場合は、ローカルセットアップ・migration・[Jevキー登録](docs/jev-setup.md)後に実行します。

```bash
uv run python scripts/https_demo.py start --provider localhost-run --classifier jev
uv run python scripts/https_demo.py status
```

接続先とGAS向け設定はGit管理外の.local/に保存されます。再起動でURLが変わるためGASのAPI_BASE_URLも更新します。停止は `uv run python scripts/https_demo.py stop` です。停止前にGASの定期トリガーも止めてください。[詳細手順](docs/https-demo.md)

## Jevを利用する

公式キーを端末へ非表示入力し、リポジトリ外に保存します。GAS・シート・GitHubへキーを登録する必要はありません。

```bash
uv run python scripts/jev.py configure
uv run python scripts/jev.py check --allow-egress --synthetic-only
```

稼働中のモックAPI・トンネルを停止後、`uv run python scripts/https_demo.py start --provider localhost-run --classifier jev`でJevを選びます。新しいURLをGASへ反映し、新規の架空メールでproviderがjevになることを確認します。既存のモック結果は再分類しません。[安全なキー登録・切替手順](docs/jev-setup.md)を参照してください。キー未設定ではJev起動を止め、モックへ黙って切り替えません。

## テスト

```bash
uv run ruff check .
uv run ruff format --check .
uv run pytest --cov=app --cov-report=term --cov-fail-under=90
node --test tests/*.test.cjs
uv run alembic check
uv run python scripts/check_repository.py
```

Pythonテストは外部ネットワーク接続を禁止し、localhostのPostgreSQLだけを許可します。専用の `triage_test` DB内にテストごとのスキーマを作り、終了時に削除します。通常用DBをテストで初期化しません。[検証記録](docs/validation.md)を参照してください。

## API

| メソッド・パス | 用途 |
| --- | --- |
| GET /health | DB疎通。認証不要 |
| POST /v1/inquiries | 受付・判定・保存・冪等な再送 |
| GET /v1/inquiries/{id} | 最新の結果・確認状態 |
| PATCH /v1/inquiries/{id}/review | revisionを指定して人が確定 |
| GET /openapi.json | 認証付きの機械可読API仕様 |

health以外は内部用Bearer認証が必要です。Swagger UIは無効で、[API仕様書](docs/api-spec.md)とlocalhost用の[確認スクリプト](scripts/review.py)を用意しています。

## 機密情報・公開方針

- リポジトリは非公開。公開への変更、Pages、公開デモ、公開コンテナ、秘密を含む成果物の配布は行いません。
- APIキー・実メール・実個人情報・Googleの実ID・DBデータ・ログ・利用アカウントの実アドレスをGitへ含めません。
- GASは非公開設定のGMAIL_ACCOUNTと実行アカウントを照合し、一致しなければ処理を停止します。
- Jevはモード選択、外部通信許可、架空データ限定の確認、サーバー側キーがそろう場合だけ呼び出します。GASへJevキーを渡しません。
- 外部AIを使う場合、情報は事業者へ送信されます。入力検査は完全ではないため、実データは使用しません。
- コミット前とCIで[除外・秘密値検査](scripts/check_repository.py)を行い、.gitignoreだけに依存しません。

## ドキュメント

- [要件定義書](docs/requirements.md)
- [構成図・データ設計・復旧](docs/architecture.md)
- [API仕様書](docs/api-spec.md)
- [開発計画・テスト方針](docs/development-plan.md)
- [Jev公式情報の確認記録](docs/jev-research.md)
- [Jev実APIのキー登録・疎通・起動手順](docs/jev-setup.md)
- [利用手順書・Google連携設定](docs/usage.md)
- [検証記録・未確認事項](docs/validation.md)

2026-12-16（日本時間）更新。Dockerは後続の任意対応に変更し、今回の実装・テスト・CIには使用していません。
