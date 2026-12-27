# 顔追従飛行制御の分離設計

## 目的

顔認証・対象顔の選択・追従用RC指令をShowから分離し、複数のShowで同じ飛行制御を利用できるようにする。
表示方法やShowのライフサイクルはShow側が担当し、飛行制御の状態と計算は [`FaceFollowFlightController`](../../../src/controllers/face_follow_controller.py) が担当する。

## Show本来の役割との対応

本システムのShowは、Scenarioから呼び出される「一つの演目」の実行単位である。したがって、Showは演目固有の初期化・実行・終了処理を担当し、必要なドローン操作は `DroneController` 経由で行う。

`FaceFollowDualMonitorShow` では、次の範囲をShowの責務としている。

- `start()`：顔追従状態を初期化し、カメラ表示を準備する
- `run()`：離陸、フレームをコントローラへ渡す処理、探索飛行、表示台本、演目の実行時間を管理する
- `stop()`：RC指令を停止し、カメラ表示を解放し、必要なら着陸する
- `handle_key()`：`Show.key_events`を通じて、この演目固有の手動操作を受け付ける
- `MediaController`への依頼：どの映像をどのモニタへ表示するかを決める

一方、次の処理はShowの責務に含めない。

- Scenarioの遷移、LAND/Emergencyなどの全体制御：`ScenarioRunner`
- キーボードの監視とキーイベントの配送：`KeyboardController`および`Show.handle_key()`
- Tello SDKとの直接通信：`TelloController` / `DroneController`
- 顔検出、対象顔の選択、追従RC値の計算：`FaceFollowFlightController`と`FaceTrackingAnalyzer`
- ウィンドウ生成、フレーム描画、カメラストリームの共有：`MediaController` / `CameraViewer`

つまり、Showは「何をいつ演出するか」を調整し、分離したコントローラは「顔の状態からどのRC指令を作るか」を担当する。この構成は、Show同士を直接呼び出さず、同じ飛行制御を別の演目から再利用するというShow設計に合わせている。

## 責務分担

| コンポーネント | 担当 |
|---|---|
| `FaceFollowFlightController` | フレーム解析、顔候補の選択、対象切替、顔未検出時の探索RC指令、追従RC指令、手動RC指令、安全停止 |
| `FaceFollowShow` | 通常の顔追従表示、Showの `start()` / `run()` / `stop()` |
| `FaceFollowDualMonitorShow` | 2画面での顔認証表示・元カメラ映像・白枠単独表示・オーバーレイ単独表示の切替、演目固有の離陸・着陸、Showの実行時間管理 |
| `FaceTrackingAnalyzer` | 画像からの顔検出とトラッキング状態の生成 |
| `MediaController` | カメラストリームの表示、モニタごとのウィンドウ、表示用プロセッサの適用 |
| `DroneController` | 実機またはMockへの接続、カメラフレーム取得、RC指令、離着陸 |

## 実行フロー

```text
DroneController.get_video_frame()
        |
        v
FaceFollowFlightController.update()
  ├─ FaceTrackingAnalyzer.analyze()
  ├─ 対象顔の選択・切替
  ├─ 顔あり: 高度・旋回の追従RC指令
  ├─ 顔なし: 待機後に上下・旋回の探索RC指令
  └─ DroneController.send_rc_control()

MediaController.show_camera()
  ├─ display_id=0: annotate_frame を適用した顔認証映像
  └─ display_id=1: processorなしの元カメラ映像
```

`FaceFollowDualMonitorShow` は、同じカメラフレームを飛行制御と表示に利用する。ただし、表示先は `display_id` で指定し、表示内容は `processor` の有無で指定する。

## 飛行軸

現在の顔追従制御は上下移動と左右旋回だけを使用する。

```python
drone.send_rc_control(
    0,          # left_right: 左右移動は使用しない
    0,          # forward_back: 前後移動は使用しない
    up_down,    # 顔の上下位置に応じた高度制御
    yaw,        # 顔の左右位置に応じた旋回制御
)
```

手動キーも同じ制約で、`UP` / `DOWN` は上下移動、`LEFT` / `RIGHT` は旋回に割り当てられている。前後移動や左右移動を追加する場合は、まず [`FaceFollowFlightController.set_manual_control()`](../../../src/controllers/face_follow_controller.py) と追従指令の軸設計を変更し、実機投入前にMockテストを追加する。

### 顔未検出時の探索飛行

顔を検出できない状態が`search_start_delay`秒続くと、追従を停止状態から探索飛行へ切り替える。探索中は`search_yaw_speed`で旋回し、`search_yaw_interval`秒ごとに旋回方向を反転する。同時に`search_vertical_speed`で上下移動し、`search_vertical_interval`秒ごとに上下方向を反転する。上下移動は赤外線ToFセンサの床面からの距離（`DroneState.height_tof`）を読み取り、`search_min_height`以上`search_max_height`以下の範囲に制限する。顔を再検出すると、探索を終了して通常の追従へ戻る。センサ値が読めない場合は上下移動を停止する。

