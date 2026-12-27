# 顔追従・2画面の実機テストShow

実機確認には `FaceFollowDualMonitorRealTestShow` を使用する。Showの台本は
`FaceFollowDualMonitorShow`を継承し、離陸直後に既存の
`src/shows/motions/height_control.py` の `adjust_height()` を呼び出して、
床面からのToF距離を60cmに合わせる。その後、親Showと同じ顔追従飛行と
2画面の描画切り替えを開始する。
実機用の既定値はShow全体180秒、顔未検出から探索開始まで10秒、対象者の
自動切替30秒、探索旋回の反転8秒、探索上下の反転12秒である。

## main.pyからの起動

リポジトリルートで、周囲の安全を確認してから実行する。

```powershell
python -m src.main --real --camera --scenario src/scenarios/face_follow_dual_monitor_real_test.json
```

`--real` はTelloへの接続に失敗してもMockへフォールバックしない。
動作確認だけを行う場合は、同じScenarioを `--mock` で起動できる。

```powershell
python -m src.main --mock --camera --scenario src/scenarios/face_follow_dual_monitor_real_test.json
```

## 高さの扱い

60cmは絶対高度ではなく、Telloの赤外線ToFセンサが返す床面からの距離である。
`adjust_height()` は `DroneState.height_tof` を読み、上下RC指令を停止するまで
P制御する。Mockドローンも上下RC指令のシミュレーション結果を
`height` と `height_tof` の両方へ反映するため、実機と同じ高さ調整の台本を
テストできる。
