from __future__ import annotations

import asyncio
import contextlib
import time
from typing import Any, Optional

from ...analyzers.face_tracking_analyzer import FaceTrackingAnalyzer, VideoFrameUnavailable
from ...controllers.drone import DroneController
from ...controllers.face_follow_controller import FaceFollowFlightController
from ..base.show import Show


class FaceFollowDualMonitorShow(Show):
    """顔追従の注釈映像と元カメラ映像を別々に表示するShow。

    表示と飛行のライフサイクルはShowが担当し、顔検出・対象選択・
    RC指令生成は、他のShowからも再利用できる
    :class:`FaceFollowFlightController` に委譲する。
    """

    requires_face_analyzer = True
    use_media_output = True

    def __init__(
        self,
        drone: DroneController,
        analyzer: Optional[FaceTrackingAnalyzer] = None,
        enable_output: bool = True,
        duration: float = 20.0,
        poll_interval: float = 0.1,
        target_switch_interval: float = 15.0,
        target_lost_grace: float = 1.0,
        face_confirm_duration: float = 0.5,
        search_start_delay: float = 2.0,
        search_yaw_speed: int = 20,
        search_vertical_speed: int = 20,
        search_yaw_interval: float = 2.0,
        search_vertical_interval: float = 3.0,
        search_min_height: int = 40,
        search_max_height: int = 120,
        deadband: float = 0.08,
        min_control_speed: int = 0,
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
                # 手動操作も自動追従と同じく、高度と旋回だけを扱う。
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
            raise RuntimeError("FaceFollowDualMonitorShow not started")

        # カメラ映像はMediaController/CameraViewerから取得する。
        # Mock時はMockDroneControllerのフレームを使い、映像がない場合は
        # 既存のPCカメラフォールバックが入力を担当する。
        await self.drone.takeoff()
        self._flight_started = True
        render_task = asyncio.create_task(self._run_render_script())
        try:
            await self._run_flight_script()
        finally:
            render_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await render_task
            self._controller.send_stop()

    async def stop(self) -> None:
        # カメラを解放して着陸する前に移動を停止する。
        # キャンセルやScenarioRunnerのLAND指令でも安全に終了できるようにする。
        self._running = False
        self._controller.send_stop()
        await self.media.disable_camera()
        if self._flight_started:
            self._flight_started = False
            await self.drone.land()

    async def _manual(self, up_down: int = 0, yaw: int = 0) -> None:
        # 一時的な手動指令は次の追従更新まで有効にする。
        # 左右移動と前後移動は常に0のままにする。
        self._controller.set_manual_control(up_down=up_down, yaw=yaw)

    def _frame_processor(self, mode: str):
        """指定した表示モード用のMediaControllerプロセッサを生成する。"""
        return lambda frame: self._controller.render_frame(frame, mode=mode)

    async def _run_flight_script(self) -> None:
        """顔追従飛行を時系列の台本として実行する。"""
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
        """2画面の表示切替を時系列の台本として実行する。"""
        await self._show_camera_mode(0, "annotated")
        await self._show_camera_mode(1, "original")

        await self._wait_for_render(2.0)
        await self._show_camera_mode(0, "white_boxes_only")

        await self._wait_for_render(2.0)
        await self._show_camera_mode(1, "overlay_only")

        await self._wait_for_render(2.0)
        await self._show_camera_mode(0, "overlay_only")

        await self._wait_for_render(2.0)
        await self._show_camera_mode(1, "white_boxes_only")

    async def _wait_for_render(self, seconds: float) -> None:
        await asyncio.sleep(seconds)

    async def _show_camera_mode(
        self,
        display_id: int,
        mode: str,
        camera_delay_seconds: float = 0.0,
    ) -> None:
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
