# Scenario

Scenarioは、実行するShowの順序と各Showから次へ移る条件をJSONで定義します。演出ロジックはPythonのShowに置き、Scenarioには記述しません。

実装: [`src/runtime/scenario.py`](../../../src/runtime/scenario.py)、[`src/runtime/scenario_runner.py`](../../../src/runtime/scenario_runner.py)

## JSON形式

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

`shows`は空にできません。各要素には`id`、`show`、`transition`が必要です。

- `id`: Scenario内で識別するID。`J`キーによる移動で使う
- `comment`: 任意の人間向け説明。実行制御には使わない
- `show`: ShowRegistryに登録された名前。現在はShowクラス名を使う
- `transition.type`: `auto`、`manual`、`duration`のいずれか
- `transition.seconds`: `duration`の場合に必須

実例は [`src/scenarios/`](../../../src/scenarios/) を参照してください。

## 実行フロー

```text
Scenario.load_from_file()
  → ShowRegistry.create()
  → Show.start()
  → Show.run()
  → transition判定
  → Show.stop()
  → 次のShow
```

各ステップではShowが新しく生成されます。最後のShowが完了しても自動ループは行いません。

## 遷移型

- `auto`: Showの`run()`が終了したら次へ進む
- `manual`: 操作コマンドを受けるまで現在のShowを継続する
- `duration`: `seconds`秒経過後に次へ進む

## ScenarioRunnerのコマンド

- `pause`: 現在のShowをキャンセルし、Pause状態にする
- `resume`: 現在のShowを再開する
- `next_show`: 次のShowへ移動する
- `previous_show`: 前のShowへ戻る
- `restart_show`: 現在のShowを再起動する
- `jump_to_show`: `show_id`で指定したステップへ移動する
- `land`: 現在のShowをキャンセルして着陸し、Runnerを停止する
- `emergency`: 現在のShowをキャンセルして緊急停止し、Runnerを停止する
