# 利用手順書

架空データ専用の検証環境向けです。Dockerは不要です。実メール・顧客データを接続しません。

## 準備と起動

Python 3.13、uv、PostgreSQL、Node.js 22を準備します。macOSでは `brew install postgresql@17`、Ubuntuでは `sudo apt-get install postgresql-16` が一例です。バイナリがPATHにない場合は `PG_BIN` にpg_ctl・initdb・psqlなどが入るディレクトリを指定します。

```bash
uv sync --locked
uv run python scripts/local_postgres.py start
uv run alembic upgrade head
```

セットアップは `.local/postgres` に専用クラスタを作り、127.0.0.1:55432だけで待ち受けます。SCRAM認証を使い、通常用triageとテスト用triage_testを作成します。既存.envが別DBを指す場合は上書きせず停止します。システムのPostgreSQLサービスは起動・登録しません。

.envと.local/pg-passwordは秘密値を含むローカル専用ファイルです。.env.exampleは項目説明用です。healthはDB接続だけを確認するので、テーブル作成にはmigrationが必要です。

DBの準備後は[Jev接続手順](jev-setup.md)でキーを登録し、`--classifier jev`を指定してAPI・HTTPSトンネルを起動します。続いて下記のGmail・Sheets設定を行います。

## テスト用プロバイダー

Jevとの接続とは別に、ローカルで再現可能なデモを行う場合はテスト用の`mock`プロバイダーを使えます。稼働中のAPI・トンネルを停止し、CLASSIFIER_MODEがmockの設定で次を実行します。

```bash
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-access-log --no-proxy-headers
```

別ターミナルで `uv run python scripts/demo.py` を実行すると同梱8件をlocalhostへ送ります。初回は5件が分類済み、その他・高緊急度・複数意図の3件が要確認になります。モックはキーワード判定で、複雑な文脈や否定表現の精度は保証しません。

## 人による確定

Jev・テスト用プロバイダーのどちらも、要確認の問い合わせをUUIDで指定して確定できます。以下の `<UUID>` は実値へ置き換えます。

```bash
uv run python scripts/review.py <UUID> --category アカウント --urgency 中
```

スクリプトは最新revisionを取得してPATCHします。競合があれば失敗し、元のAI候補は維持します。確定済みの再編集・再AI判定は対象外です。両スクリプトの送信先はlocalhost固定で、自動リダイレクト・環境プロキシを使いません。

## サーバー設定

| 設定 | 意味・初期値 |
| --- | --- |
| DATABASE_URL | postgresql+psycopg接続値。生成スクリプトが設定 |
| TEST_DATABASE_URL | localhostの_testで終わる専用DB |
| API_AUTH_TOKEN | 32文字以上の空白なしASCII。生成スクリプトが設定 |
| CLASSIFIER_MODE | mock（初期値）またはjev |
| REVIEW_THRESHOLD | 両方の選択確率の閾値。初期0.80 |
| ALLOW_JEV_EGRESS | 初期false。Jev APIへの送信許可。Jev起動スクリプトがtrueを設定 |
| JEV_SYNTHETIC_ONLY_ACK | 初期false。架空データ限定の確認。Jev起動スクリプトがtrueを設定 |
| TYPESAFE_API_KEY | 初期空。リポジトリ外の秘密ファイルからJev起動時に読み込み |
| JEV_MODEL | 初期jev-1.14.0。応答モデル名も検証 |

環境変数は.envに優先します。設定変更後はAPIを再起動します。配布設定のCLASSIFIER_MODEはmockのため、Jevを利用するときは上記の起動手順を使ってください。テスト用プロバイダーの確率は固定値で、AI精度を表しません。

## Gmail・Sheetsの実連携

検証用GASプロジェクト・非公開シート・専用ラベルとフィルタを作成し、OAuth承認後に架空メール3件でGmail→API→DB・シートの一連の処理を確認しました。5分間隔のトリガーも登録済みです。GASからlocalhostへ直接到達できないため、今回は[無料の検証用HTTPS](https-demo.md)を使用します。以下は設定・再作成手順です。実URL・Googleの実ID・アドレスは.local/とGoogle側の非公開設定だけに保存します。

