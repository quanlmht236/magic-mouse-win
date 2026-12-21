"""
HID Reader & Battery Monitor for Apple Magic Mouse 2 (2015, A1657) on Windows.

Uses `hidapi` (`hid` package) to:
1. Discover connected Magic Mouse 2 (VID 0x004C / 0x05AC, PID 0x0269) or Magic Mouse 1.
2. Open the vendor/multitouch HID interface and send the feature report
   `[0xF1, 0x02, 0x01]` to enable raw multi-touch packet streaming (Report ID 0x12).
3. Read raw reports in a background thread and push decoded `MousePacket` objects
   to an asyncio callback.
4. Poll battery percentage via HID Feature Report 0x90 and Windows Bluetooth PnP
   Device Properties (`DEVPKEY_Bluetooth_BatteryLevel`) as fallback.
"""

from __future__ import annotations

import logging
import subprocess
import sys
import threading
import time
from typing import Callable, Optional, Tuple

from protocol import (
    BATTERY_FEATURE_REPORT_ID,
    FEATURE_ENABLE_MT_MOUSE1,
    FEATURE_ENABLE_MT_MOUSE2,
    PID_MAGIC_MOUSE_1,
    SUPPORTED_DEVICES,
    MousePacket,
    parse_hid_report,
)

logger = logging.getLogger("magictouch.hid_reader")

try:
    import hid  # type: ignore
    HAS_HIDAPI = True
except ImportError:
    hid = None
    HAS_HIDAPI = False


def query_windows_bt_battery() -> Optional[int]:
    """Read Bluetooth battery level via Windows PnP PowerShell property (Windows 10/11)."""
    if sys.platform != "win32":
        return None
    ps_cmd = (
        "Get-PnpDevice -Class Bluetooth -Status OK -ErrorAction SilentlyContinue | "
        "Where-Object { $_.FriendlyName -match 'Magic Mouse' } | "
        "ForEach-Object { "
        "(Get-PnpDeviceProperty -InstanceId $_.InstanceId "
        "-KeyName '{104EA319-6EE2-4701-BD47-8DDBF425BBE5} 2' -ErrorAction SilentlyContinue).Data "
        "} | Select-Object -First 1"
    )
    try:
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_cmd],
            capture_output=True,
            text=True,
            timeout=3,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        out = res.stdout.strip()
        if out.isdigit():
            val = int(out)
            if 0 <= val <= 100:
                return val
    except Exception:
        pass
    return None


