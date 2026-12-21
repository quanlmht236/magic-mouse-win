"""
Apple Magic Mouse 2 (2015, A1657) & Magic Mouse 1 HID Protocol Parser.

Bit layout and constants verified against Linux kernel `drivers/hid/hid-magicmouse.c`.
Supports:
- Magic Mouse 2 (2015, Lightning): VID 0x004C (BT) / 0x05AC (USB), PID 0x0269
- Magic Mouse 2 (USB-C):           VID 0x004C (BT) / 0x05AC (USB), PID 0x0323
- Magic Mouse 1 (2009):            VID 0x05AC, PID 0x030D
"""

from __future__ import annotations

from dataclasses import dataclass, asdict
from typing import List, Optional, Tuple

# Vendor & Product IDs
BT_VENDOR_ID_APPLE = 0x004C
USB_VENDOR_ID_APPLE = 0x05AC

PID_MAGIC_MOUSE_1 = 0x030D
PID_MAGIC_MOUSE_2 = 0x0269       # Magic Mouse 2 (2015, A1657)
PID_MAGIC_MOUSE_2_USBC = 0x0323  # Magic Mouse 2 (USB-C)

SUPPORTED_DEVICES: List[Tuple[int, int, str]] = [
    (BT_VENDOR_ID_APPLE, PID_MAGIC_MOUSE_2, "Apple Magic Mouse 2 (2015 · Bluetooth)"),
    (USB_VENDOR_ID_APPLE, PID_MAGIC_MOUSE_2, "Apple Magic Mouse 2 (2015 · USB)"),
    (BT_VENDOR_ID_APPLE, PID_MAGIC_MOUSE_2_USBC, "Apple Magic Mouse 2 (USB-C · Bluetooth)"),
    (USB_VENDOR_ID_APPLE, PID_MAGIC_MOUSE_2_USBC, "Apple Magic Mouse 2 (USB-C · USB)"),
    (USB_VENDOR_ID_APPLE, PID_MAGIC_MOUSE_1, "Apple Magic Mouse 1 (Bluetooth)"),
]

# HID Report IDs
MOUSE1_REPORT_ID = 0x29
MOUSE2_REPORT_ID = 0x12
DOUBLE_REPORT_ID = 0xF7
BATTERY_FEATURE_REPORT_ID = 0x90

# Feature reports to enable multi-touch streaming
FEATURE_ENABLE_MT_MOUSE2 = bytes([0xF1, 0x02, 0x01])
FEATURE_ENABLE_MT_MOUSE1 = bytes([0xD7, 0x01])

# Touch states (from tdata[7] & 0xF0)
TOUCH_STATE_MASK = 0xF0
TOUCH_STATE_NONE = 0x00
TOUCH_STATE_START = 0x30
TOUCH_STATE_DRAG = 0x40

# Capacitive surface physical bounds (from hid-magicmouse.c)
MOUSE_MIN_X = -1100
MOUSE_MAX_X = 1258
MOUSE_MIN_Y = -1589
MOUSE_MAX_Y = 2047


def _sign_extend(value: int, bits: int) -> int:
    sign_bit = 1 << (bits - 1)
    return (value & (sign_bit - 1)) - (value & sign_bit)


@dataclass
class TouchPoint:
    id: int
    x: int              # Raw X in [-1100, 1258]
    y: int              # Raw Y in [-1589, 2047] (up is positive)
    nx: float           # Normalized X in [0.0, 1.0] (left -> right)
    ny: float           # Normalized Y in [0.0, 1.0] (top -> bottom)
    touch_major: int
    touch_minor: int
    size: int
    orientation: int    # -32..31
    state: int          # 0x00=none, 0x30=start, 0x40=drag
    down: bool

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class MousePacket:
    report_id: int
    left_button: bool
    right_button: bool
    dx: int
    dy: int
    touches: List[TouchPoint]
    raw_hex: str = ""

    def to_dict(self) -> dict:
        return {
            "report_id": self.report_id,
            "left_button": self.left_button,
            "right_button": self.right_button,
            "dx": self.dx,
            "dy": self.dy,
            "touches": [t.to_dict() for t in self.touches],
            "raw_hex": self.raw_hex,
        }


def normalize_coords(x: int, y: int) -> Tuple[float, float]:
    """Map raw Magic Mouse surface coordinates to [0.0, 1.0] UI space."""
    nx = (x - MOUSE_MIN_X) / (MOUSE_MAX_X - MOUSE_MIN_X)
    # Raw Y increases toward the top of the mouse; UI ny=0 is top, ny=1 is bottom
    ny = 1.0 - (y - MOUSE_MIN_Y) / (MOUSE_MAX_Y - MOUSE_MIN_Y)
    return (max(0.0, min(1.0, nx)), max(0.0, min(1.0, ny)))


def denormalize_coords(nx: float, ny: float) -> Tuple[int, int]:
    """Map normalized [0.0, 1.0] UI coordinates back to raw Magic Mouse units."""
    x = int(round(MOUSE_MIN_X + nx * (MOUSE_MAX_X - MOUSE_MIN_X)))
    y = int(round(MOUSE_MIN_Y + (1.0 - ny) * (MOUSE_MAX_Y - MOUSE_MIN_Y)))
    return x, y


