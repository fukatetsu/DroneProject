import asyncio

from src.controllers.drone.mock_controller import MockDroneController
from src.shows.motions.height_control import adjust_height


def test_mock_drone_updates_tof_height_for_adjust_height():
    async def scenario():
        drone = MockDroneController()
        await drone.connect()
        try:
            await drone.takeoff()
            await adjust_height(
                drone,
                target_height=60,
                max_speed=100,
                interval=0.01,
            )
            assert abs(drone.state.height_tof - 60) <= 3
            assert drone.state.height == drone.state.height_tof
        finally:
            await drone.disconnect()

    asyncio.run(scenario())
