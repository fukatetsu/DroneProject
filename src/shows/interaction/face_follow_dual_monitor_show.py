from __future__ import annotations

import asyncio
import contextlib
import time
from typing import Any, Dict, Optional, Tuple

from ...analyzers.face_tracking_analyzer import FaceTrackingAnalyzer, VideoFrameUnavailable
from ...controllers.drone import DroneController
from ...controllers.face_follow_controller import FaceFollowFlightController
from ..base.show import Show


class FaceFollowDualMonitorShow(Show):
    """Show face-follow annotations and the original camera feed separately.

    The Show owns presentation and flight lifecycle.  Face detection, target
    selection, and RC command generation are delegated to
    :class:`FaceFollowFlightController` so another Show can reuse them.
    """

    requires_face_analyzer = True
    use_media_output = True

    # A Show owns its performance plan.  The scenario JSON selects this Show;
    # it does not describe the individual monitor cues.
    MONITOR_SCHEDULE: Tuple[Dict[str, Any], ...] = (
        {"display_id": 0, "content": "camera", "mode": "annotated", "start_after": 0.0},
        {"display_id": 1, "content": "camera", "mode": "original", "start_after": 0.0},
        # Each later cue replaces only the selected display's processor.  The
        # other display keeps its current render mode until its own cue fires.
        {"display_id": 0, "content": "camera", "mode": "white_boxes_only", "start_after": 2.0},
        {"display_id": 1, "content": "camera", "mode": "overlay_only", "start_after": 4.0},
        {"display_id": 0, "content": "camera", "mode": "overlay_only", "start_after": 6.0},
        {"display_id": 1, "content": "camera", "mode": "white_boxes_only", "start_after": 8.0},
    )

    def __init__(
        self,
        drone: DroneController,
        analyzer: Optional[FaceTrackingAnalyzer] = None,
        enable_output: bool = True,
        duration: float = 10.0,
        poll_interval: float = 0.1,
        **control_options,
    ) -> None:
        super().__init__(drone, enable_output=enable_output)
        self._analyzer = analyzer
        self._duration = duration
        self._poll_interval = poll_interval
        self._controller = FaceFollowFlightController(
            drone,
            analyzer=analyzer,
            **control_options,
        )
        self._running = False
        self._flight_started = False
        self._monitor_tasks: list[asyncio.Task] = []
        self._validate_monitor_schedule()
        self.key_events.update(
            {
                # Manual input is intentionally limited to the same two axes
                # as automatic tracking: altitude and yaw.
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

        # The monitor cues are part of this Show's performance.  Immediate
        # cues are applied before start() returns; delayed cues run in their
        # own tasks so the ScenarioRunner can start the Show simultaneously.
        for cue in self.MONITOR_SCHEDULE:
            if cue["start_after"] == 0:
                self._start_monitor_cue(cue)
            else:
                self._monitor_tasks.append(asyncio.create_task(self._run_monitor_cue(cue)))

    async def run(self) -> None:
        if not self._running:
            raise RuntimeError("FaceFollowDualMonitorShow not started")

        # The camera stream is provided by MediaController/CameraViewer.  In
        # mock mode this can be a MockDroneController frame; with no drone
        # stream the existing camera fallback remains responsible for input.
        await self.drone.takeoff()
        self._flight_started = True
        deadline = time.monotonic() + self._duration
        frame_failure_since: Optional[float] = None
        try:
            while self._running and time.monotonic() < deadline:
                now = time.monotonic()
                try:
                    # update() analyzes the frame, chooses a target, and
                    # sends the tracking RC command through DroneController.
                    self._controller.update(
                        self.drone.get_video_frame(),
                        captured_at=self.drone.get_video_frame_captured_at(),
                        now=now,
                    )
                    frame_failure_since = None
                except VideoFrameUnavailable:
                    # Never keep the last movement command when camera input
                    # is unavailable.
                    self._controller.send_stop()
                    if frame_failure_since is None:
                        frame_failure_since = now
                await asyncio.sleep(self._poll_interval)
        finally:
            self._controller.send_stop()

    async def stop(self) -> None:
        # Stop movement before releasing the camera and landing.  This also
        # makes cancellation and ScenarioRunner LAND commands safe.
        self._running = False
        for task in self._monitor_tasks:
            task.cancel()
        for task in self._monitor_tasks:
            with contextlib.suppress(asyncio.CancelledError):
                await task
        self._monitor_tasks.clear()
        self._controller.send_stop()
        await self.media.disable_camera()
        if self._flight_started:
            self._flight_started = False
            await self.drone.land()

    async def _manual(self, up_down: int = 0, yaw: int = 0) -> None:
        # FaceFollowFlightController serializes this temporary manual command
        # with the next tracking updates; left/right and forward/back remain 0.
        self._controller.set_manual_control(up_down=up_down, yaw=yaw)

    def _frame_processor(self, mode: str):
        """Create a MediaController-compatible processor for one display."""
        return lambda frame: self._controller.render_frame(frame, mode=mode)

    def _validate_monitor_schedule(self) -> None:
        for cue in self.MONITOR_SCHEDULE:
            if cue.get("content") != "camera":
                raise ValueError("FaceFollowDualMonitorShow supports camera cues only")
            if not isinstance(cue.get("display_id"), int) or cue["display_id"] < 0:
                raise ValueError("monitor display_id must be a non-negative integer")
            if float(cue.get("start_after", 0)) < 0:
                raise ValueError("monitor start_after must not be negative")
            mode = cue.get("mode", "original")
            if mode != "original":
                FaceFollowFlightController.validate_render_mode(mode)

    async def _run_monitor_cue(self, cue: Dict[str, Any]) -> None:
        await asyncio.sleep(float(cue["start_after"]))
        if self._running:
            self._start_monitor_cue(cue)

    def _start_monitor_cue(self, cue: Dict[str, Any]) -> None:
        display_id = int(cue["display_id"])
        mode = cue.get("mode", "original")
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
