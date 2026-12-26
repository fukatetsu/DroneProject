# DroneProject

小型ドローンと人間の身体動作を組み合わせた、インタラクティブパフォーマンスシステムです。

`src/main.py` をエントリポイントとして、Scenario JSONに記述されたShowを順番に実行します。Showは `DroneController` 経由でTelloまたはMockドローンを制御します。

## 実行時の構成

```text
src/main.py
  ├─ Scenario / ScenarioRunner
  ├─ UdpImuInput → ImuState → HoopAnalyzer → HoopState
  ├─ ShowRegistry → Show
  └─ DroneController → TelloController または MockDroneController
```

## 起動

リポジトリルートで実行します。

```powershell
python -m pip install -r requirements.txt
python -m src.main
```

既定では `src/scenarios/demo.json` を読み込みます。

```powershell
python -m src.main --scenario src/scenarios/someji_start.json
```

主なオプション:

- `--scenario <path>`: 実行するScenario JSONを指定する
- `--mock`: `MockDroneController`を使う
- `--real`: 実機Telloを必須にし、接続失敗時にMockへフォールバックしない
- `--camera`: MediaControllerの出力を有効にする

実機を使わない確認には、まず `--mock` を使用してください。

## ScenarioとShow

Scenarioは `src/scenarios/*.json` に置きます。各ステップには `id`、`show`、`transition` を指定します。

```json
{
  "shows": [
    {
      "id": "TakeoffShow",
      "comment": "離陸",
      "show": "TakeoffShow",
      "transition": { "type": "auto" }
    }
  ]
}
```

`transition.type` は `auto`、`manual`、`duration` に対応します。`duration` では `seconds` も指定します。`show`にはShowRegistryに登録された実際の名前を指定してください。現在はShowクラス名（例: `TakeoffShow`, `FaceFollowShow`）が使われています。

新しいShowは `src/shows/` に作成し、`Show` の `start()`、`run()`、`stop()` を実装します。ドローン操作は必ず `DroneController` 経由で行い、Showから `DJITelloPy` を直接呼び出しません。

## 操作

実行中はコンソールから次のキーを入力できます。

| キー | 操作 |
|---|---|
| `P` | Pause。現在のShowを停止してRCをゼロにする |
| `R` | Resume |
| `N` | 次のShowへ進む |
| `B` | 前のShowへ戻る |
| `T` | 現在のShowを再実行する |
| `J` | 続けてShowの`id`を入力し、Enterで移動する |
| `L` | 着陸してScenarioを停止する |
| `E` | 緊急停止してScenarioを停止する |
| その他 | 現在のShowの`handle_key()`へ渡す |

## ドキュメント

- 作品の目的・説明: [`docs/concepts/`](docs/concepts/)
- 起動・接続・操作: [`docs/usage/operation.md`](docs/usage/operation.md)
- 全体構成: [`docs/technical/system/architecture.md`](docs/technical/system/architecture.md)
- ディレクトリ構成: [`docs/technical/system/project_structure.md`](docs/technical/system/project_structure.md)
- Show: [`docs/technical/system/show.md`](docs/technical/system/show.md)
- Scenario: [`docs/technical/system/scenario.md`](docs/technical/system/scenario.md)
- ドローン制御: [`docs/technical/system/drone_controller.md`](docs/technical/system/drone_controller.md)
- IMU・解析: [`docs/technical/system/input_device.md`](docs/technical/system/input_device.md)、[`docs/technical/system/input_imu.md`](docs/technical/system/input_imu.md)、[`docs/technical/system/analyzer.md`](docs/technical/system/analyzer.md)
- カメラ・メディア出力: [`docs/technical/system/camera_viewer.md`](docs/technical/system/camera_viewer.md)、[`docs/technical/system/media_controller.md`](docs/technical/system/media_controller.md)
- 個別演目: [`docs/technical/show/`](docs/technical/show/)

実装仕様を確認するときは、ドキュメントより現在の `src/` と `tests/` のコードを優先します。

## 必要な環境・依存関係

- Python
- DJI Tello（実機実行時）
- DJITelloPy（実機制御時）
- IMUセンサーまたはUDP IMU送信元
- BLE関連機能を使う場合のBLE環境
- その他のPython依存関係は [`requirements.txt`](requirements.txt) を参照

## テスト

```powershell
python -m pytest
```
