from __future__ import annotations

import asyncio
from asyncio import DatagramProtocol
from typing import Optional

from ...models.imu_state import ImuState
from .dt_estimator import DtEstimator
from .input_device import InputDevice


class _UdpImuProtocol(DatagramProtocol):
    def __init__(self, owner: "UdpImuInput") -> None:
        """Execute __init__.

        Args:
            owner: Value passed to __init__.

        Returns:
            Result returned by __init__.
        """
        self.owner = owner

    def datagram_received(self, data: bytes, addr) -> None:
        """Execute datagram_received.

        Args:
            data: Value passed to datagram_received.
            addr: Value passed to datagram_received.

        Returns:
            Result returned by datagram_received.
        """
        message = data.decode("utf-8", errors="ignore")
        try:
            self.owner._process_message(message)
        except Exception:
            pass

    def error_received(self, exc: Exception) -> None:
        """Execute error_received.

        Args:
            exc: Value passed to error_received.

        Returns:
            Result returned by error_received.
        """
        pass


class UdpImuInput(InputDevice):
    def __init__(
        self,
        host: str = "0.0.0.0",
        port: int = 50001,
    ) -> None:
        """Execute __init__.

        Args:
            host: Value passed to __init__.
            port: Value passed to __init__.

        Returns:
            Result returned by __init__.
        """
        self.host = host
        self.port = port

        self._state = ImuState()

        self._transport: Optional[asyncio.BaseTransport] = None
        self._protocol: Optional[_UdpImuProtocol] = None
        self._started = False

        self._dt_estimator = DtEstimator(window_size=20)

    @property
    def state(self) -> ImuState:
        """Execute state.

        Returns:
            Result returned by state.
        """
        return self._state
    
    @property
    def dt(self) -> float:
        """Execute dt.

        Returns:
            Result returned by dt.
        """
        return self._dt_estimator.dt

    @property
    def sample_rate(self) -> float:
        """Execute sample_rate.

        Returns:
            Result returned by sample_rate.
        """
        return self._dt_estimator.sample_rate

    @property
    def dt_ready(self) -> bool:
        """Execute dt_ready.

        Returns:
            Result returned by dt_ready.
        """
        return self._dt_estimator.ready

    async def start(self) -> None:
        """Execute start.

        Returns:
            Result returned by start.
        """
        if self._started:
            return

        loop = asyncio.get_running_loop()
        transport, protocol = await loop.create_datagram_endpoint(
            lambda: _UdpImuProtocol(self),
            local_addr=(self.host, self.port),
        )
        self._transport = transport
        self._protocol = protocol
        self._started = True

    async def stop(self) -> None:
        """Execute stop.

        Returns:
            Result returned by stop.
        """
        if self._transport is not None:
            self._transport.close()
        self._started = False

    def _process_message(self, message: str) -> None:
        """Execute _process_message.

        Args:
            message: Value passed to _process_message.

        Returns:
            Result returned by _process_message.
        """
        self._dt_estimator.update()

        fragments = message.split(";")

        for fragment in fragments:
            cleaned = fragment.strip()

            if not cleaned:
                continue

            try:
                self._state = ImuState.from_udp_message(
                    cleaned,
                    previous_state=self._state,
                    dt=self._dt_estimator.dt,
                )
            except ValueError:
                pass
