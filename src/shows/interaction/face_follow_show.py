from __future__ import annotations

import asyncio
import random
import time
from typing import Any, Optional

try:
    import cv2
except ImportError:  # pragma: no cover - OpenCV is a project dependency
    cv2 = None

from ...analyzers.face_tracking_analyzer import FaceTrackingAnalyzer, VideoFrameUnavailable
from ...controllers.drone import DroneController
from ...controllers.face_follow_controller import FaceFollowFlightController
from ..base.show import Show
from ..motions.height_control import adjust_height


class FaceFollowShow(FaceFollowFlightController, Show):
    """再利用可能な顔追従コントローラを使う顔追従Show。"""

    requires_face_analyzer = True
    use_media_output = True

    def __init__(
        self,
        drone: DroneController,
        analyzer: Optional[FaceTrackingAnalyzer] = None,
        enable_output: bool = True,
        poll_interval: float = 0.1,
        frame_failure_timeout: float = 2.0,
        target_switch_interval: float = 15.0,
        target_lost_grace: float = 1.0,
        face_confirm_duration: float = 0.5,
        search_start_delay: float = 2.0,
        search_yaw_speed: int = 20,
        search_vertical_speed: int = 20,
        search_yaw_interval: float = 2.0,
        search_vertical_interval: float = 3.0,
        search_min_height: int = 80,
        search_max_height: int = 150,
        deadband: float = 0.08,
        min_control_speed: int = 0,
        gain: float = 50.0,
        yaw_gain: float = 30.0,
        vertical_target_ratio: float = 0.3,
        max_speed: int = 100,
        rng: Optional[random.Random] = None,
        horizontal_target_ratio: float = 0.5,
    ) -> None:
        Show.__init__(self, drone, enable_output=enable_output)
        FaceFollowFlightController.__init__(
            self,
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
            rng=rng,
            horizontal_target_ratio=horizontal_target_ratio,
        )
        if poll_interval <= 0 or frame_failure_timeout <= 0:
            raise ValueError("Face-follow timing settings must be positive")
        self.poll_interval = poll_interval
        self.frame_failure_timeout = frame_failure_timeout
        self._running = False
        self.key_events.update(
            {
                "UP": self._move_up,
                "DOWN": self._move_down,
                "LEFT": self._yaw_left,
                "RIGHT": self._yaw_right,
                "1": self._select_target_1,
                "2": self._select_target_2,
                "3": self._select_target_3,
            }
        )

    async def start(self) -> None:
        if self._analyzer is None:
            self._analyzer = FaceTrackingAnalyzer()
        self.media.set_enabled(True)
        self.reset()
        self.media.set_camera_frame_processor(self._annotate_frame)
        try:
            await self.media.enable_camera()
            self.media.show_camera()
            self.media.set_window(monitor=0)
            self.media.set_fullscreen(True)
        except BaseException:
            self.media.set_camera_frame_processor(None)
            if self.media.is_camera_enabled():
                await self.media.disable_camera()
            self.send_stop()
            raise
        await adjust_height(self.drone, target_height=120, max_speed=60)
        self._running = True

    async def run(self) -> None:
        if self._analyzer is None:
            raise RuntimeError("FaceFollowShow not started")

        frame_failure_since: Optional[float] = None
        try:
            while self._running:
                now = time.monotonic()
                try:
                    self.update(
                        self.drone.get_video_frame(),
                        captured_at=self.drone.get_video_frame_captured_at(),
                        now=now,
                    )
                    frame_failure_since = None
                except VideoFrameUnavailable as error:
                    self.send_stop()
                    self._latest_tracking_state = None
                    if frame_failure_since is None:
                        frame_failure_since = now
                    elif now - frame_failure_since >= self.frame_failure_timeout:
                        raise RuntimeError(f"Face-follow video input failed: {error}") from error
                await asyncio.sleep(self.poll_interval)
        except BaseException:
            self.send_stop()
            raise

    async def stop(self) -> None:
        self._running = False
        try:
            self.send_stop()
        finally:
            self.media.set_camera_frame_processor(None)
            if self.media.is_camera_enabled():
                await self.media.disable_camera()

    async def _move_up(self) -> None:
        self.set_manual_control(up_down=self.max_speed)

    async def _move_down(self) -> None:
        self.set_manual_control(up_down=-self.max_speed)

    async def _yaw_left(self) -> None:
        self.set_manual_control(yaw=-self.max_speed)

    async def _yaw_right(self) -> None:
        self.set_manual_control(yaw=self.max_speed)

    async def _select_target_1(self) -> None:
        self.select_target_by_number(1)

    async def _select_target_2(self) -> None:
        self.select_target_by_number(2)

    async def _select_target_3(self) -> None:
        self.select_target_by_number(3)

    def _send_stop(self) -> None:
        self.send_stop()

    def _select_target_by_number(self, number: int) -> None:
        self.select_target_by_number(number)

    def _annotate_frame(self, frame: Any) -> Any:
        return self.annotate_frame(frame, cv2_module=cv2)
