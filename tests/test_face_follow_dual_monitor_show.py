import asyncio
import json
import sys
import time

import numpy as np

import src.main as main_module
from src.analyzers.face_tracking_analyzer import FaceTrackingAnalyzer
from src.controllers.face_follow_controller import FaceFollowFlightController
from src.models.imu_state import ImuState
from src.runtime.scenario import Scenario
from src.shows.base import show as show_base_module
from src.shows.interaction.face_follow_dual_monitor_show import FaceFollowDualMonitorShow
from src.shows.interaction import face_follow_dual_monitor_real_test_show as real_test_module
from src.shows.interaction import face_follow_quad_monitor_real_test as quad_test_module
from src.shows.interaction import face_follow_quad_monitor_sandbox_show as sandbox_test_module


class FakeMedia:
    instances = []

    def __init__(self, *args, **kwargs):
        self.calls = []
        self.camera_call_times = []
        FakeMedia.instances.append(self)

    async def enable_camera(self):
        self.calls.append(("enable",))

    def configure_display(self, **kwargs):
        self.calls.append(("configure", kwargs))

    def show_camera(self, **kwargs):
        self.camera_call_times.append(time.monotonic())
        self.calls.append(("camera", kwargs))

    def show_black(self, **kwargs):
        self.calls.append(("black", kwargs))

    async def disable_camera(self):
        self.calls.append(("disable",))

    async def shutdown(self, preserve_black=False):
        self.calls.append(("shutdown", preserve_black))

    def play_video(self, path, **kwargs):
        self.calls.append(("play_video", path, kwargs))
        callback = kwargs.get("on_finished")
        if callback is not None:
            callback()

    def stop_video(self, **kwargs):
        self.calls.append(("stop_video", kwargs))


class FakeImuInput:
    state = ImuState()

    async def start(self):
        pass

    async def stop(self):
        pass


class FakeKeyboardController:
    def __init__(self, *args, **kwargs):
        pass

    def start(self):
        pass

    async def stop(self):
        pass

    async def handle_key(self, key):
        pass


def run_main_cli(scenario_path, monkeypatch):
    """Run the real main.py CLI path with only external I/O mocked."""
    FakeMedia.instances = []

    async def no_wait(self, seconds):
        pass

    # Keep the test fast while preserving the production script's explicit
    # chronological calls to _show_camera_mode().
    monkeypatch.setattr(FaceFollowDualMonitorShow, "_wait_for_render", no_wait)
    monkeypatch.setattr(
        real_test_module.FaceFollowDualMonitorRealTestShow,
        "_wait_for_render",
        no_wait,
    )
    monkeypatch.setattr(
        quad_test_module.FaceFollowQuadMonitorRealTestShow,
        "_wait_for_render",
        no_wait,
    )
    monkeypatch.setattr(show_base_module, "MediaController", FakeMedia)
    monkeypatch.setattr(main_module, "UdpImuInput", FakeImuInput)
    monkeypatch.setattr(main_module, "KeyboardController", FakeKeyboardController)
    monkeypatch.setattr(
        sys,
        "argv",
        ["src/main.py", "--mock", "--scenario", str(scenario_path)],
    )

    previous_registry = dict(main_module.registry._registry)
    main_module.registry._registry.clear()
    try:
        asyncio.run(main_module.main())
        return list(FakeMedia.instances)
    finally:
        main_module.registry._registry.clear()
        main_module.registry._registry.update(previous_registry)


def test_dual_monitor_face_follow_scenario_is_loadable():
    scenario = Scenario.load_from_file(
        "src/scenarios/face_follow_dual_monitor_mock.json"
    )

    assert scenario.current_step.show_name == "FaceFollowDualMonitorShow"
    # The JSON selects the Show only.  Its monitor cues remain in the Show.
    assert not hasattr(scenario.current_step, "show_options")


def test_quad_monitor_face_follow_scenario_is_loadable_and_registered():
    scenario = Scenario.load_from_file(
        "src/scenarios/face_follow_quad_monitor_real_test.json"
    )

    assert scenario.current_step.show_name == "FaceFollowQuadMonitorRealTestShow"


def test_quad_monitor_sandbox_scenario_is_loadable_and_registered():
    scenario = Scenario.load_from_file(
        "src/scenarios/face_follow_quad_monitor_sandbox.json"
    )

    assert scenario.current_step.show_name == "FaceFollowQuadMonitorSandboxShow"
    assert sandbox_test_module.FaceFollowQuadMonitorSandboxShow.use_media_output


