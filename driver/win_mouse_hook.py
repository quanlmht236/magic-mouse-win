"""
Windows Low-Level Mouse Hook (WH_MOUSE_LL) — Apple Boot Camp Enhancer Mode.

Works seamlessly on top of Apple's free, signed Boot Camp driver (`AppleWirelessMouse64.exe`):
1. Natural Scrolling & Speed Scaling + Per-App Profiles on WM_MOUSEWHEEL / WM_MOUSEHWHEEL.
2. Smooth 60Hz Scroll Momentum (inertia) injected cleanly via a background thread.
3. Right-Click + Left-Click Chord -> Middle Click (open/close browser tabs, 3D orbit).
4. Right-Hold + Swipe Gestures (Mouse Gestures):
   - Hold Right Button + Drag Left/Right -> Back/Forward, Virtual Desktop, or Media Prev/Next
   - Hold Right Button + Drag Up/Down    -> Task View (Win+Tab), Show Desktop (Win+D), Volume, etc.
   - Quick Right-Click (< 34px move)     -> Normal Windows right-click context menu!

All SendInput dispatches run on a worker thread (never blocking WH_MOUSE_LL) and are tagged
with `MAGIC_EXTRA_INFO` so the hook never re-intercepts its own injected events.
"""

from __future__ import annotations

import ctypes
import logging
import math
import queue
import sys
import threading
import time
from typing import Callable, Optional

from gestures import DriverConfig, GestureAction, GestureEngine
from win_input import IS_WINDOWS, MAGIC_EXTRA_INFO, WindowsInputInjector, get_active_window_title

logger = logging.getLogger("magictouch.mouse_hook")

WM_LBUTTONDOWN = 0x0201
WM_RBUTTONDOWN = 0x0204
WM_RBUTTONUP = 0x0205
WM_MOUSEMOVE = 0x0200
WM_MOUSEWHEEL = 0x020A
WM_MOUSEHWHEEL = 0x020E
WH_MOUSE_LL = 14
LLMHF_INJECTED = 0x00000001