class MagicMouseHIDReader:
    """Background HID reader with auto-reconnect and battery polling."""

    def __init__(
        self,
        on_packet: Callable[[MousePacket], None],
        on_status_change: Callable[[dict], None],
    ) -> None:
        self._on_packet = on_packet
        self._on_status_change = on_status_change
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None

        self.connected: bool = False
        self.device_name: str = "Chưa kết nối Magic Mouse"
        self.vid: Optional[int] = None
        self.pid: Optional[int] = None
        self.battery: Optional[int] = None
        self.error: Optional[str] = None
        self._last_battery_poll: float = 0.0

    def status_dict(self) -> dict:
        return {
            "connected": self.connected,
            "has_hidapi": HAS_HIDAPI,
            "platform": sys.platform,
            "device_name": self.device_name,
            "vid": f"0x{self.vid:04X}" if self.vid is not None else None,
            "pid": f"0x{self.pid:04X}" if self.pid is not None else None,
            "battery": self.battery,
            "error": self.error,
        }

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run_loop, name="MagicMouseHIDReader", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread:
            self._thread.join(timeout=2.0)

    def _find_device(self) -> Optional[Tuple[dict, str]]:
        if not HAS_HIDAPI or hid is None:
            return None

        # Prefer vendor-defined / multitouch collections (usage_page >= 0xFF00)
        # because Windows allows opening them without exclusive mouse lock.
        candidates = []
        for vid, pid, label in SUPPORTED_DEVICES:
            try:
                infos = hid.enumerate(vid, pid)
            except Exception:
                continue
            for info in infos:
                usage_page = info.get("usage_page", 0)
                score = 2 if usage_page >= 0xFF00 else 1
                candidates.append((score, info, label))

        if not candidates:
            return None
        candidates.sort(key=lambda item: item[0], reverse=True)
        _, best_info, best_label = candidates[0]
        return best_info, best_label

    def _enable_multitouch(self, dev, pid: int) -> None:
        feature = FEATURE_ENABLE_MT_MOUSE1 if pid == PID_MAGIC_MOUSE_1 else FEATURE_ENABLE_MT_MOUSE2
        try:
            dev.send_feature_report(feature)
            logger.info("Sent multitouch enable feature report: %s", feature.hex(" "))
        except Exception as exc:
            # Per hid-magicmouse.c, some firmware returns EIO even when MT activates.
            logger.debug("Feature report returned non-fatal warning: %s", exc)

    def _poll_battery(self, dev) -> None:
        now = time.monotonic()
        if now - self._last_battery_poll < 30.0:
            return
        self._last_battery_poll = now

        # Try HID Feature Report 0x90 first
        try:
            rep = dev.get_feature_report(BATTERY_FEATURE_REPORT_ID, 4)
            if rep and len(rep) >= 3 and 0 <= rep[2] <= 100:
                if self.battery != rep[2]:
                    self.battery = int(rep[2])
                    self._on_status_change(self.status_dict())
                return
        except Exception:
            pass

        # Fallback: Windows Bluetooth PnP battery property
        bt_bat = query_windows_bt_battery()
        if bt_bat is not None and bt_bat != self.battery:
            self.battery = bt_bat
            self._on_status_change(self.status_dict())

    def _run_loop(self) -> None:
        if not HAS_HIDAPI:
            self.error = "Chưa cài thư viện `hidapi` (chạy: pip install hidapi)"
            self._on_status_change(self.status_dict())
            return

        while not self._stop_event.is_set():
            found = self._find_device()
            if not found:
                if self.connected:
                    self.connected = False
                    self.device_name = "Đã ngắt kết nối Magic Mouse"
                    self.vid = None
                    self.pid = None
                    self._on_status_change(self.status_dict())
                self._stop_event.wait(1.5)
                continue

            info, label = found
            dev = None
            try:
                dev = hid.device()
                dev.open_path(info["path"])
                dev.set_nonblocking(False)

                self.vid = info["vendor_id"]
                self.pid = info["product_id"]
                self.device_name = info.get("product_string") or label
                self.error = None
                self.connected = True

                self._enable_multitouch(dev, self.pid)
                self._last_battery_poll = 0.0
                self._poll_battery(dev)
                self._on_status_change(self.status_dict())
                logger.info(
                    "Connected to %s (VID=0x%04X PID=0x%04X usage_page=0x%04X usage=0x%04X)",
                    self.device_name,
                    self.vid,
                    self.pid,
                    info.get("usage_page", 0),
                    info.get("usage", 0),
                )

                got_touch_packet = False
                connected_at = time.monotonic()
                retried_mt = False

                while not self._stop_event.is_set():
                    raw = dev.read(128, timeout_ms=250)
                    if raw:
                        packets = parse_hid_report(bytes(raw))
                        for pkt in packets:
                            if pkt.touches and not got_touch_packet:
                                got_touch_packet = True
                                logger.info("Receiving multi-touch packets (Report 0x%02X)!", pkt.report_id)
                            self._on_packet(pkt)
                    elif not got_touch_packet and not retried_mt and (time.monotonic() - connected_at) >= 0.5:
                        retried_mt = True
                        self._enable_multitouch(dev, self.pid)
                    self._poll_battery(dev)

            except Exception as exc:
                logger.warning("HID connection lost: %s", exc)
                self.connected = False
                self.error = str(exc)
                self._on_status_change(self.status_dict())
                self._stop_event.wait(1.5)
            finally:
                if dev is not None:
                    try:
                        dev.close()
                    except Exception:
                        pass
