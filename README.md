# CoolLED AI

## About

指示文に対して、AIが表示するテキストやピクセルアニメーション、操作内容を判断・生成し、MQTTを通じてCoolLEDを制御するクラウド連携アプリです。AWS IoT Coreで受信した指示をESP32がBLE経由でCoolLEDに送信します。

## ディレクトリ構成

| ディレクトリ | 内容 |
| --- | --- |
| [decision/](decision/) | 指示文から表示内容や操作内容を判断し、CoolLED向けのデータを生成します。Lambdaのデプロイ構成も含みます。 |
| [frontend/](frontend/) | Web画面とAPI、処理ワークフロー、MQTT送信用Lambdaの構成です。 |
| [led-controller-esp32/](led-controller-esp32/) | MQTTで指示を受信し、BLE経由でCoolLEDを制御するESP32向けファームウェアです。詳しくは[README](led-controller-esp32/README.md)を参照してください。 |
| [mqtt-broker/](mqtt-broker/) | AWS IoT Coreへのデバイス登録とIoTポリシーの設定に使用します。詳しくは[README](mqtt-broker/README.md)を参照してください。 |
| [pixellab/](pixellab/) | PixelLabを使った画像・アニメーション生成とCoolLED向けデータへの変換を行います。使い方は[README](pixellab/README.md)、Lambdaのデプロイは[README](pixellab/deploy-lambda/README.md)を参照してください。 |