def test_main_cli_runs_quad_monitor_real_test_show(tmp_path, monkeypatch):
    scenario_path = tmp_path / "face_follow_quad_test.json"
    scenario_path.write_text(
        json.dumps(
            {
                "shows": [
                    {
                        "id": "FaceFollowQuadTest",
                        "show": "FaceFollowQuadMonitorRealTestShow",
                        "transition": {"type": "duration", "seconds": 0.5},
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    async def fake_adjust_height(drone, **kwargs):
        pass

    monkeypatch.setattr(quad_test_module, "adjust_height", fake_adjust_height)
    media_instances = run_main_cli(scenario_path, monkeypatch)

    media = media_instances[0]
    camera_calls = [call for call in media.calls if call[0] == "camera"]
    camera_display_ids = [call[1]["display_id"] for call in camera_calls]
    assert camera_display_ids[:4] == [0, 1, 2, 3]
    assert set(camera_display_ids) == {0, 1, 2, 3}
    black_calls = [call for call in media.calls if call[0] == "black"]
    assert {1, 2, 3}.issubset(
        {call[1]["display_id"] for call in black_calls}
    )


def test_main_cli_runs_face_follow_show_with_mock_and_scenario(tmp_path, monkeypatch):
    scenario_path = tmp_path / "face_follow_cli_test.json"
    scenario_path.write_text(
        json.dumps(
            {
                "shows": [
                    {
                        "id": "FaceFollowCliTest",
                        "show": "FaceFollowDualMonitorShow",
                        "transition": {"type": "duration", "seconds": 0.5},
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    # This invokes the same argument parsing, MockDroneController selection,
    # Show registration, ScenarioRunner creation, and cleanup used by
    # `python -m src.main --mock --scenario ...`.
    media_instances = run_main_cli(scenario_path, monkeypatch)

    assert len(media_instances) == 1
    media = media_instances[0]
    camera_calls = [call for call in media.calls if call[0] == "camera"]
    assert [call[1]["display_id"] for call in camera_calls] == [0, 1, 0, 1, 0, 1]
    assert camera_calls[0][1]["processor"] is not None  # annotated
    assert camera_calls[1][1].get("processor") is None  # original camera
    assert all(call[1].get("processor") is not None for call in camera_calls[2:])
    assert any(call[0] == "shutdown" for call in media.calls)


def test_main_cli_runs_real_test_show_and_adjusts_height_after_takeoff(
    tmp_path, monkeypatch
):
    scenario_path = tmp_path / "face_follow_real_test_cli.json"
    scenario_path.write_text(
        json.dumps(
            {
                "shows": [
                    {
                        "id": "FaceFollowRealTestCli",
                        "show": "FaceFollowDualMonitorRealTestShow",
                        "transition": {"type": "duration", "seconds": 0.5},
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    height_calls = []

    async def fake_adjust_height(drone, **kwargs):
        height_calls.append(kwargs["target_height"])

    monkeypatch.setattr(real_test_module, "adjust_height", fake_adjust_height)

    media_instances = run_main_cli(scenario_path, monkeypatch)

    assert height_calls == [60]
    camera_calls = [call for call in media_instances[0].calls if call[0] == "camera"]
    assert [call[1]["display_id"] for call in camera_calls] == [
        0, 1, 0, 1, 0, 1, 0, 1, 0, 1, 0, 1
    ]


def test_main_cli_runs_video_show_then_face_follow_show(tmp_path, monkeypatch):
    scenario_path = tmp_path / "video_then_face_follow.json"
    scenario_path.write_text(
        json.dumps(
            {
                "shows": [
                    {
                        "id": "VideoFirst",
                        "show": "MediaControllerMultiMonitorShow",
                        "transition": {"type": "auto"},
                    },
                    {
                        "id": "FaceFollowSecond",
                        "show": "FaceFollowDualMonitorShow",
                        "transition": {"type": "duration", "seconds": 0.5},
                    },
                ]
            }
        ),
        encoding="utf-8",
    )

    media_instances = run_main_cli(scenario_path, monkeypatch)

    assert len(media_instances) == 2
    video_media, face_media = media_instances
    assert [call[1] for call in video_media.calls if call[0] == "play_video"] == [
        "test1.mp4",
        "test2.mp4",
    ]
    face_camera_calls = [call for call in face_media.calls if call[0] == "camera"]
    assert [call[1]["display_id"] for call in face_camera_calls] == [0, 1, 0, 1, 0, 1]
    assert face_camera_calls[0][1]["processor"] is not None
    assert face_camera_calls[1][1].get("processor") is None
    assert all(call[1].get("processor") is not None for call in face_camera_calls[2:])
    assert ("shutdown", True) in video_media.calls
    assert ("shutdown", False) in face_media.calls


def test_face_follow_render_modes_support_overlay_only_and_white_boxes():
    class RecordingDrone:
        def send_rc_control(self, *command):
            pass

    controller = FaceFollowFlightController(
        RecordingDrone(),
        analyzer=FaceTrackingAnalyzer(
            detector=lambda frame: [(20, 20, 20, 20, 1.0)]
        ),
    )
    frame = np.full((80, 80, 3), 64, dtype=np.uint8)
    controller.update(frame, captured_at=1.0, now=1.0)

    white_boxes = controller.render_frame(frame, "white_boxes")
    white_boxes_only = controller.render_frame(frame, "white_boxes_only")
    white_boxes_and_overlay = controller.render_frame(
        frame,
        "white_boxes_and_overlay",
    )
    overlay_only = controller.render_frame(frame, "overlay_only")

    assert np.all(white_boxes[25, 25] == (255, 255, 255))
    assert np.all(white_boxes[0, 0] == (64, 64, 64))
    assert np.all(white_boxes_only[25, 25] == (255, 255, 255))
    assert np.all(white_boxes_only[0, 0] == (0, 0, 0))
    assert np.all(white_boxes_and_overlay[25, 25] == (255, 255, 255))
    assert np.all(white_boxes_and_overlay[0, 0] == (0, 0, 0))
    assert np.all(overlay_only[0, 0] == (0, 0, 0))
