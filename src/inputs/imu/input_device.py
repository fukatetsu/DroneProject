from __future__ import annotations

from abc import ABC, abstractmethod

from ...models.imu_state import ImuState


class InputDevice(ABC):

    @property
    @abstractmethod
    def state(self) -> ImuState:
        """Execute state.

        Returns:
            Result returned by state.
        """
        pass

    @abstractmethod
    async def start(self) -> None:
        """Execute start.

        Returns:
            Result returned by start.
        """
        pass

    @abstractmethod
    async def stop(self) -> None:
        """Execute stop.

        Returns:
            Result returned by stop.
        """
        pass
