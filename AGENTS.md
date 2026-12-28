# DroneProject Development Guide

## Source of truth

実装仕様を確認するときは、Markdownより現在の `src/` と `tests/` のコードを優先する。

- エントリポイント: `src/main.py`
- Scenario: `src/runtime/scenario.py`
- Scenario実行: `src/runtime/scenario_runner.py`
- Show基底クラス: `src/shows/base/show.py`
- Show登録: `src/registry/show_registry.py`
- ドローンAPI: `src/controllers/drone/drone_controller.py`
- 実機・Mock: `src/controllers/drone/tello_controller.py`、`src/controllers/drone/mock_controller.py`
- IMU入力: `src/inputs/imu/`
- 解析: `src/analyzers/`
- メディア出力: `src/output/`
- Scenario JSON: `src/scenarios/`
- テスト: `tests/`

## Documentation lookup order

- 作品概要: `docs/concepts/`
- 起動・操作: `docs/usage/operation.md`
- 全体構造: `docs/technical/system/architecture.md`
- ディレクトリ: `docs/technical/system/project_structure.md`
- Show: `docs/technical/system/show.md`
- Scenario: `docs/technical/system/scenario.md`
- ドローン制御: `docs/technical/system/drone_controller.md`
- IMU・解析: `docs/technical/system/input_device.md`、`input_imu.md`、`analyzer.md`
- カメラ・メディア: `camera_viewer.md`、`media_controller.md`
- 顔追従: `face_tracking.md`、`face_follow_tuning.md`
- 個別演目: `docs/technical/show/`

## Development rules

- 新しいShowは `src/shows/` に作成し、`start()`、`run()`、`stop()`を実装する。
- ドローン操作は必ず `DroneController`経由で行う。
- ShowからDJITelloPyを直接呼び出さない。
- ScenarioRunner、KeyboardController、入力デバイスをShowから直接操作しない。
- Show固有キーは `Show.handle_key()` を利用する。
- Scenarioの `show` にはShowRegistryに登録された実際の名前を指定する。
- 現在の標準IMU起動経路は `UdpImuInput`。`BleImuInput`は別実装として存在する。
- 実機確認の前に `--mock` とテストを使う。実機を必須にする場合のみ `--real` を使う。

## Documentation maintenance

## Python Show documentation

- 関数を更新、改名、または処理変更した場合は、docstringの引数・戻り値・例外・処理説明が現在の実装と一致するか必ず確認する。

- Showから呼び出される各関数には、処理内容と引数の意味が分かるdocstringを付ける。
- `start()`、`run()`、`stop()`だけでなく、Show内部の表示台本、制御、待機、補助関数にもdocstringを付ける。
- docstringはVS CodeのPylanceホバー表示で確認できる内容にし、実装変更時は内容も更新する。

- 実装変更時は対応するMarkdownも確認する。
- 実装済み、設計案、未実装の計画を明確に分ける。
- ファイル名、クラス名、CLIオプション、ScenarioのShow名はソースコードと一致させる。
- Markdown内のパスは `/` を使う。
- コマンド例はリポジトリルートから実行する前提にする。
- コードと文書が矛盾する場合はコードを正とし、文書を更新する。
