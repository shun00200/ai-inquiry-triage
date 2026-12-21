# Jev公式情報の確認記録

確認日：2026-12-16。公式資料をもとに、JevのHTTP APIを採用しました。

## 確認した仕様

| 公式資料 | このシステムでの採用内容 |
| --- | --- |
| [Quick start](https://docs.typesafe.ai/introduction/quickstart)・[System One API](https://docs.typesafe.ai/api/system-one) | 公式HTTP APIへBearer認証で接続。SDKは未使用 |
| [Introduction](https://docs.typesafe.ai/introduction) | カテゴリ6択・緊急度3択を判定 |
| [Confidence](https://docs.typesafe.ai/confidence) | 選択確率と信頼度指標を別々に保存 |
| [Models](https://docs.typesafe.ai/models) | モデルをjev-1.14.0に固定し、応答のモデル名も確認 |
| [Model jaggedness](https://docs.typesafe.ai/model-jaggedness) | 数値・日時・曖昧な文面などの注意点を確認 |

部署と確認の要否はPythonのルールで決めます。自由記述の理由生成やメール操作はAIへ依頼しません。

## データの取り扱い

- 送信するのは架空の件名・本文と判定用の質問です。
- 入力データには、送信者・Gmail ID・受信日時・認証情報を含めません。
- キーはリポジトリ外で管理します。[設定手順](jev-setup.md)を参照してください。
- 入力検査で機密情報などの疑いがある場合は、送信せず人の確認に回します。

保持条件は[Legal](https://docs.typesafe.ai/legal)・[Privacy Policy](https://typesafe.ai/legal/privacy-policy)・[DPA](https://typesafe.ai/legal/data-processing)で確認します。一般アカウントでデータ保持がないとは扱いません。

## 確認状況

| 確認済み | 未確認 |
| --- | --- |
| Jev実APIの認証・指定モデルへの接続 | アカウント別の保持条件・利用枠・請求額 |
| 架空メールのGmail→Jev→DB・シート保存 | 統計的な日本語精度・遅延・負荷 |

接続結果の詳細は[検証記録](validation.md)にまとめています。
