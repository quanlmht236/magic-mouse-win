"""
Windows Low-Level Mouse Hook (WH_MOUSE_LL) — Touch-Scroll Gesture & Boot Camp Enhancer.

Designed specifically to unlock touch gestures on top of Apple's signed `AppleWirelessMouse.sys`
WITHOUT needing to hold or press mouse buttons:
1. Touch-Swipe Left / Right (`WM_MOUSEHWHEEL` from glass surface):
   - Directly triggers `swipe_2f_horizontal` (Browser Back/Forward `Alt+←/→`, Virtual Desktop
     `Win+Ctrl+←/→`, Media Track, or `Alt+Tab`).
   - Automatically falls back to smooth horizontal scrolling in Excel, Google Sheets, Figma,
     Photoshop, Blender (via Per-App Profiles where `swipe_2f_horizontal == "off"`).
   - Smart Scroll Axis Lock blocks stray horizontal drift while scrolling vertically so
     vertical reading never accidentally triggers Back/Forward!
2. `Alt` + Touch-Swipe Up / Down / Left / Right on glass surface:
   - `Alt` + Touch-Swipe Up    -> `swipe_3f_up` (Task View `Win+Tab`)
   - `Alt` + Touch-Swipe Down  -> `swipe_3f_down` (Show Desktop `Win+D`)
   - `Alt` + Touch-Swipe L/R   -> `swipe_3f_horizontal` (Switch Virtual Desktop `Win+Ctrl+←/→`)
3. Vertical Touch Scroll (`WM_MOUSEWHEEL`):
   - Natural Scrolling toggle, Per-App speed scaling, and smooth 60Hz scroll inertia (Momentum).
4. Optional Middle Click & Right-Drag fallback:
   - Left + Right button chord -> Middle Click.

All 64-bit Win32 `ctypes` `argtypes`/`restype` are strictly defined so `GetMessageW` and
`SetWindowsHookExW` run reliably on 64-bit Python 3.12+ on Windows 10/11.
"""

from __future__ import annotations

import ctypes
import logging
import math
import queue
import threading
import time
from typing import Callable, Optional

from gestures import DriverConfig, GestureAction, GestureEngine
from win_input import (
    IS_WINDOWS,
    MAGIC_EXTRA_INFO,
    WindowsInputInjector,
    get_active_window_title,
    is_alt_pressed,
)

logger = logging.getLogger("magictouch.mouse_hook")

WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_RBUTTONDOWN = 0x0204
WM_RBUTTONUP = 0x0205
WM_MOUSEMOVE = 0x0200
WM_MOUSEWHEEL = 0x020A
WM_MOUSEHWHEEL = 0x020E
WH_MOUSE_LL = 14


