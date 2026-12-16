# AI問い合わせ自動仕分けシステム

[![Python 3.13](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)](pyproject.toml)
[![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)](app/api.py)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-4169E1?logo=postgresql&logoColor=white)](app/models.py)
[![Jev](https://img.shields.io/badge/AI-Jev-6254E8)](docs/jev-setup.md)
[![CI](https://github.com/shun00200/ai-inquiry-triage/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/shun00200/ai-inquiry-triage/actions/workflows/ci.yml)

**Gmailに届く問い合わせをAIで分類し、担当部署と対応の優先度を一覧にするシステムです。**

ECサイト・Webサービスを運営する中小企業向けに、問い合わせの一次仕分けを支援します。TypeSafeのJevがカテゴリと緊急度を判定し、Pythonの業務ルールが担当部署と人による確認の要否を決定。結果をPostgreSQLへ保存し、Googleスプレッドシートで共有します。

[機能](#主な機能) · [構成](#システム構成) · [セットアップ](#セットアップ) · [検証](#テストと検証) · [ドキュメント](#ドキュメント)

## 解決する課題

問い合わせを一件ずつ読み、対応の優先度を判断して担当部署へ割り当てる作業には時間がかかります。本システムはこの一次仕分けを自動化し、担当者が確認すべき問い合わせを絞り込みます。判断が難しい内容や高緊急度の問い合わせは確認窓口へ集め、人が最終判断できるようにします。

## 主な機能

- **定期取得**：GASが5分ごとに専用ラベルの対象メールを取得し、認証付きAPIへ送信します。
- **AI判定**：Jevが6カテゴリ・3段階の緊急度を判定し、選択確率とconfidenceを記録します。
- **部署の決定**：カテゴリと業務ルールから担当部署を決め、シートへ表示します。
- **人への引き継ぎ**：高緊急度・その他・低確率・AI障害などを要確認にし、理由と候補を残します。
- **保存と同期**：DBを正本としてシートへ同期し、再送や同期失敗でも問い合わせを重複登録しません。
- **手動確定**：認証付きAPIから人が判定を確定し、AIの候補と区別して保存します。

次は振り分けのイメージです。架空の説明例であり、実測のAI判定結果ではありません。

| 問い合わせの例 | カテゴリ | 緊急度 | 担当部署 | 人の確認 |
| --- | --- | --- | --- | --- |
| 発送予定日を知りたい。急ぎではない | 配送 | 低 | 物流・配送担当 | 不要 |
| 期限内に商品の交換を申し込みたい | 返品・交換 | 中 | 返品・交換担当 | 不要 |
| 同じ注文の代金が二重に請求された | 決済 | 中 | 決済・経理担当 | 不要 |
| 商品の素材を知りたい | 商品 | 低 | 商品担当 | 不要 |
| 会員情報の変更方法を知りたい | アカウント | 低 | アカウントサポート | 不要 |
| 身に覚えのないログインと注文がある | アカウント | 高 | 問い合わせ確認窓口 | 必要 |
| 相談したいが、内容の説明が足りない | その他 | 低 | 問い合わせ確認窓口 | 必要 |

通常の部署へ振り分けるにはカテゴリ・緊急度の選択確率がともに0.80以上であることなどの条件があります。要確認の場合も部署候補を保持します。詳細は[判定ルール](docs/requirements.md#判定ルール)を参照してください。

MVPの担当範囲は、部署の決定・一覧表示と人による確定までです。自動返信、部署へのメール通知、返金・注文操作は含みません。

## システム構成

```mermaid
flowchart LR
    Gmail["Gmail / 対象メール"] --> GAS["GAS / 定期取得・同期"]
    GAS -->|認証付きHTTPS| API["FastAPI / 受付・判定・部署決定"]
    API -->|件名・本文 / 判定依頼| Jev["Jev API / カテゴリ・緊急度"]
    Jev -->|候補・確率・confidence| API
    API --> DB[(PostgreSQL)]
    API -->|保存済み結果| GAS
    GAS --> Sheets["Google Sheets / 結果・要確認一覧"]
```

| 技術 | 役割 |
| --- | --- |
| Python / FastAPI / Pydantic | REST API、入力検証、業務ルール |
| TypeSafe Jev | カテゴリ・緊急度の構造化判定 |
| Google Apps Script | Gmail取得、Sheets同期、定期トリガー |
| PostgreSQL / SQLAlchemy / Alembic | 永続化、トランザクション、スキーマ管理 |
| pytest / Node.js標準テスト / Ruff | API・DB・GASの自動テスト、静的検査 |
| GitHub Actions | 静的検査・自動テスト・migration確認 |

### 設計のポイント

- **AIと業務ルールを分離**：AIはカテゴリと緊急度の候補を返し、部署・確認条件はPythonで管理します。
- **再送に耐える受付**：メール単位の一意制約で重複を防ぎ、処理済みなら保存結果を返します。通常の再送ではAIを再実行しません。
- **DBを正本とする同期**：GASはUUIDでシートの既存行を更新し、書き込み失敗後の再実行やメモの保持に対応します。
- **人の判断を保持**：AI候補と確定値を分け、revisionで同時更新や古い結果による上書きを防ぎます。

失敗時の復旧・データモデルは[構成・データ設計](docs/architecture.md)にまとめています。

## セットアップ

Python仮想環境とローカルPostgreSQLで動作します。Python 3.13、uv、PostgreSQL 16または17、SSHクライアントを用意してください。GASテストにはNode.js 22を使います。

以下はJevとGmailを連携する検証環境の起動例です。事前に[DBの準備](docs/usage.md#準備と起動)と[Jevキーの登録方法](docs/jev-setup.md)を確認してください。

```bash
uv sync --locked
uv run python scripts/local_postgres.py start
uv run alembic upgrade head
uv run python scripts/jev.py configure
uv run python scripts/https_demo.py start --provider localhost-run --classifier jev
uv run python scripts/https_demo.py status
```

続いて[Gmail・Sheetsの設定手順](docs/usage.md)に沿ってGoogle側を設定し、新規の架空メールで動作を確認します。再起動・停止・一時URLの更新は[HTTPS環境の手順](docs/https-demo.md)を参照してください。この検証環境はPCの稼働中のみ利用できます。

## テストと検証

Python 3.13とPostgreSQLを使うCIで、認証・判定ルール・DB保存・同時受付・障害復旧・GAS同期を検証します。テストではJev・Googleサービスの応答を代替し、外部サービスの利用枠を消費せずに境界値や障害を再現します。

```bash
uv run ruff check .
uv run ruff format --check .
uv run pytest --cov=app --cov-report=term --cov-fail-under=90
node --test tests/*.test.cjs
uv run alembic check
uv run python scripts/check_repository.py --history
```

自動テストに加え、架空メールで **Gmail → GAS → Jev → DB・シート** の実接続と定期同期を確認しています。検証件数・条件は[検証記録](docs/validation.md)、最新のCI結果は[GitHub Actions](https://github.com/shun00200/ai-inquiry-triage/actions/workflows/ci.yml)を参照してください。統計的なAI精度・負荷・長時間稼働は未評価です。

## データの取り扱い

架空の問い合わせだけを使うポートフォリオMVPです。Jevには判定に必要な件名・本文を送信します。APIキー、利用アカウントのアドレス、Googleの実ID、メールデータ、ログはGitへ含めません。設定と管理方法は[Jev接続手順](docs/jev-setup.md)と[利用手順書](docs/usage.md)に記載しています。

## ドキュメント

| 資料 | 内容 |
| --- | --- |
| [要件定義書](docs/requirements.md) | 対象、機能、カテゴリ・部署、要確認条件 |
| [システム構成・データ設計](docs/architecture.md) | 通信境界、DB、再送・復旧の設計 |
| [API仕様書](docs/api-spec.md) | 認証、入出力、手動確定、エラー |
| [利用手順書](docs/usage.md) | ローカル環境、Gmail・Sheets、運用 |
| [Jev接続手順](docs/jev-setup.md) | キー登録、疎通、Jevモードの起動 |
| [検証用HTTPS](docs/https-demo.md) | 一時環境の起動・停止・復旧 |
| [検証記録](docs/validation.md) | 自動テストと実接続の結果・検証範囲 |
| [開発計画](docs/development-plan.md) | 実装構成、テスト方針、今後の課題 |
| [Jev公式情報の確認記録](docs/jev-research.md) | 採用したAPI仕様・データ取扱い条件 |

## ライセンス

[MIT License](LICENSE.md)
