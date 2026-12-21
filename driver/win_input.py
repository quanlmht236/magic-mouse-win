"""
Native Windows Win32 SendInput Injector & Active Window Detector (64-bit hardened).

Injects:
- Smooth vertical & horizontal mouse wheel (MOUSEEVENTF_WHEEL / HWHEEL)
- Left / Right / Middle mouse clicks
- System & Media hotkeys (Win+Tab, Win+D, Win+Ctrl+Left/Right, Alt+Left/Right,
  Ctrl++/0, Volume Up/Down, Media Next/Prev/Play-Pause)
- Safely neutralizes physically held Alt key before firing Win+... shortcuts.
- Reads the active foreground window title on Windows for Per-App Profiles.
"""

from __future__ import annotations

import ctypes
import logging
import sys
import time
from typing import List

from gestures import GestureAction

logger = logging.getLogger("magictouch.win_input")

IS_WINDOWS = sys.platform == "win32"

MAGIC_EXTRA_INFO = 0x4D54574E  # 'MTWN' tag to prevent WH_MOUSE_LL feedback loops

VK_MAP = {
    "win": 0x5B,        # VK_LWIN
    "ctrl": 0x11,       # VK_CONTROL
    "alt": 0x12,        # VK_MENU
    "lalt": 0xA4,       # VK_LMENU
    "ralt": 0xA5,       # VK_RMENU
    "shift": 0x10,      # VK_SHIFT
    "tab": 0x09,        # VK_TAB
    "left": 0x25,       # VK_LEFT
    "up": 0x26,         # VK_UP
    "right": 0x27,      # VK_RIGHT
    "down": 0x28,       # VK_DOWN
    "d": 0x44,          # 'D'
    "c": 0x43,          # 'C'
    "v": 0x56,          # 'V'
    "0": 0x30,          # '0'
    "plus": 0xBB,       # VK_OEM_PLUS
    "minus": 0xBD,      # VK_OEM_MINUS
    "vol_up": 0xAF,     # VK_VOLUME_UP
    "vol_down": 0xAE,   # VK_VOLUME_DOWN
    "vol_mute": 0xAD,   # VK_VOLUME_MUTE
    "media_next": 0xB0, # VK_MEDIA_NEXT_TRACK
    "media_prev": 0xB1, # VK_MEDIA_PREV_TRACK
    "media_play": 0xB3, # VK_MEDIA_PLAY_PAUSE
}

EXTENDED_KEYS = {
    "win", "ralt", "left", "up", "right", "down",
    "vol_up", "vol_down", "vol_mute", "media_next", "media_prev", "media_play",
}

