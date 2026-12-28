import asyncio
from types import SimpleNamespace

import numpy as np
import pytest

from src.output.camera_viewer import CameraViewer
from src.output.media_controller import DisplayOutput, MediaController


class FakeDrone:
    def __init__(self) -> None:
        self.stream_started = False
        self.stream_stopped = False

    def start_video_stream(self) -> None:
        self.stream_started = True

    def stop_video_stream(self) -> None:
        self.stream_stopped = True

    def get_video_frame(self):
        return None


class FakeCv2:
    WINDOW_NORMAL = 0
    COLOR_RGB2BGR = 1

    def __init__(self) -> None:
        self.windows = []

    def namedWindow(self, title: str, flags=None) -> None:
        self.windows.append(("named", title, flags))

    def destroyWindow(self, title: str) -> None:
        self.windows.append(("destroy", title))

    def imshow(self, title: str, frame) -> None:
        self.windows.append(("imshow", title, frame))

    def waitKey(self, delay: int) -> int:
        return 0

    def cvtColor(self, frame, conversion):
        assert conversion == self.COLOR_RGB2BGR
        return frame[..., ::-1].copy()


def test_media_controller_normalizes_window_keys_and_dispatches_async_handler():
    async def verify():
        received = []
        controller = MediaController(FakeDrone())

        async def handler(key):
            received.append(key)

        controller.set_key_handler(handler)
        controller._dispatch_window_key(2490368)  # OpenCV UP
        controller._dispatch_window_key(ord("p"))
        controller._dispatch_window_key(ord("l"))
        await asyncio.sleep(0)

        assert received == ["UP", "p", "l"]

    asyncio.run(verify())


def test_camera_viewer_start_and_stop(monkeypatch):
    fake_cv2 = FakeCv2()
    monkeypatch.setattr("src.output.camera_viewer.cv2", fake_cv2)

    drone = FakeDrone()
    viewer = CameraViewer(drone)

    viewer.start()
    assert drone.stream_started is True

    viewer.stop()
    assert drone.stream_stopped is True


def test_media_controller_enable_and_disable_camera(monkeypatch):
    monkeypatch.setattr("src.output.media_controller.CameraViewer", CameraViewer)
    monkeypatch.setattr("src.output.media_controller.cv2", FakeCv2())

    drone = FakeDrone()
    controller = MediaController(drone)

    async def verify_lifecycle():
        await controller.enable_camera()
        assert controller.is_camera_enabled() is True
        assert controller._camera_viewer is not None

        await controller.disable_camera()
        assert controller.is_camera_enabled() is False
        await controller.shutdown()

    asyncio.run(verify_lifecycle())


def test_media_controller_pauses_camera_viewer_for_other_content(monkeypatch):
    class TrackingCameraViewer(CameraViewer):
        def __init__(self, drone) -> None:
            super().__init__(drone)
            self.paused = False
            self.resumed = False

        def pause(self) -> None:
            self.paused = True

        def resume(self) -> None:
            self.resumed = True

    monkeypatch.setattr("src.output.media_controller.CameraViewer", TrackingCameraViewer)
    monkeypatch.setattr("src.output.media_controller.cv2", FakeCv2())

    drone = FakeDrone()
    controller = MediaController(drone)

    asyncio.run(controller.enable_camera())
    controller.show_image("title.png")
    assert controller._camera_viewer.paused is True

    controller.show_camera()
    assert controller._camera_viewer.resumed is True


def test_media_and_camera_use_same_window_title(monkeypatch):
    fake_cv2 = FakeCv2()
    monkeypatch.setattr("src.output.media_controller.cv2", fake_cv2)
    monkeypatch.setattr("src.output.camera_viewer.cv2", fake_cv2)

    drone = FakeDrone()
    controller = MediaController(drone)
    controller.show_image("title.png")
    assert controller._window_title == "Drone Media Output"

    viewer = CameraViewer(drone)
    assert viewer._window_title == "Drone Media Output"


def test_camera_preview_converts_rgb_frames_to_bgr_for_opencv(monkeypatch):
    fake_cv2 = FakeCv2()
    monkeypatch.setattr("src.output.media_controller.cv2", fake_cv2)

    rgb_frame = np.array([[[255, 0, 0]]], dtype=np.uint8)

    class FrameViewer:
        def get_frame(self):
            return rgb_frame

    controller = MediaController(FakeDrone())
    controller._camera_viewer = FrameViewer()
    controller._camera_enabled = True
    controller._display_mode = "Camera"

    displayed_frame = controller._get_current_frame()
    assert displayed_frame.tolist() == [[[0, 0, 255]]]


