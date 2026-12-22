# AWS IoT Core デバイス登録

ESP32 用のモノ、クライアント証明書と秘密鍵を作成します。指定したモノタイプと
**静的**モノグループがなければ作成し、既存の場合は再利用します。既存のモノは
変更せず、同名の場合はエラーになります。`--overwrite` で既存ポリシーのみを更新
できます。CDK は不要です。

## 準備と実行

- Python 3.13 以上、`uv`、AWS 認証情報とリージョンを用意します。登録の実行者には
  IoT Core のエンドポイント・ポリシー・モノ・モノタイプ・グループの参照、
  作成、関連付け、および証明書の作成・有効化に必要な IAM 権限が必要です。
- `--policy-name` に指定した **AWS IoT ポリシー**が存在する場合は、通常はその内容を
  変更せずに新しい証明書へ関連付けます。コンソールで作成した `test` なども、
  実際に使用するクライアント ID とトピックに必要な権限があれば指定できます。
  ポリシーは複数の証明書に関連付けることができますが、証明書と秘密鍵はデバイス
  ごとに新規発行します。既存の証明書を検索・再利用することはありません。
- ポリシーが存在しない場合は `--policy-file` で JSON ファイルを指定すると、
  その内容でポリシーを作成します。ファイルがない場合はエラーです。指定ポリシーが
  存在する場合、通常はファイルを読み込まず無視します。`--overwrite` と併用した
  場合は既存ポリシーの新しいデフォルトバージョンを作成します。JSON には対象のアカウント・
  リージョンに合わせ、デバイスが使うクライアント ID とトピックに限定して
  `iot:Connect`、`iot:Publish`、`iot:Subscribe`、`iot:Receive` を必要に応じて
  許可してください。[AWS のポリシー例](https://docs.aws.amazon.com/iot/latest/developerguide/pub-sub-policy.html)
  を参考にしてください。AWS IoT ポリシーは IAM ポリシーとは別です。
  `--policy-name` を省略すると証明書は発行されますが、IoT ポリシーを別途
  関連付けない限り MQTT 接続は認可されません。
- 登録時の出力先には新規ディレクトリか空の既存ディレクトリを指定します（親ディレクトリは
  作成済み）。秘密鍵を誤ってコミットしないよう、リポジトリ外を推奨します。

## ポリシーテンプレート

[`iot-policy.template.json`](iot-policy.template.json) をコピーし、すべての
`REPLACE_REGION` と `REPLACE_ACCOUNT_ID` を対象リージョンと12桁の AWS アカウント
ID に置き換えてください。`${iot:Connection.Thing.ThingName}` は AWS IoT の
ポリシー変数なので、置き換えずに残します。登録スクリプトはプレースホルダーを
自動置換しません。

このテンプレートは、モノ名と同じ MQTT クライアント ID による接続と、以下の
トピックのみを許可する例です。ESP32 の実際のトピックに合わせて編集してください。

- 発行: `devices/<モノ名>/telemetry`
- 購読・受信: `devices/<モノ名>/commands` と、その配下のすべてのトピック
  （`devices/<モノ名>/commands/text` など）

ポリシーの `commands/*` の `*` は複数階層にも一致します。これは MQTT の
購読フィルターの `#` や `+` とは異なります。ポリシーを変更してもクライアントの
購読先は自動的に増えません。

既存の AWS IoT ポリシーは通常の登録時に変更されないため、必要に応じて AWS 上の
既存ポリシーにも `commands/*` の Subscribe・Receive 権限を追加してください。

リポジトリルートから実行例:

```sh
mkdir -p "$HOME/iot-credentials"
cp mqtt-broker/iot-policy.template.json "$HOME/iot-credentials/iot-policy.json"
# コピー先の REPLACE_REGION と REPLACE_ACCOUNT_ID を編集する
uv run --no-project --with-editable ./mqtt-broker iot-register-device \
  --region ap-northeast-1 \
  --thing-name esp32-001 --thing-type esp32 --thing-group led-devices \
  --policy-name esp32-device-policy --policy-file "$HOME/iot-credentials/iot-policy.json" \
  --output-dir "$HOME/iot-credentials/esp32-001"
```

`mqtt-broker` ディレクトリ内から実行する場合、`--with-editable ./mqtt-broker` は
存在しない `mqtt-broker/mqtt-broker` を参照するため、`--with-editable .` に
変更してください。例えば、編集済みの `iot-policy.json` がカレントディレクトリに
ある場合は次のように実行します。

```sh
mkdir -p "$HOME/iot-credentials"
uv run --no-project --with-editable . iot-register-device \
  --region ap-northeast-1 \
  --thing-name esp32-001 --thing-type esp32 --thing-group led-devices \
  --policy-name esp32-device-policy --policy-file ./iot-policy.json \
  --output-dir "$HOME/iot-credentials/esp32-001"
```

`--policy-file` と `--output-dir` の相対パスも、コマンドを実行するディレクトリを
基準に解決されます。登録時の出力先は新規または空のディレクトリを指定してください。

既存ポリシーを使う場合、`--policy-file` は省略できます。実行者にはポリシー新規
作成時の `iot:CreatePolicy` 権限も必要です。ポリシーの権限が要件に合うかは実行者が
確認してください。

## 既存ポリシーのみ更新する

`--overwrite` は指定された既存ポリシーの新バージョンを作成してデフォルトに
設定します。**そのポリシーを共有するすべての証明書に影響します。** 証明書の
再発行やモノの変更、認証情報ファイルの書き換えは行いません。

`mqtt-broker` ディレクトリ内からの実行例:

```sh
uv run --no-project --with-editable . iot-register-device \
  --region ap-northeast-1 \
  --overwrite --policy-name esp32-device-policy --policy-file ./iot-policy.json
```

`--policy-name` と `--policy-file` は必須です。`--thing-name`、`--thing-type`、
`--thing-group`、`--output-dir` は不要で、指定した場合は警告を表示して無視します。
存在しないポリシーは作成せずエラーになります。更新には `iot:CreatePolicyVersion`
権限が必要です。AWS IoT ポリシーのバージョン数が上限に達している場合はエラーに
なります。不要な非デフォルトバージョンは AWS 上で確認してから削除してください。
通信エラー時は更新が成功している可能性もあるため、再実行前に AWS 上のバージョンを
確認してください。

`--profile` と `--region` を省略した場合は通常の boto3/AWS SDK の設定を使用します。
出力先には `private.key`、`certificate.pem`、`device.json`（ATS エンドポイント、
証明書 ID/ARN など）が保存されます。秘密鍵は AWS から再取得できません。
新規ディレクトリは 0700、ファイルは 0600 を指定して作成します。既存ディレクトリの
権限変更やチェックは行いません。WSL の Windows ドライブなどでは指定した権限が
反映されないこともあるため、実際のアクセス権や ACL を確認し、秘密鍵を安全に
ESP32 に転送・保管してください。
ESP32 には証明書と秘密鍵に加え、AWS IoT のサーバー検証用 CA 証明書
（[Amazon Root CA 1](https://www.amazontrust.com/repository/AmazonRootCA1.pem)）
と `device.json` のエンドポイントを設定してください。必要な CA は使用する
TLS 構成に応じて AWS の最新ドキュメントも確認してください。

## 失敗時の復旧

途中で失敗しても、自動削除・ロールバックはしません。作成済みリソースと出力先を
確認してください。証明書 ID は発行直後に標準エラーに表示し、保存が成功すれば
`device.json` にも記録します。証明書はファイル保存と関連付けの後に有効化します。
ただし通信エラー時は最後の AWS 操作が成功している可能性もあるため、AWS 側の状態を
確認してください。不要な証明書は無効化し、ポリシーとモノの関連付けを解除して削除
します。不要なモノも削除した後、別の新規出力先で再実行してください。モノタイプと
グループは他のデバイスと共有され得るため、使用状況を確認してから削除してください。
自動作成されたポリシーも共有され得るため、同様に確認してください。
秘密鍵の保存に失敗した場合、その証明書は使用できないため削除して再発行してください。
証明書作成時の通信エラーなどで ID が表示されなかった場合も、AWS 側で証明書が作成
されている可能性があります。証明書一覧を確認してから再実行してください。
