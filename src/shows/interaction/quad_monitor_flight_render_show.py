from __future__ import annotations

import asyncio

from ...controllers.drone import DroneController
from ..base.show import Show
from ..motions.arc_move import arc_move
from ..motions.height_control import adjust_height


class QuadMonitorFlightRenderShow(Show):
    """Run an independent four-monitor render script and flight script.

    The render script owns only video files and monitor states. The flight
    script owns only drone movement, so both timelines can be edited
    independently.
    """

    use_media_output = True

    def __init__(
        self,
        drone: DroneController,
        enable_output: bool = True,
    ) -> None:
        """Initialize the independent render/flight show.

        Args:
            drone: Drone controller used for takeoff, movement, and landing.
            enable_output: Whether MediaController output is enabled.
        """
        super().__init__(drone, enable_output=enable_output)
        self._running = False
        self._flight_started = False

    async def start(self) -> None:
        """Prepare both show timelines without opening the drone camera."""
        self._running = True

    async def run(self) -> None:
        """Run the render and flight scripts concurrently until both finish.

        Raises:
            RuntimeError: If the show was not started first.
        """
        if not self._running:
            raise RuntimeError("QuadMonitorFlightRenderShow not started")

        await self.drone.takeoff()
        self._flight_started = True
        await adjust_height(self.drone, target_height=100)

        render_task = asyncio.create_task(self._run_render_script())
        flight_task = asyncio.create_task(self._run_flight_script())
        try:
            await asyncio.gather(render_task, flight_task)
        finally:
            for task in (render_task, flight_task):
                if not task.done():
                    task.cancel()
            await asyncio.gather(
                render_task,
                flight_task,
                return_exceptions=True,
            )
            await self.stop()

    async def stop(self) -> None:
        """Stop output and land the drone when this show owns the flight."""
        self._running = False
        self.drone.send_rc_control(0, 0, 0, 0)
        for display_id in range(4):
            self.media.stop_video(display_id=display_id)
            self.media.show_black(display_id=display_id)
        if self._flight_started:
            self._flight_started = False
            await self.drone.land()

    async def _run_render_script(self) -> None:
        """Execute the independent four-monitor display timeline.

        The timeline starts with monitor 0 playing ``test1.mp4`` and the other
        monitors black, then starts an asset video on one additional monitor
        at each cue.
        """
        self._show_video(0, "test1.mp4")
        for display_id in (1, 2, 3):
            self._show_black_mode(display_id)

        await self._wait_for_render(10.0)
        self._show_video(1, "test1.mp4")
        await self._wait_for_render(10.0)
        self._show_video(2, "test2.mp4")
        await self._wait_for_render(10.0)
        self._show_video(3, "test2.mp4")
        await self._wait_for_render(10.0)
        await self._wait_for_render(3.0)

        for display_id in (0, 1, 2, 3):
            self._show_black_mode(display_id)

    async def _run_flight_script(self) -> None:
        """Execute the independent flight timeline without face tracking."""
        await arc_move(
            self.drone,
            yaw=35,
            duration=10.0,
            target_height=100,
        )
        await arc_move(
            self.drone,
            lr=0,
            yaw=-25,
            duration=10.0,
            target_height=100,
        )
        await arc_move(
            self.drone,
            fb=0,
            yaw=25,
            duration=10.0,
            target_height=100,
        )
        await arc_move(
            self.drone,
            lr=0,
            yaw=-35,
            duration=10.0,
            target_height=100,
        )

    async def _wait_for_render(self, seconds: float) -> None:
        """Wait before executing the next render cue.

        Args:
            seconds: Number of seconds to wait.
        """
        await asyncio.sleep(seconds)

    def _show_video(self, display_id: int, path: str) -> None:
        """Start an asset video on one monitor.

        Args:
            display_id: Zero-based monitor identifier.
            path: Video filename resolved below the project's assets/videos
                directory by MediaController.
        """
        self.media.configure_display(
            display_id=display_id,
            fullscreen=True,
            fit_mode="contain",
        )
        self.media.play_video(path, display_id=display_id)

    def _show_black_mode(self, display_id: int) -> None:
        """Set one monitor to a black frame.

        Args:
            display_id: Zero-based monitor identifier.
        """
        self.media.configure_display(
            display_id=display_id,
            fullscreen=True,
            fit_mode="contain",
        )
        self.media.show_black(display_id=display_id)
