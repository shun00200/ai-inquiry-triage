# 検証用APIの起動・復旧手順

ローカルで動くAPIを、HTTPS経由でGASから利用するための手順です。無料のトンネルサービスで一時的な接続先を用意します。PCの停止やスリープで接続できなくなるため、検証時に使う構成です。

## 目次

- [起動方法](#起動方法)
  - [事前準備](#事前準備)
  - [トンネルの選択](#トンネルの選択)
  - [APIとトンネルの起動](#apiとトンネルの起動)
  - [GASへの設定](#gasへの設定)
  - [接続確認](#接続確認)
  - [設定ファイルとログ](#設定ファイルとログ)
- [復旧手順](#復旧手順)
  - [状態の確認](#状態の確認)
  - [再起動とGAS設定の更新](#再起動とgas設定の更新)
  - [よくある接続トラブル](#よくある接続トラブル)
- [停止方法](#停止方法)

## 起動方法

### 事前準備

[利用手順書](usage.md#準備と起動)に沿ってPython・uv・PostgreSQLを準備し、リポジトリのルートで実行します。

```bash
uv sync --locked
uv run python scripts/local_postgres.py start
uv run alembic upgrade head
```

続いて[Jevのキー登録](jev-setup.md#1-キーを登録する)を済ませます。すでに登録済みの場合は、その設定を使います。

### トンネルの選択

| サービス | 必要なツール | 起動時の指定 |
| --- | --- | --- |
| localhost.run | SSHクライアント | --provider localhost-run |
| Cloudflare Quick Tunnel | cloudflared | --provider cloudflare |

実接続の検証ではlocalhost.runを使用しました。[無料枠の仕様](https://localhost.run/docs/free-tier)では登録不要ですが、共有帯域による速度制限があり、接続先のドメインも定期的に変わります。

Cloudflareを選ぶ場合は、公式配布のcloudflaredを準備します。macOSでの導入例は`brew install cloudflared`です。[Quick Tunnelの仕様](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/)では、アカウント・独自ドメインなしで一時URLを発行できますが、再起動でホスト名が変わり、稼働保証はありません。

localhost.runへの接続時は、スクリプトが[公式のSSHホスト鍵指紋](https://localhost.run/docs/security)との一致を確認します。個人のSSH設定・鍵・エージェントは使いません。SSHホスト鍵とHTTPS証明書の検証も省略しません。トンネル運営者がHTTPSを終端するため、どちらのサービスも架空データだけで利用します。

### APIとトンネルの起動

localhost.runを使う場合：

```bash
uv run python scripts/https_demo.py start --provider localhost-run --classifier jev
```

Cloudflareを使う場合は、次のコマンドで起動します。どちらか一方を選んでください。

```bash
uv run python scripts/https_demo.py start --provider cloudflare --classifier jev
```

APIは127.0.0.1:8000、DBは127.0.0.1:55432で待ち受けます。トンネル経由で接続できるのはAPIだけです。Jevのキーはリポジトリ外の設定から読み込み、アクセスログは出力しません。

このスクリプトが起動したAPIとトンネルだけを管理します。8000番を別のプロセスが使っている場合は、誤ってそのサービスを公開しないよう起動を中止します。OS起動時の自動起動や、常駐サービスには登録しません。

### GASへの設定

起動が成功したら、Git管理外の.local/gas-script-properties.jsonを確認し、GASのScript Propertiesへ次を設定します。

| 設定項目 | 設定する内容 |
| --- | --- |
| API_BASE_URL | 起動時に発行されたHTTPSの接続先URL |
| API_AUTH_TOKEN | サーバーと共通の、内部API用の認証キー |

トンネルを再起動して接続先が変わった場合も、API_BASE_URLを更新します。認証キーをURLやログに含めないでください。接続先URLだけでは保護されたAPIを利用できません。

Gmail・シートの準備と、GASの初回設定・トリガー作成は[利用手順書](usage.md)を参照してください。

### 接続確認

```bash
uv run python scripts/https_demo.py status
```

正常時の表示例（抜粋）：

```text
API=running; HTTPS=running
HTTPS readiness: reachable
Classifier: jev
```

APIとトンネルが起動し、HTTPSで接続可能、判定方法がJevになっていることを表します。スクリプトはHTTPS証明書、稼働確認APIの応答、認証なしの問い合わせAPIが拒否されることを確認します。プロセスが起動しているだけでは、接続可能とは判断しません。

GASから問い合わせ処理を手動実行し、架空メールの結果がシートへ反映されることを確認してから、定期トリガーを有効にします。

### 設定ファイルとログ

| Git管理外のファイル | 内容 |
| --- | --- |
| .local/https-runtime.json | 接続先URLと稼働状態 |
| .local/gas-script-properties.json | GASへ設定する値。認証キーを含む |
| .local/google-resources.json | Googleプロジェクト・シートの実ID |
| .local/api.log / tunnel.log | ローカルの起動・接続ログ |
| .local/ssh-known-hosts | localhost.runの検証済み公開ホスト鍵 |

これらはGitへ追加しません。実アドレス・キー・URL・Google IDをREADME、PR、コミットメッセージ、スクリーンショットへ転記しないでください。検査スクリプトも、ローカル設定の実値が混入していないか確認します。

## 復旧手順

### 状態の確認

PCのスリープ・電源断、ネットワーク切断、プロセス停止で、GASから接続できなくなることがあります。まず接続確認コマンドで現在の状態を確認します。

```bash
uv run python scripts/https_demo.py status
```

接続できない場合はunavailableと表示されます。プロセスの起動状況も確認し、次の手順で起動し直します。

### 再起動とGAS設定の更新

1. GASの定期トリガーを停止します。
2. 既存のAPIとトンネルを停止し、起動し直します。以下はlocalhost.runの例です。Cloudflareを使う場合は、起動コマンドの指定を変更します。

   ```bash
   uv run python scripts/https_demo.py stop
   uv run python scripts/https_demo.py start --provider localhost-run --classifier jev
   uv run python scripts/https_demo.py status
   ```

3. 新しく発行された接続先を、[GASへの設定](#gasへの設定)に沿って更新します。
4. GASから手動実行し、シートへの反映を確認してから定期トリガーを再開します。

トンネルのサービスを切り替える場合も、既存のAPIとトンネルを停止してから起動してください。

### よくある接続トラブル

| 状況 | 対処 |
| --- | --- |
| URLの発行が429で拒否される | 連続して起動し直さず、数分空けて再試行 |
| 発行されたURLに接続できない・名前解決に失敗する | 再起動して別のURLを取得し、GASの接続先も更新 |
| スリープ復帰後に動かない | 接続確認コマンドとGASの実行結果を確認し、必要なら再起動 |
| 同じサービスで障害が続く | [トンネルの選択](#トンネルの選択)を確認し、別のサービスへ切り替える |
| 8000番が使用中で起動できない | このプロジェクトのAPIが残っていれば停止。別のサービスを使っている場合は、その利用状況を確認 |

長時間の運用が必要になった場合は、費用と運用条件を決めて常設環境へ移します。

## 停止方法

先にGASの定期トリガーを停止・削除してから実行します。

```bash
uv run python scripts/https_demo.py stop
uv run python scripts/local_postgres.py stop
```

このプロジェクトのプロセスを停止し、DBデータと非公開設定は残します。トリガーを残したままAPIを停止すると、GASが再試行を続けるため注意してください。
