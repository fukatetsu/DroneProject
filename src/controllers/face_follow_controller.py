from __future__ import annotations

import random
import time
from typing import Any, List, Optional, Tuple

try:
    import cv2
except ImportError:  # pragma: no cover - OpenCV is a project dependency
    cv2 = None

from ..analyzers.face_tracking_analyzer import FaceTrackingAnalyzer
from ..models.face_state import FaceDetection, FaceTrackingState


class FaceFollowFlightController:
    """Reusable face-follow flight control independent of a Show.

    A caller supplies camera frames to :meth:`update`. The controller runs
    face tracking, target selection, and RC command generation. Rendering and
    Show lifecycle management remain the caller's responsibility.
    """

    MANUAL_CONTROL_TIMEOUT = 0.35
    RENDER_MODES = frozenset(
        {
            "annotated",
            "overlay_only",
            "white_boxes",
            "white_boxes_only",
        }
    )

    def __init__(
        self,
        drone,
        analyzer: Optional[FaceTrackingAnalyzer] = None,
        target_switch_interval: float = 15.0,
        target_lost_grace: float = 1.0,
        deadband: float = 0.08,
        gain: float = 50.0,
        yaw_gain: float = 30.0,
        vertical_target_ratio: float = 0.3,
        max_speed: int = 100,
        rng: Optional[random.Random] = None,
        horizontal_target_ratio: float = 0.5,
    ) -> None:
        if target_switch_interval <= 0:
            raise ValueError("target_switch_interval must be positive")
        if (
            target_lost_grace < 0
            or deadband < 0
            or gain < 0
            or yaw_gain < 0
            or not 0 < vertical_target_ratio < 1
            or not 0 < horizontal_target_ratio < 1
            or not 1 <= max_speed <= 100
        ):
            raise ValueError("Invalid face-follow control settings")

        self.drone = drone
        self._analyzer = analyzer
        self.target_switch_interval = target_switch_interval
        self.target_lost_grace = target_lost_grace
        self.deadband = deadband
        self.gain = gain
        self.yaw_gain = yaw_gain
        self.vertical_target_ratio = vertical_target_ratio
        self.max_speed = max_speed
        self.horizontal_target_ratio = horizontal_target_ratio
        self._rng = rng if rng is not None else random.Random()
        self._latest_tracking_state: Optional[FaceTrackingState] = None
        self._target_id: Optional[int] = None
        self._target_selected_at = 0.0
        self._target_lost_at: Optional[float] = None
        self._manual_rc: Optional[Tuple[int, int, int, int]] = None
        self._manual_control_until = 0.0

    @property
    def analyzer(self) -> Optional[FaceTrackingAnalyzer]:
        return self._analyzer

    @property
    def latest_tracking_state(self) -> Optional[FaceTrackingState]:
        return self._latest_tracking_state

    @property
    def target_id(self) -> Optional[int]:
        return self._target_id

    def reset(self) -> None:
        self._latest_tracking_state = None
        self._target_id = None
        self._target_lost_at = None
        self._manual_rc = None
        self._manual_control_until = 0.0

    def update(
        self,
        frame: Any,
        captured_at: Optional[float] = None,
        now: Optional[float] = None,
    ) -> FaceTrackingState:
        # This method is the reusable boundary between a Show and face-follow
        # flight behavior.  The caller supplies frames; the controller owns
        # analysis, target selection, and RC command generation.
        if self._analyzer is None:
            self._analyzer = FaceTrackingAnalyzer()
        current_time = time.monotonic() if now is None else now
        state = self._analyzer.analyze(
            frame,
            captured_at=captured_at,
            now=current_time,
        )
        self._latest_tracking_state = state
        detection = self._select_target(state, current_time)
        self._send_current_command(detection, state, current_time)
        return state

    def _select_target(self, state: FaceTrackingState, now: float) -> Optional[FaceDetection]:
        candidates = self._numbered_candidates(state)
        by_id = {face.track_id: face for face in candidates}

        if self._target_id in by_id:
            if now - self._target_selected_at >= self.target_switch_interval and len(candidates) > 1:
                alternatives = [face for face in candidates if face.track_id != self._target_id]
                selected = self._rng.choice(alternatives)
                self._target_id = selected.track_id
                self._target_selected_at = now
            self._target_lost_at = None
            return by_id.get(self._target_id)

        if self._target_id is not None:
            if self._target_lost_at is None:
                self._target_lost_at = now
            if now - self._target_lost_at < self.target_lost_grace:
                return None

        if not candidates:
            self._target_id = None
            self._target_lost_at = None
            return None

        selected = self._rng.choice(candidates)
        self._target_id = selected.track_id
        self._target_selected_at = now
        self._target_lost_at = None
        return selected

    @staticmethod
    def _numbered_candidates(state: FaceTrackingState) -> List[FaceDetection]:
        return sorted(state.detections, key=lambda face: face.area, reverse=True)[:3]

    def select_target_by_number(self, number: int) -> None:
        state = self._latest_tracking_state
        if state is None:
            return
        candidates = self._numbered_candidates(state)
        if number > len(candidates):
            return
        selected = candidates[number - 1]
        self._target_id = selected.track_id
        self._target_selected_at = time.monotonic()
        self._target_lost_at = None

    def set_manual_control(self, up_down: int = 0, yaw: int = 0) -> None:
        self._manual_rc = (0, 0, up_down, yaw)
        self._manual_control_until = time.monotonic() + self.MANUAL_CONTROL_TIMEOUT

    def _send_current_command(
        self,
        detection: Optional[FaceDetection],
        state: FaceTrackingState,
        now: float,
    ) -> None:
        if self._manual_rc is not None and now < self._manual_control_until:
            self.drone.send_rc_control(*self._manual_rc)
            return
        self._manual_rc = None
        if detection is None:
            self.send_stop()
        else:
            self._send_tracking_command(detection, state)

    def _send_tracking_command(self, detection: FaceDetection, state: FaceTrackingState) -> None:
        center_x, center_y = detection.center
        horizontal_target_x = state.frame_width * self.horizontal_target_ratio
        error_x = (center_x - horizontal_target_x) / (state.frame_width / 2)
        vertical_target_y = state.frame_height * self.vertical_target_ratio
        error_y = (center_y - vertical_target_y) / (state.frame_height / 2)
        yaw = self._control_value(error_x, self.yaw_gain)
        up_down = -self._control_value(error_y, self.gain)
        # Face following currently controls altitude and yaw only.  Horizontal
        # translation and forward/backward movement are deliberately stopped.
        self.drone.send_rc_control(0, 0, up_down, yaw)

    def _control_value(self, error: float, gain: float) -> int:
        if abs(error) <= self.deadband:
            return 0
        value = int(error * gain)
        return max(-self.max_speed, min(self.max_speed, value))

    def send_stop(self) -> None:
        self.drone.send_rc_control(0, 0, 0, 0)

    @classmethod
    def validate_render_mode(cls, mode: str) -> None:
        if mode not in cls.RENDER_MODES:
            supported = ", ".join(sorted(cls.RENDER_MODES))
            raise ValueError(
                f"Unsupported face-follow render mode: {mode!r}; "
                f"expected one of {supported}"
            )

    def render_frame(self, frame: Any, mode: str = "annotated", cv2_module=None) -> Any:
        """Render the camera frame or a face-recognition layer.

        ``annotated`` preserves the existing output.  The ``*_only`` modes
        use a black background because OpenCV windows cannot display a
        transparent layer independently.
        """
        self.validate_render_mode(mode)
        if mode == "annotated":
            return self.annotate_frame(frame, cv2_module=cv2_module)

        cv2_impl = cv2 if cv2_module is None else cv2_module
        if cv2_impl is None:
            raise RuntimeError("OpenCV is required for face tracking annotations")

        state = self._latest_tracking_state
        if mode in {"overlay_only", "white_boxes_only"}:
            rendered = frame.copy()
            rendered[...] = 0
        else:
            rendered = frame.copy()

        if state is None:
            return rendered

        if mode in {"white_boxes", "white_boxes_only"}:
            for detection in state.detections:
                cv2_impl.rectangle(
                    rendered,
                    (detection.x, detection.y),
                    (detection.x + detection.width, detection.y + detection.height),
                    (255, 255, 255),
                    -1,
                )
            return rendered

        # Draw the existing annotation layer on a black frame, without the
        # original camera pixels.
        return self.annotate_frame(rendered, cv2_module=cv2_impl)

    def annotate_frame(self, frame: Any, cv2_module=None) -> Any:
        cv2_impl = cv2 if cv2_module is None else cv2_module
        if cv2_impl is None:
            raise RuntimeError("OpenCV is required for face tracking annotations")

        annotated = frame.copy()
        state = self._latest_tracking_state
        if state is None:
            cv2_impl.putText(annotated, "Waiting for camera frame", (10, 25), cv2_impl.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)
            return annotated

        candidates = self._numbered_candidates(state)
        candidate_numbers = {detection.track_id: index for index, detection in enumerate(candidates, start=1)}
        for detection in state.detections:
            selected = detection.track_id == self._target_id
            color = (0, 255, 0) if selected else (255, 200, 0)
            cv2_impl.rectangle(annotated, (detection.x, detection.y), (detection.x + detection.width, detection.y + detection.height), color, 2)
            number = candidate_numbers.get(detection.track_id)
            prefix = f"{number}: " if number is not None else ""
            label = f"{prefix}Target {detection.track_id}" if selected else f"{prefix}Face {detection.track_id}"
            cv2_impl.putText(annotated, label, (detection.x, max(20, detection.y - 8)), cv2_impl.FONT_HERSHEY_SIMPLEX, 0.6, color, 2)

        cv2_impl.putText(annotated, "Arrows: up/down altitude, left/right yaw", (10, 20), cv2_impl.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)
        target_keys = "Target keys: " + "  ".join(
            f"{index}={self._target_label(detection)}"
            for index, detection in enumerate(candidates, start=1)
        )
        cv2_impl.putText(annotated, target_keys if candidates else "Target keys: no faces", (10, 40), cv2_impl.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1)

        target_x = int(state.frame_width * self.horizontal_target_ratio)
        target_y = int(state.frame_height * self.vertical_target_ratio)
        cv2_impl.line(annotated, (target_x, 0), (target_x, state.frame_height - 1), (255, 255, 0), 1)
        cv2_impl.line(annotated, (0, target_y), (state.frame_width - 1, target_y), (255, 255, 0), 1)
        if not state.detections:
            cv2_impl.putText(annotated, "No face detected", (10, 25), cv2_impl.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)
        return annotated

    def _target_label(self, detection: FaceDetection) -> str:
        prefix = "Target" if detection.track_id == self._target_id else "Face"
        return f"{prefix} {detection.track_id}"
