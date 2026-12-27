import asyncio
from types import SimpleNamespace

from src.runtime.scenario import Scenario
from src.shows.reel.media_controller_multi_monitor_show import (
    MediaControllerMultiMonitorShow,
)


class FakeDrone:
    pass


def test_media_controller_multi_monitor_scenario_is_loadable():
    scenario = Scenario.load_from_file(
        "src/scenarios/media_controller_multi_monitor.json"
    )

    assert scenario.current_step.show_name == "MediaControllerMultiMonitorShow"
    assert scenario.current_step.transition.type == "auto"


def test_multi_monitor_show_starts_two_videos_on_separate_displays(monkeypatch):
    monkeypatch.setattr(
        "src.output.media_controller.get_monitors",
        lambda: [
            SimpleNamespace(x=0, y=0, width=1920, height=1080),
            SimpleNamespace(x=1920, y=0, width=1920, height=1080),
        ],
    )

    calls = []

    class FakeMedia:
        def configure_display(self, **kwargs):
            calls.append(("configure", kwargs))
            return True

        def play_video(self, path, **kwargs):
            calls.append(("play", path, kwargs))

        def stop_video(self, **kwargs):
            calls.append(("stop", kwargs))

    show = MediaControllerMultiMonitorShow(FakeDrone(), enable_output=True)
    show.media = FakeMedia()

    async def run_show():
        await show.start()
        show.media.play_video = lambda path, **kwargs: (
            calls.append(("play", path, kwargs)),
            kwargs["on_finished"](),
        )
        await show.run()
        await show.stop()

    asyncio.run(run_show())

    play_calls = [call for call in calls if call[0] == "play"]
    assert [(call[1], call[2]["display_id"]) for call in play_calls] == [
        ("test1.mp4", 0),
        ("test2.mp4", 1),
    ]
