from __future__ import annotations

import asyncio

from ...controllers.drone import DroneController
from ..base.show import Show


class MediaControllerMultiMonitorShow(Show):
    """Play two test videos simultaneously on display 0 and display 1.

    This show is intended for MediaController verification. It does not
    control the drone, so it is safe to run with MockDroneController.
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
            raise RuntimeError("MediaControllerMultiMonitorShow not started")

        finished = asyncio.Event()
        remaining = 2

        def on_video_finished() -> None:
            nonlocal remaining
            remaining -= 1
            if remaining <= 0:
                finished.set()

        # Each call owns a different DisplayOutput and therefore has an
        # independent capture task and playback position.
        self.media.play_video(
            "test1.mp4",
            display_id=0,
            on_finished=on_video_finished,
        )
        self.media.play_video(
            "test2.mp4",
            display_id=1,
            on_finished=on_video_finished,
        )

        # An unavailable second monitor intentionally disables only that
        # output. The timeout prevents the test show from hanging in that
        # configuration because its callback is never invoked.
        try:
            await asyncio.wait_for(finished.wait(), timeout=60.0)
        except asyncio.TimeoutError:
            pass

    async def stop(self) -> None:
        self._running = False
        self.media.stop_video(display_id=0)
        self.media.stop_video(display_id=1)
