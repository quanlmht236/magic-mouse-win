"""
HID Reader & Battery Monitor for Apple Magic Mouse 2 (2015, A1657) on Windows.

Opens ALL accessible HID collections of the Magic Mouse 2 simultaneously so that:
1. Feature Report `0xF1 0x02 0x01` is delivered to the exact collection that owns it.
2. Input Report `0x12` (or `0x29` / `0xF7`) is captured regardless of which
   `usage_page` / `usage` collection Windows `hidclass.sys` routes it to.
3. Logs all discovered collections and first received raw packet for instant diagnostics.
"""

from __future__ import annotations

import logging
import subprocess
import sys
import threading
import time
from typing import Callable, List, Optional, Tuple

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
    """Multi-collection HID reader with auto-reconnect and battery polling."""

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

    def _find_all_collections(self) -> List[Tuple[dict, str]]:
        if not HAS_HIDAPI or hid is None:
            return []

        found: List[Tuple[dict, str]] = []
        for vid, pid, label in SUPPORTED_DEVICES:
            try:
                infos = hid.enumerate(vid, pid)
            except Exception:
                continue
            for info in infos:
                found.append((info, label))
        return found

    def _enable_multitouch_all(self, handles: List[Tuple[object, dict]], pid: int) -> None:
        primary = FEATURE_ENABLE_MT_MOUSE1 if pid == PID_MAGIC_MOUSE_1 else FEATURE_ENABLE_MT_MOUSE2
        reports = [primary, FEATURE_ENABLE_MT_MOUSE1] if pid != PID_MAGIC_MOUSE_1 else [primary]
        for dev, info in handles:
            up = info.get("usage_page", 0)
            us = info.get("usage", 0)
            for rep in reports:
                try:
                    res = dev.send_feature_report(rep)
                    if res >= 0:
                        logger.info(
                            "Sent MT feature [%s] -> usage_page=0x%04X usage=0x%04X (ret=%s)",
                            rep.hex(" "), up, us, res,
                        )
                        break
                except Exception:
                    pass

    def _poll_battery(self, handles: List[Tuple[object, dict]]) -> None:
        now = time.monotonic()
        if now - self._last_battery_poll < 30.0:
            return
        self._last_battery_poll = now

        for dev, _ in handles:
            try:
                rep = dev.get_feature_report(BATTERY_FEATURE_REPORT_ID, 4)
                if rep and len(rep) >= 3 and 0 <= rep[2] <= 100:
                    if self.battery != rep[2]:
                        self.battery = int(rep[2])
                        self._on_status_change(self.status_dict())
                    return
            except Exception:
                pass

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
            collections = self._find_all_collections()
            if not collections:
                if self.connected:
                    self.connected = False
                    self.device_name = "Đã ngắt kết nối Magic Mouse"
                    self.vid = None
                    self.pid = None
                    self._on_status_change(self.status_dict())
                self._stop_event.wait(1.5)
                continue

            # Log all discovered HID collections for diagnostics
            logger.info("Found %d HID collection(s) for Magic Mouse:", len(collections))
            for idx, (info, _) in enumerate(collections):
                logger.info(
                    "  [%d] VID=0x%04X PID=0x%04X usage_page=0x%04X usage=0x%04X iface=%s",
                    idx,
                    info.get("vendor_id", 0),
                    info.get("product_id", 0),
                    info.get("usage_page", 0),
                    info.get("usage", 0),
                    info.get("interface_number", -1),
                )

            handles: List[Tuple[object, dict]] = []
            primary_info, primary_label = collections[0]
            try:
                for info, _ in collections:
                    # Windows exclusively locks Generic Desktop Mouse (0x0001:0x0002) for reading;
                    # skip it so we don't trigger a read-error reconnect loop.
                    if info.get("usage_page", 0) == 0x0001:
                        continue
                    try:
                        d = hid.device()
                        d.open_path(info["path"])
                        d.set_nonblocking(True)
                        handles.append((d, info))
                        logger.info(
                            "  -> Opened collection usage_page=0x%04X usage=0x%04X",
                            info.get("usage_page", 0),
                            info.get("usage", 0),
                        )
                    except Exception as exc:
                        logger.info(
                            "  -> Skipped collection usage_page=0x%04X usage=0x%04X (%s)",
                            info.get("usage_page", 0),
                            info.get("usage", 0),
                            exc,
                        )

                if not handles:
                    self.error = "Không mở được HID collection nào của Magic Mouse"
                    self._on_status_change(self.status_dict())
                    self._stop_event.wait(2.0)
                    continue

                self.vid = primary_info["vendor_id"]
                self.pid = primary_info["product_id"]
                self.device_name = primary_info.get("product_string") or primary_label
                self.error = None
                self.connected = True

                self._enable_multitouch_all(handles, self.pid)
                self._last_battery_poll = 0.0
                self._poll_battery(handles)
                self._on_status_change(self.status_dict())

                seen_raw_ids = set()
                got_touch_packet = False
                connected_at = time.monotonic()
                retried_mt = False
                last_device_check = connected_at

                while not self._stop_event.is_set():
                    had_data = False
                    for dev, info in handles:
                        try:
                            raw = dev.read(128)
                        except Exception as exc:
                            raise RuntimeError(f"Read failed on 0x{info.get('usage_page', 0):04X}: {exc}")
                        if raw:
                            had_data = True
                            raw_bytes = bytes(raw)
                            rid = raw_bytes[0]
                            key = (info.get("usage_page", 0), info.get("usage", 0), rid)
                            if key not in seen_raw_ids:
                                seen_raw_ids.add(key)
                                logger.info(
                                    "First packet on usage_page=0x%04X usage=0x%04X: Report=0x%02X len=%d hex=%s",
                                    key[0], key[1], rid, len(raw_bytes), raw_bytes[:20].hex(" ").upper(),
                                )
                            packets = parse_hid_report(raw_bytes)
                            for pkt in packets:
                                if pkt.touches and not got_touch_packet:
                                    got_touch_packet = True
                                    logger.info("Multi-touch streaming active (Report 0x%02X)!", pkt.report_id)
                                self._on_packet(pkt)

                    now = time.monotonic()
                    if not got_touch_packet and not retried_mt and (now - connected_at) >= 0.8:
                        retried_mt = True
                        self._enable_multitouch_all(handles, self.pid)

                    if now - last_device_check >= 3.0:
                        last_device_check = now
                        if not self._find_all_collections():
                            raise RuntimeError("Magic Mouse disconnected")

                    self._poll_battery(handles)
                    if not had_data:
                        time.sleep(0.004)

            except Exception as exc:
                logger.warning("HID connection lost: %s", exc)
                self.connected = False
                self.error = str(exc)
                self._on_status_change(self.status_dict())
                self._stop_event.wait(1.5)
            finally:
                for dev, _ in handles:
                    try:
                        dev.close()
                    except Exception:
                        pass
