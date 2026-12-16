# システム構成・データ設計

## 責務と通信境界

```mermaid
flowchart TB
    subgraph Google[Google検証環境 / 非公開]
        Gmail[専用Gmail / 架空メール]
        GAS[GAS / 取得・再送・同期]
        Sheet[Sheets / 結果と確認状態]
        Gmail --> GAS
        GAS --> Sheet
    end
    subgraph Server[Python venv / ローカル実行環境]
        API[FastAPI / 認証・検証]
        Service[Pythonサービス / 判定・確認・部署]
        Provider[Classifierインターフェース]
        DB[(PostgreSQL)]
        API --> Service
        Service --> Provider
        Service --> DB
    end
    GAS -->|HTTPS / 独立したAPI用キー| API
    API -->|DB保存後の結果| GAS
    Provider -->|架空の件名・本文| Jev[Jev公式API / カテゴリ・緊急度]
    Jev -->|候補・確率・confidence| Provider
    CI[GitHub Actions] -. 契約・業務ルール・実DBテスト .-> Server
```

Python・FastAPIを中心に、SQLAlchemyとAlembicでDB操作とスキーマ更新を管理します。依存バージョンはuv.lockで固定。RedisやCeleryは使わず同期APIとし、Dockerを使用しません。

GASはメール取得・シート書き込みのみを受け持ちます。FastAPIにGoogleの認証情報を持たせません。Jevの資格情報はサーバーだけに保持します。

## 正常時と再送時

```mermaid
sequenceDiagram
    participant G as GAS
    participant A as FastAPI
    participant D as PostgreSQL
    participant C as Jev APIアダプター
    participant S as Sheets
    G->>G: ScriptLock取得・対象メール選別
    G->>A: POST /v1/inquiries（同じメールID）
    A->>D: 一意キーでprocessing行を予約してcommit
    alt 処理済みのID
        D-->>A: 保存済み結果
    else 新しいID
        A->>C: カテゴリ・緊急度の判定
        C-->>A: 候補と確率 または障害
        A->>D: 結果・部署・確認理由をcommit
    end
    A-->>G: 保存済み結果（再送でも同じID）
    G->>S: ID検索後にupsert
    G->>G: 同期成功を記録・ScriptLock解放
```

予約と結果保存を短い別トランザクションにし、外部API待機中はDBトランザクションを保持しません。予約は一意制約で競合を防止し、同時送信でAIを重複実行しません。

GASはメール単位のIDを使います。Gmailの検索がスレッド単位になる場合も各メッセージを個別に確認し、対象外メッセージや送信済みメールを送らない設計です。既読化・スレッドラベルだけで処理済みを判定しません。

## 失敗時の設計

| 状況 | 処理・復旧 |
| --- | --- |
| API呼び出しがタイムアウト | 同じメールIDと内容を再送。結果保存済みならその結果を返す |
| 同一IDの処理が進行中 | 202とRetry-Afterを返す。新たなAI呼び出しはしない |
| processingのまま中断 | 60秒超の再送・取得時に条件付き更新で要確認へ移す。遅れて返った元処理は結果を上書きしない |
| Jevのエラー・応答不正 | 結果を未判定の要確認として保存。障害理由コードを付ける |
| DBが利用不可・commit失敗 | 成功応答しない。503とし、GASは処理済みにしない |
| DB成功後にSheetsが失敗 | GASは同期完了としない。同じPOSTで保存済み結果を取得し、シートをupsertする |
| Sheets成功後にGASが中断 | 再実行時にIDで既存行を更新し、追加しない |
| 人がAPIで判定を確定 | GETの結果で既存行を更新。AI候補を保持し、二重確定はrevision競合を検出 |

