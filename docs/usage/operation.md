# 操作方法

## 起動

リポジトリルートで実行します。

```powershell
python -m src.main
```

指定したScenarioを実行する場合:

```powershell
python -m src.main --scenario src/scenarios/someji_start.json
```

オプション:

- `--mock`: `MockDroneController`を使用する
- `--real`: 実機Telloを必須にする。接続失敗時にMockへ切り替えない
- `--camera`: MediaControllerの出力を有効にする

`--mock` と `--real` は同時に指定できません。オプションを指定しない場合、TelloControllerの生成・接続に失敗するとMockへフォールバックします。

現在の起動経路では、フープ入力として `UdpImuInput` を使用します。入力データは `ImuState`、`HoopAnalyzer`、`HoopState` の順に処理され、Showへ渡されます。

## 演目中のキー操作

| キー | 動作 |
|---|---|
| `P` | Pause。Showを一時停止し、RC指令をゼロにする |
| `R` | Resume |
| `N` | 次のShowへ移動 |
| `B` | 前のShowへ移動 |
| `T` | 現在のShowを再起動 |
| `J` | Showの`id`を入力して移動。入力後にEnter |
| `L` | 現在のShowをキャンセルして着陸し、Scenarioを停止 |
| `E` | 現在のShowをキャンセルして緊急停止し、Scenarioを停止 |

上記以外のキーは、現在のShowに登録されたキーイベントへ渡されます。

## 接続

### Tello

実機を使用する場合は、PCをTelloのWi-Fiアクセスポイントへ接続してから起動します。実機接続を強制する場合は `--real` を指定してください。

```powershell
python -m src.main --real --scenario src/scenarios/face_follow_tello_test.json
```

### Mock

```powershell
python -m src.main --mock --scenario src/scenarios/demo.json
```

## フープ入力

標準起動ではUDPで受信したIMUデータを `UdpImuInput` が処理します。BLE入力の実装は `BleImuInput` として存在しますが、現在の `src/main.py` の標準起動経路では生成されません。
