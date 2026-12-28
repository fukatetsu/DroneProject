from __future__ import annotations

import asyncio
from collections import deque
import inspect
from dataclasses import dataclass, field
from pathlib import Path
import time
import pygame
from typing import Any, Callable, Optional
from screeninfo import get_monitors

try:
    import cv2
except ImportError:
    cv2 = None

try:
    import numpy as np
except ImportError:
    np = None

try:
    from PIL import Image
except ImportError:
    Image = None


from ..controllers.drone.drone_controller import DroneController
from .camera_viewer import CameraViewer
from .image_transition import ImageTransition


_FRAME_NOT_PROVIDED = object()


@dataclass
class DisplayOutput:
    """State owned by one physical display/window."""

    display_id: int
    monitor_index: int
    window_title: str
    fullscreen: bool = False
    fit_mode: str = "contain"
    display_mode: str = "Black"
    image_frame: Any = None
    video_capture: Any = None
    video_task: Optional[asyncio.Task] = None
    video_frame: Any = None
    video_playing: bool = False
    camera_frame_processor: Optional[Callable[[Any], Any]] = None
    camera_delay_seconds: float = 0.0
    camera_frame_buffer: Any = field(default_factory=deque)
    on_video_finished: Optional[Callable[[], None]] = None
    window_created: bool = False