if IS_WINDOWS:
    from ctypes import wintypes

    INPUT_MOUSE = 0
    INPUT_KEYBOARD = 1

    MOUSEEVENTF_LEFTDOWN = 0x0002
    MOUSEEVENTF_LEFTUP = 0x0004
    MOUSEEVENTF_RIGHTDOWN = 0x0008
    MOUSEEVENTF_RIGHTUP = 0x0010
    MOUSEEVENTF_MIDDLEDOWN = 0x0020
    MOUSEEVENTF_MIDDLEUP = 0x0040
    MOUSEEVENTF_WHEEL = 0x0800
    MOUSEEVENTF_HWHEEL = 0x1000

    KEYEVENTF_EXTENDEDKEY = 0x0001
    KEYEVENTF_KEYUP = 0x0002

    ULONG_PTR = ctypes.c_ulonglong if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_ulong

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [
            ("dx", wintypes.LONG),
            ("dy", wintypes.LONG),
            ("mouseData", wintypes.DWORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ULONG_PTR),
        ]

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ("wVk", wintypes.WORD),
            ("wScan", wintypes.WORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ULONG_PTR),
        ]

    class HARDWAREINPUT(ctypes.Structure):
        _fields_ = [
            ("uMsg", wintypes.DWORD),
            ("wParamL", wintypes.WORD),
            ("wParamH", wintypes.WORD),
        ]

    class _INPUT_UNION(ctypes.Union):
        _fields_ = [
            ("mi", MOUSEINPUT),
            ("ki", KEYBDINPUT),
            ("hi", HARDWAREINPUT),
        ]

    class INPUT(ctypes.Structure):
        _anonymous_ = ("_union",)
        _fields_ = [
            ("type", wintypes.DWORD),
            ("_union", _INPUT_UNION),
        ]

    _user32 = ctypes.windll.user32
    _SendInput = _user32.SendInput
    _SendInput.argtypes = (wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
    _SendInput.restype = wintypes.UINT

    _user32.GetForegroundWindow.argtypes = ()
    _user32.GetForegroundWindow.restype = wintypes.HWND
    _user32.GetWindowTextLengthW.argtypes = (wintypes.HWND,)
    _user32.GetWindowTextLengthW.restype = ctypes.c_int
    _user32.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
    _user32.GetWindowTextW.restype = ctypes.c_int
    _user32.MapVirtualKeyW.argtypes = (wintypes.UINT, wintypes.UINT)
    _user32.MapVirtualKeyW.restype = wintypes.UINT
    _user32.GetAsyncKeyState.argtypes = (ctypes.c_int,)
    _user32.GetAsyncKeyState.restype = wintypes.SHORT


def is_alt_pressed() -> bool:
    """Check if physical Alt key is currently held down on Windows."""
    if not IS_WINDOWS:
        return False
    return bool(_user32.GetAsyncKeyState(0x12) & 0x8000)


def get_active_window_title() -> str:
    """Return the active Windows foreground window title for Per-App Profiles."""
    if not IS_WINDOWS:
        return ""
    try:
        hwnd = _user32.GetForegroundWindow()
        if not hwnd:
            return ""
        length = _user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return ""
        buf = ctypes.create_unicode_buffer(length + 1)
        _user32.GetWindowTextW(hwnd, buf, length + 1)
        return buf.value
    except Exception:
        return ""


class WindowsInputInjector:
    """Dispatches GestureAction items to Windows via Win32 SendInput."""

    def __init__(self, dry_run: bool = not IS_WINDOWS) -> None:
        self.dry_run = dry_run or not IS_WINDOWS

    def execute(self, action: GestureAction) -> None:
        if action.kind == "scroll_v":
            self.scroll_vertical(int(action.value))
        elif action.kind == "scroll_h":
            self.scroll_horizontal(int(action.value))
        elif action.kind == "middle_click":
            self.mouse_click("middle")
        elif action.kind == "left_click":
            self.mouse_click("left")
        elif action.kind == "right_click":
            self.mouse_click("right")
        elif action.kind == "hotkey":
            self.send_hotkey(list(action.value))

    def scroll_vertical(self, delta: int) -> None:
        if delta == 0:
            return
        if self.dry_run:
            logger.debug("[DRY-RUN] scroll_v(%+d)", delta)
            return
        inp = INPUT(
            type=INPUT_MOUSE,
            mi=MOUSEINPUT(0, 0, ctypes.c_uint32(delta).value, MOUSEEVENTF_WHEEL, 0, MAGIC_EXTRA_INFO),
        )
        _SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))

    def scroll_horizontal(self, delta: int) -> None:
        if delta == 0:
            return
        if self.dry_run:
            logger.debug("[DRY-RUN] scroll_h(%+d)", delta)
            return
        inp = INPUT(
            type=INPUT_MOUSE,
            mi=MOUSEINPUT(0, 0, ctypes.c_uint32(delta).value, MOUSEEVENTF_HWHEEL, 0, MAGIC_EXTRA_INFO),
        )
        _SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))

    def mouse_click(self, button: str = "middle") -> None:
        if self.dry_run:
            logger.info("[DRY-RUN] %s_click()", button)
            return
        flags_map = {
            "left": (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP),
            "right": (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP),
            "middle": (MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP),
        }
        down_flag, up_flag = flags_map.get(button, (MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP))
        inputs = (INPUT * 2)(
            INPUT(type=INPUT_MOUSE, mi=MOUSEINPUT(0, 0, 0, down_flag, 0, MAGIC_EXTRA_INFO)),
            INPUT(type=INPUT_MOUSE, mi=MOUSEINPUT(0, 0, 0, up_flag, 0, MAGIC_EXTRA_INFO)),
        )
        _SendInput(2, inputs, ctypes.sizeof(INPUT))

    def send_hotkey(self, keys: List[str]) -> None:
        if not keys:
            return
        if self.dry_run:
            logger.info("[DRY-RUN] send_hotkey(%s)", "+".join(keys))
            return

        lower_keys = [k.lower() for k in keys]
        pre_events: List[INPUT] = []

        # If user triggered gesture via Alt + Touch Swipe, release Alt cleanly so Win+Tab / Win+D works
        if "alt" not in lower_keys and is_alt_pressed():
            ctrl_vk = VK_MAP["ctrl"]
            ctrl_scan = _user32.MapVirtualKeyW(ctrl_vk, 0)
            pre_events.append(INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(ctrl_vk, ctrl_scan, 0, 0, MAGIC_EXTRA_INFO)))
            pre_events.append(INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(ctrl_vk, ctrl_scan, KEYEVENTF_KEYUP, 0, MAGIC_EXTRA_INFO)))
            for alt_name in ("lalt", "ralt", "alt"):
                avk = VK_MAP[alt_name]
                ascan = _user32.MapVirtualKeyW(avk, 0)
                aflags = KEYEVENTF_KEYUP | (KEYEVENTF_EXTENDEDKEY if alt_name in EXTENDED_KEYS else 0)
                pre_events.append(INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(avk, ascan, aflags, 0, MAGIC_EXTRA_INFO)))

        if pre_events:
            arr_pre = (INPUT * len(pre_events))(*pre_events)
            _SendInput(len(pre_events), arr_pre, ctypes.sizeof(INPUT))
            time.sleep(0.012)

        down_events: List[INPUT] = []
        up_events: List[INPUT] = []
        for k in lower_keys:
            vk = VK_MAP.get(k)
            if vk is None:
                continue
            scan = _user32.MapVirtualKeyW(vk, 0)
            flags = KEYEVENTF_EXTENDEDKEY if k in EXTENDED_KEYS else 0
            down_events.append(INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(vk, scan, flags, 0, MAGIC_EXTRA_INFO)))

        for k in reversed(lower_keys):
            vk = VK_MAP.get(k)
            if vk is None:
                continue
            scan = _user32.MapVirtualKeyW(vk, 0)
            flags = KEYEVENTF_KEYUP | (KEYEVENTF_EXTENDEDKEY if k in EXTENDED_KEYS else 0)
            up_events.append(INPUT(type=INPUT_KEYBOARD, ki=KEYBDINPUT(vk, scan, flags, 0, MAGIC_EXTRA_INFO)))

        if down_events:
            arr_down = (INPUT * len(down_events))(*down_events)
            _SendInput(len(down_events), arr_down, ctypes.sizeof(INPUT))
            time.sleep(0.025)
            arr_up = (INPUT * len(up_events))(*up_events)
            _SendInput(len(up_events), arr_up, ctypes.sizeof(INPUT))
