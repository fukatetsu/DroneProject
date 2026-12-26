# MediaController

## 目的

`MediaController` は、Showが使用する映像・音声出力を管理するコンポーネントです。

Showは演出のタイミングと表示内容を決め、`MediaController`は次の処理を担当します。

- Telloカメラ映像の取得と表示
- 静止画像の表示
- 動画フレームの再生と表示
- BGM・SEの再生
- モニタごとのウィンドウ管理
- 全画面表示
- 表示終了・停止処理

`ScenarioRunner`は`MediaController`を直接操作しません。現在実行中のShowが、自分の`MediaController`を通して映像演出を管理します。

## 現行実装

現行コードの主要実装は [`src/output/media_controller.py`](../../../src/output/media_controller.py) です。

現在の`MediaController`は、1インスタンスにつき1つの表示状態を管理します。

- `_display_mode`: `Camera`、`Image`、`Video`、`Black`
- `_image_frame`: 現在の静止画像
- `_video_frame`: 現在の動画フレーム
- `_video_task`: 動画再生タスク
- `_camera_viewer`: カメラ映像の取得元
- `_window_title`: OpenCVウィンドウ名
- `_window_created`: ウィンドウ生成状態

したがって、現在のコードは複数モニタへ同時に独立したコンテンツを表示する機能をまだ持ちません。以下の4モニタ仕様は拡張後の設計です。

## Showとの関係

[`Show`](../../../src/shows/base/show.py) はコンストラクタで`MediaController`を生成します。

```python
self.media = MediaController(
    drone,
    enabled=enable_output,
)
```

表示内容と切り替えタイミングはShowが管理します。

```python
async def start(self):
    await self.media.enable_camera()

async def run(self):
    self.media.play_video(
        "opening.mp4",
        display_id=0,
    )

    self.media.show_camera(
        display_id=1,
    )

async def stop(self):
    await self.media.shutdown()
```

ScenarioはShowの順序と遷移条件を管理し、モニタの具体的な映像演出はShowに持たせます。

## 4モニタ出力の設計

`MediaController`は1つのShowから1つ生成し、その内部で複数の表示先を管理します。

```text
Show
└── MediaController
    ├── DisplayOutput(0)
    ├── DisplayOutput(1)
    ├── DisplayOutput(2)
    └── DisplayOutput(3)
```

モニタの指定は番号で行います。`display_id`が表示先の番号であり、`screeninfo.get_monitors()`の配列番号に対応します。`display_id`は表示内容の名前ではありません。表示する内容は`show_image()`、`play_video()`、`show_camera()`などのメソッドで別に指定します。

```python
self.media.configure_display(
    display_id=0,
    fullscreen=True,
    fit_mode="contain",
)
```

### モニタ台数

接続されているモニタだけで動作できるようにします。

- 4台接続時: 4出力を使用する
- 3台接続時: 3出力を使用する
- 1台接続時: 1出力を使用する
- 指定した番号が存在しない場合: その出力を無効化し、警告を記録する

本番演出で特定モニタが必須の場合は、Show側で存在確認を行い、必要に応じて明示的にエラー終了させます。

### `DisplayOutput`の状態

表示先ごとに、少なくとも次の状態を持ちます。

```text
display_id
monitor_index
window_title
fullscreen
fit_mode
display_mode
image_frame
video_capture
video_task
video_frame
camera_frame_processor
```

あるモニタの動画を停止しても、他のモニタの動画・画像・カメラ表示には影響させません。

## 推奨API

既存APIとの互換性を保つため、`display_id`の既定値は`0`とします。既存のShowは引き続き1画面用APIを使用でき、新しいShowだけ複数画面APIを利用できます。

### 表示先設定

```python
self.media.configure_display(
    display_id=0,
    fullscreen=True,
    fit_mode="contain",
)
```

引数:

- `display_id`: モニタ番号。`screeninfo.get_monitors()`の配列番号
- `fullscreen`: 全画面表示するか
- `fit_mode`: `contain`または`cover`

### 静止画像

```python
self.media.show_image(
    "title.png",
    display_id=2,
)
```

画像は表示先ごとに保持します。画像ファイルは現在と同様、`assets/images/`を基準に解決します。

### 動画

```python
self.media.play_video(
    "left.mp4",
    display_id=0,
    on_finished=self.video_finished,
)

self.media.play_video(
    "right.mp4",
    display_id=1,
)
```

動画は表示先ごとに独立した再生状態を持ちます。

- 異なる動画を同時に再生できる
- 同じ動画を複数モニタで再生できる
- 1つの動画だけを停止できる
- 終了コールバックは表示先単位で実行する
- 動画終了時は、その表示先を黒画面にする

動画音声は再生しません。現在の実装もOpenCVで映像フレームだけを読み込んでおり、動画音声を扱っていません。

### Telloカメラ映像

```python
await self.media.enable_camera()

self.media.show_camera(
    display_id=3,
)
```

Telloからの映像取得は1系統だけにします。複数の表示先は、`DroneController`が保持する同じ最新フレームを共有します。

```text
Tello
  ↓ 1つの映像ストリーム
TelloController._latest_frame
  ├─ monitor0
  ├─ monitor1
  ├─ monitor2
  └─ monitor3
```

4モニタのために`streamon()`やフレーム取得タスクを4つ起動してはいけません。

### モニタ別オーバレイ

カメラ映像は、表示先ごとにフレームプロセッサを設定できるようにします。

```python
self.media.show_camera(
    display_id=0,
    processor=self._annotate_tracking_frame,
)

self.media.show_camera(
    display_id=1,
)
```

これにより、次のような演出が可能になります。

- モニタ0だけ顔検出枠を表示する
- 別モニタには加工していないTello映像を表示する
- 特定モニタだけタイトルやテキストを重ねる
- モニタごとにクロップや色補正を変更する