class MediaController:
    """Manage all media output.

    Show only changes output state.
    This class owns rendering.
    """

    def __init__(
        self,
        drone: DroneController,
        enabled: bool = True,
    ) -> None:

        """Execute __init__.

        Args:
            drone: Value passed to __init__.
            enabled: Value passed to __init__.

        Returns:
            Result returned by __init__.
        """
        self._drone = drone
        self._enabled = enabled

        # camera
        self._camera_enabled = False
        self._camera_viewer: Optional[CameraViewer] = None
        self._camera_frame_processor: Optional[Callable[[Any], Any]] = None

        # tasks
        self._render_task: Optional[asyncio.Task] = None
        self._key_handler: Optional[Callable[[str], Any]] = None
        self._key_tasks: set[asyncio.Task] = set()
        self._volume_fade_task: Optional[asyncio.Task] = None
        self._outputs: dict[int, DisplayOutput] = {}
        self._render_output: Optional[DisplayOutput] = None

        # Legacy attributes remain as read-only-compatible state for callers
        # and tests that used the original one-window implementation.
        self._window_title = "Drone Media Output"
        self._window_created = False

        # audio placeholder
        self._master_volume = 100
        self._bgm_volume = 100
        self._se_volume = 100

        self._root_dir = self._resolve_project_root()

        self._image_transition = ImageTransition()

        self._blend_task: Optional[asyncio.Task] = None
        self._blend_generation = 0

        self._blend_from = None
        self._blend_to = None
        self._blend_frame = None

        self._blend_task = None

        if not pygame.mixer.get_init():
            pygame.mixer.init()

        self._se_sounds: list[pygame.mixer.Sound] = []


    # =====================================================
    # Camera
    # =====================================================

    def set_key_handler(self, handler: Optional[Callable[[str], Any]]) -> None:
        """表示ウィンドウで取得したキーを受け取るハンドラを設定する。"""
        self._key_handler = handler

    @staticmethod
    def _normalize_window_key(key_code: int) -> Optional[str]:
        """OpenCVのキーコードをKeyboardController用のキー名へ変換する。"""
        arrow_keys = {
            2490368: "UP",
            2621440: "DOWN",
            2424832: "LEFT",
            2555904: "RIGHT",
        }
        if key_code in arrow_keys:
            return arrow_keys[key_code]
        if 0 <= key_code <= 255:
            key = chr(key_code)
            return key if key.isprintable() else None
        return None

    def _dispatch_window_key(self, key_code: int) -> None:
        """Execute _dispatch_window_key.

        Args:
            key_code: Value passed to _dispatch_window_key.

        Returns:
            Result returned by _dispatch_window_key.
        """
        if self._key_handler is None or key_code < 0:
            return
        key = self._normalize_window_key(key_code)
        if key is None:
            return
        result = self._key_handler(key)
        if inspect.isawaitable(result):
            task = asyncio.create_task(result)
            self._key_tasks.add(task)
            task.add_done_callback(self._key_tasks.discard)

    async def enable_camera(self) -> None:

        """Execute enable_camera.

        Returns:
            Result returned by enable_camera.
        """
        if not self._enabled:
            return

        if self._camera_viewer is None:
            self._camera_viewer = CameraViewer(
                self._drone
            )

        if not self._camera_enabled:
            self._camera_viewer.start()
            self._camera_enabled = True


    async def disable_camera(self) -> None:

        """Execute disable_camera.

        Returns:
            Result returned by disable_camera.
        """
        self._camera_enabled = False

        if self._camera_viewer is not None:
            self._camera_viewer.stop()
            self._camera_viewer = None

        for display_id in list(self._outputs):
            self._show_black_compat(display_id)
        if not self._outputs:
            self._show_black_compat(0)

    def _show_black_compat(self, display_id: int) -> None:
        """Clear one display while tolerating legacy no-argument mocks."""
        try:
            self.show_black(display_id)
        except TypeError:
            self.show_black()



    def is_camera_enabled(self) -> bool:
        """Execute is_camera_enabled.

        Returns:
            Result returned by is_camera_enabled.
        """
        return self._camera_enabled



    def show_camera(
        self,
        display_id: int = 0,
        processor: Optional[Callable[[Any], Any]] = None,
    ) -> None:

        """Execute show_camera.

        Args:
            display_id: Value passed to show_camera.
            processor: Value passed to show_camera.

        Returns:
            Result returned by show_camera.
        """
        if not self._enabled:
            return

        self._ensure_render_loop()

        output = self._get_or_create_output(display_id)
        if output is None or not self._camera_enabled:
            self.show_black(display_id)
            return

        if self._camera_viewer is not None:
            self._camera_viewer.resume()
        output.display_mode = "Camera"
        output.camera_frame_processor = processor

    def set_camera_frame_processor(
        self,
        processor: Optional[Callable[[Any], Any]],
        display_id: int = 0,
    ) -> None:
        """Execute set_camera_frame_processor.

        Args:
            processor: Value passed to set_camera_frame_processor.
            display_id: Value passed to set_camera_frame_processor.

        Returns:
            Result returned by set_camera_frame_processor.
        """
        output = self._get_or_create_output(display_id)
        if output is not None:
            output.camera_frame_processor = processor



    async def shutdown(self, preserve_black: bool = False) -> None:
        """Execute shutdown.

        Args:
            preserve_black: Value passed to shutdown.

        Returns:
            Result returned by shutdown.
        """
        for output in list(self._outputs.values()):
            self._stop_video(output)

        if preserve_black:
            # Keep the existing windows alive and paint a black frame before
            # the next Show is created. This prevents a blank desktop frame
            # during ScenarioRunner transitions.
            black_frame = self._create_black_frame()
            if black_frame is not None:
                for output in list(self._outputs.values()):
                    output.display_mode = "Black"
                    self._render_output = output
                    self._display_frame(black_frame)
                self._render_output = None
                if cv2 is not None and self._outputs:
                    wait_key = getattr(cv2, "waitKeyEx", cv2.waitKey)
                    self._dispatch_window_key(wait_key(1))

        if self._camera_viewer is not None:
            self._camera_viewer.stop()
            self._camera_viewer = None

        if self._render_task is not None:
            self._render_task.cancel()
            try:
                await self._render_task
            except asyncio.CancelledError:
                pass
            self._render_task = None

        if cv2 is not None and not preserve_black:
            for output in list(self._outputs.values()):
                if not output.window_created:
                    continue
                try:
                    cv2.destroyWindow(output.window_title)
                except Exception as exc:
                    print(
                        f"[MediaController] Window cleanup skipped for "
                        f"{output.window_title}: {exc}"
                    )
                finally:
                    output.window_created = False
            cv2.waitKey(1)   # destroyWindowを反映させる
            self._window_created = False

    def _pause_camera_viewer(self) -> None:
        """Execute _pause_camera_viewer.

        Returns:
            Result returned by _pause_camera_viewer.
        """
        if self._camera_viewer is not None:
            self._camera_viewer.pause()



    # =====================================================
    # Image
    # =====================================================

    def show_image(self, path: str, display_id: int = 0) -> None:

        """Execute show_image.

        Args:
            path: Value passed to show_image.
            display_id: Value passed to show_image.

        Returns:
            Result returned by show_image.
        """
        if not self._enabled:
            return

        if not self._has_camera_output(except_display_id=display_id):
            self._pause_camera_viewer()
        self._ensure_render_loop()

        output = self._get_or_create_output(display_id)
        if output is None:
            return

        resolved_path = self._resolve_asset_path(
            path,
            "images",
        )

        frame = self._load_image_frame(
            resolved_path
        )

        if frame is None:
            self.show_black(display_id)
            return

        output.image_frame = frame
        output.display_mode = "Image"



    # =====================================================
    # Video
    # =====================================================

    def play_video(
        self,
        path: str,
        on_finished: Optional[Callable[[], None]] = None,
        display_id: int = 0,
    ) -> None:

        """Execute play_video.

        Args:
            path: Value passed to play_video.
            on_finished: Value passed to play_video.
            display_id: Value passed to play_video.

        Returns:
            Result returned by play_video.
        """
        if not self._enabled:
            return

        if not self._has_camera_output(except_display_id=display_id):
            self._pause_camera_viewer()
        self._ensure_render_loop()

        output = self._get_or_create_output(display_id)
        if output is None:
            return
        self._stop_video(output)

        output.video_task = asyncio.create_task(
            self._video_loop(
                output,
                path,
                on_finished,
            )
        )



    async def _video_loop(
        self,
        output: DisplayOutput,
        path: str,
        on_finished: Optional[Callable[[], None]],
    ) -> None:

        """Execute _video_loop.

        Args:
            output: Value passed to _video_loop.
            path: Value passed to _video_loop.
            on_finished: Value passed to _video_loop.

        Returns:
            Result returned by _video_loop.
        """
        if cv2 is None:
            return


        resolved_path = self._resolve_asset_path(
            path,
            "videos",
        )

        capture = cv2.VideoCapture(
            str(resolved_path)
        )


        if not capture.isOpened():
            print(
                f"[MediaController] Cannot open video: {resolved_path}"
            )
            self.show_black(output.display_id)
            if on_finished:
                self._invoke_callback(on_finished)
            return


        output.video_capture = capture
        output.video_playing = True
        output.on_video_finished = on_finished
        output.display_mode = "Video"


        fps = capture.get(
            cv2.CAP_PROP_FPS
        )

        if fps <= 0:
            fps = 30


        interval = 1 / fps


        start_time = time.perf_counter()
        frame_index = 0

        try:

            while output.video_playing:

                ok, frame = capture.read()

                if not ok:
                    break

                output.video_frame = frame

                frame_index += 1

                target_time = start_time + frame_index / fps
                delay = target_time - time.perf_counter()

                if delay > 0:
                    await asyncio.sleep(delay)



        except asyncio.CancelledError:
            pass


        finally:

            capture.release()

            output.video_playing = False
            output.video_capture = None
            output.video_frame = None
            self.show_black(output.display_id)

            if on_finished:
                self._invoke_callback(
                    on_finished
                )



    def stop_video(self, display_id: int = 0) -> None:
        """Execute stop_video.

        Args:
            display_id: Value passed to stop_video.

        Returns:
            Result returned by stop_video.
        """
        output = self._outputs.get(display_id)
        if output is not None:
            self._stop_video(output)



    def is_playing_video(self, display_id: int = 0) -> bool:
        """Execute is_playing_video.

        Args:
            display_id: Value passed to is_playing_video.

        Returns:
            Result returned by is_playing_video.
        """
        output = self._outputs.get(display_id)
        return output.video_playing if output is not None else False



    def _stop_video(self, output: DisplayOutput):
        """Execute _stop_video.

        Args:
            output: Value passed to _stop_video.

        Returns:
            Result returned by _stop_video.
        """
        output.video_playing = False

        if output.video_task is not None:
            output.video_task.cancel()
            output.video_task = None

        if output.video_capture is not None:
            output.video_capture.release()
            output.video_capture = None



    # =====================================================
    # Display
    # =====================================================

    def show_black(self, display_id: int = 0) -> None:

        """Execute show_black.

        Args:
            display_id: Value passed to show_black.

        Returns:
            Result returned by show_black.
        """
        if not self._enabled:
            return

        self._ensure_render_loop()

        output = self._get_or_create_output(display_id)
        if output is not None:
            output.display_mode = "Black"



    async def _render_loop(self):
        """Execute _render_loop.

        Returns:
            Result returned by _render_loop.
        """
        try:
            while True:
                # 1周期につきカメラからの取得は1回だけにする。各モニタが
                # 個別に取得すると、表示順や加工時間によってフレーム時刻が
                # ずれ、後段のモニタが更新されていないように見えるため。
                camera_frame = _FRAME_NOT_PROVIDED
                if (
                    self._camera_viewer is not None
                    and any(
                        output.display_mode == "Camera"
                        for output in self._outputs.values()
                    )
                ):
                    camera_frame = self._camera_viewer.get_frame()

                for output in list(self._outputs.values()):
                    self._render_output = output
                    frame = self._get_current_frame(output, camera_frame)
                    if frame is None:
                        frame = self._create_black_frame()
                    self._display_frame(frame)
                if cv2 is not None and self._outputs:
                    wait_key = getattr(cv2, "waitKeyEx", cv2.waitKey)
                    self._dispatch_window_key(wait_key(1))
                await asyncio.sleep(0.016)
        except asyncio.CancelledError:
            pass
        finally:
            self._render_output = None



    def _get_current_frame(
        self,
        output: Optional[DisplayOutput] = None,
        camera_frame: Any = _FRAME_NOT_PROVIDED,
    ):
        """Execute _get_current_frame.

        Args:
            output: Value passed to _get_current_frame.
            camera_frame: Current render-cycle camera frame. When omitted, the
                method obtains a frame itself for backward compatibility.

        Returns:
            Result returned by _get_current_frame.
        """
        output = output or self._outputs.get(0)
        if output is None and getattr(self, "_display_mode", None) == "Camera":
            output = DisplayOutput(
                display_id=0,
                monitor_index=0,
                window_title=self._window_title,
                display_mode="Camera",
                camera_frame_processor=self._camera_frame_processor,
            )
        if output is None:
            return None

        if output.display_mode == "Camera":
            if self._camera_viewer is None:
                return None
            if camera_frame is _FRAME_NOT_PROVIDED:
                frame = self._camera_viewer.get_frame()
            else:
                frame = camera_frame
            frame = self._get_delayed_camera_frame(output, frame)
            if frame is None or output.camera_frame_processor is None:
                processed_frame = frame
            else:
                processed_frame = output.camera_frame_processor(frame)
            if processed_frame is not None and cv2 is not None:
                return cv2.cvtColor(processed_frame, cv2.COLOR_RGB2BGR)
            return processed_frame

        if output.display_mode == "Video":
            return output.video_frame

        if output.display_mode == "Image":
            if output is self._outputs.get(0) and self._blend_frame is not None:
                return self._blend_frame
            return output.image_frame

        return None



    def _display_frame(
        self,
        frame: Any,
    ) -> None:

        """Execute _display_frame.

        Args:
            frame: Value passed to _display_frame.

        Returns:
            Result returned by _display_frame.
        """
        if cv2 is None:
            return


        output = self._render_output or self._outputs.get(0)
        if output is None:
            return
        self._ensure_window()
        cv2.imshow(output.window_title, self._fit_frame(frame, output))



    # =====================================================
    # Window
    # =====================================================

    def set_window(
        self,
        monitor: Optional[int] = None,
        x: Optional[int] = None,
        y: Optional[int] = None,
        width: Optional[int] = None,
        height: Optional[int] = None,
    ) -> None:

        """Execute set_window.

        Args:
            monitor: Value passed to set_window.
            x: Value passed to set_window.
            y: Value passed to set_window.
            width: Value passed to set_window.
            height: Value passed to set_window.

        Returns:
            Result returned by set_window.
        """
        if not self._enabled:
            return

        display_id = 0 if monitor is None else monitor
        output = self._get_or_create_output(display_id)
        if output is None:
            return
        self._render_output = output
        self._ensure_window()
        self._render_output = None
        if cv2 is None or not output.window_created:
            return

        # モニタ位置を取得
        if monitor is not None:
            monitors = get_monitors()

            if not (0 <= monitor < len(monitors)):
                raise ValueError(
                    f"Invalid monitor index: {monitor}"
                )

            m = monitors[monitor]

            if x is None:
                x = m.x

            if y is None:
                y = m.y

            if width is None:
                width = m.width

            if height is None:
                height = m.height

        if width is not None and height is not None:
            cv2.resizeWindow(
                output.window_title,
                width,
                height,
            )

        if x is not None and y is not None:
            cv2.moveWindow(
                output.window_title,
                x,
                y,
            )



    def set_fullscreen(self, enabled: bool, display_id: int = 0) -> None:
        """Execute set_fullscreen.

        Args:
            enabled: Value passed to set_fullscreen.
            display_id: Value passed to set_fullscreen.

        Returns:
            Result returned by set_fullscreen.
        """
        output = self._get_or_create_output(display_id)
        if output is None:
            return
        output.fullscreen = enabled
        self._render_output = output
        self._ensure_window()
        self._render_output = None
        self._apply_monitor_window(output)
        return

    def configure_display(
        self,
        display_id: int = 0,
        fullscreen: bool = False,
        fit_mode: str = "contain",
        camera_delay_seconds: float = 0.0,
    ) -> bool:
        """Execute configure_display.

        Args:
            display_id: Value passed to configure_display.
            fullscreen: Value passed to configure_display.
            fit_mode: Value passed to configure_display.
            camera_delay_seconds: Value passed to configure_display.

        Returns:
            Result returned by configure_display.
        """
        if fit_mode not in {"contain", "cover"}:
            raise ValueError("fit_mode must be 'contain' or 'cover'")
        if camera_delay_seconds < 0:
            raise ValueError("camera_delay_seconds must be non-negative")
        output = self._get_or_create_output(display_id)
        if output is None:
            return False
        output.fullscreen = fullscreen
        output.fit_mode = fit_mode
        if output.camera_delay_seconds != camera_delay_seconds:
            output.camera_frame_buffer.clear()
        output.camera_delay_seconds = camera_delay_seconds
        self._render_output = output
        self._ensure_window()
        self._render_output = None
        self._apply_monitor_window(output)
        return True

    def _get_delayed_camera_frame(self, output: DisplayOutput, frame: Any):
        """Return a frame after the per-display camera delay has elapsed."""
        delay = output.camera_delay_seconds
        if frame is None or delay <= 0:
            if delay <= 0:
                output.camera_frame_buffer.clear()
            return frame

        now = time.monotonic()
        output.camera_frame_buffer.append((now, frame))
        target_time = now - delay
        delayed_frame = output.camera_frame_buffer[0][1]
        while len(output.camera_frame_buffer) > 1:
            captured_at, candidate = output.camera_frame_buffer[1]
            if captured_at > target_time:
                break
            output.camera_frame_buffer.popleft()
            delayed_frame = candidate
        return delayed_frame

    def _ensure_window(self, output: Optional[DisplayOutput] = None):
        """Execute _ensure_window.

        Args:
            output: Value passed to _ensure_window.

        Returns:
            Result returned by _ensure_window.
        """
        output = output or self._render_output or self._outputs.get(0)
        if output is None or cv2 is None or output.window_created:
            return
        cv2.namedWindow(output.window_title, cv2.WINDOW_NORMAL)
        output.window_created = True
        if output.display_id == 0:
            self._window_created = True

    def _apply_monitor_window(self, output: DisplayOutput) -> None:
        """Execute _apply_monitor_window.

        Args:
            output: Value passed to _apply_monitor_window.

        Returns:
            Result returned by _apply_monitor_window.
        """
        if cv2 is None or not output.window_created:
            return
        monitor = self._get_monitor(output.monitor_index)
        if monitor is None:
            return
        if hasattr(cv2, "resizeWindow"):
            cv2.resizeWindow(output.window_title, monitor.width, monitor.height)
        if hasattr(cv2, "moveWindow"):
            cv2.moveWindow(output.window_title, monitor.x, monitor.y)
        if hasattr(cv2, "setWindowProperty") and hasattr(cv2, "WND_PROP_FULLSCREEN"):
            cv2.setWindowProperty(
                output.window_title,
                cv2.WND_PROP_FULLSCREEN,
                cv2.WINDOW_FULLSCREEN if output.fullscreen else cv2.WINDOW_NORMAL,
            )

    def _fit_frame(self, frame: Any, output: DisplayOutput) -> Any:
        """Execute _fit_frame.

        Args:
            frame: Value passed to _fit_frame.
            output: Value passed to _fit_frame.

        Returns:
            Result returned by _fit_frame.
        """
        if cv2 is None or np is None or frame is None:
            return frame
        monitor = self._get_monitor(output.monitor_index)
        if monitor is None or not hasattr(frame, "shape") or len(frame.shape) < 2:
            return frame
        src_h, src_w = frame.shape[:2]
        if src_w <= 0 or src_h <= 0:
            return frame
        if output.fit_mode == "cover":
            scale = max(monitor.width / src_w, monitor.height / src_h)
        else:
            scale = min(monitor.width / src_w, monitor.height / src_h)
        dst_w = max(1, int(src_w * scale))
        dst_h = max(1, int(src_h * scale))
        resized = cv2.resize(frame, (dst_w, dst_h))
        if output.fit_mode == "cover":
            left = max(0, (dst_w - monitor.width) // 2)
            top = max(0, (dst_h - monitor.height) // 2)
            return resized[top:top + monitor.height, left:left + monitor.width]
        canvas = np.zeros((monitor.height, monitor.width, 3), dtype=resized.dtype)
        left = (monitor.width - dst_w) // 2
        top = (monitor.height - dst_h) // 2
        canvas[top:top + dst_h, left:left + dst_w] = resized
        return canvas

    def _get_monitor(self, display_id: int):
        """Execute _get_monitor.

        Args:
            display_id: Value passed to _get_monitor.

        Returns:
            Result returned by _get_monitor.
        """
        try:
            monitors = get_monitors()
        except Exception as exc:
            print(f"[MediaController] Cannot enumerate monitors: {exc}")
            return None
        if not isinstance(display_id, int) or display_id < 0 or display_id >= len(monitors):
            print(f"[MediaController] Display {display_id} is not connected; output disabled")
            return None
        return monitors[display_id]

    def _get_or_create_output(self, display_id: int) -> Optional[DisplayOutput]:
        """Execute _get_or_create_output.

        Args:
            display_id: Value passed to _get_or_create_output.

        Returns:
            Result returned by _get_or_create_output.
        """
        if not isinstance(display_id, int) or display_id < 0:
            print(f"[MediaController] Invalid display id: {display_id}")
            return None
        output = self._outputs.get(display_id)
        if output is not None:
            return output
        if self._get_monitor(display_id) is None:
            return None
        output = DisplayOutput(
            display_id=display_id,
            monitor_index=display_id,
            window_title=f"Drone Media Output - monitor{display_id}",
        )
        self._outputs[display_id] = output
        return output

    def _has_camera_output(self, except_display_id: Optional[int] = None) -> bool:
        """Execute _has_camera_output.

        Args:
            except_display_id: Value passed to _has_camera_output.

        Returns:
            Result returned by _has_camera_output.
        """
        return any(
            output.display_mode == "Camera" and output.display_id != except_display_id
            for output in self._outputs.values()
        )



    def _ensure_render_loop(self):

        """Execute _ensure_render_loop.

        Returns:
            Result returned by _ensure_render_loop.
        """
        if (
            self._render_task is not None
            and not self._render_task.done()
        ):
            return

        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return

        self._render_task = loop.create_task(
            self._render_loop()
        )



    # =====================================================
    # Audio (placeholder)
    # =====================================================

    def play_bgm(
        self,
        path: str,
        loop: bool = False,
        on_finished: Optional[Callable[[], None]] = None,
    ) -> None:

        """Execute play_bgm.

        Args:
            path: Value passed to play_bgm.
            loop: Value passed to play_bgm.
            on_finished: Value passed to play_bgm.

        Returns:
            Result returned by play_bgm.
        """
        if not self._enabled:
            self._invoke_callback(on_finished)
            return

        resolved = self._resolve_asset_path(path, "audio")

        if not resolved.exists():
            print(f"[MediaController] BGM not found: {resolved}")
            self._invoke_callback(on_finished)
            return

        pygame.mixer.music.load(str(resolved))

        volume = (
            self._master_volume
            * self._bgm_volume
            / 10000
        )

        pygame.mixer.music.set_volume(volume)
        pygame.mixer.music.play(-1 if loop else 0)

        if on_finished is not None and not loop:

            async def _wait():

                """Execute _wait.

                Returns:
                    Result returned by _wait.
                """
                while pygame.mixer.music.get_busy():
                    await asyncio.sleep(0.05)

                self._invoke_callback(on_finished)

            try:
                asyncio.get_running_loop().create_task(_wait())
            except RuntimeError:
                pass


    def stop_bgm(self) -> None:

        """Execute stop_bgm.

        Returns:
            Result returned by stop_bgm.
        """
        pygame.mixer.music.stop()



    def play_se(
        self,
        path: str,
        on_finished: Optional[Callable[[], None]] = None,
    ) -> None:

        """Execute play_se.

        Args:
            path: Value passed to play_se.
            on_finished: Value passed to play_se.

        Returns:
            Result returned by play_se.
        """
        if not self._enabled:
            self._invoke_callback(on_finished)
            return

        resolved = self._resolve_asset_path(path, "audio")

        if not resolved.exists():
            print(f"[MediaController] SE not found: {resolved}")
            self._invoke_callback(on_finished)
            return

        sound = pygame.mixer.Sound(str(resolved))

        volume = (
            self._master_volume
            * self._se_volume
            / 10000
        )

        sound.set_volume(volume)

        channel = sound.play()

        if channel is None:
            self._invoke_callback(on_finished)
            return

        self._se_sounds.append(sound)

        if on_finished is not None:

            async def _wait():

                """Execute _wait.

                Returns:
                    Result returned by _wait.
                """
                while channel.get_busy():
                    await asyncio.sleep(0.02)

                self._invoke_callback(on_finished)

            try:
                asyncio.get_running_loop().create_task(_wait())
            except RuntimeError:
                pass


    def stop_all_audio(self) -> None:

        """Execute stop_all_audio.

        Returns:
            Result returned by stop_all_audio.
        """
        pygame.mixer.music.stop()
        pygame.mixer.stop()



    def set_master_volume(
        self,
        volume: int,
    ) -> None:

        """Execute set_master_volume.

        Args:
            volume: Value passed to set_master_volume.

        Returns:
            Result returned by set_master_volume.
        """
        self._master_volume = self._clamp_volume(volume)

        pygame.mixer.music.set_volume(
            self._master_volume
            * self._bgm_volume
            / 10000
        )



    def set_bgm_volume(
        self,
        volume: int,
    ) -> None:

        """Execute set_bgm_volume.

        Args:
            volume: Value passed to set_bgm_volume.

        Returns:
            Result returned by set_bgm_volume.
        """
        self._bgm_volume = self._clamp_volume(volume)

        pygame.mixer.music.set_volume(
            self._master_volume
            * self._bgm_volume
            / 10000
        )



    def set_se_volume(
        self,
        volume: int,
    ) -> None:

        """Execute set_se_volume.

        Args:
            volume: Value passed to set_se_volume.

        Returns:
            Result returned by set_se_volume.
        """
        self._se_volume = self._clamp_volume(volume)

    def _apply_bgm_volume(self, volume: float) -> None:
        """
        Apply BGM volume.

        Args:
            volume:
                BGM volume.
                Range: 0.0 - 100.0
        """

        volume = max(0.0, min(100.0, volume))

        pygame.mixer.music.set_volume(
            (
                self._master_volume
                * volume
            ) / 10000.0
        )
    def fade_bgm_volume(
        self,
        target_volume: float,
        duration: float,
    ) -> None:
        """
        Fade BGM volume.

        Args:
            target_volume:
                Target volume.
                Range: 0 - 100

            duration:
                Fade duration [sec].
        """

        if self._volume_fade_task is not None:
            self._volume_fade_task.cancel()

        self._volume_fade_task = asyncio.create_task(
            self._run_bgm_volume_fade(
                target_volume,
                duration,
            )
        )

    async def _run_bgm_volume_fade(
        self,
        target_volume: float,
        duration: float,
    ) -> None:
        """
        Fade BGM volume asynchronously.
        """

        start_volume = self._bgm_volume

        start = time.monotonic()

        try:

            while True:

                progress = min(
                    1.0,
                    (time.monotonic() - start) / duration,
                )

                volume = (
                    start_volume
                    + (target_volume - start_volume)
                    * progress
                )

                self._bgm_volume = volume

                self._apply_bgm_volume(volume)

                if progress >= 1.0:
                    break

                await asyncio.sleep(1 / 60)

        except asyncio.CancelledError:
            return

        finally:
            self._bgm_volume = target_volume
            self._apply_bgm_volume(target_volume)

    # =====================================================
    # Utility
    # =====================================================

    def set_enabled(
        self,
        enabled: bool,
    ):

        """Execute set_enabled.

        Args:
            enabled: Value passed to set_enabled.

        Returns:
            Result returned by set_enabled.
        """
        self._enabled = enabled

        if not enabled:
            for output in list(self._outputs.values()):
                self._stop_video(output)



    def _create_black_frame(self):

        """Execute _create_black_frame.

        Returns:
            Result returned by _create_black_frame.
        """
        if np is None:
            return None

        return np.zeros(
            (480,640,3),
            dtype=np.uint8,
        )



    def _load_image_frame(
        self,
        path: Path,
    ):

        """Execute _load_image_frame.

        Args:
            path: Value passed to _load_image_frame.

        Returns:
            Result returned by _load_image_frame.
        """
        if Image is None or np is None:
            return None


        try:

            with Image.open(path) as img:

                rgb = img.convert(
                    "RGB"
                )

                return np.array(rgb)[:, :, ::-1]


        except Exception:

            return None



    def _resolve_asset_path(
        self,
        path: str,
        asset_type: str,
    ) -> Path:

        """Execute _resolve_asset_path.

        Args:
            path: Value passed to _resolve_asset_path.
            asset_type: Value passed to _resolve_asset_path.

        Returns:
            Result returned by _resolve_asset_path.
        """
        return (
            self._root_dir
            / "assets"
            / asset_type
            / path
        )



    def _resolve_project_root(self):

        """Execute _resolve_project_root.

        Returns:
            Result returned by _resolve_project_root.
        """
        return Path(__file__).resolve().parents[2]



    def _invoke_callback(
        self,
        callback,
    ):

        """Execute _invoke_callback.

        Args:
            callback: Value passed to _invoke_callback.

        Returns:
            Result returned by _invoke_callback.
        """
        if inspect.iscoroutinefunction(callback):

            try:
                loop = asyncio.get_running_loop()
                loop.create_task(
                    callback()
                )

            except RuntimeError:
                asyncio.run(
                    callback()
                )

        else:

            callback()



    def _clamp_volume(
        self,
        volume: int,
    ):

        """Execute _clamp_volume.

        Args:
            volume: Value passed to _clamp_volume.

        Returns:
            Result returned by _clamp_volume.
        """
        return max(
            0,
            min(
                100,
                int(volume),
            ),
        )
    
    def blend_image(
        self,
        from_path: str,
        to_path: str,
        effect: str = "fade",
        easing: str = "linear",
        duration: float = 1.0,
        display_id: int = 0,
    ) -> None:
        """
        Start an image transition.

        The transition runs asynchronously and does not block the caller.
        If another transition is already running, it is immediately cancelled
        and replaced with the new transition.

        Args:
            from_path:
                Source image path.
                The transition starts from this image.

            to_path:
                Destination image path.
                The transition ends with this image.

            effect:
                Transition effect.

                Supported:
                    - fade
                    - wipe_left
                    - wipe_right
                    - wipe_fade_left
                    - wipe_fade_right

            easing:
                Easing function applied to the transition progress.

                Supported:
                    - linear
                    - ease_in
                    - ease_out
                    - ease_in_out

            duration:
                Transition duration in seconds.

        Notes:
            - The transition is executed in the background using an asyncio task.
            - Starting a new transition automatically cancels any previous transition.
            - The caller can continue executing while the transition is playing.
        """

        if not self._enabled:
            return

        output = self._get_or_create_output(display_id)
        if output is None:
            return

        self._ensure_render_loop()

        from_image = self._load_image_frame(
            self._resolve_asset_path(
                from_path,
                "images",
            )
        )

        to_image = self._load_image_frame(
            self._resolve_asset_path(
                to_path,
                "images",
            )
        )

        if from_image is None or to_image is None:
            return

        # Resize if necessary
        if from_image.shape != to_image.shape:
            to_image = cv2.resize(
                to_image,
                (
                    from_image.shape[1],
                    from_image.shape[0],
                ),
            )

        #
        # Kill previous transition
        #
        self._blend_generation += 1

        if self._blend_task is not None:
            self._blend_task.cancel()

        self._blend_from = from_image
        self._blend_to = to_image

        output.image_frame = from_image
        self._blend_frame = from_image
        output.display_mode = "Image"

        generation = self._blend_generation

        self._blend_task = asyncio.create_task(
            self._run_image_transition(
                effect,
                easing,
                duration,
                generation,
            )
        )

    async def _run_image_transition(
        self,
        effect: str,
        easing: str,
        duration: float,
        generation: int,
    ) -> None:
        """
        Execute image transition.

        A transition automatically terminates when a
        newer transition starts.
        """

        start = time.monotonic()

        try:

            while True:

                #
                # New transition has started.
                #
                if generation != self._blend_generation:
                    return

                raw_progress = (
                    time.monotonic()
                    - start
                ) / duration

                if raw_progress >= 1.0:
                    break

                progress = self._image_transition.apply_easing(
                    raw_progress,
                    easing,
                )

                self._blend_frame = (
                    self._image_transition.create_frame(
                        self._blend_from,
                        self._blend_to,
                        progress,
                        effect,
                    )
                )

                await asyncio.sleep(0.016)

            #
            # Complete transition
            #
            if generation == self._blend_generation:
                output = self._outputs.get(0)
                if output is not None:
                    output.image_frame = self._blend_to
                self._blend_frame = None

        except asyncio.CancelledError:
            return

        finally:

            #
            # Only the latest transition may clear the task.
            #
            if generation == self._blend_generation:
                self._blend_task = None

    def _stop_blend(self) -> None:
        """
        Stop current image transition.
        """

        if self._blend_task is not None:
            self._blend_task.cancel()
            self._blend_task = None

        self._blend_frame = None
