# Jev APIの設定・起動手順

Gmail→GAS→API→DB・シートの判定を、TypeSafeの公式Jev APIで行います。`--classifier jev`を指定するとJevが返したカテゴリ・緊急度・選択確率・confidence・モデル名を保存します。選択確率とconfidenceはAPI応答の値をそれぞれ記録します。

## キーの保存先と送信範囲

キーは公式[TypeSafeコンソール](https://console.typesafe.ai/)で取得します。[公式Quick start](https://docs.typesafe.ai/introduction/quickstart)と[データ取扱い条件](https://docs.typesafe.ai/legal)を確認してください。キー取得や課金設定はこのスクリプトでは行いません。

実キーを保存する場所は **ホームディレクトリの.config/ai-inquiry-triage/jev.env** です。Gitリポジトリの外に置き、ディレクトリを700、ファイルを600にします。保存先が別のGitリポジトリ内になっている場合や、シンボリックリンクの場合も拒否します。キーは画面へ表示せず、コマンド引数・シェル履歴・GAS・シート・GitHub Secretsへ渡しません。.env.exampleのTYPESAFE_API_KEYは空欄のままにします。

送信先は公式の `https://api.typesafe.ai/v1/systemone` 固定です。送るのは架空の件名・本文と質問だけで、送信者、Gmail ID、受信日時は含めません。リダイレクト・環境プロキシ・自動再試行は無効です。架空の目印と機密パターン検査はAPIアダプター側でも確認しますが、完全な個人情報検出ではありません。実データは使わないでください。

## 1. キーを登録する

リポジトリのルートで実行します。端末の非表示入力にキーを入力してください。チャットへ貼る必要はありません。パイプやキー引数には対応せず、非表示入力ができない場合は中止します。

```bash
uv sync --locked
uv run python scripts/jev.py configure
uv run python scripts/jev.py status
```

configureはキーを保存する操作です。疎通確認とAPI起動は次の手順で行います。モデルは初期値で`jev-1.14.0`へ固定します。別の公式バージョンを使う場合はconfigureの`--model`に固定バージョンを指定します。latest等の別名は使いません。

## 2. 架空データ1件で疎通を確認する

次のコマンドは組み込みの架空問い合わせを1件だけ公式Jevへ送信します。利用枠を消費する可能性があります。Gmail・DB・既存問い合わせは読みません。両方のフラグがない場合は通信しません。

```bash
uv run python scripts/jev.py check --allow-egress --synthetic-only
```

成功時は`provider=jev`相当の構造化JSON、モデル名、カテゴリ、緊急度、選択確率、confidenceを出力します。キー・入力本文・生のHTTP応答は出しません。出力が同じ確率でも固定値の挿入ではなく、APIの返却値です。値の違いを精度の証明には使いません。

| 固定エラーコード | 対処 |
| --- | --- |
| jev_credentials_missing_run_configure | configureを実行 |
| jev_credentials_permissions_must_be_600 | 秘密ファイルの権限を600へ戻す |
| provider_auth_error | キーの有効性を確認してconfigureで更新 |
| provider_access_denied | アカウントのAPI・モデル利用権限を確認 |
| provider_rate_limited / provider_overloaded | 時間を空け、利用枠を確認して手動再実行 |
| provider_timeout / provider_error | 公式サービスの稼働と接続を確認 |
| invalid_provider_response | モデルと契約仕様を確認。結果は採用しない |

## 3. Gmail連携用APIをJevモードで起動する

[ローカルDBの準備](usage.md)を済ませ、DB・API認証を設定した既存の実行用チェックアウトで作業します。稼働中APIと別の作業用チェックアウトから同じポートに重ねて起動しないでください。GASの時間主導トリガーを止め、既存のトンネルを、そのトンネルを起動したチェックアウトから停止します。コードを更新後に実行します。

```bash
uv run python scripts/https_demo.py stop
uv run python scripts/https_demo.py start --provider localhost-run --classifier jev
uv run python scripts/https_demo.py status
```

Jevを明示選択した場合だけ、外部の秘密ファイルからキーを読み、Jevモード・通信許可・架空データ確認をAPIのプロセス環境へ設定します。キーがない、権限が広い、形式が不正な場合はAPIやトンネルを起動する前に止まります。既に別モードで起動中なら、停止・再起動を求めます。勝手にmockへ切り替えません。statusのClassifierがjevで、HTTPS readinessがreachableになっていることを確認します。

API_BASE_URLが変わるので、.local/gas-script-properties.jsonの値をGASのScript Propertiesへ反映します。JevキーはGASに登録しません。その後GASのprocessInquiriesを手動実行し、シートのproviderがjevであることを確認してから5分間隔トリガーを再開します。

**既に処理済みのメールは再分類されません。** モックの結果は冪等性により保持されます。新しい架空メールを送って確認してください。本文の先頭は「検証用の架空問い合わせです。」、件名の先頭は[TRIAGE-DEMO]とし、指定送信元・専用ラベル・受信トレイ等の[GAS条件](usage.md)も満たします。API障害等で未判定・要確認として保存された問い合わせも、自動でJevへ再送しません。

## テスト用プロバイダー

再現可能なデモには`--classifier mock`も利用できます。切り替え前にGASトリガーとAPI・トンネルを停止します。このモードではキーワードによる代替判定を行い、JevキーはAPIプロセスへ渡しません。[設定の初期値とローカルデモ](usage.md#テスト用プロバイダー)を参照してください。キーの失効は公式コンソールで行います。

## Gitへ含めないための検査

新規チェックアウトでは次を実行すると、コミット前・コミットメッセージ検査・push前の検査が有効になります。既存のカスタムフックがある場合は、同じ検査コマンドをそのフックへ組み込みます。

```bash
git config --local core.hooksPath .githooks
uv run python scripts/check_repository.py --staged --history
```

現在の外部秘密ファイルにあるキーと、追跡対象・コミット履歴・コミットメッセージを照合し、値を表示せずに中止します。追跡ファイルへの空でないTYPESAFE_API_KEY設定行も拒否します。CIではキーを受け取らず、全履歴を取得して一般の漏えいパターンを検査します。フックを無効化したり強制追加したりせず、検査エラーがあればpushを中止してください。万一既に送った場合は、履歴削除だけで安全とせず、まず公式コンソールでキーを失効します。

## 検証範囲

自動テストでは、公式HTTP契約を代替し、実PostgreSQLへのJev結果保存・再送、キー漏えい防止と通信前停止を確認します。2026-12-16には利用者の非表示入力後、上記の直接疎通と新規架空メールのDB・シート保存、時間主導型の同期まで確認しました。実際の認証値・キー・実行環境のURL・Google IDは検証資料に記載しません。実モデルの日本語精度・実請求額・負荷・遅延は未評価です。[検証記録](validation.md)を参照してください。
