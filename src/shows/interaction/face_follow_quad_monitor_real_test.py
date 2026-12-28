from __future__ import annotations

import asyncio
import contextlib
import time
from typing import Optional

from ...analyzers.face_tracking_analyzer import FaceTrackingAnalyzer, VideoFrameUnavailable
from ...controllers.drone import DroneController
from ...controllers.face_follow_controller import FaceFollowFlightController
from ..base.show import Show
from ..motions.height_control import adjust_height


class FaceFollowQuadMonitorRealTestShow(Show):
    """実機確認用に飛行と4画面表示を独立して記述したShow。

    ``FaceFollowDualMonitorShow``を継承せず、実機テストに必要な表示台本を
    このShow自身が管理する。モニタを10秒間隔で1台ずつ有効にし、
    40秒時点で4台すべてを異なる表示モードにする。
    """

    requires_face_analyzer = True
    use_media_output = True

    def __init__(
        self,
        drone: DroneController,
        analyzer: Optional[FaceTrackingAnalyzer] = None,
        enable_output: bool = True,
        duration: float = 75.0,  # 4画面表示開始から着陸までのShow時間（秒）
        poll_interval: float = 0.05,  # 顔認識・RC指令を更新する周期（秒）
        target_switch_interval: float = 15.0,  # 対象切替の基準時間（秒）
        target_lost_grace: float = 0.5,  # 対象を見失った直後に待つ猶予（秒）
        face_confirm_duration: float = 0.25,  # 顔を追従対象として確定する時間（秒）
        search_start_delay: float = 1.5,  # 顔なしから探索を開始するまでの時間（秒）
        search_yaw_speed: int = 40,  # 探索時の旋回速度（RC値）
        search_vertical_speed: int = 30,  # 探索時の上下移動速度（RC値）
        search_yaw_interval: float = 1.0,  # 旋回方向を変える基本周期（秒）
        search_vertical_interval: float = 1.5,  # 上下方向を変える基本周期（秒）
        search_min_height: int = 60,  # 探索中に許可する最低高度（ToF cm）
        search_max_height: int = 150,  # 探索中に許可する最高高度（ToF cm）
        target_switch_pause: float = 3.0,  # 対象切替前に停止する基準時間（秒）
        target_switch_search_duration: float = 5.0,  # 切替後に探索する基準時間（秒）
        target_lost_search_duration: float = 5.0,  # 対象喪失後に最低探索する時間（秒）
        target_switch_interval_range=(6.0, 8.0),  # 対象追従時間のランダム幅（秒）
        target_switch_pause_range=(2.0, 2.50),  # 対象切替前停止時間のランダム幅（秒）
        target_switch_search_duration_range=(5.0, 7.0),  # 切替後探索時間のランダム幅（秒）
        search_yaw_speed_range=(35, 70),  # 探索旋回速度のランダム幅（RC値）
        search_vertical_speed_range=(25, 40),  # 探索上下速度のランダム幅（RC値）
        search_yaw_interval_range=(3.5, 6.5),  # 旋回を続ける時間のランダム幅（秒）
        search_vertical_interval_range=(2.0, 4.0),  # 上下を続ける時間のランダム幅（秒）
        search_direction_pause: float = 2.0,  # 探索方向切替前の停止基準時間（秒）
        search_direction_pause_range=(1.5, 2.5),  # 探索方向切替前停止のランダム幅（秒）
        deadband: float = 0.02,
        min_control_speed: int = 8,
        gain: float = 50.0,
        yaw_gain: float = 30.0,
        vertical_target_ratio: float = 0.3,
        max_speed: int = 100,
        horizontal_target_ratio: float = 0.5,
        rng=None,
    ) -> None:
        super().__init__(drone, enable_output=enable_output)
        self._analyzer = analyzer
        self._duration = duration
        self._poll_interval = poll_interval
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
        if self._analyzer is None:
            self._analyzer = FaceTrackingAnalyzer()
            self._controller._analyzer = self._analyzer
        self._controller.reset()
        await self.media.enable_camera()
        self._running = True

    async def run(self) -> None:
        if not self._running:
            raise RuntimeError("FaceFollowQuadMonitorRealTestShow not started")

        # 離陸直後の最初の飛行命令は床面から60cmへのToF高度調整にする。
        await self.drone.takeoff()
        self._flight_started = True
        await adjust_height(self.drone, target_height=60)

        render_task = asyncio.create_task(self._run_render_script())
        try:
            await self._run_flight_script()
        finally:
            render_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await render_task
            self._controller.send_stop()

    async def stop(self) -> None:
        self._running = False
        self._controller.send_stop()
        await self.media.disable_camera()
        if self._flight_started:
            self._flight_started = False
            await self.drone.land()

    async def _manual(self, up_down: int = 0, yaw: int = 0) -> None:
        self._controller.set_manual_control(up_down=up_down, yaw=yaw)

    async def _run_flight_script(self) -> None:
        deadline = time.monotonic() + self._duration
        while self._running and time.monotonic() < deadline:
            now = time.monotonic()
            try:
                self._controller.update(
                    self.drone.get_video_frame(),
                    captured_at=self.drone.get_video_frame_captured_at(),
                    now=now,
                )
            except VideoFrameUnavailable:
                self._controller.send_stop()
            await asyncio.sleep(self._poll_interval)

    async def _run_render_script(self) -> None:
        """4画面を段階的に有効化し、70秒で全画面を元映像へ戻す。"""
        # 0秒: 1台目だけドローン映像、残り3台は黒画面。
        await self._show_camera_mode(0, "original")
        for display_id in (1, 2, 3):
            self._show_black_mode(display_id)

        # 10秒ごとに1台ずつ点灯し、各モニタへ異なる表示モードを割り当てる。
        await self._wait_for_render(10.0)
        for display_id in (1, 2, 3):
            await self._show_camera_mode(display_id, "white_boxes_only")
        await self._show_camera_mode(1, "annotated")
        await self._wait_for_render(10.0)
        await self._show_camera_mode(2, "overlay_only")
        await self._wait_for_render(10.0)
        await self._show_camera_mode(3, "white_boxes_and_overlay")

        # 30〜40秒: 4台目が安定して表示されるまで待ち、40秒時点で全画面を確認。
        await self._wait_for_render(10.0)
        # 40〜70秒: 4種類の表示モードを維持する。
        await self._wait_for_render(30.0)

        # 70秒: 4台すべてをドローンの元カメラ映像へ切り替える。
        for display_id in range(4):
            await self._show_camera_mode(display_id, "original")

        # 75秒: Show自身がstop()して着陸する。
        await self._wait_for_render(5.0)
        # 表示台本の時刻を基準に着陸する。Scenario側のタイマーずれに依存しない。
        await self.stop()

    async def _wait_for_render(self, seconds: float) -> None:
        await asyncio.sleep(seconds)

    def _frame_processor(self, mode: str):
        return lambda frame: self._controller.render_frame(frame, mode=mode)

    def _show_black_mode(self, display_id: int) -> None:
        self.media.configure_display(
            display_id=display_id,
            fullscreen=True,
            fit_mode="contain",
        )
        self.media.show_black(display_id=display_id)

    async def _show_camera_mode(self, display_id: int, mode: str) -> None:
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
        )
        if mode == "original":
            self.media.show_camera(display_id=display_id)
        else:
            self.media.show_camera(
                display_id=display_id,
                processor=self._frame_processor(mode),
            )