def parse_touch_point(tdata: bytes) -> TouchPoint:
    """Decode an 8-byte Magic Mouse 1/2 touch record."""
    # Exact bit extraction matching Linux hid-magicmouse.c:
    # id = (tdata[6] << 2 | tdata[5] >> 6) & 0xf
    # x = (tdata[1] << 28 | tdata[0] << 20) >> 20
    # y = -((tdata[2] << 24 | tdata[1] << 16) >> 20)
    touch_id = ((tdata[6] << 2) | (tdata[5] >> 6)) & 0x0F

    x_12 = ((tdata[1] & 0x0F) << 8) | tdata[0]
    x = _sign_extend(x_12, 12)

    y_12 = (tdata[2] << 4) | ((tdata[1] & 0xF0) >> 4)
    y = -_sign_extend(y_12, 12)

    touch_major = tdata[3]
    touch_minor = tdata[4]
    size = tdata[5] & 0x3F
    orientation = (tdata[6] >> 2) - 32
    state = tdata[7] & TOUCH_STATE_MASK
    down = state != TOUCH_STATE_NONE

    nx, ny = normalize_coords(x, y)
    return TouchPoint(
        id=touch_id,
        x=x,
        y=y,
        nx=round(nx, 4),
        ny=round(ny, 4),
        touch_major=touch_major,
        touch_minor=touch_minor,
        size=size,
        orientation=orientation,
        state=state,
        down=down,
    )


def parse_hid_report(data: bytes) -> List[MousePacket]:
    """Parse a raw HID input report from Magic Mouse 2 (0x12) or Magic Mouse 1 (0x29)."""
    if not data:
        return []

    report_id = data[0]

    # Handle bundled double reports (0xF7)
    if report_id == DOUBLE_REPORT_ID:
        if len(data) < 2:
            return []
        first_len = data[1]
        if len(data) < first_len + 2:
            return []
        packets = parse_hid_report(data[2 : 2 + first_len])
        packets.extend(parse_hid_report(data[2 + first_len :]))
        return packets

    if report_id == MOUSE2_REPORT_ID:
        # Magic Mouse 2 (2015, A1657): header is 14 bytes + 8*N touch records.
        # On Windows (hidclass.sys), buffers are padded with trailing 0x00 bytes to a fixed
        # report length (e.g. 64 or 96 bytes), so (size - 14) % 8 is NOT necessarily 0.
        size = len(data)
        if size < 8:
            return []
        clicks = data[1]
        dx = int.from_bytes(data[2:4], byteorder="little", signed=True)
        dy = int.from_bytes(data[4:6], byteorder="little", signed=True)

        touches: List[TouchPoint] = []
        if size >= 22:
            npoints = min(15, (size - 14) // 8)
            for i in range(npoints):
                offset = 14 + i * 8
                chunk = data[offset : offset + 8]
                if not any(chunk):
                    continue
                tp = parse_touch_point(chunk)
                if tp.down:
                    touches.append(tp)

        return [
            MousePacket(
                report_id=report_id,
                left_button=bool(clicks & 0x01),
                right_button=bool(clicks & 0x02),
                dx=dx,
                dy=dy,
                touches=touches,
                raw_hex=data.hex(" ").upper(),
            )
        ]

    if report_id == MOUSE1_REPORT_ID:
        # Magic Mouse 1: 6-byte header + 8*N bytes (also allow Windows trailing zero padding)
        size = len(data)
        if size < 6:
            return []
        npoints = min(15, (size - 6) // 8)

        dx_raw = ((data[3] & 0x0C) << 6) | data[1]
        dy_raw = ((data[3] & 0x30) << 4) | data[2]
        dx = _sign_extend(dx_raw, 10)
        dy = _sign_extend(dy_raw, 10)
        clicks = data[3]

        touches = []
        for i in range(npoints):
            offset = 6 + i * 8
            chunk = data[offset : offset + 8]
            if not any(chunk):
                continue
            tp = parse_touch_point(chunk)
            if tp.down:
                touches.append(tp)

        return [
            MousePacket(
                report_id=report_id,
                left_button=bool(clicks & 0x01),
                right_button=bool(clicks & 0x02),
                dx=dx,
                dy=dy,
                touches=touches,
                raw_hex=data.hex(" ").upper(),
            )
        ]

    return []


def encode_mouse2_report(
    touches: List[TouchPoint],
    left_button: bool = False,
    right_button: bool = False,
    dx: int = 0,
    dy: int = 0,
) -> bytes:
    """
    Encode TouchPoints back into a valid Magic Mouse 2 (0x12) HID report.
    Useful for unit testing and simulator telemetry verification.
    """
    header = bytearray(14)
    header[0] = MOUSE2_REPORT_ID
    header[1] = (1 if left_button else 0) | (2 if right_button else 0)
    header[2:4] = int(dx).to_bytes(2, byteorder="little", signed=True)
    header[4:6] = int(dy).to_bytes(2, byteorder="little", signed=True)

    payload = bytearray(header)
    for tp in touches:
        tdata = bytearray(8)
        x_12 = tp.x & 0xFFF
        y_12 = (-tp.y) & 0xFFF
        tdata[0] = x_12 & 0xFF
        tdata[1] = ((x_12 >> 8) & 0x0F) | ((y_12 & 0x0F) << 4)
        tdata[2] = (y_12 >> 4) & 0xFF
        tdata[3] = tp.touch_major & 0xFF
        tdata[4] = tp.touch_minor & 0xFF
        tdata[5] = (tp.size & 0x3F) | ((tp.id & 0x03) << 6)
        tdata[6] = ((tp.id >> 2) & 0x03) | (((tp.orientation + 32) & 0x3F) << 2)
        tdata[7] = tp.state & TOUCH_STATE_MASK
        payload.extend(tdata)

    return bytes(payload)
