from __future__ import annotations

import asyncio
import contextlib
import time
from typing import Optional

from ...analyzers.face_tracking_analyzer import FaceTrackingAnalyzer, VideoFrameUnavailable
from ...controllers.drone import DroneController
from ...controllers.face_follow_controller import FaceFollowFlightController
from ..base.show import Show


class FaceFollowQuadMonitorSandboxShow(Show):
    """離着陸せずに4画面の顔認識表示だけを確認するSandbox Show。"""

    requires_face_analyzer = True
    use_media_output = True

    def __init__(
        self,
        drone: DroneController,
        analyzer: Optional[FaceTrackingAnalyzer] = None,
        enable_output: bool = True,
        duration: float = 30.0,  # Sandboxの実行時間（秒）
        step_duration: float = 5.0,  # 次のモニタ表示へ進む間隔（秒）
        delay_step_seconds: float = 1.0,  # モニタ番号ごとに増やす映像遅延（秒）
    ) -> None:
        super().__init__(drone, enable_output=enable_output)
        self._analyzer = analyzer
        self._duration = duration
        self._step_duration = step_duration
        self._delay_step_seconds = delay_step_seconds
        self._controller = FaceFollowFlightController(
            drone,
            analyzer=analyzer,
            face_confirm_duration=0.0,
        )
        self._running = False

    async def start(self) -> None:
        if self._analyzer is None:
            self._analyzer = FaceTrackingAnalyzer()
            self._controller._analyzer = self._analyzer
        self._controller.reset()
        await self.media.enable_camera()
        self._running = True

    async def run(self) -> None:
        if not self._running:
            raise RuntimeError("FaceFollowQuadMonitorSandboxShow not started")

        render_task = asyncio.create_task(self._run_render_script())
        try:
            await self._run_analysis_loop()
        finally:
            render_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await render_task
            self._controller.send_stop()

    async def stop(self) -> None:
        self._running = False
        self._controller.send_stop()
        await self.media.disable_camera()

    async def _run_analysis_loop(self) -> None:
        deadline = time.monotonic() + self._duration
        while self._running and time.monotonic() < deadline:
            try:
                self._controller.update(
                    self.drone.get_video_frame(),
                    captured_at=self.drone.get_video_frame_captured_at(),
                )
            except VideoFrameUnavailable:
                self._controller.send_stop()
            await asyncio.sleep(0.05)

    async def _run_render_script(self) -> None:
        """4台の表示モードを順番に確認する表示台本。"""
        self._show_black_mode(0)
        self._show_black_mode(1)
        self._show_black_mode(2)
        self._show_black_mode(3)

        modes = (
            (0, "original"),
            (1, "annotated"),
            (2, "overlay_only"),
            (3, "white_boxes_and_overlay"),
        )
        for display_id, mode in modes:
            await self._show_camera_mode(display_id, mode)
            await asyncio.sleep(self._step_duration)

        # 全モニタを元映像に戻して、遅延表示や表示モードの確認を終える。
        for display_id in range(4):
            await self._show_camera_mode(display_id, "original")

    def _frame_processor(self, mode: str):
        return lambda frame: self._controller.render_frame(frame, mode=mode)

    def _show_black_mode(self, display_id: int) -> None:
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
        camera_delay_seconds: Optional[float] = None,
    ) -> None:
        """指定モニタへ元映像または顔認識表示を設定する。

        Args:
            display_id: 0から始まる物理モニタ番号。
            mode: `original`または顔認識用の描画モード。
            camera_delay_seconds: 遅延秒数。Noneの場合はモニタ番号に応じて
                0秒、1秒、2秒、3秒を自動設定する。

        各モニタには ``display_id * delay_step_seconds`` 秒の遅延を設定します。
        そのため、4画面では 0秒、1秒、2秒、3秒の映像遅延を同時に比較できます。
        """
        if mode != "original":
            FaceFollowFlightController.validate_render_mode(mode)
        delay_seconds = (
            display_id * self._delay_step_seconds
            if camera_delay_seconds is None
            else camera_delay_seconds
        )
        self.media.configure_display(
            display_id=display_id,
            fullscreen=True,
            fit_mode="contain",
            camera_delay_seconds=delay_seconds,
        )
        if mode == "original":
            self.media.show_camera(display_id=display_id)
        else:
            self.media.show_camera(
                display_id=display_id,
                processor=self._frame_processor(mode),
            )