def test_media_controller_keeps_independent_display_states(monkeypatch):
    monkeypatch.setattr(
        "src.output.media_controller.get_monitors",
        lambda: [
            SimpleNamespace(x=0, y=0, width=1920, height=1080),
            SimpleNamespace(x=1920, y=0, width=1080, height=1920),
        ],
    )
    monkeypatch.setattr("src.output.media_controller.cv2", FakeCv2())

    controller = MediaController(FakeDrone())
    asyncio.run(controller.enable_camera())

    first_processor = lambda frame: frame
    second_processor = lambda frame: frame
    controller.show_camera(display_id=0, processor=first_processor)
    controller.show_camera(display_id=1, processor=second_processor)

    assert sorted(controller._outputs) == [0, 1]
    assert controller._outputs[0].display_mode == "Camera"
    assert controller._outputs[1].display_mode == "Camera"
    assert controller._outputs[0].camera_frame_processor is first_processor
    assert controller._outputs[1].camera_frame_processor is second_processor
    assert controller._camera_viewer is not None

    asyncio.run(controller.shutdown())


def test_media_controller_delays_camera_frames_per_display(monkeypatch):
    controller = MediaController(FakeDrone())
    output = DisplayOutput(
        display_id=1,
        monitor_index=1,
        window_title="test",
        camera_delay_seconds=1.0,
    )
    timestamps = iter([0.0, 0.5, 1.1, 1.6])
    monkeypatch.setattr(
        "src.output.media_controller.time.monotonic",
        lambda: next(timestamps),
    )

    frame_a = np.full((1, 1, 3), 1, dtype=np.uint8)
    frame_b = np.full((1, 1, 3), 2, dtype=np.uint8)
    frame_c = np.full((1, 1, 3), 3, dtype=np.uint8)
    frame_d = np.full((1, 1, 3), 4, dtype=np.uint8)

    assert controller._get_delayed_camera_frame(output, frame_a) is frame_a
    assert controller._get_delayed_camera_frame(output, frame_b) is frame_a
    assert controller._get_delayed_camera_frame(output, frame_c) is frame_a
    assert controller._get_delayed_camera_frame(output, frame_d) is frame_b


def test_unavailable_display_is_disabled_without_affecting_connected_outputs(monkeypatch):
    monkeypatch.setattr(
        "src.output.media_controller.get_monitors",
        lambda: [SimpleNamespace(x=0, y=0, width=1920, height=1080)],
    )
    monkeypatch.setattr("src.output.media_controller.cv2", FakeCv2())

    controller = MediaController(FakeDrone())
    assert controller.configure_display(0, fullscreen=True, fit_mode="contain") is True
    assert controller.configure_display(1, fullscreen=True, fit_mode="cover") is False
    assert sorted(controller._outputs) == [0]


def test_shutdown_does_not_destroy_legacy_window_name(monkeypatch):
    fake_cv2 = FakeCv2()
    monkeypatch.setattr("src.output.media_controller.cv2", fake_cv2)

    controller = MediaController(FakeDrone())
    # Simulate stale legacy state from the former one-window implementation.
    controller._window_created = True

    asyncio.run(controller.shutdown())

    assert ("destroy", "Drone Media Output") not in fake_cv2.windows


def test_video_completion_switches_display_to_black(monkeypatch):
    class FakeCapture:
        def __init__(self):
            self.frames = [np.zeros((2, 2, 3), dtype=np.uint8)]

        def isOpened(self):
            return True

        def get(self, property_id):
            return 1000

        def read(self):
            if self.frames:
                return True, self.frames.pop(0)
            return False, None

        def release(self):
            pass

    class VideoCv2(FakeCv2):
        CAP_PROP_FPS = 1

        def VideoCapture(self, path):
            return FakeCapture()

    fake_cv2 = VideoCv2()
    monkeypatch.setattr("src.output.media_controller.cv2", fake_cv2)

    controller = MediaController(FakeDrone())
    output = DisplayOutput(
        display_id=0,
        monitor_index=0,
        window_title="test",
    )
    controller._outputs[0] = output
    finished = []

    async def run_video():
        await controller._video_loop(
            output,
            "test.mp4",
            lambda: finished.append(True),
        )
        await controller.shutdown()

    asyncio.run(run_video())

    assert output.display_mode == "Black"
    assert output.video_playing is False
    assert finished == [True]