class BootCampGestureProcessor:
    """Pure-Python stateful touch-scroll & gesture processor (unit-testable on any OS)."""

    STROKE_RESET_GAP = 0.22  # Seconds of silence before treating touch scroll as a new stroke

    def __init__(self, config: DriverConfig) -> None:
        self.config = config
        self.active_profile: str = "default"

        # Touch-scroll stroke, Deadzone & Axis Lock state
        self._last_wheel_any_ts: float = 0.0
        self._stroke_v_abs: float = 0.0
        self._stroke_h_abs: float = 0.0
        self._stroke_axis: Optional[str] = None  # None | 'v' | 'h'
        self._stroke_unlocked: bool = False
        self._deadzone_accum: float = 0.0
        self._v_scroll_rem: float = 0.0
        self._h_scroll_rem: float = 0.0
        self._h_signed_accum: float = 0.0
        self._v_alt_signed_accum: float = 0.0
        self._stroke_gesture_fired: bool = False
        self._gesture_cooldown_until: float = 0.0

        # Cursor motion guard (suppress accidental touch scroll while moving mouse fast)
        self._last_cursor_pos: Optional[tuple[int, int]] = None
        self._last_cursor_ts: float = 0.0
        self._cursor_move_accum: float = 0.0
        self._last_fast_move_ts: float = 0.0

        # Momentum state
        self.momentum_v: float = 0.0
        self.momentum_h: float = 0.0
        self._last_v_ts: float = 0.0
        self._last_h_ts: float = 0.0

        # Button / chord / optional right-drag state
        self.left_down: bool = False
        self.left_down_ts: float = 0.0
        self.right_down: bool = False
        self.right_origin = (0, 0)
        self.right_gesture_fired: bool = False

    def update_config(self, config: DriverConfig) -> None:
        self.config = config
        if not config.momentum_enabled:
            self.momentum_v = 0.0
            self.momentum_h = 0.0

    def track_cursor_move(self, x: int, y: int, now: Optional[float] = None) -> None:
        """Track optical sensor cursor velocity to suppress accidental resting-finger touches."""
        ts = now if now is not None else time.monotonic()
        if self._last_cursor_pos is not None:
            dt = ts - self._last_cursor_ts
            dist = math.hypot(x - self._last_cursor_pos[0], y - self._last_cursor_pos[1])
            if dt > 0.06:
                self._cursor_move_accum = dist
            else:
                self._cursor_move_accum = self._cursor_move_accum * 0.65 + dist
            if self._cursor_move_accum >= 24.0:
                self._last_fast_move_ts = ts
        self._last_cursor_pos = (x, y)
        self._last_cursor_ts = ts

    def _reset_stroke_if_needed(self, ts: float) -> None:
        if ts - self._last_wheel_any_ts > self.STROKE_RESET_GAP:
            self._stroke_v_abs = 0.0
            self._stroke_h_abs = 0.0
            self._stroke_axis = None
            self._stroke_unlocked = False
            self._deadzone_accum = 0.0
            self._v_scroll_rem = 0.0
            self._h_scroll_rem = 0.0
            self._h_signed_accum = 0.0
            self._v_alt_signed_accum = 0.0
            self._stroke_gesture_fired = False
        self._last_wheel_any_ts = ts

    def handle_wheel(
        self,
        is_horizontal: bool,
        raw_delta: int,
        window_title: str = "",
        now: Optional[float] = None,
        alt_held: bool = False,
    ) -> Optional[GestureAction]:
        if not self.config.enabled or raw_delta == 0:
            return None

        ts = now if now is not None else time.monotonic()
        self._reset_stroke_if_needed(ts)

        eff_cfg, pid = self.config.resolve_for_window(window_title)
        self.active_profile = pid

        glass_gain = max(0.25, min(3.0, eff_cfg.glass_sensitivity / 100.0))
        hswipe_gain = max(0.25, min(3.0, eff_cfg.hswipe_sensitivity / 100.0))
        gesture_gain = glass_gain * hswipe_gain

        # Threshold in Windows wheel units scaled by glass & gesture swipe sensitivity
        base_wheel_thresh = max(36.0, eff_cfg.swipe_threshold * 0.45)
        swipe_wheel_thresh = max(18.0, base_wheel_thresh / gesture_gain)

        # ------------------------------------------------------------
        # A. (Alt + Glass Swipe) OR (Right-Press + Glass Swipe) -> 3-Finger Gestures!
        # ------------------------------------------------------------
        right_press_swipe = self.right_down and eff_cfg.bootcamp_right_gestures
        if (alt_held and eff_cfg.alt_touch_gestures) or right_press_swipe:
            self.momentum_v = 0.0
            self.momentum_h = 0.0
            if self._stroke_gesture_fired or self.right_gesture_fired or ts < self._gesture_cooldown_until:
                return GestureAction("suppress", 0, "", "3f_swipe")

            prefix = "Nhấn phải + Vuốt kính" if right_press_swipe else "Alt + Vuốt mặt kính"
            if is_horizontal:
                self._h_signed_accum += raw_delta
                if abs(self._h_signed_accum) >= swipe_wheel_thresh:
                    going_right = (self._h_signed_accum > 0)
                    if eff_cfg.invert_hswipe:
                        going_right = not going_right
                    act = GestureEngine._resolve_horizontal_action(
                        eff_cfg.swipe_3f_horizontal, going_right, 3
                    )
                    if act:
                        act.label = act.label.replace("Vuốt 3 ngón", prefix)
                        act.source = "touch_swipe"
                        self._stroke_gesture_fired = True
                        if right_press_swipe:
                            self.right_gesture_fired = True
                        self._gesture_cooldown_until = ts + 0.42
                        return act
            else:
                self._v_alt_signed_accum += raw_delta
                if abs(self._v_alt_signed_accum) >= swipe_wheel_thresh:
                    going_up = self._v_alt_signed_accum > 0
                    mode = eff_cfg.swipe_3f_up if going_up else eff_cfg.swipe_3f_down
                    act = GestureEngine._resolve_vertical_3f_action(mode, "up" if going_up else "down")
                    if act:
                        act.label = act.label.replace("Vuốt 3 ngón", prefix)
                        act.source = "touch_swipe"
                        self._stroke_gesture_fired = True
                        if right_press_swipe:
                            self.right_gesture_fired = True
                        self._gesture_cooldown_until = ts + 0.42
                        return act
            return GestureAction("suppress", 0, "", "3f_swipe")

        # ------------------------------------------------------------
        # A2. Glass Surface Deadzone & Cursor-Move Accidental Touch Guard
        # ------------------------------------------------------------
        if not self._stroke_unlocked:
            deadzone_thresh = float(eff_cfg.glass_deadzone) * 1.6
            if eff_cfg.suppress_touch_on_move and (ts - self._last_fast_move_ts) < 0.09:
                deadzone_thresh = max(deadzone_thresh, 36.0) * 1.5
            if deadzone_thresh > 0.0:
                self._deadzone_accum += abs(raw_delta)
                if self._deadzone_accum <= deadzone_thresh:
                    return GestureAction("suppress", 0, "", "glass_deadzone")
            self._stroke_unlocked = True

        # ------------------------------------------------------------
        # B. Update Stroke Energy & Smart Axis Lock
        # ------------------------------------------------------------
        if is_horizontal:
            self._stroke_h_abs += abs(raw_delta)
        else:
            self._stroke_v_abs += abs(raw_delta)

        if eff_cfg.scroll_axis_lock and self._stroke_axis is None:
            if self._stroke_v_abs >= 44 and self._stroke_v_abs > self._stroke_h_abs * 1.35:
                self._stroke_axis = "v"
            elif self._stroke_h_abs >= 44 and self._stroke_h_abs > self._stroke_v_abs * 1.35:
                self._stroke_axis = "h"

        # Swallow stray cross-axis drift when axis is locked
        if is_horizontal and self._stroke_axis == "v":
            return GestureAction("suppress", 0, "", "axis_lock")
        if (not is_horizontal) and self._stroke_axis == "h":
            return GestureAction("suppress", 0, "", "axis_lock")

        # ------------------------------------------------------------
        # C. Bare Horizontal Touch Swipe -> Back/Forward or Desktop!
        # ------------------------------------------------------------
        if is_horizontal and eff_cfg.touch_hswipe_gesture and eff_cfg.swipe_2f_horizontal != "off":
            self.momentum_h = 0.0
            if self._stroke_gesture_fired or ts < self._gesture_cooldown_until:
                return GestureAction("suppress", 0, "", "hswipe_cooldown")

            # Require horizontal motion to clearly dominate vertical motion
            if self._stroke_v_abs > self._stroke_h_abs * 0.85 and self._stroke_v_abs > 30:
                return GestureAction("suppress", 0, "", "hswipe_guard")

            self._h_signed_accum += raw_delta
            if abs(self._h_signed_accum) >= swipe_wheel_thresh:
                going_right = self._h_signed_accum > 0
                if eff_cfg.invert_hswipe:
                    going_right = not going_right
                act = GestureEngine._resolve_horizontal_action(
                    eff_cfg.swipe_2f_horizontal, going_right, 2
                )
                if act:
                    act.label = act.label.replace("Vuốt 2 ngón", "Vuốt ngang mặt kính")
                    act.source = "touch_swipe"
                    self._stroke_gesture_fired = True
                    self._gesture_cooldown_until = ts + 0.38
                    return act
            return GestureAction("suppress", 0, "", "hswipe_accum")

        # ------------------------------------------------------------
        # D. Smooth Vertical & Horizontal Scroll (with Glass Sensitivity & Momentum)
        # ------------------------------------------------------------
        if not eff_cfg.scroll_enabled:
            return None
        if is_horizontal and not eff_cfg.horizontal_scroll:
            return GestureAction("suppress", 0, "", "hscroll_off")

        sign = -1 if eff_cfg.natural_scroll else 1
        scale = max(0.15, (eff_cfg.scroll_speed / 32.0) * glass_gain)

        if (
            sign == 1
            and abs(scale - 1.0) < 0.03
            and not eff_cfg.momentum_enabled
            and eff_cfg.glass_deadzone == 0
            and not eff_cfg.suppress_touch_on_move
        ):
            return None

        exact_delta = raw_delta * sign * scale
        if is_horizontal:
            self._h_scroll_rem += exact_delta
            new_delta = int(self._h_scroll_rem)
            self._h_scroll_rem -= new_delta
        else:
            self._v_scroll_rem += exact_delta
            new_delta = int(self._v_scroll_rem)
            self._v_scroll_rem -= new_delta

        if new_delta == 0:
            return GestureAction("suppress", 0, "", "subpixel")

        if eff_cfg.momentum_enabled:
            if is_horizontal:
                dt = max(0.012, min(0.20, ts - self._last_h_ts))
                self._last_h_ts = ts
                boost = min(850.0, abs(new_delta) / dt * 0.28)
                self.momentum_h = self.momentum_h * 0.45 + (boost if new_delta > 0 else -boost) * 0.55
            else:
                dt = max(0.012, min(0.20, ts - self._last_v_ts))
                self._last_v_ts = ts
                boost = min(850.0, abs(new_delta) / dt * 0.28)
                self.momentum_v = self.momentum_v * 0.45 + (boost if new_delta > 0 else -boost) * 0.55

        kind = "scroll_h" if is_horizontal else "scroll_v"
        label = f"Cuộn {'ngang' if is_horizontal else 'dọc'} {new_delta:+d}"
        return GestureAction(kind, new_delta, label, "bootcamp_scroll")

    def tick_momentum(self, dt: float = 1.0 / 60.0, now: Optional[float] = None) -> list[GestureAction]:
        if not (self.config.enabled and self.config.scroll_enabled and self.config.momentum_enabled):
            self.momentum_v = 0.0
            self.momentum_h = 0.0
            return []

        ts = now if now is not None else time.monotonic()
        # Only glide AFTER finger stops actively sending wheel packets (> 65ms)
        if (ts - self._last_wheel_any_ts) < 0.065:
            return []

        actions: list[GestureAction] = []
        decay = self.config.momentum_friction ** (dt * 60.0)

        if abs(self.momentum_v) >= 22.0:
            step = int(round(self.momentum_v * dt))
            if step != 0:
                actions.append(GestureAction("scroll_v", step, f"Quán tính dọc {step:+d}", "momentum"))
            self.momentum_v *= decay
        else:
            self.momentum_v = 0.0

        if self.config.horizontal_scroll and abs(self.momentum_h) >= 22.0:
            step = int(round(self.momentum_h * dt))
            if step != 0:
                actions.append(GestureAction("scroll_h", step, f"Quán tính ngang {step:+d}", "momentum"))
            self.momentum_h *= decay
        else:
            self.momentum_h = 0.0

        return actions

    # Optional Right-Click Chord & Drag fallback
    def handle_lbutton_down(self, now: Optional[float] = None) -> Optional[GestureAction]:
        ts = now if now is not None else time.monotonic()
        self.left_down = True
        self.left_down_ts = ts
        if self.config.enabled and self.right_down and not self.right_gesture_fired:
            if self.config.middle_click_mode != "off":
                self.right_gesture_fired = True
                return GestureAction("middle_click", True, "Middle Click (Tổ hợp Trái + Phải)", "chord")
        return None

    def handle_lbutton_up(self) -> None:
        self.left_down = False

    def handle_rbutton_down(self, x: int, y: int, now: Optional[float] = None) -> tuple[bool, Optional[GestureAction]]:
        """Returns (swallow, optional_immediate_action)."""
        ts = now if now is not None else time.monotonic()
        self.momentum_v = 0.0
        self.momentum_h = 0.0

        # Simultaneous Left + Right click within 150ms -> Middle Click!
        if self.config.enabled and self.left_down and (ts - self.left_down_ts) <= 0.18:
            if self.config.middle_click_mode != "off":
                return True, GestureAction("middle_click", True, "Middle Click (Nhấn đồng thời Trái + Phải)", "chord")

        if not (self.config.enabled and self.config.bootcamp_right_gestures):
            return False, None

        self.right_down = True
        self.right_origin = (x, y)
        self.right_gesture_fired = False
        return True, None

    def handle_mouse_move(self, x: int, y: int, window_title: str = "") -> Optional[GestureAction]:
        if not (self.config.enabled and self.right_down and not self.right_gesture_fired):
            return None

        dx = x - self.right_origin[0]
        dy = self.right_origin[1] - y
        dist = math.hypot(dx, dy)
        thresh_px = max(34, int(self.config.swipe_threshold * 0.22))
        if dist < thresh_px:
            return None

        eff_cfg, pid = self.config.resolve_for_window(window_title)
        self.active_profile = pid
        self.right_gesture_fired = True

        if abs(dx) >= abs(dy):
            going_right = dx > 0
            if eff_cfg.invert_hswipe:
                going_right = not going_right
            act = GestureEngine._resolve_horizontal_action(eff_cfg.swipe_3f_horizontal, going_right, 3)
            if act:
                act.label = act.label.replace("Vuốt 3 ngón", "Nhấn phải + Lướt chuột")
                act.source = "bootcamp_gesture"
                return act
        else:
            mode = eff_cfg.swipe_3f_up if dy > 0 else eff_cfg.swipe_3f_down
            act = GestureEngine._resolve_vertical_3f_action(mode, "up" if dy > 0 else "down")
            if act:
                act.label = act.label.replace("Vuốt 3 ngón", "Nhấn phải + Lướt chuột")
                act.source = "bootcamp_gesture"
                return act
        return None

    def handle_rbutton_up(self) -> Optional[GestureAction]:
        if not self.right_down:
            return None
        was_fired = self.right_gesture_fired
        self.right_down = False
        self.right_gesture_fired = False
        if not was_fired:
            return GestureAction("right_click", True, "Click chuột phải", "passthrough")
        return None