ここで、`display_id=0`はモニタ番号を指定し、`processor=self._annotate_tracking_frame`が表示内容へのオーバレイ処理を指定します。表示先と表示内容は別の引数・別の責務です。

顔追跡の解析用フレームと表示用フレームは、原則として同じTello最新フレームを利用します。解析用に別のTello映像取得ループを作りません。

## アスペクト比

各表示先には、`contain`または`cover`を指定できます。

### `contain`

映像全体を表示し、余った領域を黒で埋めます。映像の欠落や歪みを避けたい場合に使用します。

### `cover`

表示領域全体を埋め、余分な部分をクロップします。モニタを映像で完全に埋めたい場合に使用します。

### 変換処理

```text
入力フレーム
  → 色形式変換
  → contain / cover の比率計算
  → リサイズまたはクロップ
  → 対象モニタの表示領域へ描画
```

`stretch`はサポートしません。人物やドローンが変形して見えることを防ぐためです。

推奨値:

- Telloカメラ: `contain`
- 人物・ドローン映像: `contain`または`cover`
- 背景動画: `cover`
- タイトル画像: `contain`

## ウィンドウ管理

4モニタ化後は、表示先ごとに異なるOpenCVウィンドウを作成します。

```text
Drone Media Output - monitor0
Drone Media Output - monitor1
Drone Media Output - monitor2
Drone Media Output - monitor3
```

各ウィンドウについて次を個別に設定します。

- モニタ番号
- モニタの位置
- モニタの幅と高さ
- 全画面状態
- 表示内容

OpenCVのGUIイベント処理が競合しないよう、4ウィンドウの更新は1つの描画ループで行います。各ウィンドウを別スレッドから操作しません。

## カメラのライフサイクル

### `enable_camera()`

カメラを利用するShowの`start()`で呼び出します。

```python
await self.media.enable_camera()
```

内部では、必要に応じて`CameraViewer`を生成し、`DroneController`の共有映像ストリームを取得します。

### `disable_camera()`

Showの終了時に呼び出します。

```python
await self.media.disable_camera()
```

カメラ表示を停止し、表示先の未指定状態を黒画面に戻します。ただし、他の表示先がカメラ映像を使用中の場合は、共有ストリームを停止してはいけません。

### `shutdown()`

Showの終了処理や例外処理で呼び出し、次をすべて停止します。

- 表示先ごとの動画再生タスク
- カメラ表示
- レンダリングループ
- OpenCVウィンドウ
- 表示先ごとの保持フレーム

## 音声

動画音声は使用しません。動画再生と音声再生は別の機能として扱います。

### BGM

```python
self.media.play_bgm(
    "opening.mp3",
    loop=True,
)
```

### SE

```python
self.media.play_se("flap.wav")
```

BGM・SEは既存の`pygame`実装を利用します。動画再生処理から音声トラックを取り出したり、動画ごとに音声を再生したりしません。

## Showの実装例

```python
async def start(self):
    await self.media.enable_camera()

    self.media.configure_display(
        display_id=0,
        fullscreen=True,
        fit_mode="contain",
    )
    self.media.configure_display(
        display_id=1,
        fullscreen=True,
        fit_mode="cover",
    )

async def run(self):
    self.media.play_video(
        "left.mp4",
        display_id=0,
    )
    self.media.show_camera(
        display_id=1,
        processor=self._annotate_frame,
    )

    await self.drone.takeoff()

async def stop(self):
    await self.media.shutdown()
```

Showはドローン操作と映像演出のタイミングを同じライフサイクル内で管理できます。

## 非責務

`MediaController`は次を担当しません。

- ドローンの飛行判断
- 離陸・着陸の演出判断
- Scenarioの遷移
- 顔や物体の解析そのもの
- 動画編集
- 録画

画像解析はAnalyzerまたはShow側で行い、`MediaController`には表示用のフレームプロセッサとして渡します。

## エラー処理

- 存在しない動画・画像は対象表示先を黒画面にする
- 存在しないモニタ番号は対象表示先を無効化し、警告を出す
- 1つの動画の読み込み失敗で他の表示先を停止しない
- カメラフレームが取得できない場合は、その表示先を黒画面または最後の有効フレームにする
- `shutdown()`は、途中でエラーが発生しても可能な限り全出力を解放する

## テスト方針

既存の [`tests/test_media_controller.py`](../../../tests/test_media_controller.py) を拡張し、次を確認します。

1. モニタ番号を表示先へ割り当てられる
2. 4台未満のモニタでも接続済みの表示先だけで動作する
3. 表示先ごとに異なるウィンドウタイトルを持つ
4. 4つの異なる動画を同時再生できる
5. 1つの動画を停止しても他の表示先が継続する
6. 画像・動画・カメラを表示先ごとに指定できる
7. Telloの映像ストリームが重複起動されない
8. 同じカメラフレームを複数表示先で共有できる
9. モニタごとに`contain`または`cover`を適用できる
10. 特定モニタだけにオーバレイを適用できる
11. 動画音声が再生されない
12. すべての動画タスクとウィンドウを`shutdown()`で解放できる

## 実装時の注意

- 既存の`show_image()`、`play_video()`、`show_camera()`は`display_id=0`を既定値とする互換APIとして残す
- Telloの映像取得は1系統に保ち、表示だけを複数化する
- 動画再生状態は表示先ごとに分離する
- OpenCVの`waitKey()`とウィンドウ更新は1つの描画ループに集約する
- モニタ番号はOSの認識順で変化し得るため、Show側で論理名との対応を明示する
- 実機飛行中の表示停止とドローン停止を混同しない。映像停止は飛行停止を意味しない