GASは単一プロジェクトに限定し、[ScriptLock](https://developers.google.com/apps-script/reference/lock/lock-service)で手動実行と定期実行の重なりを防ぎます。シートのID列・判定列は保護し、同じシートへ書く別のGASは用意しません。DBとSheetsをまたぐ原子性は保証せず、IDによる再実行可能な同期で復旧します。

JevはSDKではなく公式HTTP APIを直接呼びます。接続3秒・その他I/O10秒のタイムアウトで、自動再試行・環境プロキシ・リダイレクトを無効にしています。I/Oごとの制限であり、総時間の厳密な上限ではありません。失敗は要確認に保存し、GASの再送でもAIを再実行しません。

同期失敗メールは未完了のIDとして再処理します。GASのローカル状態は補助であり、正本はDBです。シート行には最終同期時刻を持たせ、最近30日分の対象メールを分割再走査し、GETで保存済み結果を毎回最大10行ずつ再同期します。Script Propertiesへ本文や無期限のID一覧を蓄積しません。

## データモデル

MVPは`inquiries`と`classification_results`の2テーブルです。

| inquiries | 内容 |
| --- | --- |
| id | UUID / 主キー |
| source, source_message_id | gmailなどとメッセージIDの組。一意制約 |
| payload_hash | 正規化した入力のハッシュ。同じID・違う本文は409 |
| received_at, subject, body | 受信日時と架空テキスト。送信者は保存しない |
| status | processing / classified / review_required / reviewed |
| created_at, updated_at, revision | UTC日時と楽観ロック用番号 |

| classification_results | 内容 |
| --- | --- |
| inquiry_id | 外部キー・一意制約（MVPでは1件につき1結果） |
| provider | mock / jev / unavailable |
| model_version, rule_version | 判定に使ったモデル・業務ルール版 |
| category, urgency | 元の判定候補。未判定はnull |
| category_probability, urgency_probability | 選択した候補の確率。未判定はnull |
| category_confidence, urgency_confidence | Jevのconfidence。未判定やモックはnull可 |
| suggested_department | 元のカテゴリに基づく部署候補 |
| department, requires_review, review_reasons | 実際の振り分けと理由コード |
| final_category, final_urgency, reviewed_at | 人が確定した値・日時。確認前はnull |

人の確定時に`department`を再計算し、`status=reviewed`・`requires_review=false`とします。MVPの確認者は単一の検証管理者で、個人別認証・詳細な監査履歴は後続課題です。本文を複製するAI生レスポンスやヘッダーは保存しません。

シートの列：問い合わせUUID、受信日時、カテゴリ候補、緊急度候補、選択確率、部署候補、現在の担当部署、要確認、確認理由、状態、確定カテゴリ、確定緊急度、provider、revision、最終同期時刻、メモ。件名・本文・送信者・メールID・秘密情報は転記しません。文字列は数式として評価されない方法で書き込みます。

## 検証環境

- API：uvの仮想環境で127.0.0.1:8000に起動。localhost.runの一時HTTPS経路を介してGASから接続します。Cloudflare Quick Tunnelにも対応します。
- DB：ローカルの専用PostgreSQLクラスタを127.0.0.1:55432に起動。DBのポートはインターネット公開しません。
- AI：サーバーからJev公式APIへ接続し、モデルjev-1.14.0で架空の件名・本文を分類します。
- Google：単一の検証用アカウント、専用ラベル、非公開GAS・Sheetsを使用します。
- CI：Ubuntu上に直接インストールしたPostgreSQLと代替応答で検証します。テスト用プロバイダーの設定は[利用手順](usage.md#テスト用プロバイダー)を参照してください。

PCの停止・スリープやトンネルの切断でGASから到達できなくなります。一時URLの更新・復旧は[HTTPS手順](https-demo.md)で扱います。常設ホスティングと自動デプロイは対象外です。

## 実装上の補足

APIはリポジトリ層にDB操作を集約し、HTTP・業務ルール・プロバイダーを分離しています。GoogleのOAuth承認、架空メール取得、Jev判定、DB・シート保存、5分間隔トリガーの実行を確認しました。[検証記録](validation.md)参照。
