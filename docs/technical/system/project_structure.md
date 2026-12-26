# Project Structure

この文書は、現在リポジトリに存在する主要なディレクトリと実装責務を示します。

```text
src/
├─ analyzers/
├─ controllers/
│  ├─ drone/
│  └─ keyboard/
├─ inputs/
│  └─ imu/
├─ models/
├─ output/
├─ registry/
├─ runtime/
├─ scenarios/
├─ shows/
│  ├─ base/
│  ├─ flight/
│  ├─ interaction/
│  ├─ ISCA/
│  ├─ motions/
│  ├─ reel/
│  ├─ rug_experiment/
│  └─ someji/
└─ main.py
```

## 主要モジュール

- `src/main.py`: CLI、ドローン・IMU・Analyzer・Runnerの初期化、Show登録、終了処理
- `src/runtime/`: Scenarioの読み込みとShow実行のランタイム
- `src/registry/`: Show名からFactoryを検索してインスタンスを生成
- `src/shows/base/`: Showの抽象インターフェースと共通機能
- `src/shows/flight/`: 飛行演出
- `src/shows/interaction/`: IMUやカメラ解析と連動する演出
- `src/shows/motions/`: 移動・RC・高度制御の補助処理
- `src/controllers/drone/`: 実機TelloとMockドローンの制御
- `src/controllers/keyboard/`: コンソールキーの通知
- `src/inputs/imu/`: UDP/BLE IMU入力
- `src/analyzers/`: IMUや映像を演出向け状態へ変換
- `src/models/`: 共通データモデル
- `src/output/`: カメラ映像、画像、動画、音声などの出力
- `src/scenarios/`: Scenario JSON
- `tests/`: テスト

## 依存方向

```text
InputDevice → ImuState → Analyzer → HoopState → Show
Show → DroneController → TelloController / MockDroneController
ScenarioRunner → ShowRegistry → Show
KeyboardController → ScenarioRunner
Show → MediaController
```

ShowからScenarioRunner、KeyboardController、入力デバイス、DJITelloPyを直接操作しません。