1. 指定したGoogleアカウントでログインし、架空メール専用ラベル、非公開シート、単独GASプロジェクトを用意します。既存の実メールは処理対象にしません。
2. gas/Code.gsとgas/TriageCore.jsをGASエディターへ追加します。後者はTriageCore.gsという名前でも構いません。
3. gas/appsscript.jsonをマニフェストへ反映し、Advanced Gmail Serviceを有効にします。標準GCPプロジェクトではGmail APIも有効化します。[Google公式手順](https://developers.google.com/apps-script/advanced/gmail)
4. 下記Script Propertiesを管理者が直接登録します。Jevキーは登録しません。
5. setupTriage()を手動実行し、権限を確認します。InquiriesとFailuresが作成され、API管理列が保護されます。編集・共有は管理者に限定します。
6. 自分で用意した架空メールでprocessInquiries()を手動実行して検証します。このシステムからメール送信は行いません。
7. 確認後にinstallTriageTrigger()を実行し、5分間隔のトリガーを作ります。重複作成はしません。[時間主導トリガー](https://developers.google.com/apps-script/guides/triggers/installable)

| Script Property | 値の条件 |
| --- | --- |
| API_BASE_URL | 検証用HTTPSオリジン。パス・末尾スラッシュ・ユーザー情報なし |
| API_AUTH_TOKEN | サーバーの内部API用キーと一致する値 |
| GMAIL_ACCOUNT | Gmail受信・GAS実行に使う指定アカウント。実アドレスはScript Propertiesだけに設定 |
| SPREADSHEET_ID | 非公開の検証用シートID |
| GMAIL_LABEL | 架空メール専用ラベル。英数字・_/-のみ |
| SYNTHETIC_SENDER | 架空メール専用送信元のアドレス |
| SYNTHETIC_DATA_ACK | true。架空データだけであることを管理者が確認 |

GASの設定・処理・トリガー作成前に、Gmailの実行アカウントとGMAIL_ACCOUNTを照合します。一致しなければ、メール取得・シート操作・API送信を開始しません。GASプロジェクトとトリガーは指定アカウントで作成してください。[公式getProfile仕様](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users/getProfile)

実アドレスはGitHubのソース・README・PR・コミットメッセージへ記載しません。ローカルの指定先はGit管理外の.local/google-account.jsonに保存し、必要な実値をGoogleの非公開設定へ直接登録します。GMAIL_ACCOUNTは受信・実行アカウント、SYNTHETIC_SENDERは架空メールの送信者で、役割は別です。

対象は、過去30日・受信トレイ内・指定ラベル・指定送信元・件名が[TRIAGE-DEMO]で始まるメールです。本文は「検証用の架空問い合わせです。」で始めます。送信済み、添付、HTMLだけのメール、条件不一致は送信しません。Gmail APIでメッセージ単位に処理します。[公式messages.list仕様](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.messages/list)

Advanced Gmail Serviceが返す本文のバイト配列をUTF-8へ変換します。REST形式のテストデータに含まれるBase64URL文字列にも対応します。

1回につき取得最大10件・既存行再同期最大10件。ページトークンとカーソルで順に処理します。約4分を目安に次回へ持ち越しますが、通信中断時間の厳密な保証ではありません。

シートはUUIDと判定項目のみで、件名・本文・送信者・Gmail IDを転記しません。編集はメモ列のみとし、人の確定はAPIで行って再同期します。

## 障害と復旧

| 状況 | 対処 |
| --- | --- |
| DB接続不可 | 専用DBのstatus/startを確認。APIは503で未完了扱い |
| AI利用不可 | 未判定・要確認として保存。人がAPIで確定 |
| 同じメールが処理中 | 202。GASは後で再送 |
| 処理中断が60秒超 | 次の同一メール再送またはID取得で要確認へ移す。再AI判定しない |
| シート書き込み失敗 | 成功キャッシュを作らず再実行。同じUUIDの行を更新 |
| 401・409・422等 | Failuresへ固定コードを記録して再送停止。原因解消後に該当失敗行を削除 |
| 202・通信失敗・429・5xx | 最大8回のGAS実行で再試行。その後retry_exhaustedで手動確認 |
| トリガー全体失敗 | triage_run_failed:処理段階を確認。configuration、gmail_list、payload等の固定値だけを記録し、生エラーや本文をログへ追加しない |
| Gmailページトークン無効 | トークンを破棄し次回先頭から再走査。IDで重複防止 |

FailuresのキーはGmail IDのSHA-256です。手動再試行では該当失敗行を削除し、成功キャッシュが失効するまで最大6時間待つか、管理者が該当キャッシュを削除します。機密を含むデバッグログは追加しません。

## Jev接続と送信範囲

[公式確認記録](jev-research.md)を読み、適用保持条件・権限・予算を確認した後だけ設定します。キーは公式コンソールから取得し実行環境へ直接投入します。チャットやGitへ貼る必要はありません。

[Jev実APIの設定手順](jev-setup.md)に従って、`scripts/jev.py configure`でキーをリポジトリ外へ非表示入力し、組み込みの架空データ1件で疎通を確認します。その後、HTTPS起動の`--classifier jev`でCLASSIFIER_MODE・通信許可・架空データ確認を明示的に有効化します。送信前に架空の目印・機密らしいパターン・危険な指示・対応外入力を検査しますが、完全な検出ではありません。実データは使用しません。

公式HTTPSホストへの直接HTTPのみで、リダイレクト・環境プロキシ・自動再試行は無効。接続3秒・その他I/O10秒のタイムアウトを設定します。応答上限・確率・選択肢・モデル名を検証し、不正なら要確認です。2026-12-16に架空データの直接疎通とGmailからDB・シートへの実接続を確認しました。精度評価・負荷試験は未実施です。

## 終了・データ保持

APIはCtrl+C、DBは `uv run python scripts/local_postgres.py stop` で停止します。データは保持され再起動できます。終了時はGoogleトリガーを停止し、架空メール・シート行・専用DBデータを削除し、不要キーを失効します。保存目安30日は手動運用で、自動削除機能はありません。
