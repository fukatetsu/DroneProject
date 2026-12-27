from __future__ import annotations

import asyncio

from ...controllers.drone import DroneController
from ..base.show import Show


class MediaControllerCameraVideoShow(Show):
    """Test camera/video compositing while performing a short flight.

    Display 0 plays ``test1.mp4`` and display 1 shows the Tello camera feed.
    The show is intentionally short and uses only basic DroneController
    commands so it can be run with MockDroneController.
    """

    use_media_output = True

    def __init__(
        self,
        drone: DroneController,
        enable_output: bool | None = None,
    ) -> None:
        super().__init__(
            drone,
            enable_output=True if enable_output is None else enable_output,
        )
        self._running = False

    async def start(self) -> None:
        self._running = True
        # CameraViewer keeps the existing source-selection behavior here:
        # Tello frames are used when available, and MockDroneController's
        # camera fallback is used when no drone stream is available.
        await self.media.enable_camera()
        self.media.configure_display(
            display_id=0,
            fullscreen=True,
            fit_mode="contain",
        )
        self.media.configure_display(
            display_id=1,
            fullscreen=True,
            fit_mode="contain",
        )

    async def run(self) -> None:
        if not self._running:
            raise RuntimeError("MediaControllerCameraVideoShow not started")

        await self.drone.takeoff()

        # The camera and video are assigned to different displays and remain
        # active while the drone performs the short test flight.
        self.media.show_camera(display_id=1)
        video_finished = asyncio.Event()
        self.media.play_video(
            "test1.mp4",
            display_id=0,
            on_finished=video_finished.set,
        )

        await self.drone.move_forward(30)
        await asyncio.sleep(0.5)
        await self.drone.move_back(30)

        try:
            await asyncio.wait_for(video_finished.wait(), timeout=60.0)
        except asyncio.TimeoutError:
            pass

    async def stop(self) -> None:
        self._running = False
        self.media.stop_video(display_id=0)
        await self.media.disable_camera()
        await self.drone.land()
