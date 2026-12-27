import asyncio

from src.runtime.scenario import Scenario
from src.shows.reel.media_controller_camera_video_show import (
    MediaControllerCameraVideoShow,
)


class FakeDrone:
    def __init__(self):
        self.commands = []
        self.synthetic_frame_set = False

    def set_video_frame(self, frame):
        self.synthetic_frame_set = True

    async def takeoff(self):
        self.commands.append("takeoff")

    async def move_forward(self, distance):
        self.commands.append(("move_forward", distance))

    async def move_back(self, distance):
        self.commands.append(("move_back", distance))

    async def land(self):
        self.commands.append("land")


def test_camera_video_scenario_is_loadable():
    scenario = Scenario.load_from_file(
        "src/scenarios/media_controller_camera_video.json"
    )

    assert scenario.current_step.show_name == "MediaControllerCameraVideoShow"
    assert scenario.current_step.transition.type == "auto"


def test_camera_and_video_are_started_on_separate_displays(monkeypatch):
    calls = []

    class FakeMedia:
        async def enable_camera(self):
            calls.append(("enable_camera",))

        def configure_display(self, **kwargs):
            calls.append(("configure", kwargs))
            return True

        def show_camera(self, **kwargs):
            calls.append(("camera", kwargs))

        def play_video(self, path, **kwargs):
            calls.append(("video", path, kwargs))
            kwargs["on_finished"]()

        def stop_video(self, **kwargs):
            calls.append(("stop_video", kwargs))

        async def disable_camera(self):
            calls.append(("disable_camera",))

    drone = FakeDrone()
    show = MediaControllerCameraVideoShow(drone, enable_output=True)
    show.media = FakeMedia()

    async def run_show():
        await show.start()
        await show.run()
        await show.stop()

    asyncio.run(run_show())

    camera_call = next(call for call in calls if call[0] == "camera")
    video_call = next(call for call in calls if call[0] == "video")
    assert camera_call[1]["display_id"] == 1
    assert video_call[2]["display_id"] == 0
    assert video_call[2]["on_finished"] is not None
    assert drone.commands == [
        "takeoff",
        ("move_forward", 30),
        ("move_back", 30),
        "land",
    ]
    assert drone.synthetic_frame_set is False
