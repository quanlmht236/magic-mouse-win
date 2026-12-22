"""Unit tests for Magic Mouse 2 (2015) HID protocol, Axis Lock, Per-App Profiles & gestures."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from gestures import DriverConfig, GestureEngine
from protocol import (
    MOUSE2_REPORT_ID,
    TOUCH_STATE_DRAG,
    TOUCH_STATE_START,
    TouchPoint,
    encode_mouse2_report,
    normalize_coords,
    parse_hid_report,
)


def make_tp(tid: int, x: int, y: int, state: int = TOUCH_STATE_DRAG, size: int = 16) -> TouchPoint:
    nx, ny = normalize_coords(x, y)
    return TouchPoint(
        id=tid, x=x, y=y, nx=nx, ny=ny,
        touch_major=24, touch_minor=18, size=size, orientation=0, state=state, down=True,
    )


class TestMagicMouse2Protocol(unittest.TestCase):
    def test_roundtrip_mouse2_report(self):
        t1 = make_tp(1, -420, 810, TOUCH_STATE_START, size=18)
        t2 = make_tp(2, 512, -320, TOUCH_STATE_DRAG, size=14)
        raw = encode_mouse2_report([t1, t2], left_button=True, right_button=False, dx=-15, dy=27)
        self.assertEqual(raw[0], MOUSE2_REPORT_ID)
        packets = parse_hid_report(raw)
        self.assertEqual(len(packets), 1)
        self.assertEqual(packets[0].touches[0].x, -420)
        self.assertEqual(packets[0].touches[1].y, -320)

    def test_windows_padded_mouse2_report(self):
        t1 = make_tp(1, -300, 100, TOUCH_STATE_START)
        t2 = make_tp(2, 0, 120, TOUCH_STATE_DRAG)
        t3 = make_tp(3, 300, 100, TOUCH_STATE_DRAG)
        raw = encode_mouse2_report([t1, t2, t3])
        # Pad to 64 bytes like Windows hidclass.sys does (64 - 14 = 50, NOT divisible by 8!)
        padded = raw + bytes(64 - len(raw))
        self.assertEqual(len(padded), 64)
        packets = parse_hid_report(padded)
        self.assertEqual(len(packets), 1)
        self.assertEqual(len(packets[0].touches), 3)
        self.assertEqual(packets[0].touches[2].x, 300)


class TestGestureEngine(unittest.TestCase):
    def test_smooth_scroll_axis_lock_and_momentum(self):
        engine = GestureEngine(DriverConfig(natural_scroll=True, scroll_speed=40, scroll_axis_lock=True, momentum_enabled=True))
        p1 = parse_hid_report(encode_mouse2_report([make_tp(1, 0, 0, TOUCH_STATE_START)]))[0]
        # Strong vertical move + slight horizontal jitter (should be locked to vertical!)
        p2 = parse_hid_report(encode_mouse2_report([make_tp(1, 35, 350, TOUCH_STATE_DRAG)]))[0]
        p3 = parse_hid_report(encode_mouse2_report([]))[0]

        engine.process_packet(p1, now=1.00)
        acts = engine.process_packet(p2, now=1.02)
        self.assertTrue(any(a.kind == "scroll_v" for a in acts))
        self.assertFalse(any(a.kind == "scroll_h" for a in acts))

        engine.process_packet(p3, now=1.04)
        mom_acts = engine.tick_momentum(1.0 / 60.0)
        self.assertTrue(any(a.kind == "scroll_v" and a.source == "momentum" for a in mom_acts))

    def test_center_zone_middle_click(self):
        engine = GestureEngine(DriverConfig(middle_click_mode="center_click", middle_zone_width=350))
        pkt = parse_hid_report(encode_mouse2_report([make_tp(1, 100, 200, TOUCH_STATE_START)], left_button=True))[0]
        acts = engine.process_packet(pkt, now=1.0)
        self.assertTrue(any(a.kind == "middle_click" for a in acts))

    def test_per_app_profile_override(self):
        engine = GestureEngine(DriverConfig(per_app_enabled=True, swipe_2f_horizontal="browser_nav", swipe_threshold=400))
        p1 = parse_hid_report(encode_mouse2_report([make_tp(1, -200, 0, TOUCH_STATE_START), make_tp(2, 100, 0, TOUCH_STATE_START)]))[0]
        p2 = parse_hid_report(encode_mouse2_report([make_tp(1, 300, 10, TOUCH_STATE_DRAG), make_tp(2, 600, 10, TOUCH_STATE_DRAG)]))[0]

        # In Microsoft Excel, default profile disables 2-finger swipe
        engine.process_packet(p1, now=2.0, window_title="Budget.xlsx - Microsoft Excel")
        acts_excel = engine.process_packet(p2, now=2.08, window_title="Budget.xlsx - Microsoft Excel")
        self.assertEqual(engine.active_profile, "excel")
        self.assertEqual(len(acts_excel), 0)

        # In Chrome, 2-finger swipe triggers Forward (Alt+Right)
        engine.process_packet(parse_hid_report(encode_mouse2_report([]))[0], now=2.2)
        engine.process_packet(p1, now=3.0, window_title="GitHub - Google Chrome")
        acts_chrome = engine.process_packet(p2, now=3.08, window_title="GitHub - Google Chrome")
        self.assertEqual(engine.active_profile, "browser")
        self.assertTrue(any(a.kind == "hotkey" and a.value == ["alt", "right"] for a in acts_chrome))

    def test_three_finger_swipe_up_task_view(self):
        engine = GestureEngine(DriverConfig(swipe_3f_up="task_view", swipe_threshold=400))
        p1 = parse_hid_report(encode_mouse2_report([
            make_tp(1, -300, -200, TOUCH_STATE_START),
            make_tp(2, 0, -180, TOUCH_STATE_START),
            make_tp(3, 300, -200, TOUCH_STATE_START),
        ]))[0]
        p2 = parse_hid_report(encode_mouse2_report([
            make_tp(1, -290, 350, TOUCH_STATE_DRAG),
            make_tp(2, 10, 370, TOUCH_STATE_DRAG),
            make_tp(3, 310, 350, TOUCH_STATE_DRAG),
        ]))[0]
        engine.process_packet(p1, now=3.0)
        acts = engine.process_packet(p2, now=3.09)
        self.assertTrue(any(a.kind == "hotkey" and a.value == ["win", "tab"] for a in acts))


class TestBootCampEnhancer(unittest.TestCase):
    def test_wheel_natural_scroll_and_momentum(self):
        from win_mouse_hook import BootCampGestureProcessor

        proc = BootCampGestureProcessor(DriverConfig(natural_scroll=True, scroll_speed=32, momentum_enabled=True))
        act = proc.handle_wheel(False, 120, now=1.0)
        self.assertIsNotNone(act)
        self.assertEqual(act.kind, "scroll_v")
        self.assertLess(act.value, 0)  # Flipped for natural scroll

        # Momentum ticks after finger stops (> 65ms gap)
        mom = proc.tick_momentum(1.0 / 60.0, now=1.10)
        self.assertTrue(any(a.kind == "scroll_v" and a.source == "momentum" for a in mom))

    def test_touch_hswipe_gesture_vs_excel_scroll_and_axis_lock(self):
        from win_mouse_hook import BootCampGestureProcessor

        proc = BootCampGestureProcessor(
            DriverConfig(touch_hswipe_gesture=True, swipe_2f_horizontal="browser_nav", swipe_threshold=200)
        )

        # 1. Bare horizontal touch swipe in Chrome -> Back (Alt+Left) without any button press!
        a1 = proc.handle_wheel(True, -50, window_title="Docs - Google Chrome", now=2.00)
        self.assertEqual(a1.kind, "suppress")
        a2 = proc.handle_wheel(True, -60, window_title="Docs - Google Chrome", now=2.03)
        self.assertEqual(a2.kind, "hotkey")
        self.assertEqual(a2.value, ["alt", "left"])

        # 2. In Excel, bare horizontal touch swipe automatically scrolls spreadsheet horizontally!
        a_excel = proc.handle_wheel(True, 80, window_title="Report.xlsx - Microsoft Excel", now=3.00)
        self.assertEqual(a_excel.kind, "scroll_h")

        # 3. Vertical scroll locks axis to 'v' and blocks stray horizontal jitter from firing Back/Forward
        proc.handle_wheel(False, -120, window_title="News - Google Chrome", now=4.00)
        stray_h = proc.handle_wheel(True, -120, window_title="News - Google Chrome", now=4.02)
        self.assertEqual(stray_h.kind, "suppress")

    def test_alt_touch_swipe_triggers_3f_gestures(self):
        from win_mouse_hook import BootCampGestureProcessor

        proc = BootCampGestureProcessor(
            DriverConfig(alt_touch_gestures=True, swipe_3f_up="task_view", swipe_3f_horizontal="virtual_desktop", swipe_threshold=200)
        )

        # Alt + vertical touch swipe up -> Task View (Win+Tab)
        proc.handle_wheel(False, 55, now=5.00, alt_held=True)
        act_up = proc.handle_wheel(False, 55, now=5.02, alt_held=True)
        self.assertEqual(act_up.kind, "hotkey")
        self.assertEqual(act_up.value, ["win", "tab"])

        # Alt + horizontal touch swipe left -> Next Virtual Desktop (Win+Ctrl+Right) even in Excel
        proc.handle_wheel(True, -55, window_title="Budget.xlsx - Excel", now=6.00, alt_held=True)
        act_desk = proc.handle_wheel(True, -55, window_title="Budget.xlsx - Excel", now=6.02, alt_held=True)
        self.assertEqual(act_desk.kind, "hotkey")
        self.assertEqual(act_desk.value, ["win", "ctrl", "right"])

    def test_right_click_passthrough_vs_chord_and_swipe(self):
        from win_mouse_hook import BootCampGestureProcessor

        proc = BootCampGestureProcessor(DriverConfig(bootcamp_right_gestures=True, swipe_3f_up="task_view"))

        # Quick right-click -> normal right_click passthrough
        swallow, imm = proc.handle_rbutton_down(500, 500, now=1.0)
        self.assertTrue(swallow)
        self.assertIsNone(imm)
        self.assertIsNone(proc.handle_mouse_move(505, 503))
        rc = proc.handle_rbutton_up()
        self.assertIsNotNone(rc)
        self.assertEqual(rc.kind, "right_click")

        # Right + Left chord -> middle_click
        proc.handle_rbutton_down(500, 500, now=2.0)
        mc = proc.handle_lbutton_down(now=2.05)
        self.assertIsNotNone(mc)
        self.assertEqual(mc.kind, "middle_click")
        proc.handle_lbutton_up()
        self.assertIsNone(proc.handle_rbutton_up())

        # Right-hold + drag up -> Win+Tab (Task View)
        proc.handle_rbutton_down(500, 500, now=3.0)
        up_act = proc.handle_mouse_move(502, 410)
        self.assertIsNotNone(up_act)
        self.assertEqual(up_act.value, ["win", "tab"])
        self.assertIsNone(proc.handle_rbutton_up())

        # Right-hold + drag left -> Next Virtual Desktop (Win+Ctrl+Right), distinct from bare swipe Back!
        proc.handle_rbutton_down(500, 500, now=4.0)
        desk_act = proc.handle_mouse_move(410, 502)
        self.assertIsNotNone(desk_act)
        self.assertEqual(desk_act.value, ["win", "ctrl", "right"])
        self.assertIsNone(proc.handle_rbutton_up())

        # Right-hold + swipe finger UP on glass surface (without moving mouse!) -> Win+Tab (Task View)
        proc.handle_rbutton_down(500, 500, now=5.0)
        proc.handle_wheel(False, 60, now=5.02)
        glass_up = proc.handle_wheel(False, 60, now=5.04)
        self.assertIsNotNone(glass_up)
        self.assertEqual(glass_up.value, ["win", "tab"])
        self.assertIsNone(proc.handle_rbutton_up())

    def test_glass_sensitivity_deadzone_and_move_guard(self):
        from win_mouse_hook import BootCampGestureProcessor

        # 1. Deadzone filters resting-finger micro-jitter, then unlocks smoothly
        proc_dz = BootCampGestureProcessor(DriverConfig(glass_deadzone=20, glass_sensitivity=100, momentum_enabled=True))
        jitter = proc_dz.handle_wheel(False, 12, now=1.00)
        self.assertEqual(jitter.kind, "suppress")  # 12 <= 20 * 1.6 (32)
        unlocked = proc_dz.handle_wheel(False, 30, now=1.03)
        self.assertEqual(unlocked.kind, "scroll_v")
        # Once unlocked, even fine 4-unit slow scroll passes smoothly!
        fine = proc_dz.handle_wheel(False, 4, now=1.05)
        self.assertEqual(fine.kind, "scroll_v")
        self.assertEqual(fine.value, 4)

        # 2. High glass sensitivity (200%) doubles scroll delta & triggers horizontal swipe on tiny flick
        proc_hi = BootCampGestureProcessor(
            DriverConfig(glass_deadzone=0, glass_sensitivity=200, hswipe_sensitivity=150, swipe_threshold=220)
        )
        sc = proc_hi.handle_wheel(False, 40, now=2.00)
        self.assertEqual(sc.kind, "scroll_v")
        self.assertEqual(sc.value, 80)  # 40 * 2.0

        # Tiny 35-unit horizontal touch flick fires Back immediately at 200% * 150% sensitivity!
        sw = proc_hi.handle_wheel(True, -35, window_title="Docs - Google Chrome", now=3.00)
        self.assertEqual(sw.kind, "hotkey")
        self.assertEqual(sw.value, ["alt", "left"])

        # 3. Fast cursor move suppresses accidental new touch scroll until intentional swipe
        proc_mv = BootCampGestureProcessor(DriverConfig(glass_deadzone=4, suppress_touch_on_move=True))
        proc_mv.track_cursor_move(100, 100, now=4.00)
        proc_mv.track_cursor_move(160, 120, now=4.02)  # 63px fast move
        accidental = proc_mv.handle_wheel(False, 24, now=4.04)
        self.assertEqual(accidental.kind, "suppress")


if __name__ == "__main__":
    unittest.main()
