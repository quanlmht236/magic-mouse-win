"""
Multi-Touch Gesture Recognition, Scroll Axis Lock & Inertia Engine (Magic Utilities style).

Features:
- Smooth 2D scrolling (vertical & horizontal) with Natural Scroll option
- Smart Scroll Axis Lock (locks to vertical or horizontal during a swipe to eliminate diagonal drift)
- Exponential-decay scroll momentum / inertia (60 Hz)
- Tap-to-Click (1-finger light tap -> Left Click)
- Left-handed / Right-handed mode
- Middle Click emulation (Center-zone click, 2-finger click, 3-finger tap, 2-finger tap)
- 2-Finger & 3-Finger swipes (Browser nav, Virtual Desktop, Task View, Show Desktop, Volume, Media)
- Smart Zoom (1-finger double tap)
- Per-App Profile overrides (Chrome/Edge, Excel, Figma/Photoshop, VS Code)
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field, asdict
from typing import Dict, List, Optional, Tuple

from protocol import MousePacket, TouchPoint


DEFAULT_APP_PROFILES: Dict[str, dict] = {
    "browser": {
        "label": "Trình duyệt (Chrome / Edge / Firefox)",
        "match": ["chrome", "edge", "firefox", "brave"],
        "enabled": True,
        "scroll_speed": 34,
        "horizontal_scroll": True,
        "swipe_2f_horizontal": "browser_nav",
    },
    "excel": {
        "label": "Bảng tính (Excel / Sheets)",
        "match": ["excel", "sheets", "calc"],
        "enabled": True,
        "scroll_speed": 26,
        "horizontal_scroll": True,
        "swipe_2f_horizontal": "off",
    },
    "design": {
        "label": "Thiết kế (Figma / Photoshop / Illustrator)",
        "match": ["figma", "photoshop", "illustrator", "blender"],
        "enabled": True,
        "scroll_speed": 24,
        "horizontal_scroll": True,
        "swipe_2f_horizontal": "off",
    },
    "code": {
        "label": "Lập trình (VS Code / Cursor / JetBrains)",
        "match": ["visual studio code", "cursor", "pycharm", "intellij"],
        "enabled": True,
        "scroll_speed": 30,
        "horizontal_scroll": True,
        "swipe_2f_horizontal": "browser_nav",
    },
}


@dataclass
class DriverConfig:
    enabled: bool = True
    # Point & Click (Magic Utilities style)
    left_handed: bool = False
    tap_to_click: bool = False
    middle_click_mode: str = "center_click"  # center_click | two_finger_click | three_finger_tap | two_finger_tap | off
    middle_zone_width: int = 350
    smart_zoom_enabled: bool = True
    # Glass Surface Sensitivity & Accidental Touch Protection
    glass_sensitivity: int = 100          # 25..250 (%) Master capacitive glass gain
    glass_deadzone: int = 6               # 0..40 Micro-jitter / resting-finger filter
    hswipe_sensitivity: int = 100         # 25..250 (%) Gesture swipe responsiveness
    suppress_touch_on_move: bool = True   # Prevent accidental scroll while moving cursor fast
    # Scrolling & Physics
    scroll_enabled: bool = True
    natural_scroll: bool = False    # False = keep Windows/BootCamp default; True = invert (macOS Natural)
    horizontal_scroll: bool = True
    scroll_axis_lock: bool = True   # Prevents diagonal jitter while scrolling
    scroll_speed: int = 32          # 4..63
    momentum_enabled: bool = True
    momentum_friction: float = 0.91 # 0.80..0.96
    # Multi-touch & Touch-Scroll gestures (no button press needed!)
    touch_hswipe_gesture: bool = True   # Light left/right touch swipe -> Back/Forward or Virtual Desktop
    invert_hswipe: bool = False         # Flip left/right horizontal touch swipe direction
    alt_touch_gestures: bool = True     # Hold Alt + light touch swipe Up/Down/Left/Right -> 3-finger gestures
    swipe_2f_horizontal: str = "browser_nav"      # browser_nav | virtual_desktop | media_track | alt_tab | off
    swipe_3f_up: str = "task_view"                # task_view | maximize | volume_up | off
    swipe_3f_down: str = "show_desktop"           # show_desktop | minimize | volume_down | off
    swipe_3f_horizontal: str = "virtual_desktop"  # virtual_desktop | browser_nav | media_track | off
    swipe_threshold: int = 220
    bootcamp_right_gestures: bool = True   # Press Right + Swipe (glass or mouse) -> 3-Finger Gestures!
    # Battery & Windows integration
    low_battery_alert: int = 20
    per_app_enabled: bool = True
    config_version: int = 3
    app_profiles: Dict[str, dict] = field(default_factory=lambda: {k: dict(v) for k, v in DEFAULT_APP_PROFILES.items()})

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "DriverConfig":
        valid_keys = cls.__dataclass_fields__.keys()
        filtered = {k: v for k, v in data.items() if k in valid_keys}
        if "app_profiles" in filtered and isinstance(filtered["app_profiles"], dict):
            merged_profiles = {k: dict(v) for k, v in DEFAULT_APP_PROFILES.items()}
            for pk, pv in filtered["app_profiles"].items():
                if isinstance(pv, dict):
                    merged_profiles[pk] = {**merged_profiles.get(pk, {}), **pv}
            filtered["app_profiles"] = merged_profiles
        return cls(**filtered)

    def resolve_for_window(self, window_title: str) -> Tuple["DriverConfig", str]:
        """Return effective config & matched profile ID for the foreground Windows app."""
        if not self.per_app_enabled or not window_title:
            return self, "default"
        lower = window_title.lower()
        for pid, prof in self.app_profiles.items():
            if not prof.get("enabled", True):
                continue
            keywords = prof.get("match", [])
            if any(kw.lower() in lower for kw in keywords):
                merged = self.to_dict()
                for key in ("scroll_speed", "horizontal_scroll", "swipe_2f_horizontal"):
                    if key in prof:
                        merged[key] = prof[key]
                return DriverConfig.from_dict(merged), pid
        return self, "default"


@dataclass
class GestureAction:
    kind: str         # scroll_v | scroll_h | middle_click | left_click | right_click | hotkey
    value: object
    label: str
    source: str = "gesture"


class GestureEngine:
    """Stateful multi-touch interpreter modeled after Magic Utilities for Windows."""

    def __init__(self, config: Optional[DriverConfig] = None) -> None:
        self.config = config or DriverConfig()
        self.active_profile: str = "default"
        self._prev_touches: Dict[int, TouchPoint] = {}
        self._prev_left: bool = False
        self._prev_right: bool = False

        # Scroll & Axis Lock state
        self._vel_x: float = 0.0
        self._vel_y: float = 0.0
        self._momentum_x: float = 0.0
        self._momentum_y: float = 0.0
        self._last_packet_ts: float = time.monotonic()
        self._scroll_accum_x: float = 0.0
        self._scroll_accum_y: float = 0.0
        self._axis_lock: Optional[str] = None  # None | 'v' | 'h'
        self._axis_accum_x: float = 0.0
        self._axis_accum_y: float = 0.0

        # Multi-finger gesture tracking
        self._gesture_start_ts: float = 0.0
        self._gesture_finger_count: int = 0
        self._gesture_max_fingers: int = 0
        self._gesture_origin: Optional[Tuple[float, float]] = None
        self._swipe_dx: float = 0.0
        self._swipe_dy: float = 0.0
        self._gesture_fired: bool = False
        self._gesture_cooldown_until: float = 0.0

        # Smart Zoom double-tap tracking
        self._last_single_tap_ts: float = 0.0
        self._last_single_tap_pos: Tuple[float, float] = (0.0, 0.0)
        self._zoomed_in: bool = False

    def update_config(self, new_config: DriverConfig) -> None:
        self.config = new_config
        if not self.config.momentum_enabled:
            self._momentum_x = 0.0
            self._momentum_y = 0.0

    def process_packet(
        self,
        packet: MousePacket,
        now: Optional[float] = None,
        window_title: str = "",
    ) -> List[GestureAction]:
        ts = now if now is not None else time.monotonic()
        dt = max(0.004, min(0.1, ts - self._last_packet_ts))
        self._last_packet_ts = ts

        eff_cfg, profile_id = self.config.resolve_for_window(window_title)
        self.active_profile = profile_id

        if not eff_cfg.enabled:
            self._prev_touches = {t.id: t for t in packet.touches}
            self._prev_left = packet.left_button
            self._prev_right = packet.right_button
            return []

        actions: List[GestureAction] = []
        touches = packet.touches
        num_fingers = len(touches)

        if num_fingers > 0:
            self._momentum_x = 0.0
            self._momentum_y = 0.0

        # 1. Physical Click -> Middle Click (Center Zone or 2-Finger Click)
        clicked_now = (packet.left_button or packet.right_button) and not (
            self._prev_left or self._prev_right
        )
        if clicked_now:
            if eff_cfg.middle_click_mode == "center_click":
                firm = [t for t in touches if t.size >= 8]
                if len(firm) == 1:
                    w = eff_cfg.middle_zone_width
                    if -w <= firm[0].x <= w:
                        actions.append(
                            GestureAction("middle_click", True, "Middle Click (Nhấn vùng giữa)", "click")
                        )
            elif eff_cfg.middle_click_mode == "two_finger_click" and num_fingers == 2:
                actions.append(
                    GestureAction("middle_click", True, "Middle Click (Nhấn 2 ngón)", "click")
                )

        # 2. Finger transitions (taps, Smart Zoom, momentum launch)
        if num_fingers > 0:
            cx = sum(t.x for t in touches) / num_fingers
            cy = sum(t.y for t in touches) / num_fingers

            if self._gesture_finger_count == 0:
                self._gesture_start_ts = ts
                self._gesture_max_fingers = num_fingers
                self._gesture_origin = (cx, cy)
                self._swipe_dx = 0.0
                self._swipe_dy = 0.0
                self._gesture_fired = False
                self._vel_x = 0.0
                self._vel_y = 0.0
                self._axis_lock = None
                self._axis_accum_x = 0.0
                self._axis_accum_y = 0.0
            elif num_fingers > self._gesture_max_fingers:
                self._gesture_max_fingers = num_fingers
                self._gesture_origin = (cx, cy)
                # Keep _swipe_dx/_swipe_dy if already moving with 2+ fingers so 2->3 transition is seamless
                if self._gesture_finger_count < 2:
                    self._swipe_dx = 0.0
                    self._swipe_dy = 0.0
                self._gesture_fired = False
        elif self._gesture_finger_count > 0:
            elapsed = ts - self._gesture_start_ts
            last_centroid = self._prev_centroid()

            if (
                not self._gesture_fired
                and elapsed < 0.24
                and self._gesture_origin is not None
                and last_centroid is not None
            ):
                dist = math.hypot(
                    last_centroid[0] - self._gesture_origin[0],
                    last_centroid[1] - self._gesture_origin[1],
                )
                if dist < 140:
                    if self._gesture_max_fingers == 3 and eff_cfg.middle_click_mode == "three_finger_tap":
                        actions.append(GestureAction("middle_click", True, "Middle Click (Chạm 3 ngón)", "tap"))
                    elif self._gesture_max_fingers == 2 and eff_cfg.middle_click_mode == "two_finger_tap":
                        actions.append(GestureAction("middle_click", True, "Middle Click (Chạm 2 ngón)", "tap"))
                    elif self._gesture_max_fingers == 1:
                        # Smart Zoom double-tap check
                        if (
                            eff_cfg.smart_zoom_enabled
                            and ts - self._last_single_tap_ts < 0.34
                            and math.hypot(
                                last_centroid[0] - self._last_single_tap_pos[0],
                                last_centroid[1] - self._last_single_tap_pos[1],
                            ) < 260
                        ):
                            self._zoomed_in = not self._zoomed_in
                            hotkey = ["ctrl", "plus"] if self._zoomed_in else ["ctrl", "0"]
                            label = "Smart Zoom In (Ctrl + +)" if self._zoomed_in else "Smart Zoom Reset (Ctrl + 0)"
                            actions.append(GestureAction("hotkey", hotkey, label, "tap"))
                            self._last_single_tap_ts = 0.0
                        else:
                            self._last_single_tap_ts = ts
                            self._last_single_tap_pos = last_centroid
                            if eff_cfg.tap_to_click:
                                # Left or right tap depending on side and left_handed setting
                                is_right_side = last_centroid[0] > 120
                                if eff_cfg.left_handed:
                                    is_right_side = not is_right_side
                                kind = "right_click" if is_right_side else "left_click"
                                label = "Tap to Click (Chuột phải)" if is_right_side else "Tap to Click (Chuột trái)"
                                actions.append(GestureAction(kind, True, label, "tap"))

            # Launch scroll inertia
            if (
                eff_cfg.scroll_enabled
                and eff_cfg.momentum_enabled
                and self._gesture_max_fingers == 1
                and (abs(self._vel_y) > 45 or abs(self._vel_x) > 45)
            ):
                self._momentum_x = max(-1800.0, min(1800.0, self._vel_x))
                self._momentum_y = max(-1800.0, min(1800.0, self._vel_y))

            self._gesture_origin = None
            self._gesture_fired = False
            self._gesture_max_fingers = 0
            self._axis_lock = None

        # 3. Active 1-Finger Smooth Scrolling + Smart Axis Lock
        if (
            num_fingers == 1
            and eff_cfg.scroll_enabled
            and not packet.left_button
            and not packet.right_button
        ):
            t = touches[0]
            prev = self._prev_touches.get(t.id)
            if prev is not None:
                raw_dx = t.x - prev.x
                raw_dy = t.y - prev.y

                if eff_cfg.scroll_axis_lock and self._axis_lock is None:
                    self._axis_accum_x += abs(raw_dx)
                    self._axis_accum_y += abs(raw_dy)
                    if self._axis_accum_y >= 55 or self._axis_accum_x >= 55:
                        if self._axis_accum_y >= self._axis_accum_x * 1.35:
                            self._axis_lock = "v"
                        elif self._axis_accum_x >= self._axis_accum_y * 1.35:
                            self._axis_lock = "h"

                if self._axis_lock == "v":
                    raw_dx = 0
                elif self._axis_lock == "h":
                    raw_dy = 0

                glass_gain = max(0.25, min(3.0, eff_cfg.glass_sensitivity / 100.0))
                if eff_cfg.glass_deadzone > 0 and abs(raw_dx) <= eff_cfg.glass_deadzone and abs(raw_dy) <= eff_cfg.glass_deadzone:
                    raw_dx = 0
                    raw_dy = 0

                speed_factor = (0.25 + (eff_cfg.scroll_speed / 63.0) * 1.45) * 0.24 * glass_gain
                direction = -1.0 if eff_cfg.natural_scroll else 1.0

                delta_y = raw_dy * speed_factor * direction
                delta_x = raw_dx * speed_factor * (-direction if eff_cfg.natural_scroll else direction)

                self._vel_y = self._vel_y * 0.55 + (delta_y / dt) * 0.45
                self._vel_x = self._vel_x * 0.55 + (delta_x / dt) * 0.45

                self._scroll_accum_y += delta_y
                if abs(self._scroll_accum_y) >= 4.0:
                    emit_y = int(round(self._scroll_accum_y))
                    self._scroll_accum_y -= emit_y
                    self._gesture_fired = True
                    actions.append(GestureAction("scroll_v", emit_y, f"Cuộn dọc {emit_y:+d}", "gesture"))

                if eff_cfg.horizontal_scroll:
                    self._scroll_accum_x += delta_x
                    if abs(self._scroll_accum_x) >= 6.0:
                        emit_x = int(round(self._scroll_accum_x))
                        self._scroll_accum_x -= emit_x
                        self._gesture_fired = True
                        actions.append(GestureAction("scroll_h", emit_x, f"Cuộn ngang {emit_x:+d}", "gesture"))

        # 4. Multi-Finger Swipes (2-Finger & 3-Finger) using per-finger delta accumulation
        if (
            num_fingers >= 2
            and not self._gesture_fired
            and ts >= self._gesture_cooldown_until
        ):
            matched_dx = []
            matched_dy = []
            for t in touches:
                prev = self._prev_touches.get(t.id)
                if prev is not None:
                    matched_dx.append(t.x - prev.x)
                    matched_dy.append(t.y - prev.y)

            if matched_dx:
                self._swipe_dx += sum(matched_dx) / len(matched_dx)
                self._swipe_dy += sum(matched_dy) / len(matched_dy)

            dx = self._swipe_dx
            dy = self._swipe_dy
            gesture_gain = max(0.25, min(3.0, eff_cfg.glass_sensitivity / 100.0)) * max(
                0.25, min(3.0, eff_cfg.hswipe_sensitivity / 100.0)
            )
            thresh_2f = max(70, int(round(eff_cfg.swipe_threshold / gesture_gain)))
            thresh_3f = max(60, int(round((eff_cfg.swipe_threshold * 0.78) / gesture_gain)))
            eff_fingers = max(num_fingers, self._gesture_max_fingers)

            if eff_fingers == 2:
                if abs(dx) >= thresh_2f and abs(dx) > abs(dy) * 1.25:
                    action = self._resolve_horizontal_action(eff_cfg.swipe_2f_horizontal, dx > 0, 2)
                    if action:
                        actions.append(action)
                        self._gesture_fired = True
                        self._gesture_cooldown_until = ts + 0.35
            elif eff_fingers >= 3:
                if abs(dy) >= thresh_3f and abs(dy) > abs(dx) * 1.15:
                    action = self._resolve_vertical_3f_action(
                        eff_cfg.swipe_3f_up if dy > 0 else eff_cfg.swipe_3f_down,
                        "up" if dy > 0 else "down",
                    )
                    if action:
                        actions.append(action)
                        self._gesture_fired = True
                        self._gesture_cooldown_until = ts + 0.45
                elif abs(dx) >= thresh_3f and abs(dx) > abs(dy) * 1.15:
                    action = self._resolve_horizontal_action(eff_cfg.swipe_3f_horizontal, dx > 0, 3)
                    if action:
                        actions.append(action)
                        self._gesture_fired = True
                        self._gesture_cooldown_until = ts + 0.45

        self._gesture_finger_count = num_fingers
        self._prev_touches = {t.id: t for t in touches}
        self._prev_left = packet.left_button
        self._prev_right = packet.right_button
        return actions

    def tick_momentum(self, dt: float = 1.0 / 60.0) -> List[GestureAction]:
        if not (self.config.enabled and self.config.scroll_enabled and self.config.momentum_enabled):
            self._momentum_x = 0.0
            self._momentum_y = 0.0
            return []

        if abs(self._momentum_x) < 12.0 and abs(self._momentum_y) < 12.0:
            self._momentum_x = 0.0
            self._momentum_y = 0.0
            return []

        actions: List[GestureAction] = []
        decay = self.config.momentum_friction ** (dt * 60.0)

        self._scroll_accum_y += self._momentum_y * dt
        if abs(self._scroll_accum_y) >= 2.0:
            emit_y = int(round(self._scroll_accum_y))
            self._scroll_accum_y -= emit_y
            if emit_y != 0:
                actions.append(GestureAction("scroll_v", emit_y, f"Quán tính dọc {emit_y:+d}", "momentum"))

        if self.config.horizontal_scroll:
            self._scroll_accum_x += self._momentum_x * dt
            if abs(self._scroll_accum_x) >= 2.0:
                emit_x = int(round(self._scroll_accum_x))
                self._scroll_accum_x -= emit_x
                if emit_x != 0:
                    actions.append(GestureAction("scroll_h", emit_x, f"Quán tính ngang {emit_x:+d}", "momentum"))

        self._momentum_x *= decay
        self._momentum_y *= decay
        return actions

    def _prev_centroid(self) -> Optional[Tuple[float, float]]:
        if not self._prev_touches:
            return None
        pts = list(self._prev_touches.values())
        return (sum(t.x for t in pts) / len(pts), sum(t.y for t in pts) / len(pts))

    @staticmethod
    def _resolve_horizontal_action(mode: str, going_right: bool, fingers: int) -> Optional[GestureAction]:
        arrow = "phải" if going_right else "trái"
        if mode == "browser_nav":
            keys = ["alt", "right"] if going_right else ["alt", "left"]
            return GestureAction("hotkey", keys, f"Vuốt {fingers} ngón {arrow} → {'Forward (Alt+→)' if going_right else 'Back (Alt+←)'}")
        if mode == "virtual_desktop":
            keys = ["win", "ctrl", "left"] if going_right else ["win", "ctrl", "right"]
            return GestureAction("hotkey", keys, f"Vuốt {fingers} ngón {arrow} → {'Desktop trước' if going_right else 'Desktop kế tiếp'}")
        if mode == "media_track":
            keys = ["media_next"] if going_right else ["media_prev"]
            return GestureAction("hotkey", keys, f"Vuốt {fingers} ngón {arrow} → {'Bài tiếp theo' if going_right else 'Bài trước'}")
        if mode == "alt_tab":
            return GestureAction("hotkey", ["alt", "tab"], f"Vuốt {fingers} ngón {arrow} → Chuyển cửa sổ (Alt+Tab)")
        return None

    @staticmethod
    def _resolve_vertical_3f_action(mode: str, direction: str) -> Optional[GestureAction]:
        dir_vn = "lên" if direction == "up" else "xuống"
        mapping = {
            "task_view": (["win", "tab"], "Task View (Win+Tab)"),
            "show_desktop": (["win", "d"], "Hiện Desktop (Win+D)"),
            "maximize": (["win", "up"], "Phóng to cửa sổ (Win+↑)"),
            "minimize": (["win", "down"], "Thu nhỏ cửa sổ (Win+↓)"),
            "volume_up": (["vol_up"], "Tăng âm lượng"),
            "volume_down": (["vol_down"], "Giảm âm lượng"),
        }
        if mode in mapping:
            keys, desc = mapping[mode]
            return GestureAction("hotkey", keys, f"Vuốt 3 ngón {dir_vn} → {desc}")
        return None