class BootCampGestureProcessor:
    """Pure-Python stateful logic for Boot Camp Enhancer (unit-testable on any OS)."""

    def __init__(self, config: DriverConfig) -> None:
        self.config = config
        self.right_down: bool = False
        self.right_origin = (0, 0)
        self.right_gesture_fired: bool = False
        self.momentum_v: float = 0.0
        self.momentum_h: float = 0.0
        self._last_wheel_ts: float = 0.0
        self.active_profile: str = "default"

    def update_config(self, config: DriverConfig) -> None:
        self.config = config
        if not config.momentum_enabled:
            self.momentum_v = 0.0
            self.momentum_h = 0.0

    def handle_wheel(
        self, is_horizontal: bool, raw_delta: int, window_title: str = "", now: Optional[float] = None
    ) -> Optional[GestureAction]:
        if not (self.config.enabled and self.config.scroll_enabled):
            return None

        eff_cfg, pid = self.config.resolve_for_window(window_title)
        self.active_profile = pid
        if is_horizontal and not eff_cfg.horizontal_scroll:
            return GestureAction("suppress", 0, "Chặn cuộn ngang (theo hồ sơ)", "hook")

        # Apple Boot Camp defaults to classic Windows scroll direction; flip when Natural Scroll is ON
        sign = -1 if eff_cfg.natural_scroll else 1
        scale = max(0.25, eff_cfg.scroll_speed / 32.0)
        new_delta = int(round(raw_delta * sign * scale))
        if new_delta == 0:
            new_delta = 1 if (raw_delta * sign) > 0 else -1

        ts = now if now is not None else time.monotonic()
        if eff_cfg.momentum_enabled:
            dt = max(0.015, min(0.25, ts - self._last_wheel_ts))
            boost = min(900.0, abs(new_delta) / dt * 0.35)
            signed_boost = boost if new_delta > 0 else -boost
            if is_horizontal:
                self.momentum_h = self.momentum_h * 0.4 + signed_boost * 0.6
            else:
                self.momentum_v = self.momentum_v * 0.4 + signed_boost * 0.6
        self._last_wheel_ts = ts

        kind = "scroll_h" if is_horizontal else "scroll_v"
        label = f"Cuộn {'ngang' if is_horizontal else 'dọc'} {new_delta:+d}"
        return GestureAction(kind, new_delta, label, "bootcamp")

    def tick_momentum(self, dt: float = 1.0 / 60.0) -> list[GestureAction]:
        if not (self.config.enabled and self.config.scroll_enabled and self.config.momentum_enabled):
            self.momentum_v = 0.0
            self.momentum_h = 0.0
            return []

        actions: list[GestureAction] = []
        decay = self.config.momentum_friction ** (dt * 60.0)

        if abs(self.momentum_v) >= 18.0:
            step = int(round(self.momentum_v * dt))
            if step != 0:
                actions.append(GestureAction("scroll_v", step, f"Quán tính dọc {step:+d}", "momentum"))
            self.momentum_v *= decay
        else:
            self.momentum_v = 0.0

        if self.config.horizontal_scroll and abs(self.momentum_h) >= 18.0:
            step = int(round(self.momentum_h * dt))
            if step != 0:
                actions.append(GestureAction("scroll_h", step, f"Quán tính ngang {step:+d}", "momentum"))
            self.momentum_h *= decay
        else:
            self.momentum_h = 0.0

        return actions

    def handle_rbutton_down(self, x: int, y: int) -> bool:
        """Returns True if the event should be swallowed to watch for a gesture or chord."""
        if not (self.config.enabled and self.config.bootcamp_right_gestures):
            return False
        self.right_down = True
        self.right_origin = (x, y)
        self.right_gesture_fired = False
        self.momentum_v = 0.0
        self.momentum_h = 0.0
        return True

    def handle_lbutton_down_while_right(self) -> Optional[GestureAction]:
        """Right + Left chord -> Middle Click."""
        if not (self.config.enabled and self.right_down and not self.right_gesture_fired):
            return None
        if self.config.middle_click_mode == "off":
            return None
        self.right_gesture_fired = True
        return GestureAction("middle_click", True, "Middle Click (Giữ phải + Click trái)", "chord")

    def handle_mouse_move(self, x: int, y: int, window_title: str = "") -> Optional[GestureAction]:
        if not (self.config.enabled and self.right_down and not self.right_gesture_fired):
            return None

        dx = x - self.right_origin[0]
        dy = self.right_origin[1] - y  # Up is positive
        dist = math.hypot(dx, dy)
        thresh_px = max(28, int(self.config.swipe_threshold * 0.22))
        if dist < thresh_px:
            return None

        eff_cfg, pid = self.config.resolve_for_window(window_title)
        self.active_profile = pid
        self.right_gesture_fired = True

        if abs(dx) >= abs(dy):
            act = GestureEngine._resolve_horizontal_action(eff_cfg.swipe_2f_horizontal, dx > 0, 2)
            if act:
                act.label = act.label.replace("Vuốt 2 ngón", "Giữ phải + Kéo")
                act.source = "bootcamp_gesture"
                return act
        else:
            mode = eff_cfg.swipe_3f_up if dy > 0 else eff_cfg.swipe_3f_down
            act = GestureEngine._resolve_vertical_3f_action(mode, "up" if dy > 0 else "down")
            if act:
                act.label = act.label.replace("Vuốt 3 ngón", "Giữ phải + Kéo")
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
            # Normal quick right click!
            return GestureAction("right_click", True, "Click chuột phải", "passthrough")
        return None


