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
| 30秒 | モニタ3を`white_boxes_only`で点灯 |
| 40秒 | 4台すべてが異なる表示モードで点灯 |
| 70秒 | 4台すべてを元カメラ映像へ切替 |
| 75秒 | 5秒間表示した後、Show自身が停止して着陸 |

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
