# 無料の検証用HTTPS

DockerなしのローカルAPIとPostgreSQLを、無料トンネルでGASから到達できるHTTPSへ接続します。Cloudflare Quick Tunnelと、代替のlocalhost.runに対応します。ユーザーが選択した、PC稼働中だけ利用する検証構成です。常時稼働・本番環境ではありません。

[Cloudflare公式仕様](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/)では、アカウント・独自ドメインなしで一時URLを発行でき、再起動でホスト名が変わり、稼働保証がないことが説明されています。メールによる対話的認証はGASの非対話クライアントには使えないため、アプリ側のBearer認証を使います。

## 初回の起動

SSHクライアントを準備し、[Jev接続手順](jev-setup.md)のキー登録を済ませます。以下は実接続を確認したlocalhost.runでの起動例です。

```bash
uv sync --locked
uv run python scripts/local_postgres.py start
uv run alembic upgrade head
uv run python scripts/https_demo.py start --provider localhost-run --classifier jev
uv run python scripts/https_demo.py status
```

APIは127.0.0.1:8000、PostgreSQLは127.0.0.1:55432で待ち受け、トンネルがAPIだけをHTTPSへ接続します。DBの外部公開はしません。`--classifier jev`でJev公式APIを使う判定プロセスを起動します。キーはリポジトリ外から読み込み、アクセスログは出力しません。

スクリプトは専用プロセスを起動し、PIDとコマンドの目印を確認して管理します。8000番が別プロセスに使われている場合は、そのサービスを誤って公開しないよう中止します。OS起動時の自動起動には設定しません。

## トンネルの選択

localhost.runはSSHクライアントで動作します。Cloudflare Quick Tunnelを使う場合は公式配布のcloudflaredを準備し、起動時に`--provider cloudflare --classifier jev`を指定します。macOSでの導入例は`brew install cloudflared`です。常駐サービスには登録しません。切り替え前に、このプロジェクトの既存トンネルとAPIを停止します。

```bash
uv run python scripts/https_demo.py stop
uv run python scripts/https_demo.py start --provider localhost-run --classifier jev
uv run python scripts/https_demo.py status
```

[公式の無料枠](https://localhost.run/docs/free-tier)は登録不要ですが、共有帯域で速度が制限され、ドメインが定期的に変わります。GASへ設定済みでも、ドメイン変更後はAPI_BASE_URLの更新が必要です。検証時はこの代替経路を使用しました。

接続時は[公式公開のSSHホスト鍵指紋](https://localhost.run/docs/security)との一致を確認します。個人のSSH設定・鍵・エージェントを使わず、鍵不要の専用接続方式を使用します。SSHホスト鍵とHTTPS証明書の検証を省略しません。トンネル運営者はHTTPSを終端するため、両サービスとも架空データ限定で使います。

## 非公開の実行情報

| Git管理外のファイル | 内容 |
| --- | --- |
| .local/https-runtime.json | 一時URL・管理用PID・準備状態 |
| .local/gas-script-properties.json | GASへ設定する実値。認証キーを含む |
| .local/google-resources.json | Googleプロジェクト・シートの実ID |
| .local/api.log / tunnel.log | ローカルの起動・接続ログ |
| .local/ssh-known-hosts | localhost.runの検証済み公開ホスト鍵 |

これらはGitへ追加しません。実アドレス・キー・URL・Google IDをGitHubのREADME、PR、コミットメッセージ、スクリーンショットへ転記しません。検査スクリプトはローカル実値の混入も検出します。

## GASへの設定

起動時に発行したAPI_BASE_URLをGASのScript Propertiesへ設定します。API_AUTH_TOKENはサーバーのローカル設定と一致させ、URLやログに含めません。Gmail・シート設定は[利用手順](usage.md)を参照してください。

この構成ではURLが変わるため、トンネルを再起動したらAPI_BASE_URLも更新する必要があります。URLだけでは保護APIへアクセスできません。healthは公開の疎通確認用で、問い合わせ情報は返しません。

## 準備状態と復旧

起動時にTLS検証、health 200、未認証の保護APIが401になることを確認します。これらを通過するまで実行状態をrunningにしません。statusでも現在のHTTPS疎通と未認証401を確認し、停止・切断時はunavailableと表示します。稀にURL発行後もDNSで解決できない場合は、stop後にstartで別の検証URLを取得し、GAS設定を更新します。

URLの作成自体が429で拒否された場合は、連続して起動し直さず、数分空けてから再試行します。プロセスが動いているだけでは接続できるとは限らないため、スリープ復帰後はHTTPSの疎通とGASの実行結果も確認します。

PCのスリープ・電源断、ネットワーク切断、プロセス停止で到達できなくなります。一時URLを固定の稼働環境と扱わないでください。長時間運用が必要になった場合は、費用と運用条件を決めて別の常設環境へ移します。

## 停止

先にGASの5分間隔トリガーを停止・削除してから実行します。

```bash
uv run python scripts/https_demo.py stop
uv run python scripts/local_postgres.py stop
```

専用プロセスだけを停止し、DBデータと非公開設定は保持します。トリガーを残したままAPIを停止すると、GASが一時障害として再試行するため注意してください。
