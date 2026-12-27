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


class FaceFollowDualMonitorRealTestShow(Show):
    """実機確認用に飛行と2画面表示を独立して記述したShow。

    ``FaceFollowDualMonitorShow``を継承せず、実機テストに必要な表示台本を
    このShow自身が管理する。元カメラ映像と注釈付き映像を主表示とし、
    単独オーバーレイや白枠表示は短時間だけ確認する。
    """

    requires_face_analyzer = True
    use_media_output = True

    def __init__(
        self,
        drone: DroneController,
        analyzer: Optional[FaceTrackingAnalyzer] = None,
        enable_output: bool = True,
        duration: float = 180.0,
        poll_interval: float = 0.1,
        target_switch_interval: float = 30.0,
        target_lost_grace: float = 1.0,
        face_confirm_duration: float = 0.75,
        search_start_delay: float = 10.0,
        search_yaw_speed: int = 20,
        search_vertical_speed: int = 20,
        search_yaw_interval: float = 8.0,
        search_vertical_interval: float = 12.0,
        search_min_height: int = 80,
        search_max_height: int = 150,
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
            raise RuntimeError("FaceFollowDualMonitorRealTestShow not started")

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
        """元映像と注釈映像を主にした実機確認用の表示台本。"""
        # 開始直後は2画面とも内容が分かる映像を表示する。
        await self._show_camera_mode(0, "annotated")
        await self._show_camera_mode(1, "original")
        await self._wait_for_render(15.0)

        # 左右を入れ替え、2画面の独立切替を確認する。
        await self._show_camera_mode(0, "original")
        await self._show_camera_mode(1, "annotated")
        await self._wait_for_render(15.0)

        # 単独表示系は短時間だけ確認し、主表示が失われる時間を作らない。
        await self._show_camera_mode(0, "white_boxes")
        await self._show_camera_mode(1, "overlay_only")
        await self._wait_for_render(4.0)

        await self._show_camera_mode(0, "annotated")
        await self._show_camera_mode(1, "original")
        await self._wait_for_render(15.0)

        await self._show_camera_mode(0, "white_boxes_only")
        await self._show_camera_mode(1, "annotated")
        await self._wait_for_render(4.0)

        await self._show_camera_mode(0, "annotated")
        await self._show_camera_mode(1, "original")

    async def _wait_for_render(self, seconds: float) -> None:
        await asyncio.sleep(seconds)

    def _frame_processor(self, mode: str):
        return lambda frame: self._controller.render_frame(frame, mode=mode)

    async def _show_camera_mode(self, display_id: int, mode: str) -> None:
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