class WindowsMouseHook:
    """Runs WH_MOUSE_LL on Windows to enhance Apple Boot Camp Magic Mouse driver."""

    def __init__(
        self,
        config: DriverConfig,
        injector: WindowsInputInjector,
        on_action: Callable[[GestureAction], None],
    ) -> None:
        self.processor = BootCampGestureProcessor(config)
        self.injector = injector
        self._on_action = on_action
        self._queue: "queue.Queue[GestureAction]" = queue.Queue()
        self._stop_event = threading.Event()
        self._hook_thread: Optional[threading.Thread] = None
        self._worker_thread: Optional[threading.Thread] = None
        self._momentum_thread: Optional[threading.Thread] = None
        self._hook_id = None
        self._hook_proc_ref = None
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
        if IS_WINDOWS and self._hook_id:
            try:
                ctypes.windll.user32.UnhookWindowsHookEx(self._hook_id)
            except Exception:
                pass

    def _enqueue(self, action: GestureAction) -> None:
        if action.kind == "suppress":
            return
        self._queue.put(action)

    def _worker_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                act = self._queue.get(timeout=0.2)
            except queue.Empty:
                continue
            try:
                self.injector.execute(act)
                if act.source != "passthrough":
                    self._on_action(act)
            except Exception as exc:
                logger.debug("Hook worker error: %s", exc)

    def _momentum_loop(self) -> None:
        dt = 1.0 / 60.0
        while not self._stop_event.is_set():
            acts = self.processor.tick_momentum(dt)
            for act in acts:
                self._enqueue(act)
            time.sleep(dt)

    def _hook_loop(self) -> None:
        from ctypes import wintypes

        class POINT(ctypes.Structure):
            _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]

        class MSLLHOOKSTRUCT(ctypes.Structure):
            _fields_ = [
                ("pt", POINT),
                ("mouseData", wintypes.DWORD),
                ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD),
                ("dwExtraInfo", ctypes.c_ulonglong if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_ulong),
            ]

        LRESULT = ctypes.c_ssize_t
        HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

        user32 = ctypes.windll.user32
        user32.SetWindowsHookExW.argtypes = (ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD)
        user32.SetWindowsHookExW.restype = wintypes.HHOOK
        user32.CallNextHookEx.argtypes = (wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
        user32.CallNextHookEx.restype = LRESULT

        last_title_ts = [0.0]
        cached_title = [""]

        def get_cached_title() -> str:
            now = time.monotonic()
            if now - last_title_ts[0] >= 0.4:
                cached_title[0] = get_active_window_title()
                last_title_ts[0] = now
            return cached_title[0]

        def low_level_mouse_proc(nCode, wParam, lParam):
            if nCode >= 0:
                info = ctypes.cast(lParam, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
                # Never intercept our own injected SendInput events
                if info.dwExtraInfo == MAGIC_EXTRA_INFO or (info.flags & LLMHF_INJECTED):
                    return user32.CallNextHookEx(self._hook_id, nCode, wParam, lParam)

                if wParam in (WM_MOUSEWHEEL, WM_MOUSEHWHEEL):
                    raw_delta = ctypes.c_short((info.mouseData >> 16) & 0xFFFF).value
                    act = self.processor.handle_wheel(
                        is_horizontal=(wParam == WM_MOUSEHWHEEL),
                        raw_delta=raw_delta,
                        window_title=get_cached_title(),
                    )
                    if act is not None:
                        self._enqueue(act)
                        return 1  # Swallow original wheel and replace with enhanced scroll

                elif wParam == WM_RBUTTONDOWN:
                    if self.processor.handle_rbutton_down(info.pt.x, info.pt.y):
                        return 1

                elif wParam == WM_LBUTTONDOWN:
                    act = self.processor.handle_lbutton_down_while_right()
                    if act is not None:
                        self._enqueue(act)
                        return 1

                elif wParam == WM_MOUSEMOVE:
                    if self.processor.right_down:
                        act = self.processor.handle_mouse_move(info.pt.x, info.pt.y, get_cached_title())
                        if act is not None:
                            self._enqueue(act)

                elif wParam == WM_RBUTTONUP:
                    if self.processor.right_down:
                        act = self.processor.handle_rbutton_up()
                        if act is not None:
                            self._enqueue(act)
                        return 1

            return user32.CallNextHookEx(self._hook_id, nCode, wParam, lParam)

        self._hook_proc_ref = HOOKPROC(low_level_mouse_proc)
        self._hook_id = user32.SetWindowsHookExW(WH_MOUSE_LL, self._hook_proc_ref, None, 0)
        if not self._hook_id:
            logger.warning("Failed to install WH_MOUSE_LL hook.")
            return

        self.active = True
        logger.info("Windows Boot Camp Enhancer Hook (WH_MOUSE_LL) active!")

        msg = wintypes.MSG()
        while not self._stop_event.is_set():
            res = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
            if res <= 0:
                break
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

        self.active = False