これらの値はScenario JSONではなく、実行するShowのコンストラクタで指定する。`FaceFollowDualMonitorShow`を例にすると次のように記述する。

```python
show = FaceFollowDualMonitorShow(
    drone,
    search_start_delay=3.0,
    search_yaw_speed=15,
    search_vertical_speed=10,
    search_yaw_interval=2.0,
    search_vertical_interval=4.0,
    search_min_height=80,
    search_max_height=150,
    gain=40.0,
    yaw_gain=25.0,
    max_speed=60,
    target_switch_interval=20.0,
)
```

`face_confirm_duration`秒以上連続して顔を検出した場合だけ追従を開始するため、一瞬だけ映った誤検出では探索を終了しない。`target_switch_interval`は追従対象を自動的に切り替える間隔で、別の顔があれば切り替える。別の顔がない場合は現在の顔を対象から外して探索へ戻り、同じ顔を無期限に追従し続けない。`target_lost_grace`は選択中の顔が一時的に見えなくなったときの停止猶予であり、`search_start_delay`とは別に探索開始までの時間を指定する。正中付近で比例指令が小さくなりすぎる場合は`min_control_speed`を設定し、不感帯を超えている間の最低速度を確保する。

## モニタ表示

[`FaceFollowDualMonitorShow`](../../../src/shows/interaction/face_follow_dual_monitor_show.py) は次の設定を行う。

```python
self.media.show_camera(
    display_id=0,
    processor=self._controller.annotate_frame,
)
self.media.show_camera(display_id=1)
```

- `display_id=0`: 顔検出枠、対象ID、目標位置などのオーバーレイ映像
- `display_id=1`: オーバーレイを加えない元カメラ映像
- 各モニタのアスペクト比設定は `configure_display()` の `fit_mode` で `contain` または `cover` を指定する
- 接続モニタ数が4台未満の場合、`MediaController` が利用可能なモニタだけで動作する

### 表示モード

各モニタの表示内容と切り替え時刻は、`FaceFollowDualMonitorShow.run()` から呼び出す台本としてShow内部に記述する。`_show_camera_mode(display_id, mode)` を必要なタイミングごとに順番に呼び出し、Scenario JSONには演出内容を記述せず、実行するShow名だけを指定する。モニタ番号と表示内容は別の引数で指定する。

| モード | 出力 |
|---|---|
| `annotated` | 元映像に顔枠、対象ID、目標位置などを重ねる（既定の顔認証画面） |
| `overlay_only` | 元映像を表示せず、黒背景に顔枠・対象ID・操作案内などの情報だけを表示 |
| `white_boxes` | 元映像を表示し、認識した顔の矩形を白色で塗りつぶす |
| `white_boxes_only` | 元映像を表示せず、黒背景に認識した顔の白い矩形だけを表示 |

Show内部の既定演出では、モニタ0に`annotated`、モニタ1に`original`を表示してから、2秒ごとにモニタ0・1を個別に`white_boxes_only`、`overlay_only`へ切り替える。各呼び出しは対象`display_id`だけを更新し、他のモニタの表示状態には影響しない。接続されていないモニタの出力は `MediaController` が無効化する。待機処理と飛行処理は別タスクで動作するため、`run()`内では飛行命令と映像演出を時系列の台本として併記できる。

`overlay_only` と `white_boxes_only` は、OpenCVウィンドウで透明なレイヤーを単独表示できないため、黒背景に描画する。オーバーレイ情報は [`FaceFollowFlightController.render_frame()`](../../../src/controllers/face_follow_controller.py) が生成し、Showはそれを各モニタの `processor` としてMediaControllerへ渡す。

## 再利用方法

別のShowからも、表示処理と飛行制御を分けて利用できる。

```python
controller = FaceFollowFlightController(
    drone,
    analyzer=face_analyzer,
    max_speed=40,
)

state = controller.update(
    drone.get_video_frame(),
    captured_at=drone.get_video_frame_captured_at(),
)
annotated = controller.annotate_frame(frame)
```

利用側のShowは、`controller.reset()`、フレーム取得、停止時の `controller.send_stop()` をライフサイクルに合わせて呼び出す。ShowからDJITelloPyを直接呼び出してはいけない。

## テストと実行

JSONからScenarioを読み込み、`ScenarioRunner` が `ShowRegistry` 経由でShowを生成・実行する経路を [`tests/test_face_follow_dual_monitor_show.py`](../../../tests/test_face_follow_dual_monitor_show.py) でMock検証する。Showをテスト本体から直接生成して実行してはいけない。

```powershell
python -m src.main --mock --scenario src/scenarios/face_follow_dual_monitor_mock.json
```

実機で確認する場合は、同じScenarioを `--real` で実行する。初回は短い実行時間、低い最大速度、十分な安全範囲で確認すること。
