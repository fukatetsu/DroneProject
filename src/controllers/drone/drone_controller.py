from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Optional, Set

from ...models.drone_state import DroneState


class DroneController(ABC):

    @abstractmethod
    async def connect(self):
        """Execute connect.

        Returns:
            Result returned by connect.
        """
        pass

    @abstractmethod
    async def disconnect(self):
        """Execute disconnect.

        Returns:
            Result returned by disconnect.
        """
        pass

    @abstractmethod
    async def takeoff(self):
        """Execute takeoff.

        Returns:
            Result returned by takeoff.
        """
        pass

    @abstractmethod
    async def land(self):
        """Execute land.

        Returns:
            Result returned by land.
        """
        pass

    @abstractmethod
    async def emergency(self):
        """Execute emergency.

        Returns:
            Result returned by emergency.
        """
        pass

    @abstractmethod
    async def move_up(
        self,
        distance: int,
    ):
        """Execute move_up.

        Args:
            distance: Value passed to move_up.

        Returns:
            Result returned by move_up.
        """
        pass

    @abstractmethod
    async def move_down(
        self,
        distance: int,
    ):
        """Execute move_down.

        Args:
            distance: Value passed to move_down.

        Returns:
            Result returned by move_down.
        """
        pass

    @abstractmethod
    async def move_left(
        self,
        distance: int,
    ):
        """Execute move_left.

        Args:
            distance: Value passed to move_left.

        Returns:
            Result returned by move_left.
        """
        pass

    @abstractmethod
    async def move_right(
        self,
        distance: int,
    ):
        """Execute move_right.

        Args:
            distance: Value passed to move_right.

        Returns:
            Result returned by move_right.
        """
        pass

    @abstractmethod
    async def move_forward(
        self,
        distance: int,
    ):
        """Execute move_forward.

        Args:
            distance: Value passed to move_forward.

        Returns:
            Result returned by move_forward.
        """
        pass

    @abstractmethod
    async def move_back(
        self,
        distance: int,
    ):
        """Execute move_back.

        Args:
            distance: Value passed to move_back.

        Returns:
            Result returned by move_back.
        """
        pass

    @abstractmethod
    async def rotate_clockwise(
        self,
        angle: int,
    ):
        """Execute rotate_clockwise.

        Args:
            angle: Value passed to rotate_clockwise.

        Returns:
            Result returned by rotate_clockwise.
        """
        pass

    @abstractmethod
    async def rotate_counter_clockwise(
        self,
        angle: int,
    ):
        """Execute rotate_counter_clockwise.

        Args:
            angle: Value passed to rotate_counter_clockwise.

        Returns:
            Result returned by rotate_counter_clockwise.
        """
        pass

    @abstractmethod
    async def go_xyz_speed(
        self,
        x: int,
        y: int,
        z: int,
        speed: int,
    ):
        """Execute go_xyz_speed.

        Args:
            x: Value passed to go_xyz_speed.
            y: Value passed to go_xyz_speed.
            z: Value passed to go_xyz_speed.
            speed: Value passed to go_xyz_speed.

        Returns:
            Result returned by go_xyz_speed.
        """
        pass

    @abstractmethod
    async def curve_xyz_speed(
        self,
        x1: int,
        y1: int,
        z1: int,
        x2: int,
        y2: int,
        z2: int,
        speed: int,
    ):
        """Execute curve_xyz_speed.

        Args:
            x1: Value passed to curve_xyz_speed.
            y1: Value passed to curve_xyz_speed.
            z1: Value passed to curve_xyz_speed.
            x2: Value passed to curve_xyz_speed.
            y2: Value passed to curve_xyz_speed.
            z2: Value passed to curve_xyz_speed.
            speed: Value passed to curve_xyz_speed.

        Returns:
            Result returned by curve_xyz_speed.
        """
        pass

    @abstractmethod
    async def flip(self, direction: str) -> None:
        """Execute flip.

        Args:
            direction: Value passed to flip.

        Returns:
            Result returned by flip.
        """
        pass

    @abstractmethod
    def send_rc_control(
        self,
        left_right: int,
        forward_back: int,
        up_down: int,
        yaw: int,
    ):
        """Execute send_rc_control.

        Args:
            left_right: Value passed to send_rc_control.
            forward_back: Value passed to send_rc_control.
            up_down: Value passed to send_rc_control.
            yaw: Value passed to send_rc_control.

        Returns:
            Result returned by send_rc_control.
        """
        pass

    @abstractmethod
    def start_video_stream(self) -> None:
        """Execute start_video_stream.

        Returns:
            Result returned by start_video_stream.
        """
        pass

    @abstractmethod
    def stop_video_stream(self) -> None:
        """Execute stop_video_stream.

        Returns:
            Result returned by stop_video_stream.
        """
        pass

    @abstractmethod
    def get_video_frame(self):
        """Execute get_video_frame.

        Returns:
            Result returned by get_video_frame.
        """
        pass

    def get_video_frame_captured_at(self) -> Optional[float]:
        """Return the monotonic capture time for the latest frame, if available."""
        return None

    def acquire_video_stream(self, owner: object) -> None:
        """Execute acquire_video_stream.

        Args:
            owner: Value passed to acquire_video_stream.

        Returns:
            Result returned by acquire_video_stream.
        """
        owners: Set[object] = getattr(self, "_video_stream_owners", set())
        if owner in owners:
            return
        if not owners:
            self.start_video_stream()
        owners.add(owner)
        self._video_stream_owners = owners

    def release_video_stream(self, owner: object) -> None:
        """Execute release_video_stream.

        Args:
            owner: Value passed to release_video_stream.

        Returns:
            Result returned by release_video_stream.
        """
        owners: Set[object] = getattr(self, "_video_stream_owners", set())
        if owner not in owners:
            return
        owners.remove(owner)
        if not owners:
            self._video_stream_owners = owners
            self.stop_video_stream()

    @abstractmethod
    def pause(self) -> None:
        """Execute pause.

        Returns:
            Result returned by pause.
        """
        pass

    @property
    @abstractmethod
    def state(self) -> DroneState:
        """Execute state.

        Returns:
            Result returned by state.
        """
        pass
