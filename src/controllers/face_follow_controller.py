from __future__ import annotations

import random
import math
import time
from typing import Any, List, Optional, Tuple

try:
    import cv2
except ImportError:  # pragma: no cover - OpenCV is a project dependency
    cv2 = None

from ..analyzers.face_tracking_analyzer import FaceTrackingAnalyzer
from ..models.face_state import FaceDetection, FaceTrackingState


class FaceFollowFlightController:
    """Showから独立して再利用できる顔追従飛行制御。

    呼び出し側が :meth:`update` にカメラフレームを渡すと、コントローラが
    顔追跡・対象選択・RC指令生成を行う。描画とShowのライフサイクル管理は
    呼び出し側が担当する。
    """

    MANUAL_CONTROL_TIMEOUT = 0.35
    RENDER_MODES = frozenset(
        {
            "annotated",
            "overlay_only",
            "white_boxes",
            "white_boxes_only",
            "white_boxes_and_overlay",
        }
    )

    def __init__(
        self,
        drone,
        analyzer: Optional[FaceTrackingAnalyzer] = None,
        target_switch_interval: float = 15.0,
        target_lost_grace: float = 1.0,
        face_confirm_duration: float = 0.5,
        search_start_delay: float = 2.0,
        search_yaw_speed: int = 20,
        search_vertical_speed: int = 20,
        search_yaw_interval: float = 2.0,
        search_vertical_interval: float = 3.0,
        search_min_height: int = 80,
        search_max_height: int = 150,
        target_switch_pause: float = 0.0,
        target_switch_search_duration: float = 0.0,
        target_lost_search_duration: float = 0.0,
        target_switch_interval_range: Optional[Tuple[float, float]] = None,
        target_switch_pause_range: Optional[Tuple[float, float]] = None,
        target_switch_search_duration_range: Optional[Tuple[float, float]] = None,
        search_yaw_speed_range: Optional[Tuple[int, int]] = None,
        search_vertical_speed_range: Optional[Tuple[int, int]] = None,
        search_yaw_interval_range: Optional[Tuple[float, float]] = None,
        search_vertical_interval_range: Optional[Tuple[float, float]] = None,
        search_direction_pause: float = 0.0,
        search_direction_pause_range: Optional[Tuple[float, float]] = None,
        deadband: float = 0.08,
        min_control_speed: int = 0,
        gain: float = 50.0,
        yaw_gain: float = 30.0,
        vertical_target_ratio: float = 0.3,
        max_speed: int = 100,
        rng: Optional[random.Random] = None,
        horizontal_target_ratio: float = 0.5,
    ) -> None:
        """顔追従飛行コントローラを生成する。

        Args:
            drone: ``send_rc_control``と``state.height_tof``を提供する
                DroneController。飛行命令はこのオブジェクト経由で送る。
            analyzer: カメラフレームから顔を検出する解析器。省略時は
                最初の``update``で``FaceTrackingAnalyzer``を生成する。
            target_switch_interval: 複数人を検出しているとき、現在の対象を
                別の対象へ自動切替する間隔（秒）。
            target_lost_grace: 選択中の顔を見失ったあと、別の対象へ切り替える
                まで停止して待つ猶予時間（秒）。
            face_confirm_duration: 顔を連続検出して追従を開始するまでの確認時間
                （秒）。一瞬だけ映った誤検出では探索を終了しない。
            search_start_delay: 顔を一人も検出できない状態から探索飛行へ
                切り替えるまでの時間（秒）。
            search_yaw_speed: 探索中の左右旋回速度。TelloのRC値で、符号は
                内部で交互に切り替えるため絶対値を使う。
            search_vertical_speed: 探索中の上下速度。ToFの上下限で安全側に
                クランプされる。
            search_yaw_interval: 探索中に旋回方向を切り替える間隔（秒）。
            search_vertical_interval: 探索中に上下方向を切り替える間隔（秒）。
            search_min_height: 探索飛行で許可する床面からのToF距離の下限（cm）。
            search_max_height: 探索飛行で許可する床面からのToF距離の上限（cm）。
            deadband: 顔の画面中心からの正規化誤差に対する不感帯。これ未満の
                誤差では対応するRC値を0にする。
            min_control_speed: 不感帯を超えた誤差に対して最低限出すRC速度。
                比例計算値が小さくなっても、正中へ詰めるための速度を維持する。
            gain: 顔の上下位置の誤差を上下RC速度へ変換する比例ゲイン。
            yaw_gain: 顔の左右位置の誤差を旋回RC速度へ変換する比例ゲイン。
            vertical_target_ratio: 顔を追従する画面内の目標Y位置。画面高に
                対する0から1までの比率。
            max_speed: 顔追従時の上下・旋回RC速度の絶対上限。
            rng: 対象者のランダム選択に使う乱数生成器。テストでは固定seedの
                生成器を渡すことで選択結果を再現できる。
            horizontal_target_ratio: 顔を追従する画面内の目標X位置。画面幅に
                対する0から1までの比率。

        ``search_min_height``と``search_max_height``は絶対高度ではなく、
        Telloの赤外線ToFセンサが返す床面からの距離を表す。
        """
        if target_switch_interval <= 0:
            raise ValueError("target_switch_interval must be positive")
        if (
            target_lost_grace < 0
            or face_confirm_duration < 0
            or search_start_delay < 0
            or search_yaw_interval <= 0
            or search_vertical_interval <= 0
            or search_min_height < 0
            or search_max_height <= search_min_height
            or target_switch_pause < 0
            or target_switch_search_duration < 0
            or target_lost_search_duration < 0
            or search_direction_pause < 0
            or deadband < 0
            or not 0 <= min_control_speed <= 100
            or gain < 0
            or yaw_gain < 0
            or not 0 < vertical_target_ratio < 1
            or not 0 < horizontal_target_ratio < 1
            or not 1 <= max_speed <= 100
            or not 0 <= abs(search_yaw_speed) <= 100
            or not 0 <= abs(search_vertical_speed) <= 100
        ):
            raise ValueError("Invalid face-follow control settings")
        if min_control_speed > max_speed:
            raise ValueError("min_control_speed must not exceed max_speed")

        self._validate_range(target_switch_interval_range, "target_switch_interval_range")
        self._validate_range(target_switch_pause_range, "target_switch_pause_range")
        self._validate_range(
            target_switch_search_duration_range,
            "target_switch_search_duration_range",
        )
        self._validate_range(search_yaw_speed_range, "search_yaw_speed_range")
        self._validate_range(
            search_vertical_speed_range,
            "search_vertical_speed_range",
        )
        self._validate_range(search_yaw_interval_range, "search_yaw_interval_range")
        self._validate_range(
            search_vertical_interval_range,
            "search_vertical_interval_range",
        )
        self._validate_range(
            search_direction_pause_range,
            "search_direction_pause_range",
        )

        self.drone = drone
        self._analyzer = analyzer
        self.target_switch_interval = target_switch_interval
        self.target_lost_grace = target_lost_grace
        self.face_confirm_duration = face_confirm_duration
        self.search_start_delay = search_start_delay
        self.search_yaw_speed = int(search_yaw_speed)
        self.search_vertical_speed = int(search_vertical_speed)
        self.search_yaw_interval = search_yaw_interval
        self.search_vertical_interval = search_vertical_interval
        self.search_min_height = search_min_height
        self.search_max_height = search_max_height
        self.target_switch_pause = target_switch_pause
        self.target_switch_search_duration = target_switch_search_duration
        self.target_lost_search_duration = target_lost_search_duration
        self.target_switch_interval_range = target_switch_interval_range or (
            target_switch_interval,
            target_switch_interval,
        )
        self.target_switch_pause_range = target_switch_pause_range or (
            target_switch_pause,
            target_switch_pause,
        )
        self.target_switch_search_duration_range = (
            target_switch_search_duration_range
            or (target_switch_search_duration, target_switch_search_duration)
        )
        self.search_yaw_speed_range = search_yaw_speed_range or (
            self.search_yaw_speed,
            self.search_yaw_speed,
        )
        self.search_vertical_speed_range = search_vertical_speed_range or (
            self.search_vertical_speed,
            self.search_vertical_speed,
        )
        self.search_yaw_interval_range = search_yaw_interval_range or (
            search_yaw_interval,
            search_yaw_interval,
        )
        self.search_vertical_interval_range = search_vertical_interval_range or (
            search_vertical_interval,
            search_vertical_interval,
        )
        self.search_direction_pause = search_direction_pause
        self.search_direction_pause_range = search_direction_pause_range or (
            search_direction_pause,
            search_direction_pause,
        )
        self.deadband = deadband
        self.min_control_speed = int(min_control_speed)
        self.gain = gain
        self.yaw_gain = yaw_gain
        self.vertical_target_ratio = vertical_target_ratio
        self.max_speed = max_speed
        self.horizontal_target_ratio = horizontal_target_ratio
        self._rng = rng if rng is not None else random.Random()
        self._latest_tracking_state: Optional[FaceTrackingState] = None
        self._target_id: Optional[int] = None
        self._blocked_target_id: Optional[int] = None
        self._target_selected_at = 0.0
        self._target_switch_interval_current = target_switch_interval
        self._target_lost_at: Optional[float] = None
        self._no_face_since: Optional[float] = None
        self._face_seen_since: Optional[float] = None
        self._search_started_at: Optional[float] = None
        self._target_switch_started_at: Optional[float] = None
        self._target_switch_from_id: Optional[int] = None
        self._target_switch_pause_current = target_switch_pause
        self._target_switch_search_duration_current = target_switch_search_duration
        self._target_lost_search_started_at: Optional[float] = None
        self._search_yaw_speed_current = self.search_yaw_speed
        self._search_vertical_speed_current = self.search_vertical_speed
        self._search_yaw_interval_current = self.search_yaw_interval
        self._search_vertical_interval_current = self.search_vertical_interval
        self._search_direction_pause_current = search_direction_pause
        self._search_direction_pause_until: Optional[float] = None
        self._search_pending_yaw_flip = False
        self._search_pending_vertical_flip = False
        self._search_yaw_direction = 1
        self._search_vertical_direction = 1
        self._search_next_yaw_switch_at: Optional[float] = None
        self._search_next_vertical_switch_at: Optional[float] = None
        self._manual_rc: Optional[Tuple[int, int, int, int]] = None
        self._manual_control_until = 0.0

    @staticmethod
    def _validate_range(value, name: str) -> None:
        """Execute _validate_range.

        Args:
            value: Value passed to _validate_range.
            name: Value passed to _validate_range.

        Returns:
            Result returned by _validate_range.
        """
        if value is None:
            return
        if len(value) != 2 or value[0] < 0 or value[1] < value[0]:
            raise ValueError(f"Invalid {name}")

    def _sample_range(self, value: Tuple[float, float], integer: bool = False):
        """Execute _sample_range.

        Args:
            value: Value passed to _sample_range.
            integer: Value passed to _sample_range.

        Returns:
            Result returned by _sample_range.
        """
        if value[0] == value[1]:
            return int(value[0]) if integer else value[0]
        sampled = self._rng.uniform(value[0], value[1])
        return int(round(sampled)) if integer else sampled

    def _sample_search_motion(self) -> None:
        """Execute _sample_search_motion.

        Returns:
            Result returned by _sample_search_motion.
        """
        self._search_yaw_speed_current = self._sample_range(
            self.search_yaw_speed_range,
            integer=True,
        )
        self._search_vertical_speed_current = self._sample_range(
            self.search_vertical_speed_range,
            integer=True,
        )
        self._search_yaw_interval_current = self._sample_range(
            self.search_yaw_interval_range,
        )
        self._search_vertical_interval_current = self._sample_range(
            self.search_vertical_interval_range,
        )
        self._search_direction_pause_current = self._sample_range(
            self.search_direction_pause_range,
        )
        self._search_direction_pause_until = None
        self._search_pending_yaw_flip = False
        self._search_pending_vertical_flip = False
        self._search_yaw_direction = 1
        self._search_vertical_direction = 1
        self._search_next_yaw_switch_at = (
            self._search_started_at + self._search_yaw_interval_current
        )
        self._search_next_vertical_switch_at = (
            self._search_started_at + self._search_vertical_interval_current
        )

    @property
    def analyzer(self) -> Optional[FaceTrackingAnalyzer]:
        """Execute analyzer.

        Returns:
            Result returned by analyzer.
        """
        return self._analyzer

    @property
    def latest_tracking_state(self) -> Optional[FaceTrackingState]:
        """Execute latest_tracking_state.

        Returns:
            Result returned by latest_tracking_state.
        """
        return self._latest_tracking_state

    @property
    def target_id(self) -> Optional[int]:
        """Execute target_id.

        Returns:
            Result returned by target_id.
        """
        return self._target_id

    def reset(self) -> None:
        """Execute reset.

        Returns:
            Result returned by reset.
        """
        self._latest_tracking_state = None
        self._target_id = None
        self._blocked_target_id = None
        self._target_lost_at = None
        self._no_face_since = None
        self._face_seen_since = None
        self._search_started_at = None
        self._target_switch_started_at = None
        self._target_switch_from_id = None
        self._target_switch_interval_current = self.target_switch_interval
        self._target_lost_search_started_at = None
        self._search_started_at = None
        self._search_direction_pause_until = None
        self._search_pending_yaw_flip = False
        self._search_pending_vertical_flip = False
        self._search_next_yaw_switch_at = None
        self._search_next_vertical_switch_at = None
        self._manual_rc = None
        self._manual_control_until = 0.0

    def update(
        self,
        frame: Any,
        captured_at: Optional[float] = None,
        now: Optional[float] = None,
        send_control: bool = True,
    ) -> FaceTrackingState:
        # Showと顔追従飛行を分離する再利用境界。
        # フレームは呼び出し側から受け取り、解析・対象選択・RC指令生成は
        # コントローラが担当する。
        """Execute update.

        Args:
            frame: Value passed to update.
            captured_at: Value passed to update.
            now: Value passed to update.
            send_control: Whether to send the calculated RC command. Set to
                False when another flight action owns the drone movement while
                the latest face-tracking state still needs to be refreshed.

        Returns:
            Result returned by update.
        """
        if self._analyzer is None:
            self._analyzer = FaceTrackingAnalyzer()
        current_time = time.monotonic() if now is None else now
        state = self._analyzer.analyze(
            frame,
            captured_at=captured_at,
            now=current_time,
        )
        self._latest_tracking_state = state
        faces_confirmed = self._update_face_confirmation(state, current_time)
        if faces_confirmed:
            detection = self._select_target(state, current_time)
        else:
            # 単発の顔検出は誤認識の可能性があるため、対象選択に使わない。
            detection = None
            if self._target_id is not None and not state.detections:
                if self._target_lost_at is None:
                    self._target_lost_at = current_time
                if current_time - self._target_lost_at >= self.target_lost_grace:
                    if self.target_lost_search_duration > 0:
                        if self._target_lost_search_started_at is None:
                            self._target_lost_search_started_at = current_time
                            self._target_id = None
                    else:
                        self._target_id = None
                        self._target_lost_at = None

        if detection is not None:
            self._no_face_since = None
            self._search_started_at = None
        elif self._no_face_since is None:
            self._no_face_since = current_time
        if send_control:
            self._send_current_command(detection, state, current_time)
        return state

    def _update_face_confirmation(
        self,
        state: FaceTrackingState,
        now: float,
    ) -> bool:
        """顔が一定時間継続して検出されたかを判定する。"""
        if not state.detections:
            self._face_seen_since = None
            return False
        if self._face_seen_since is None:
            self._face_seen_since = now
        return now - self._face_seen_since >= self.face_confirm_duration

    def _select_target(self, state: FaceTrackingState, now: float) -> Optional[FaceDetection]:
        """Execute _select_target.

        Args:
            state: Value passed to _select_target.
            now: Value passed to _select_target.

        Returns:
            Result returned by _select_target.
        """
        candidates = self._numbered_candidates(state)
        by_id = {face.track_id: face for face in candidates}

        if self._target_lost_search_started_at is not None:
            if (
                now - self._target_lost_search_started_at
                < self.target_lost_search_duration
            ):
                return None
            self._target_lost_search_started_at = None

        if self._target_switch_started_at is not None:
            elapsed = now - self._target_switch_started_at
            switch_duration = (
                self._target_switch_pause_current
                + self._target_switch_search_duration_current
            )
            if elapsed < switch_duration:
                return None
            previous_id = self._target_switch_from_id
            self._target_switch_started_at = None
            self._target_switch_from_id = None
            alternatives = [
                face for face in candidates if face.track_id != previous_id
            ]
            if not alternatives:
                self._blocked_target_id = previous_id
                self._target_id = None
                self._target_lost_at = now
                return None
            selected = self._rng.choice(alternatives)
            self._target_id = selected.track_id
            self._target_selected_at = now
            self._target_switch_interval_current = self._sample_range(
                self.target_switch_interval_range,
            )
            self._target_lost_at = None
            return selected

        # 対象を一定時間追従した後、代替対象がなければ同じ顔を永続的に
        # 追い続けず、探索へ戻す。対象が画面から消えれば再び選択を許可する。
        if (
            self._blocked_target_id is not None
            and self._blocked_target_id not in by_id
        ):
            self._blocked_target_id = None
        if self._blocked_target_id is not None:
            candidates = [
                face
                for face in candidates
                if face.track_id != self._blocked_target_id
            ]
            by_id = {face.track_id: face for face in candidates}

        if self._target_id in by_id:
            if now - self._target_selected_at >= self._target_switch_interval_current:
                alternatives = [
                    face for face in candidates if face.track_id != self._target_id
                ]
                if alternatives and (
                    self.target_switch_pause_range[1] > 0
                    or self.target_switch_search_duration_range[1] > 0
                ):
                    self._target_switch_started_at = now
                    self._target_switch_from_id = self._target_id
                    self._target_switch_pause_current = self._sample_range(
                        self.target_switch_pause_range,
                    )
                    self._target_switch_search_duration_current = self._sample_range(
                        self.target_switch_search_duration_range,
                    )
                    self._target_id = None
                    self._target_lost_at = None
                    return None
                if alternatives:
                    selected = self._rng.choice(alternatives)
                    self._target_id = selected.track_id
                    self._target_selected_at = now
                    self._target_switch_interval_current = self._sample_range(
                        self.target_switch_interval_range,
                    )
                else:
                    self._blocked_target_id = self._target_id
                    self._target_id = None
                    self._target_lost_at = now
                    return None
            self._target_lost_at = None
            return by_id.get(self._target_id)

        if self._target_id is not None:
            if self._target_lost_at is None:
                self._target_lost_at = now
            if now - self._target_lost_at < self.target_lost_grace:
                return None
            if self.target_lost_search_duration > 0:
                if self._target_lost_search_started_at is None:
                    self._target_lost_search_started_at = now
                    self._target_id = None
                if (
                    now - self._target_lost_search_started_at
                    < self.target_lost_search_duration
                ):
                    return None
                self._target_lost_search_started_at = None

        if not candidates:
            self._target_id = None
            self._target_lost_at = None
            return None

        selected = self._rng.choice(candidates)
        self._target_id = selected.track_id
        self._target_selected_at = now
        self._target_switch_interval_current = self._sample_range(
            self.target_switch_interval_range,
        )
        self._target_lost_at = None
        self._target_lost_search_started_at = None
        return selected

    @staticmethod
    def _numbered_candidates(state: FaceTrackingState) -> List[FaceDetection]:
        """Execute _numbered_candidates.

        Args:
            state: Value passed to _numbered_candidates.

        Returns:
            Result returned by _numbered_candidates.
        """
        return sorted(state.detections, key=lambda face: face.area, reverse=True)[:3]

    def select_target_by_number(self, number: int) -> None:
        """Execute select_target_by_number.

        Args:
            number: Value passed to select_target_by_number.

        Returns:
            Result returned by select_target_by_number.
        """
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
        """Execute set_manual_control.

        Args:
            up_down: Value passed to set_manual_control.
            yaw: Value passed to set_manual_control.

        Returns:
            Result returned by set_manual_control.
        """
        self._manual_rc = (0, 0, up_down, yaw)
        self._manual_control_until = time.monotonic() + self.MANUAL_CONTROL_TIMEOUT

    def _send_current_command(
        self,
        detection: Optional[FaceDetection],
        state: FaceTrackingState,
        now: float,
    ) -> None:
        """Execute _send_current_command.

        Args:
            detection: Value passed to _send_current_command.
            state: Value passed to _send_current_command.
            now: Value passed to _send_current_command.

        Returns:
            Result returned by _send_current_command.
        """
        if self._manual_rc is not None and now < self._manual_control_until:
            self.drone.send_rc_control(*self._manual_rc)
            return
        self._manual_rc = None
        if self._target_switch_started_at is not None:
            elapsed = now - self._target_switch_started_at
            if elapsed < self._target_switch_pause_current:
                self.send_stop()
            else:
                self._send_search_command(now)
            return
        if self._target_lost_search_started_at is not None:
            self._send_search_command(now)
            return
        if detection is None:
            if self._should_search(now):
                self._send_search_command(now)
            else:
                self.send_stop()
        else:
            self._send_tracking_command(detection, state)

    def _should_search(self, now: float) -> bool:
        """顔が見えない状態が続いたときに探索へ移るか判定する。"""
        return (
            self._no_face_since is not None
            and now - self._no_face_since >= self.search_start_delay
        )

    def _send_search_command(self, now: float) -> None:
        """高度を上下させながら左右を旋回する探索指令を送る。"""
        if self._search_started_at is None:
            self._search_started_at = now
            self._sample_search_motion()

        if self._search_direction_pause_until is not None:
            if now < self._search_direction_pause_until:
                # 停止中にもう一方の軸の反転時刻が来ても、別の停止を作らず
                # 現在の停止区間へまとめる。
                if (
                    self._search_next_yaw_switch_at is not None
                    and now >= self._search_next_yaw_switch_at
                ):
                    self._search_pending_yaw_flip = True
                    self._search_next_yaw_switch_at = (
                        self._search_direction_pause_until
                        + self._search_yaw_interval_current
                    )
                if (
                    self._search_next_vertical_switch_at is not None
                    and now >= self._search_next_vertical_switch_at
                ):
                    self._search_pending_vertical_flip = True
                    self._search_next_vertical_switch_at = (
                        self._search_direction_pause_until
                        + self._search_vertical_interval_current
                    )
                self.send_stop()
                return
            if self._search_pending_yaw_flip:
                self._search_yaw_direction *= -1
            if self._search_pending_vertical_flip:
                self._search_vertical_direction *= -1
            self._search_pending_yaw_flip = False
            self._search_pending_vertical_flip = False
            self._search_direction_pause_until = None

        due_yaw = (
            self._search_next_yaw_switch_at is not None
            and now >= self._search_next_yaw_switch_at
        )
        due_vertical = (
            self._search_next_vertical_switch_at is not None
            and now >= self._search_next_vertical_switch_at
        )
        if self._search_direction_pause_current <= 0 and (due_yaw or due_vertical):
            if due_yaw:
                yaw_flips = 0
                while now >= self._search_next_yaw_switch_at:
                    self._search_next_yaw_switch_at += self._search_yaw_interval_current
                    yaw_flips += 1
                if yaw_flips % 2:
                    self._search_yaw_direction *= -1
            if due_vertical:
                vertical_flips = 0
                while now >= self._search_next_vertical_switch_at:
                    self._search_next_vertical_switch_at += (
                        self._search_vertical_interval_current
                    )
                    vertical_flips += 1
                if vertical_flips % 2:
                    self._search_vertical_direction *= -1
            due_yaw = False
            due_vertical = False
        if due_yaw or due_vertical:
            if due_yaw:
                self._search_pending_yaw_flip = True
                if self._search_direction_pause_current > 0:
                    self._search_next_yaw_switch_at = (
                        now
                        + self._search_direction_pause_current
                        + self._search_yaw_interval_current
                    )
                else:
                    self._search_next_yaw_switch_at += self._search_yaw_interval_current
            if due_vertical:
                self._search_pending_vertical_flip = True
                if self._search_direction_pause_current > 0:
                    self._search_next_vertical_switch_at = (
                        now
                        + self._search_direction_pause_current
                        + self._search_vertical_interval_current
                    )
                else:
                    self._search_next_vertical_switch_at += (
                        self._search_vertical_interval_current
                    )
            if self._search_direction_pause_current > 0:
                self._search_direction_pause_until = (
                    now + self._search_direction_pause_current
                )
                self.send_stop()
                return
            if self._search_pending_yaw_flip:
                self._search_yaw_direction *= -1
                self._search_pending_yaw_flip = False
            if self._search_pending_vertical_flip:
                self._search_vertical_direction *= -1
                self._search_pending_vertical_flip = False

        yaw = self._search_yaw_speed_current * self._search_yaw_direction
        up_down = self._search_vertical_speed_current * self._search_vertical_direction
        absolute_height = self._absolute_height()
        if absolute_height is None:
            # 高度センサが読めないときは、安全のため上下だけ停止する。
            up_down = 0
        elif absolute_height < self.search_min_height:
            up_down = abs(self._search_vertical_speed_current)
        elif absolute_height > self.search_max_height:
            up_down = -abs(self._search_vertical_speed_current)
        elif absolute_height <= self.search_min_height and up_down < 0:
            up_down = 0
        elif absolute_height >= self.search_max_height and up_down > 0:
            up_down = 0
        self.drone.send_rc_control(0, 0, up_down, yaw)

    def _absolute_height(self) -> Optional[int]:
        """ToFセンサから取得した現在の絶対高度(cm)を返す。"""
        state = getattr(self.drone, "state", None)
        height = getattr(state, "height_tof", None)
        if height is None or height < 0:
            return None
        return int(height)

    def _send_tracking_command(self, detection: FaceDetection, state: FaceTrackingState) -> None:
        """Execute _send_tracking_command.

        Args:
            detection: Value passed to _send_tracking_command.
            state: Value passed to _send_tracking_command.

        Returns:
            Result returned by _send_tracking_command.
        """
        center_x, center_y = detection.center
        horizontal_target_x = state.frame_width * self.horizontal_target_ratio
        error_x = (center_x - horizontal_target_x) / (state.frame_width / 2)
        vertical_target_y = state.frame_height * self.vertical_target_ratio
        error_y = (center_y - vertical_target_y) / (state.frame_height / 2)
        yaw = self._control_value(error_x, self.yaw_gain)
        up_down = -self._control_value(error_y, self.gain)
        # 現在の顔追従は高度と旋回だけを制御する。
        # 左右移動と前後移動は意図的に停止しておく。
        self.drone.send_rc_control(0, 0, up_down, yaw)

    def _control_value(self, error: float, gain: float) -> int:
        """Execute _control_value.

        Args:
            error: Value passed to _control_value.
            gain: Value passed to _control_value.

        Returns:
            Result returned by _control_value.
        """
        if abs(error) <= self.deadband:
            return 0
        value = int(error * gain)
        if value == 0:
            value = 1 if error > 0 else -1
        if abs(value) < self.min_control_speed:
            value = self.min_control_speed if value > 0 else -self.min_control_speed
        return max(-self.max_speed, min(self.max_speed, value))

    def send_stop(self) -> None:
        """Execute send_stop.

        Returns:
            Result returned by send_stop.
        """
        self.drone.send_rc_control(0, 0, 0, 0)

    @classmethod
    def validate_render_mode(cls, mode: str) -> None:
        """Validate a face-follow render mode.

        Args:
            mode: One of `annotated`, `overlay_only`, `white_boxes`,
                `white_boxes_only`, or `white_boxes_and_overlay`.

        Returns:
            None.

        Raises:
            ValueError: If the render mode is unsupported.
        """
        """Execute validate_render_mode.

        Args:
            mode: Value passed to validate_render_mode.

        Returns:
            Result returned by validate_render_mode.
        """
        if mode not in cls.RENDER_MODES:
            supported = ", ".join(sorted(cls.RENDER_MODES))
            raise ValueError(
                f"Unsupported face-follow render mode: {mode!r}; "
                f"expected one of {supported}"
            )

    def render_frame(self, frame: Any, mode: str = "annotated", cv2_module=None) -> Any:
        """Render face-tracking information onto a camera frame.

        Args:
            frame: Input RGB camera frame.
            mode: `annotated` adds face boxes and HUD to the source frame;
                `overlay_only` uses a black background with HUD only;
                `white_boxes` adds white boxes to the source frame;
                `white_boxes_only` uses a black background with white boxes;
                `white_boxes_and_overlay` adds white boxes, HUD, and radar scan.
            cv2_module: OpenCV-compatible module, or the default cv2 when omitted.

        Returns:
            Rendered RGB frame.

        Raises:
            ValueError: If `mode` is unsupported.
            RuntimeError: If OpenCV is unavailable.
        """
        """カメラ映像または顔認識レイヤーを描画する。

        ``annotated`` は既存の出力を維持する。``*_only`` は、OpenCVの
        ウィンドウで透明レイヤーを単独表示できないため黒背景を使う。
        """
        self.validate_render_mode(mode)
        if mode == "annotated":
            return self.annotate_frame(frame, cv2_module=cv2_module)

        cv2_impl = cv2 if cv2_module is None else cv2_module
        if cv2_impl is None:
            raise RuntimeError("OpenCV is required for face tracking annotations")

        if mode == "white_boxes_only":
            return self._render_white_boxes_only(frame, cv2_impl)

        state = self._latest_tracking_state
        overlay_modes = {
            "overlay_only",
            "white_boxes_only",
            "white_boxes_and_overlay",
        }
        if mode in overlay_modes:
            rendered = frame.copy()
            rendered[...] = 0
        else:
            rendered = frame.copy()

        if state is None:
            return rendered

        white_box_modes = {
            "white_boxes",
            "white_boxes_only",
            "white_boxes_and_overlay",
        }
        if mode in white_box_modes:
            for detection in state.detections:
                cv2_impl.rectangle(
                    rendered,
                    (detection.x, detection.y),
                    (detection.x + detection.width, detection.y + detection.height),
                    (255, 255, 255),
                    -1,
                )
            if mode == "white_boxes_and_overlay":
                rendered = self.annotate_frame(rendered, cv2_module=cv2_impl)
                height, width = rendered.shape[:2]
                scan_y = int((time.monotonic() * 90) % max(1, height))
                pulse = 2 + int((math.sin(time.monotonic() * 5) + 1) * 2)
                cv2_impl.line(
                    rendered,
                    (0, scan_y),
                    (width - 1, scan_y),
                    (255, 255, 0),
                    1,
                )
                cv2_impl.putText(
                    rendered,
                    "RADAR SCAN // TARGET LOCK",
                    (10, max(20, height - 20)),
                    cv2_impl.FONT_HERSHEY_SIMPLEX,
                    0.5,
                    (255, 255, 0),
                    1,
                )
                if state.detections:
                    for detection in state.detections:
                        cv2_impl.rectangle(
                            rendered,
                            (detection.x, detection.y),
                            (detection.x + detection.width, detection.y + detection.height),
                            (255, 255, 255),
                            -1,
                        )
                        cv2_impl.rectangle(
                            rendered,
                            (detection.x, detection.y),
                            (detection.x + detection.width, detection.y + detection.height),
                            (255, 255, 255),
                            pulse,
                        )
                return rendered
            return rendered

        # 元のカメラ画素を含めず、黒背景に既存の注釈レイヤーを描画する。
        return self.annotate_frame(rendered, cv2_module=cv2_impl)

    def _render_white_boxes_only(self, frame: Any, cv2_module) -> Any:
        """最新の顔認識結果から白枠だけを毎フレーム再描画する。

        Args:
            frame: 入力カメラフレーム。
            cv2_module: OpenCV互換モジュール。

        Returns:
            黒背景に最新の顔検出枠だけを描画したフレーム。
        """
        rendered = frame.copy()
        rendered[...] = 0
        state = self._latest_tracking_state
        if state is None:
            return rendered

        height, width = rendered.shape[:2]
        for detection in state.detections:
            x1 = max(0, min(width - 1, detection.x))
            y1 = max(0, min(height - 1, detection.y))
            x2 = max(0, min(width - 1, detection.x + detection.width))
            y2 = max(0, min(height - 1, detection.y + detection.height))
            if x2 < x1 or y2 < y1:
                continue
            cv2_module.rectangle(
                rendered,
                (x1, y1),
                (x2, y2),
                (255, 255, 255),
                -1,
            )
        return rendered

    def annotate_frame(self, frame: Any, cv2_module=None) -> Any:
        """Execute annotate_frame.

        Args:
            frame: Value passed to annotate_frame.
            cv2_module: Value passed to annotate_frame.

        Returns:
            Result returned by annotate_frame.
        """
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
        """Execute _target_label.

        Args:
            detection: Value passed to _target_label.

        Returns:
            Result returned by _target_label.
        """
        prefix = "Target" if detection.track_id == self._target_id else "Face"
        return f"{prefix} {detection.track_id}"
