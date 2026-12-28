from __future__ import annotations

import asyncio
import contextlib
import time
from typing import Any, Awaitable, Callable, Optional

from ...analyzers.face_tracking_analyzer import FaceTrackingAnalyzer, VideoFrameUnavailable
from ...controllers.drone import DroneController
from ...controllers.face_follow_controller import FaceFollowFlightController
from ..base.show import Show
from ..motions.height_control import adjust_height
from ..motions.arc_move import arc_move



class FaceFollowQuadMonitorRealTestShow(Show):
    """実機確認用に飛行と4画面表示を独立して記述したShow。

    ``FaceFollowDualMonitorShow``を継承せず、実機テストに必要な表示台本を
    このShow自身が管理する。モニタを10秒間隔で1台ずつ有効にし、
    40秒時点で4台すべてを異なる表示モードにする。
    """

    requires_face_analyzer = True
    use_media_output = True

    # 探索・追従のフロー:
    # 1. カメラフレームを解析し、face_confirm_duration秒以上の連続検出で対象を確定する。
    # 2. 対象が見えている間は、gain/yaw_gainと画面内の目標位置を基準に追従する。
    # 3. target_switch_interval到達、またはtarget_lost_grace超過で探索へ移行する。
    # 4. 探索開始時に*_rangeから速度・方向変更周期・停止時間を抽選する。
    # 5. 高度がsearch_min_height〜search_max_heightの範囲外なら、探索方向より高度復帰を優先する。
    # 6. 範囲内へ戻った後、旋回と上下移動を各interval_rangeに従って継続する。
    #
    # 値の分類:
    # - target_* / face_*: 顔の確定、見失い、対象切替の時間基準。
    # - search_*_speed: 探索時のRC速度。
    # - search_*_range: 探索サイクルごとの速度・周期・停止時間のランダム幅。
    # - search_min_height / search_max_height: 探索時の安全高度範囲（ToF cm）。
    # - deadband / gain / yaw_gain / min_control_speed: 追従時の応答性。
    # - poll_interval: 顔認識と飛行制御を繰り返す周期。
    # - render scriptの時間設定: 画面台本専用で、探索設定とは独立している。

    def __init__(
        self,
        drone: DroneController,
        analyzer: Optional[FaceTrackingAnalyzer] = None,
        enable_output: bool = True,
        duration: float = 75.0,  # 4画面表示開始から着陸までのShow時間（秒）
        poll_interval: float = 0.05,  # 顔認識・RC指令を更新する周期（秒）
        target_switch_interval: float = 8.0,  # 対象切替の基準時間（秒）
        target_lost_grace: float = 0.5,  # 対象を見失った直後に待つ猶予（秒）
        face_confirm_duration: float = 0.1,  # 顔を追従対象として確定する時間（秒）
        search_start_delay: float = 1.5,  # 顔なしから探索を開始するまでの時間（秒）
        search_yaw_speed: int = 40,  # 探索時の旋回速度（RC値）
        search_vertical_speed: int = 30,  # 探索時の上下移動速度（RC値）
        search_yaw_interval: float = 1.0,  # 旋回方向を変える基本周期（秒）
        search_vertical_interval: float = 1.5,  # 上下方向を変える基本周期（秒）
        search_min_height: int = 80,  # 探索中に許可する最低高度（ToF cm）
        search_max_height: int = 150,  # 探索中に許可する最高高度（ToF cm）
        target_switch_pause: float = 1.0,  # 対象切替前に停止する基準時間（秒）
        target_switch_search_duration: float = 1.0,  # 切替後に探索する基準時間（秒）
        target_lost_search_duration: float = 1.0,  # 対象喪失後に最低探索する時間（秒）
        target_switch_interval_range=(6.0, 8.0),  # 対象追従時間のランダム幅（秒）
        target_switch_pause_range=(1.0, 1.5),  # 対象切替前停止時間のランダム幅（秒）
        target_switch_search_duration_range=(1.0, 3.0),  # 切替後探索時間のランダム幅（秒）
        search_yaw_speed_range=(35, 70),  # 探索旋回速度のランダム幅（RC値）
        search_vertical_speed_range=(25, 40),  # 探索上下速度のランダム幅（RC値）
        search_yaw_interval_range=(3.5, 6.5),  # 旋回を続ける時間のランダム幅（秒）
        search_vertical_interval_range=(2.0, 4.0),  # 上下を続ける時間のランダム幅（秒）
        search_direction_pause: float = 0.5,  # 探索方向切替前の停止基準時間（秒）
        search_direction_pause_range=(0.2, 1),  # 探索方向切替前停止のランダム幅（秒）
        deadband: float = 0.02,
        min_control_speed: int = 8,
        gain: float = 50.0,
        yaw_gain: float = 30.0,
        vertical_target_ratio: float = 0.3,
        max_speed: int = 100,
        horizontal_target_ratio: float = 0.5,
        rng=None,
    ) -> None:
        """4画面表示と顔追従テストShowを初期化する。

        Args:
            drone: 操作対象のDroneController。
            analyzer: 顔検出・追跡に使う解析器。Noneの場合はstart()で生成する。
            enable_output: MediaControllerの映像出力を有効にするか。
            duration: 飛行・顔追従を実行する時間（秒）。
            poll_interval: 顔解析とRC更新の間隔（秒）。
            target_switch_interval: 自動ターゲット切り替えの基準間隔（秒）。
            target_lost_grace: ターゲット消失時の猶予（秒）。
            face_confirm_duration: 顔を追従対象として確定する時間（秒）。
            search_start_delay: 探索を開始するまでの顔なし時間（秒）。
            search_yaw_speed: 探索時の旋回速度。
            search_vertical_speed: 探索時の上下移動速度。
            search_yaw_interval: 旋回方向の切り替え間隔（秒）。
            search_vertical_interval: 上下方向の切り替え間隔（秒）。
            search_min_height: 探索時の最低高度（cm）。
            search_max_height: 探索時の最高高度（cm）。
            target_switch_pause: ターゲット切り替え前の停止時間（秒）。
            target_switch_search_duration: ターゲット切り替え後の探索時間（秒）。
            target_lost_search_duration: ターゲット消失後の探索時間（秒）。
            target_switch_interval_range: 切り替え間隔のランダム範囲（秒）。
            target_switch_pause_range: 切り替え前停止時間のランダム範囲（秒）。
            target_switch_search_duration_range: 切り替え後探索時間のランダム範囲（秒）。
            search_yaw_speed_range: 探索旋回速度のランダム範囲。
            search_vertical_speed_range: 探索上下速度のランダム範囲。
            search_yaw_interval_range: 旋回方向間隔のランダム範囲（秒）。
            search_vertical_interval_range: 上下方向間隔のランダム範囲（秒）。
            search_direction_pause: 探索方向切り替え前の停止時間（秒）。
            search_direction_pause_range: 方向切り替え停止時間のランダム範囲（秒）。
            deadband: 顔位置制御の不感帯。
            min_control_speed: 不感帯外で適用する最低速度。
            gain: 水平方向制御ゲイン。
            yaw_gain: 旋回制御ゲイン。
            vertical_target_ratio: 画面内の上下目標位置の割合。
            max_speed: RC指令の最大速度。
            horizontal_target_ratio: 画面内の左右目標位置の割合。
            rng: ランダム値生成器。テスト時の再現性確保に使う。

        Returns:
            None。
        """
        """4画面表示テストShowの設定と顔追従コントローラを初期化する。"""
        super().__init__(drone, enable_output=enable_output)
        self._analyzer = analyzer
        # poll_intervalだけはShow側で保持し、顔認識ループのsleep間隔に使う。
        self._poll_interval = poll_interval
        # 以下は顔の確定・切替・探索・追従制御の設定をコントローラへ渡す。
        # *_rangeを指定した項目は、各探索・切替サイクルで幅の中から値が選ばれる。
        self._controller = FaceFollowFlightController(
            drone,
            analyzer=analyzer,
            target_switch_interval=target_switch_interval,
            target_lost_grace=target_lost_grace,
            face_confirm_duration=face_confirm_duration,
            search_start_delay=search_start_delay,
            search_yaw_speed=search_yaw_speed,
            search_vertical_speed=search_vertical_speed,
            search_yaw_interval=search_yaw_interval,
            search_vertical_interval=search_vertical_interval,
            search_min_height=search_min_height,
            search_max_height=search_max_height,
            target_switch_pause=target_switch_pause,
            target_switch_search_duration=target_switch_search_duration,
            target_lost_search_duration=target_lost_search_duration,
            target_switch_interval_range=target_switch_interval_range,
            target_switch_pause_range=target_switch_pause_range,
            target_switch_search_duration_range=target_switch_search_duration_range,
            search_yaw_speed_range=search_yaw_speed_range,
            search_vertical_speed_range=search_vertical_speed_range,
            search_yaw_interval_range=search_yaw_interval_range,
            search_vertical_interval_range=search_vertical_interval_range,
            search_direction_pause=search_direction_pause,
            search_direction_pause_range=search_direction_pause_range,
            deadband=deadband,
            min_control_speed=min_control_speed,
            gain=gain,
            yaw_gain=yaw_gain,
            vertical_target_ratio=vertical_target_ratio,
            max_speed=max_speed,
            horizontal_target_ratio=horizontal_target_ratio,
            rng=rng,
        )
        self._running = False
        self._flight_started = False
        self.key_events.update(
            {
                "UP": lambda: self._manual(up_down=self._controller.max_speed),
                "DOWN": lambda: self._manual(up_down=-self._controller.max_speed),
                "LEFT": lambda: self._manual(yaw=-self._controller.max_speed),
                "RIGHT": lambda: self._manual(yaw=self._controller.max_speed),
            }
        )

    async def start(self) -> None:
        """顔解析器とカメラを開始する。

        Returns:
            None。
        """
        """顔認識器、カメラ表示、Showの実行状態を開始する。"""
        if self._analyzer is None:
            self._analyzer = FaceTrackingAnalyzer()
            self._controller._analyzer = self._analyzer
        self._controller.reset()
        await self.media.enable_camera()
        self._running = True

    async def run(self) -> None:
        """離陸後に飛行処理と4画面表示台本を実行する。

        Returns:
            None。

        Raises:
            RuntimeError: start()が呼ばれていない場合。
        """
        """離陸して高度を調整し、飛行処理と4画面表示処理を並行実行する。"""
        if not self._running:
            raise RuntimeError("FaceFollowQuadMonitorRealTestShow not started")

        # 離陸直後の最初の飛行命令は床面から60cmへのToF高度調整にする。
        await self.drone.takeoff()
        self._flight_started = True
        await adjust_height(self.drone, target_height=150)

        render_task = asyncio.create_task(self._run_render_script())
        flight_task = asyncio.create_task(self._run_flight_script())
        try:
            # 画面台本の待機区間内で飛行制御も更新する。
            await asyncio.gather(render_task, flight_task)
        finally:
            for task in (render_task, flight_task):
                if not task.done():
                    task.cancel()
            await asyncio.gather(render_task, flight_task, return_exceptions=True)
            self._controller.send_stop()

    async def stop(self) -> None:
        """飛行制御とカメラ表示を停止し、飛行中なら着陸する。

        Returns:
            None。
        """
        """飛行制御を停止し、カメラ表示を終了して必要なら着陸する。"""
        self._running = False
        self._controller.send_stop()
        await self.media.disable_camera()
        if self._flight_started:
            self._flight_started = False
            await self.drone.land()

    async def _manual(self, up_down: int = 0, yaw: int = 0) -> None:
        """手動の上下移動または旋回指令を設定する。

        Args:
            up_down: 上昇・下降速度。正で上昇、負で下降する。
            yaw: 旋回速度。正負で方向を指定する。

        Returns:
            None。
        """
        """キーボード操作による上下移動または旋回の手動制御を設定する。"""
        self._controller.set_manual_control(up_down=up_down, yaw=yaw)

    async def _run_render_script(self) -> None:
        """映像切り替えだけを管理する独立した時系列台本を実行する。

        Returns:
            None.
        """
        await self._show_camera_mode(0, "original")
        await self._show_camera_mode(1, "original")
        await self._show_camera_mode(2, "original")
        await self._show_camera_mode(3, "original")
        # for display_id in (1, 2, 3):
        #     self._show_black_mode(display_id)

        # 0秒: モニタ0だけ元映像、モニタ1〜3は黒画面。
        await self._wait_for_render(10.0)
        # 10秒: モニタを顔認識付き映像へ切り替える。
        await self._show_camera_mode(2, "white_boxes_only")
        await self._show_camera_mode(1, "overlay_only")

        await self._wait_for_render(10.0)
        # 20秒: モニタ1をオーバーレイのみの表示へ切り替える。
        await self._show_camera_mode(2, "white_boxes_and_overlay")
        await self._show_camera_mode(1, "white_boxes_and_overlay")

        await self._wait_for_render(10.0)
        # 30秒: 最終的な表示段階に変更
        await self._show_camera_mode(3, "annotated")
        await self._show_camera_mode(0, "annotated")



        # 30〜70秒: 4画面の表示を維持する。
        await self._wait_for_render(10.0)
        await self._wait_for_render(25.0)

        # 70秒: 0を元カメラ映像へ残りを黒画面に切り替える。
        await self._show_camera_mode(0, "original")
        await self._show_camera_mode(1, "original")
        await self._show_camera_mode(2, "original")
        await self._show_camera_mode(3, "original")
        await self._wait_for_render(3.0)


        self._show_black_mode(2)
        self._show_black_mode(3)
        self._show_black_mode(1)
        self._show_black_mode(0)
        await self._wait_for_render(2.0)


        await self._wait_for_render(5.0)


    async def _run_flight_script(self) -> None:
        """トラッキングと単独飛行を順番に実行する独立した飛行台本を実行する。

        画面台本を変更せず、この関数内でトラッキング区間と
        `_run_flight_action()`による飛行パターンを組み合わせられる。

        Returns:
            None.
        """
        # 画面台本の時間軸に合わせたトラッキング区間。
        await self._run_tracking_segment(10.0)
        await asyncio.gather(
            arc_move(self.drone, yaw=40, fb=0, duration=10, lr=0, ud=-20,
                     target_height=60, does_send_zero=True),
            self._observe_tracking_segment(10.0),
        )
        await self._run_tracking_segment(45.0)
        await asyncio.gather(
                    arc_move(
                        self.drone,
                        yaw=-10,
                        fb=0,
                        duration=3,
                        lr=0,
                        ud=-860,
                        target_height=50,
                        does_send_zero=True,
                    ),
                    self._observe_tracking_segment(3.0),
                )
        await asyncio.gather(
            arc_move(self.drone, yaw=0, fb=0, duration=2, lr=0, ud=-20,
                     target_height=50, does_send_zero=True),
            self._observe_tracking_segment(2.0),
        )
        await asyncio.gather(
            arc_move(
                self.drone,
                yaw=80,
                fb=0,
                duration=5,
                lr=0,
                ud=60,
                target_height=130,
                does_send_zero=True,
            ),
            self._observe_tracking_segment(5.0),
        )

        await self.stop()

    async def _run_tracking_segment(self, seconds: float) -> None:
        """指定時間だけ1つのトラッキング区間を実行する。

        Args:
            seconds: トラッキングを行う時間（秒）。

        Returns:
            None.
        """
        tracking_task = asyncio.create_task(self._track_for_duration(seconds))
        try:
            await self._wait_for_render(seconds)
        finally:
            tracking_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await tracking_task

    async def _observe_tracking_segment(self, seconds: float) -> None:
        """顔認識結果だけを更新し、単独飛行中のRC制御は行わない。

        Args:
            seconds: 顔認識結果を更新し続ける秒数。

        Returns:
            None.
        """
        """顔認識結果だけを更新し、単独飛行中のRC制御は行わない。"""
        await self._track_for_duration(seconds, send_control=False)

    async def _track_for_duration(
        self,
        seconds: float,
        send_control: bool = True,
    ) -> None:
        """指定時間、カメラフレームの顔認識状態を更新する。

        Args:
            seconds: 処理を継続する秒数。
            send_control: 顔認識結果からRC制御を送るかどうか。単独飛行
                アクションと並行する場合はFalseにする。

        Returns:
            None.
        """
        """1つの飛行台本区間で顔認識と追従RC制御を更新する。

        Args:
            seconds: 顔認識・追従制御を続ける時間（秒）。

        Returns:
            None.
        """
        deadline = time.monotonic() + seconds
        while self._running and time.monotonic() < deadline:
            now = time.monotonic()
            try:
                self._controller.update(
                    self.drone.get_video_frame(),
                    captured_at=self.drone.get_video_frame_captured_at(),
                    now=now,
                    send_control=send_control,
                )
            except VideoFrameUnavailable:
                if send_control:
                    self._controller.send_stop()
            remaining = deadline - time.monotonic()
            if remaining > 0:
                await asyncio.sleep(min(self._poll_interval, remaining))

    async def _wait_for_render(self, seconds: float) -> None:
        """映像台本の次の切り替えまで画面側だけを待機する。

        Args:
            seconds: 次の映像切り替えまでの待機時間（秒）。

        Returns:
            None.
        """
        await asyncio.sleep(seconds)

    async def _run_flight_action(
        self,
        action: Callable[..., Awaitable[Any]],
        *args: Any,
        **kwargs: Any,
    ) -> Any:
        """台本の一部として、追従以外の飛行アクションを1回実行する。

        Args:
            action: `DroneController`の非同期飛行メソッド。例として
                `move_forward`、`rotate_clockwise`、`go_xyz_speed`などを渡す。
            *args: 飛行メソッドへ渡す位置引数。
            **kwargs: 飛行メソッドへ渡すキーワード引数。

        Returns:
            指定した飛行メソッドの戻り値。
        """
        self._controller.send_stop()
        try:
            return await action(*args, **kwargs)
        finally:
            self._controller.send_stop()

    def _frame_processor(self, mode: str):
        """指定モードのフレーム処理関数を生成する。

        Args:
            mode: `annotated`、`overlay_only`、`white_boxes`、
                `white_boxes_only`、`white_boxes_and_overlay` のいずれか。

        Returns:
            入力フレームを指定モードで描画するCallable。
        """
        """指定した描画モードで顔認識表示を生成するフレーム処理関数を返す。"""
        return lambda frame: self._controller.render_frame(frame, mode=mode)

    def _show_black_mode(self, display_id: int) -> None:
        """指定モニタを黒画面に切り替える。

        Args:
            display_id: 0始まりの物理モニタ番号。

        Returns:
            None。
        """
        """指定モニタを黒画面に設定する。"""
        self.media.configure_display(
            display_id=display_id,
            fullscreen=True,
            fit_mode="contain",
        )
        self.media.show_black(display_id=display_id)

    async def _show_camera_mode(
        self,
        display_id: int,
        mode: str,
        camera_delay_seconds: float = 0.0,
    ) -> None:
        """指定モニタにカメラ映像または顔認識描画を表示する。

        Args:
            display_id: 0始まりの物理モニタ番号。
            mode: `original`は加工なし、`annotated`は顔枠とHUD付き、
                `overlay_only`は黒背景にオーバーレイのみ、`white_boxes`は
                元映像に白い検出枠、`white_boxes_only`は黒背景に白枠、
                `white_boxes_and_overlay`は黒背景に白枠・HUD・レーダーを表示する。
            camera_delay_seconds: このモニタへ表示するカメラ映像の遅延秒数。
                既定値は0秒。

        Returns:
            None。

        Raises:
            ValueError: `mode`がサポート対象外の場合。
        """
        """指定モニタへカメラ映像を表示する。

        Args:
            display_id: `MediaController`のモニタ番号。0から始まる。
            mode: 表示モード。`original`は元映像、その他は顔認識レイヤーを
                黒背景へ描画する。`white_boxes_and_overlay`は白い検出箱、
                HUD、レーダースキャン、対象枠のパルスを組み合わせる。
        """
        if mode != "original":
            FaceFollowFlightController.validate_render_mode(mode)
        self.media.configure_display(
            display_id=display_id,
            fullscreen=True,
            fit_mode="contain",
            camera_delay_seconds=camera_delay_seconds,
        )
        if mode == "original":
            self.media.show_camera(display_id=display_id)
        else:
            self.media.show_camera(
                display_id=display_id,
                processor=self._frame_processor(mode),
            )
