# API仕様書

FastAPIで実装済みのMVP契約です。JevのAPIそのものとは別です。認証付きGET /openapi.jsonで機械可読仕様を取得できます。Swagger UIは無効です。

## 共通

- ベースパス：`/v1`（healthは除外）。UTF-8 JSON、日時はタイムゾーン必須のRFC 3339、DBではUTC。
- `/health`以外は`Authorization: Bearer <API用の秘密値>`が必須です。これはJevキーとは異なる値です。
- API用キーはサーバーとGASの管理者だけが設定します。インターネット利用時はHTTPS必須、認証ヘッダーを転送先以外へ送信しません。
- 未知の入力フィールドは拒否。文字数と64KiBの本文上限を適用します。
- 共通エラー形式は`error.code`と処理用`request_id`のみ。不正入力値、本文、認証値、上流の生エラーを含めません。FastAPI標準のvalidationエラーもこの形式に整形します。

| メソッド・パス | 用途 | 正常応答 |
| --- | --- | --- |
| GET /health | 起動・DB疎通。AIには接続しない | 200（DB不可は503） |
| GET /openapi.json | 認証付きAPIスキーマ | 200 |
| POST /v1/inquiries | 受付、判定、DB保存。同一メールの再送にも使用 | 新規201、保存済み200、処理中202 |
| GET /v1/inquiries/{id} | 最新状態と結果取得 | 200 |
| PATCH /v1/inquiries/{id}/review | 人による判定確定 | 200 |

## POST /v1/inquiries

入力例はすべて架空です。以下は仕様の例で、実際の実行結果ではありません。

```json
{
  "source": "gmail",
  "source_message_id": "synthetic-message-0001",
  "received_at": "2026-12-16T10:00:00+09:00",
  "subject": "[TRIAGE-DEMO] 発送予定日の確認",
  "body": "検証用の架空問い合わせです。商品の発送予定日を教えてください。急ぎではありません。"
}
```

`source`はMVPでは`gmail`固定。メッセージIDは英数字・ハイフン・アンダースコアの1〜128文字、件名は0〜200文字、本文は空白のみ不可・1〜10,000文字。件名や本文への実データ入力は認めません。合成データであることをフラグだけで技術的に保証できないため、専用メールボックスと管理運用で制限します。

通常の結果例（確率は説明用）：

```json
{
  "id": "d69fd326-d1ed-4c93-b3bb-08d17e0d9001",
  "status": "classified",
  "received_at": "2026-12-16T01:00:00Z",
  "provider": "jev",
  "model_version": "jev-1.14.0",
  "rule_version": "triage-v1",
  "category": "配送",
  "urgency": "低",
  "category_probability": 0.96,
  "urgency_probability": 0.89,
  "category_confidence": 0.91,
  "urgency_confidence": 0.83,
  "suggested_department": "物流・配送担当",
  "department": "物流・配送担当",
  "requires_review": false,
  "review_reasons": [],
  "final_category": null,
  "final_urgency": null,
  "reviewed_at": null,
  "revision": 1
}
```

`provider=jev`では実APIの選択確率とconfidenceを記録します。両者は別の指標であり、実測の正解率を表すものではありません。テスト用の`provider=mock`は固定の代替値を返します。応答に本文・件名・送信者・メッセージID・Jev生レスポンスは含めません。

Jev失敗時もDBへ保存できれば201です。`status=review_required`、`provider=unavailable`、カテゴリ・緊急度・各確率・confidence・モデル・候補部署はnull、`department=問い合わせ確認窓口`、`requires_review=true`とします。理由例は`provider_timeout`です。

同じ`(source, source_message_id)`と同じ正規化入力なら既存結果を返し、AIを再実行しません。別内容なら409。入力ハッシュにはsource・ID・UTC受信日時・正規化件名・本文を含めます。正規化は改行形式と日時のみで、本文の意味を変える省略を行いません。

処理中の202は`id`・`status=processing`・`revision`だけを返し、`Retry-After: 5`を付けます。GASは確定結果としてシートへ書かず、後で同じPOSTを再送します。60秒を超える中断は要確認へ移し、その後のAPI取得で確定状態を返します。

## GET /v1/inquiries/{id}

POSTと同じ結果スキーマを返します。処理中は上記の簡易スキーマ、見つからない場合は404です。GASはシートのUUIDを使って再同期します。

## PATCH /v1/inquiries/{id}/review

```json
{
  "revision": 1,
  "final_category": "配送",
  "final_urgency": "中"
}
```

`review_required`の問い合わせだけを確定できます。確定カテゴリは6種類、緊急度は高・中・低のenumです。指定revisionとDBが一致しなければ409。人の確定値に基づいて部署を再計算し、`status=reviewed`、`requires_review=false`、`reviewed_at`、新しいrevisionを返します。元の候補・確率・確認理由は履歴情報として保持します。確認窓口のままが適切な「その他」も人が確定できます。

誤操作による再編集や再AI判定はMVPの対象外です。レビューが不要な`classified`状態、`processing`状態、確定済みの`reviewed`状態へのPATCHは409です。

## エラーと確認理由

| HTTP | error.code例 | 意味 |
| --- | --- | --- |
| 401 | unauthorized | 認証なし・不正（秘密値の内容は返さない） |
| 404 | inquiry_not_found | 存在しないUUID |
| 409 | duplicate_payload_conflict / revision_conflict / invalid_status | ID衝突、更新競合、確定対象外 |
| 413 | payload_too_large | HTTP本文上限超過 |
| 422 | invalid_request | enum・文字数・日時・JSON構造の不正 |
| 503 | storage_unavailable | DB保存・疎通失敗 |

確認理由の候補：`low_category_probability`、`low_urgency_probability`、`other_category`、`high_urgency`、`insufficient_context`、`unsupported_input`、`suspicious_input`、`sensitive_input_detected`、`provider_disabled`、`provider_unconfigured`、`provider_timeout`、`provider_error`、`invalid_provider_response`、`processing_interrupted`。生の上流エラー文字列は保存・返却しません。

未判定を要確認として受け付ける場合と、入力形式が壊れているため422で拒否する場合を分けます。401・409・413・422はGASで無限再送せず、本文を含めない処理失敗一覧で管理者が確認します。202・通信障害・503のみ上限付きで再送します。

## 補足

受信日時・確認日時はUTCで返します。元の判定はproviderでmock/jev/unavailableを区別します。HTTPエラー・検証エラー・DB障害は入力値を含めない形式へ整形します。想定外エラーは500 internal_errorです。

実装は[app/api.py](../app/api.py)、入出力の型は[app/schemas.py](../app/schemas.py)を参照してください。