class WindowsMouseHook:
    """Runs 64-bit hardened WH_MOUSE_LL hook on Windows 10/11."""

    def __init__(
        self,
        config: DriverConfig,
        injector: WindowsInputInjector,
        on_action: Callable[[GestureAction], None],
        on_touch_activity: Optional[Callable[[int, bool, int], None]] = None,
    ) -> None:
        self.processor = BootCampGestureProcessor(config)
        self.injector = injector
        self._on_action = on_action
        self._on_touch_activity = on_touch_activity
        self._queue: "queue.Queue[GestureAction]" = queue.Queue()
        self._stop_event = threading.Event()
        self._hook_thread: Optional[threading.Thread] = None
        self._worker_thread: Optional[threading.Thread] = None
        self._momentum_thread: Optional[threading.Thread] = None
        self._hook_id = None
        self._hook_proc_ref = None
        self._hook_thread_id: int = 0
        self.active: bool = False

    def update_config(self, config: DriverConfig) -> None:
        self.processor.update_config(config)

    def start(self) -> None:
        if not IS_WINDOWS:
            return
        if self._hook_thread and self._hook_thread.is_alive():
            return
        self._stop_event.clear()
        self._worker_thread = threading.Thread(target=self._worker_loop, name="MouseHookWorker", daemon=True)
        self._momentum_thread = threading.Thread(target=self._momentum_loop, name="MouseHookMomentum", daemon=True)
        self._hook_thread = threading.Thread(target=self._hook_loop, name="WinMouseHook", daemon=True)
        self._worker_thread.start()
        self._momentum_thread.start()
        self._hook_thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if IS_WINDOWS:
            if self._hook_id:
                try:
                    ctypes.windll.user32.UnhookWindowsHookEx(self._hook_id)
                except Exception:
                    pass
            if self._hook_thread_id:
                try:
                    ctypes.windll.user32.PostThreadMessageW(self._hook_thread_id, 0x0012, 0, 0)  # WM_QUIT
                except Exception:
                    pass

    def _enqueue(self, action: GestureAction) -> None:
        if action.kind == "suppress":
            return
        self._queue.put(action)

    def _worker_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                item = self._queue.get(timeout=0.2)
            except queue.Empty:
                continue
            try:
                if isinstance(item, tuple) and len(item) == 4 and item[0] == "telemetry":
                    _, hz, is_horiz, raw_delta = item
                    if self._on_touch_activity is not None:
                        self._on_touch_activity(hz, is_horiz, raw_delta)
                    continue

                act = item
                if act.kind not in ("scroll_v", "scroll_h") and act.source != "passthrough":
                    logger.info("Touch Gesture triggered: %s -> %s", act.label, act.value)
                self.injector.execute(act)
                if act.source != "passthrough":
                    self._on_action(act)
            except Exception as exc:
                logger.warning("Hook worker error: %s", exc)

    def _momentum_loop(self) -> None:
        dt = 1.0 / 60.0
        while not self._stop_event.is_set():
            acts = self.processor.tick_momentum(dt)
            for act in acts:
                self._enqueue(act)
            time.sleep(dt)

    def _hook_loop(self) -> None:
        from ctypes import wintypes

        ULONG_PTR = ctypes.c_ulonglong if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_ulong
        LRESULT = ctypes.c_ssize_t

        class POINT(ctypes.Structure):
            _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]

        class MSLLHOOKSTRUCT(ctypes.Structure):
            _fields_ = [
                ("pt", POINT),
                ("mouseData", wintypes.DWORD),
                ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD),
                ("dwExtraInfo", ULONG_PTR),
            ]

        HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32

        user32.SetWindowsHookExW.argtypes = (ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD)
        user32.SetWindowsHookExW.restype = wintypes.HHOOK
        user32.CallNextHookEx.argtypes = (wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
        user32.CallNextHookEx.restype = LRESULT
        user32.UnhookWindowsHookEx.argtypes = (wintypes.HHOOK,)
        user32.UnhookWindowsHookEx.restype = wintypes.BOOL
        user32.GetMessageW.argtypes = (ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT)
        user32.GetMessageW.restype = wintypes.BOOL
        user32.TranslateMessage.argtypes = (ctypes.POINTER(wintypes.MSG),)
        user32.TranslateMessage.restype = wintypes.BOOL
        user32.DispatchMessageW.argtypes = (ctypes.POINTER(wintypes.MSG),)
        user32.DispatchMessageW.restype = LRESULT
        kernel32.GetCurrentThreadId.argtypes = ()
        kernel32.GetCurrentThreadId.restype = wintypes.DWORD
        kernel32.GetModuleHandleW.argtypes = (wintypes.LPCWSTR,)
        kernel32.GetModuleHandleW.restype = wintypes.HINSTANCE

        self._hook_thread_id = int(kernel32.GetCurrentThreadId())

        last_title_ts = [0.0]
        cached_title = [""]
        logged_v = [False]
        logged_h = [False]
        wheel_timestamps = []

        def get_cached_title() -> str:
            now = time.monotonic()
            if now - last_title_ts[0] >= 0.35:
                cached_title[0] = get_active_window_title()
                last_title_ts[0] = now
            return cached_title[0]

        def low_level_mouse_proc(nCode, wParam, lParam):
            try:
                if nCode >= 0 and lParam:
                    addr = lParam & 0xFFFFFFFFFFFFFFFF
                    info = MSLLHOOKSTRUCT.from_address(addr)

                    # Only skip events injected by MagicTouch Win itself!
                    if info.dwExtraInfo == MAGIC_EXTRA_INFO:
                        return user32.CallNextHookEx(self._hook_id, nCode, wParam, lParam)

                    if wParam in (WM_MOUSEWHEEL, WM_MOUSEHWHEEL):
                        is_horiz = (wParam == WM_MOUSEHWHEEL)
                        raw_delta = ctypes.c_short((info.mouseData >> 16) & 0xFFFF).value

                        if is_horiz and not logged_h[0]:
                            logged_h[0] = True
                            logger.info("Detected Magic Mouse horizontal touch swipe (WM_MOUSEHWHEEL delta=%+d)!", raw_delta)
                        elif (not is_horiz) and not logged_v[0]:
                            logged_v[0] = True
                            logger.info("Detected Magic Mouse vertical touch scroll (WM_MOUSEWHEEL delta=%+d)!", raw_delta)

                        # Instant sliding-window Hz calculation (accurate even on short 150ms swipes!)
                        now_ts = time.monotonic()
                        wheel_timestamps.append(now_ts)
                        cutoff = now_ts - 0.5
                        while wheel_timestamps and wheel_timestamps[0] < cutoff:
                            wheel_timestamps.pop(0)
                        inst_hz = max(35, min(120, len(wheel_timestamps) * 2))
                        self._queue.put(("telemetry", inst_hz, is_horiz, raw_delta))

                        act = self.processor.handle_wheel(
                            is_horizontal=is_horiz,
                            raw_delta=raw_delta,
                            window_title=get_cached_title(),
                            alt_held=is_alt_pressed(),
                        )
                        if act is not None:
                            self._enqueue(act)
                            return 1  # Swallow original wheel event

                    elif wParam == WM_LBUTTONDOWN:
                        act = self.processor.handle_lbutton_down()
                        if act is not None:
                            self._enqueue(act)
                            return 1

                    elif wParam == WM_LBUTTONUP:
                        self.processor.handle_lbutton_up()

                    elif wParam == WM_RBUTTONDOWN:
                        swallow, act = self.processor.handle_rbutton_down(info.pt.x, info.pt.y)
                        if act is not None:
                            self._enqueue(act)
                        if swallow:
                            return 1

                    elif wParam == WM_MOUSEMOVE:
                        if self.processor.right_down:
                            act = self.processor.handle_mouse_move(info.pt.x, info.pt.y, get_cached_title())
                            if act is not None:
                                self._enqueue(act)
                        else:
                            self.processor.track_cursor_move(info.pt.x, info.pt.y)

                    elif wParam == WM_RBUTTONUP:
                        if self.processor.right_down:
                            act = self.processor.handle_rbutton_up()
                            if act is not None:
                                self._enqueue(act)
                            return 1
            except Exception as exc:
                logger.error("WH_MOUSE_LL callback exception: %s", exc)

            return user32.CallNextHookEx(self._hook_id, nCode, wParam, lParam)

        self._hook_proc_ref = HOOKPROC(low_level_mouse_proc)
        hmod = kernel32.GetModuleHandleW(None)
        self._hook_id = user32.SetWindowsHookExW(WH_MOUSE_LL, self._hook_proc_ref, hmod, 0)
        if not self._hook_id:
            self._hook_id = user32.SetWindowsHookExW(WH_MOUSE_LL, self._hook_proc_ref, None, 0)
        if not self._hook_id:
            err = ctypes.get_last_error()
            logger.error("Failed to install WH_MOUSE_LL hook (err=%s).", err)
            return

        self.active = True
        logger.info("MagicTouch Win v1.4 Touch-Scroll Hook (WH_MOUSE_LL) active & listening!")

        msg = wintypes.MSG()
        while not self._stop_event.is_set():
            res = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
            if res == 0 or res == -1:
                logger.warning("WH_MOUSE_LL GetMessageW exited with res=%s", res)
                break
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

        self.active = False
