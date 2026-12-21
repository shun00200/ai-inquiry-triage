# API仕様書

問い合わせの受付、判定結果の取得、人による確定を行うAPIです。Jevとの通信はサーバー側で行います。機械可読の仕様は、認証付きのGET /openapi.jsonで取得できます。

## 共通

- データ形式はUTF-8のJSONです。日時はタイムゾーンを含むRFC 3339形式で受け付け、UTCで返します。
- `/health`以外には`Authorization: Bearer <API用の秘密値>`を指定します。JevのAPIキーとは別の値です。
- インターネット経由の接続にはHTTPSを使います。API用の秘密値をURLに含めません。
- 定義されていない入力項目は受け付けません。文字数制限と、HTTP本文64KiBの上限を適用します。

| メソッド・パス | 用途 | 正常応答 |
| --- | --- | --- |
| GET /health | 起動・DB接続の確認 | 200（DBに接続できない場合は503） |
| GET /openapi.json | API仕様の取得 | 200 |
| POST /v1/inquiries | 問い合わせの受付・判定・保存 | 新規201、受付済み200、処理中202 |
| GET /v1/inquiries/{id} | 最新の判定結果と確認状態の取得 | 200 |
| PATCH /v1/inquiries/{id}/review | 人による判定の確定 | 200 |

## POST /v1/inquiries

### 送信する内容

以下は架空の入力例です。

```json
{
  "source": "gmail",
  "source_message_id": "synthetic-message-0001",
  "received_at": "2026-12-16T10:00:00+09:00",
  "subject": "[TRIAGE-DEMO] 発送予定日の確認",
  "body": "検証用の架空問い合わせです。商品の発送予定日を教えてください。急ぎではありません。"
}
```

| 項目 | 意味・入力条件 |
| --- | --- |
| source | 受付元。現在はgmailを指定 |
| source_message_id | メール単位のID。半角英数字・ハイフン・アンダースコアで1〜128文字 |
| received_at | 受信日時。タイムゾーンを含める |
| subject | 件名。0〜200文字 |
| body | 本文。1〜10,000文字。空白だけの入力は不可 |

同じメールを再送するときは、同じメールIDと内容を送ります。受付済みなら保存した結果を返し、AI判定を繰り返しません。同じIDで内容が異なる場合は409です。日時の表記や改行形式を揃えて比較しますが、本文を省略したり意味を変えたりはしません。

入力は架空の問い合わせに限定します。専用メールボックスと対象メールの条件を使い、実データを処理しない運用とします。

### 判定結果

通常の応答例です。確率などの値は説明用で、実際の実行結果ではありません。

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

| 結果例の項目 | 読み方 |
| --- | --- |
| id / status | 問い合わせIDと処理状態。この例のclassifiedは「分類済み」 |
| category / urgency | AIが選んだカテゴリと緊急度 |
| category_probability / urgency_probability | 選ばれたカテゴリ・緊急度の確率。0〜1の値 |
| category_confidence / urgency_confidence | Jevが返す別の信頼度指標。選択確率や実測の正解率とは区別 |
| suggested_department / department | カテゴリに対応する部署候補と、実際に割り当てた担当部署 |
| requires_review / review_reasons | 人の確認が必要かどうかと、その理由 |
| final_category / final_urgency / reviewed_at | 人が確定したカテゴリ・緊急度と確定日時。未確定ではnull |
| provider / model_version / rule_version | 判定方法、使用したAIモデル、業務ルールのバージョン |
| revision | 更新番号。人による確定時に、古い結果を上書きしないために使用 |

Jevを利用した場合は、実APIの選択確率と信頼度指標を記録します。テスト用の判定では固定の代替値を使います。応答には、問い合わせ本文・件名・送信者・メールID・Jevからの応答全文を含めません。

### 判定できなかった場合

Jevとの通信失敗などで判定できなくても、DBに保存できれば201を返します。カテゴリ・緊急度・確率などは未判定とし、人の確認が必要な問い合わせとして保存します。担当部署は「問い合わせ確認窓口」となります。

人の確認対象になる条件は[要件定義書の判定ルール](requirements.md#判定ルール)を参照してください。

### 処理中の場合

処理中は202を返し、問い合わせID・処理状態・更新番号だけを通知します。`Retry-After: 5`は、5秒後を目安に再送する案内です。GASはこの時点では確定結果としてシートへ書き込みません。

処理が中断したまま60秒を超えた場合は、再送または結果取得の際に要確認へ変更します。AI判定は自動でやり直しません。

## GET /v1/inquiries/{id}

問い合わせIDを指定し、最新の判定結果と確認状態を取得します。応答項目は受付時と同じです。処理中の場合は簡易応答、IDが見つからない場合は404を返します。GASはこのAPIでシートの既存行を更新します。

## PATCH /v1/inquiries/{id}/review

要確認の問い合わせに対して、人がカテゴリと緊急度を確定します。

```json
{
  "revision": 1,
  "final_category": "配送",
  "final_urgency": "中"
}
```

更新番号には、直前に取得した結果のrevisionを指定します。確定するカテゴリと緊急度は、それぞれfinal_categoryとfinal_urgencyに設定します。カテゴリは6種類、緊急度は高・中・低から選びます。

確定後は担当部署を再計算し、確認済みの状態・確定日時・増加した更新番号を返します。AIが返した元の候補や確率、確認理由は残します。「その他」を確認窓口で対応すると判断した場合も確定できます。

ほかの処理ですでに更新されていた場合は409です。処理中、確認不要、確定済みの問い合わせも確定できません。確定後の再編集やAIによる再判定はMVPの対象外です。

## エラー時の応答

| HTTP | 内容 |
| --- | --- |
| 401 | 認証情報がない、または正しくない |
| 404 | 指定した問い合わせIDが見つからない |
| 409 | 同じメールIDで内容が異なる、同時更新が発生した、確定できない状態だった |
| 413 | HTTP本文が上限を超えている |
| 422 | 選択肢・文字数・日時・JSON形式などが正しくない |
| 503 | DBに接続できない、または保存に失敗した |
| 500 | 想定外のサーバーエラーが発生した |

入力形式が不正な場合の応答例（HTTP 422）：

```json
{
  "error": {"code": "invalid_request"},
  "request_id": "a3eb2cec-9b4d-4c63-8d46-1cef83abbf48"
}
```

error.codeはエラーの種類を示し、この例では「入力形式の誤り」です。request_idは、どの処理で発生したかを確認するためのIDです。入力値・本文・認証情報や、内部処理・Jevのエラーメッセージ全文は応答に含めません。

GASは認証や入力の誤りなどを繰り返し再送せず、エラー一覧へ記録します。処理中、一時的な通信障害、アクセス集中、サーバー障害の場合は、回数を制限して再送します。

実装は[APIのソースコード](../app/api.py)、詳しい項目定義は[入出力の型定義](../app/schemas.py)を参照してください。
