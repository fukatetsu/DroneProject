from __future__ import annotations

import asyncio
import contextlib
from typing import Optional

from ...models.imu_state import ImuState
from .input_device import InputDevice


class BleImuInput(InputDevice):
    def __init__(self) -> None:
        """Execute __init__.

        Returns:
            Result returned by __init__.
        """
        self._state = ImuState()
        self._task: Optional[asyncio.Task[None]] = None
        self._stop_event = asyncio.Event()

    @property
    def state(self) -> ImuState:
        """Execute state.

        Returns:
            Result returned by state.
        """
        return self._state

    async def start(self) -> None:
        """Execute start.

        Returns:
            Result returned by start.
        """
        self._stop_event.clear()
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        """Execute stop.

        Returns:
            Result returned by stop.
        """
        self._stop_event.set()
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task

    async def _run(self) -> None:
        """Execute _run.

        Returns:
            Result returned by _run.
        """
        while not self._stop_event.is_set():
            self._state = await self._read_imu_state()
            await asyncio.sleep(0.02)

    async def _read_imu_state(self) -> ImuState:
        """Execute _read_imu_state.

        Returns:
            Result returned by _read_imu_state.
        """
        raise NotImplementedError("BLE IMU 読み取り処理を実装してください。")
