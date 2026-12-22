# pixellab/deploy-lambda

[lambda_handler.py](../lambda_handler.py) を、コンテナイメージの Lambda として CDK (Python) でデプロイします。

## 構成

- `../lambda-image/Dockerfile` : Lambda 用イメージ (`public.ecr.aws/lambda/python:3.13`)。ビルドコンテキストは `pixellab/` で、許可リスト方式の `../lambda-image/Dockerfile.dockerignore` により、`.env` や出力画像はイメージにもビルドコンテキストにも入りません。単体でのビルドは `pixellab/` で `docker build -f lambda-image/Dockerfile -t pixellab-lambda .`。これはローカルでの動作確認用で、デプロイには不要です (`cdk deploy` が自前でビルドして ECR へ push し、Lambda に関連付けます)
- `pixellab_stack.py`, `app.py` : `DockerImageFunction` (15 分 / 512 MB / x86_64)、動作確認用 S3 バケット、IAM 権限
- `store_api_key.py` : `.env` の `PIXELLAB_API_KEY` を Secrets Manager に登録するスクリプト

API キーの値は CDK のテンプレート (`cdk.out/`) や Lambda の設定に入れません。CDK は名前でシークレットを参照して読み取り権限を付与するだけで、値は `store_api_key.py` が登録します。

## 設定 (`.env`)

`pixellab/deploy-lambda/.env` を優先し、無ければ `pixellab/.env` も参照します。

| 変数 | 既定値 | 説明 |
| --- | --- | --- |
| `PIXELLAB_API_KEY` | (必須) | PixelLab の API キー。Secrets Manager に登録される |
| `PIXELLAB_SECRET_NAME` | `pixellab/api-key` | Secrets Manager のシークレット名 |

## デプロイ

```sh
uv sync
uv run python store_api_key.py   # .env のキーを Secrets Manager へ (作成または更新)
npx aws-cdk@latest bootstrap                    # 初回のみ
npx aws-cdk@latest deploy
```

プロキシ配下では環境変数 `http_proxy` / `https_proxy` が docker build の build args として渡されます。キーを変更したときは `store_api_key.py` を再実行します (再デプロイは不要ですが、ウォーム状態の Lambda は取得済みのキーを使い続けるため、反映は次のコールドスタートです)。

## 呼び出し

```sh
aws lambda invoke --function-name <FunctionName> --cli-binary-format raw-in-base64-out \
  --cli-read-timeout 900 \
  --payload '{"image_prompt": "red car", "action_prompt": "drives to the right", "frame_count": 8}' \
  response.json
```

`FunctionName` はデプロイ時の出力に表示されます。レスポンスの `payload` が MQTT 送信用 JSON です。動作確認用に、`DebugBucketName` のバケットの `debug/` 以下へ `first-frame.png`、`animation-original.gif`、`animation-panel.gif`、`animation.json` が毎回上書き保存されます。入力の詳細は [lambda_handler.py](../lambda_handler.py) の先頭を参照してください。

