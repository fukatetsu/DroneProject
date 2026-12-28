# 顔追従・4画面の実機テストShow

`FaceFollowQuadMonitorRealTestShow` は、ドローンのカメラ映像を4台のモニタへ
段階的に表示する実機テスト用Showである。起動は必ず `main.py` とScenarioを
経由する。

## 表示タイムライン

| 経過時間 | 表示 |
|---:|---|
| 0秒 | モニタ0のみ元カメラ映像。モニタ1〜3は黒画面 |
| 10秒 | モニタ1を`annotated`で点灯 |
| 20秒 | モニタ2を`overlay_only`で点灯 |
| 30秒 | モニタ3を`white_boxes_and_overlay`で点灯 |
| 40秒 | 4台すべてが異なる表示モードで点灯 |
| 70秒 | 4台すべてを元カメラ映像へ切替 |
| 75秒 | 5秒間表示した後、Show自身が停止して着陸 |

`white_boxes_and_overlay` は、ドローン映像を黒背景へ置き換えたうえで、検出した
顔の白い矩形、対象ID・候補番号などのHUD、レーダースキャン線、対象枠のパルスを
描画する。

## 起動

Mock確認:

```powershell
.\.venv\Scripts\python.exe -m src.main --mock --camera --scenario src/scenarios/face_follow_quad_monitor_real_test.json
```

実機確認:

```powershell
.\.venv\Scripts\python.exe -m src.main --real --camera --scenario src/scenarios/face_follow_quad_monitor_real_test.json
```

4台のモニタがOSから認識され、`screeninfo`でモニタ0〜3として列挙されることを
事前に確認する。`--mock`でもカメラ映像を表示する場合はPCカメラが必要である。

## 離着陸なしのSandbox

表示モードだけを確認する場合は、`FaceFollowQuadMonitorSandboxShow`を使う。
このShowは離陸・着陸を行わず、5秒ごとに元映像、注釈映像、オーバーレイ、
`white_boxes_and_overlay`を各モニタへ表示し、最後に全モニタを元映像へ戻す。

```powershell
.\.venv\Scripts\python.exe -m src.main --mock --camera --scenario src/scenarios/face_follow_quad_monitor_sandbox.json
```

サンドボックスでは、表示先ごとに映像遅延も同時に確認できます。モニタ0から順に
0秒、1秒、2秒、3秒の遅延を `MediaController` が管理します。顔認識用の表示プロセッサは
遅延後のフレームに適用されるため、各モニタの時間差を比較できます。
## Flight and display timelines

`FaceFollowQuadMonitorRealTestShow` runs two independent timelines:

- `_run_render_script()`: display mode changes and display timing only.
- `_run_flight_script()`: tracking segments and standalone flight actions.

The flight timeline can combine segments such as
`_run_tracking_segment(10.0)` and `_run_flight_action(...)` in sequence.
