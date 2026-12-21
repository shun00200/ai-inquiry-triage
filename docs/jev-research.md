# Jev公式情報の確認記録

確認日：2026-12-16（日本時間）。認証不要の公式公開ページを再確認し、HTTPアダプターを実装しました。初期検証はHTTPモックで実施し、後段で利用者がローカル登録したキーによる実APIの疎通と架空メール連携を確認しました。キーの自動取得・他プロジェクトからの探索は行っていません。

## 公式性とAPIの所在

[TypeSafe公式サイト](https://typesafe.ai/)がリンクしている`docs.typesafe.ai`を一次情報として採用しました。検索結果には似た名称の非公式サイトがあるため、設計根拠には使っていません。

- [公式Quick start](https://docs.typesafe.ai/introduction/quickstart)：Pythonの`typesafe-sdk`、`TypeSafeClient`、`TYPESAFE_API_KEY`を確認。
- [公式System One API](https://docs.typesafe.ai/api/system-one)：`POST https://api.typesafe.ai/v1/systemone`、Bearer認証、モデル名（model）・入力データ（state）・質問（questions）の指定方法を確認。
- [公式ドキュメント索引](https://docs.typesafe.ai/llms.txt)：API、SDK、制約、データ取扱いページの所在を確認。

ここにあるAPIの一般URLは公開仕様です。アカウントの秘密値や環境固有のURLとは区別します。

## 設計への採用

[Introduction](https://docs.typesafe.ai/introduction)では、Choice・Score・Noulなどの型付き質問と構造化結果が説明されています。本MVPではカテゴリ6択と緊急度3択を別々のChoiceとして同じ架空テキストに問い、最終部署と要確認はPythonで決めます。自由記述の理由生成やメールの自動操作は求めません。

[Confidence](https://docs.typesafe.ai/confidence)で、Choiceの選択肢ごとの確率とconfidenceは別の値であることを確認しました。判定条件は選択確率を使い、confidenceは別途記録します。閾値は日本語の架空データで調整し、公式値や精度保証とは扱いません。

[Models](https://docs.typesafe.ai/models)の確認時点では最新リリースは`jev-1.14.0`、`jev-latest`は同モデルを指しています。本MVPはjev-1.14.0に固定し、実応答のモデル名も検証・記録します。このモデルへのAPI接続を確認済みです。

[Model jaggedness](https://docs.typesafe.ai/model-jaggedness)には、文面の字義通りの解釈、数値・日時の扱い、不要な長文、敵対的な入力などの注意点があります。質問と選択肢の基準を具体化し、不要な引用・署名・添付を渡さず、悪意ある本文もテストに含めます。危険な入力の検出を完全な防御とは扱いません。

## 外部送信・保存への対応

[公式Legal](https://docs.typesafe.ai/legal)にはデータ保持に関する契約と、企業向けZDRの案内があります。一般アカウントが初期状態でZDRであるとは解釈しません。[Privacy Policy](https://typesafe.ai/legal/privacy-policy)はInputを学習・微調整に使わない旨を示していますが、入力の処理や保存がなくなることを意味しません。[Data Processing Addendum](https://typesafe.ai/legal/data-processing)も契約条件として実利用前に適用範囲を確認する対象です。

したがって「外部流出が絶対にない」とは保証しません。本MVPは次の境界を設けます。

1. Jevモード起動時に送信許可・架空データ確認・秘密ファイルの権限を検査する。
2. 自動テストは代替応答を使い、API契約・DB・Google連携の障害や境界値を再現する。
3. 判定対象は架空データだけ。氏名、送信者、署名、注文番号、添付、認証情報を送信しない。
4. 外部送信前に最小化と機密パターン検査。疑いがあれば送信せず要確認。マスキングの完全性には依存しない。
5. キーは実行環境に注入し、コード、Git履歴、GAS、シート、CI、ログへ含めない。
6. 通信先は公式HTTPSホストに限定し、別ホストへのリダイレクトで認証値を送らない。
7. 利用条件、適用される保持方針、アカウント権限、予算が確認できなければ連携をスキップする。

## 未確認事項

- このユーザーに適用される契約・保持設定、利用枠。キーによる認証とjev-1.14.0へのAPI接続は後段で確認しました。
- 日本語の問い合わせでの統計的な精度、遅延、費用。SDKは採用していません。
- ローカル実行モデルの提供や、データを一切外に出さずに公式APIを使う方法は今回確認していません。

SDKは導入せず公式HTTP契約に沿うアダプターを用意し、モデル名・選択肢・分布・confidenceを検証します。実APIの疎通結果は末尾を参照してください。実精度は未評価です。キーを探すための既存プロジェクトの秘密ファイルや環境変数の探索は行っていません。

## 実装後の安全設定

Jevモード起動ではリポジトリ外のキーを読み込み、送信許可と架空データ確認をプロセスへ設定します。配布設定の初期値は[利用手順の設定表](usage.md#サーバー設定)にまとめています。アダプターを直接生成しても通信直前に設定を再確認します。接続先は公式ホスト固定で、プロキシ・リダイレクト・自動再試行を使いません。送信するstateは架空の件名・本文だけで、送信者・Gmail ID・受信日時は送りません。

## Jevモード起動への対応

同日の再確認でも、[公式System One](https://docs.typesafe.ai/api/system-one)のBearer認証と、モデル名・入力データ・質問を指定する形式、[公式Models](https://docs.typesafe.ai/models)の固定モデルjev-1.14.0、[Confidence](https://docs.typesafe.ai/confidence)の選択確率とconfidenceの区別を採用しています。非公式の中継サービスには接続しません。

HTTPSスクリプトの`--classifier jev`で公式APIを使用します。キーの非表示登録、リポジトリ外保存、組み込み架空データだけの疎通コマンド、キー未設定での起動中止、Gitフックと履歴検査を追加しました。[設定・起動手順](jev-setup.md)を参照してください。

利用者によるキー登録後に、組み込み架空データ1件の直接疎通と、新規架空メール1件のGmail→GAS→Jev→DB・シートを確認しました。実行モデルはjev-1.14.0で、判定方法にJevが記録されることを確認しました。実キーはリポジトリ、GAS、シート、CI、ログへ含めていません。[検証記録](validation.md)に少数例の結果と未評価事項を記載し、日本語精度の保証とは区別しています。
