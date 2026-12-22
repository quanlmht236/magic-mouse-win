"""
MagicTouch Win — Local Companion Driver Server (Magic Utilities style).

- Serves the Web App Control Panel on http://127.0.0.1:8765
- Streams real-time multi-touch telemetry, battery, active profile & gesture events over WebSocket
- Detects active foreground Windows app for Per-App Profiles
- Supports Windows Auto-Start toggle & Windows System Tray icon
"""

from __future__ import annotations

import asyncio
import json
import logging
import mimetypes
import os
import sys
import time
from pathlib import Path
from typing import Set

from gestures import DriverConfig, GestureAction, GestureEngine
from hid_reader import MagicMouseHIDReader
from protocol import MousePacket, TouchPoint, denormalize_coords, encode_mouse2_report, parse_hid_report
from tray import start_tray_icon
from win_input import IS_WINDOWS, WindowsInputInjector, get_active_window_title
from win_mouse_hook import WindowsMouseHook
from win_startup import is_startup_enabled, set_startup_enabled

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("magictouch.server")

if getattr(sys, "frozen", False):
    ROOT_DIR = Path(sys._MEIPASS)  # type: ignore[attr-defined]
    CONFIG_PATH = Path(sys.executable).resolve().parent / "config.json"
else:
    ROOT_DIR = Path(__file__).resolve().parent.parent
    CONFIG_PATH = ROOT_DIR / "config.json"

WEB_DIR = ROOT_DIR / "web"
HOST = os.environ.get("MAGICTOUCH_HOST", "127.0.0.1")
PORT = int(os.environ.get("MAGICTOUCH_PORT", "8765"))


def load_config() -> DriverConfig:
    if CONFIG_PATH.exists():
        try:
            data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            if data.get("config_version", 1) < 3:
                if data.get("config_version", 1) < 2:
                    data["natural_scroll"] = False
                    data["swipe_threshold"] = min(int(data.get("swipe_threshold", 220)), 240)
                data["config_version"] = 3
                data["touch_hswipe_gesture"] = True
                data["alt_touch_gestures"] = True
                data["bootcamp_right_gestures"] = True
                cfg = DriverConfig.from_dict(data)
                save_config(cfg)
                return cfg
            return DriverConfig.from_dict(data)
        except Exception as exc:
            logger.warning("Failed to load config.json, using defaults: %s", exc)
    return DriverConfig()


def save_config(cfg: DriverConfig) -> None:
    try:
        CONFIG_PATH.write_text(json.dumps(cfg.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8")
    except Exception as exc:
        logger.warning("Failed to save config.json: %s", exc)


class MagicTouchServer:
    def __init__(self) -> None:
        self.config = load_config()
        self.engine = GestureEngine(self.config)
        self.injector = WindowsInputInjector()
        self.clients: Set[object] = set()
        self.loop: asyncio.AbstractEventLoop | None = None
        self.packet_count = 0
        self.hz = 0
        self._last_hz_ts = time.monotonic()
        self._last_win_poll = 0.0
        self._active_window_title = ""
        self._last_hook_telemetry_ts = 0.0
        self._virtual_nx = 0.5
        self._virtual_ny = 0.35

        self.reader = MagicMouseHIDReader(
            on_packet=self._on_hid_packet_threadsafe,
            on_status_change=self._on_status_change_threadsafe,
        )
        self.mouse_hook = WindowsMouseHook(
            config=self.config,
            injector=self.injector,
            on_action=self._on_hook_action_threadsafe,
            on_touch_activity=self._on_hook_touch_activity_threadsafe,
        )

    def _on_hook_action_threadsafe(self, act: GestureAction) -> None:
        if self.loop is not None and self.clients:
            asyncio.run_coroutine_threadsafe(
                self.broadcast(
                    {
                        "type": "actions",
                        "data": [{"kind": act.kind, "value": act.value, "label": act.label, "source": act.source}],
                    }
                ),
                self.loop,
            )

    def _on_hook_touch_activity_threadsafe(self, hz: int, is_horiz: bool, raw_delta: int) -> None:
        if self.loop is None or not self.clients:
            return
        now = time.monotonic()
        if now - self._last_hook_telemetry_ts < 0.030:
            return
        self._last_hook_telemetry_ts = now

        if is_horiz:
            self._virtual_nx = max(0.18, min(0.82, 0.5 + (raw_delta / 240.0)))
            self._virtual_ny = 0.34
        else:
            self._virtual_nx = 0.5
            self._virtual_ny = max(0.16, min(0.58, 0.36 - (raw_delta / 260.0)))

        payload = {
            "type": "telemetry",
            "data": {
                "packet": {
                    "report_id": 0x12,
                    "left_button": False,
                    "right_button": False,
                    "touches": [
                        {
                            "id": 1,
                            "nx": round(self._virtual_nx, 3),
                            "ny": round(self._virtual_ny, 3),
                            "touch_major": 26,
                            "touch_minor": 19,
                        }
                    ],
                    "raw_hex": f"BOOTCAMP TOUCH {'HWHEEL' if is_horiz else 'VWHEEL'} DELTA={raw_delta:+d}",
                },
                "hz": hz,
                "touch_intensity": abs(raw_delta),
                "active_profile": self.mouse_hook.processor.active_profile,
                "actions": [],
            },
        }
        asyncio.run_coroutine_threadsafe(self.broadcast(payload), self.loop)

    def _on_hid_packet_threadsafe(self, packet: MousePacket) -> None:
        if self.loop is not None:
            self.loop.call_soon_threadsafe(self._handle_packet, packet)

    def _on_status_change_threadsafe(self, status: dict) -> None:
        if self.loop is not None:
            asyncio.run_coroutine_threadsafe(
                self.broadcast({"type": "status", "data": status}),
                self.loop,
            )

    def _handle_packet(self, packet: MousePacket) -> None:
        self.packet_count += 1
        now = time.monotonic()
        if now - self._last_hz_ts >= 1.0:
            self.hz = self.packet_count
            self.packet_count = 0
            self._last_hz_ts = now

        if now - self._last_win_poll >= 0.4:
            self._active_window_title = get_active_window_title()
            self._last_win_poll = now

        actions = self.engine.process_packet(packet, now=now, window_title=self._active_window_title)
        for act in actions:
            # Skip injecting 1-finger HID scroll when Windows Boot Camp hook is already handling native wheel scroll
            if self.mouse_hook.active and act.kind in ("scroll_v", "scroll_h"):
                continue
            if act.kind not in ("scroll_v", "scroll_h"):
                logger.info("Gesture executed: %s (%s)", act.label, act.value)
            self.injector.execute(act)

        if self.clients:
            payload = {
                "type": "telemetry",
                "data": {
                    "packet": packet.to_dict(),
                    "hz": self.hz,
                    "active_profile": self.engine.active_profile,
                    "active_window": self._active_window_title,
                    "actions": [
                        {"kind": a.kind, "value": a.value, "label": a.label, "source": a.source}
                        for a in actions
                    ],
                },
            }
            asyncio.create_task(self.broadcast(payload))

    async def momentum_loop(self) -> None:
        dt = 1.0 / 60.0
        while True:
            actions = self.engine.tick_momentum(dt)
            if actions:
                for act in actions:
                    self.injector.execute(act)
                if self.clients:
                    await self.broadcast(
                        {
                            "type": "actions",
                            "data": [
                                {"kind": a.kind, "value": a.value, "label": a.label, "source": a.source}
                                for a in actions
                            ],
                        }
                    )
            await asyncio.sleep(dt)

    async def broadcast(self, message: dict) -> None:
        if not self.clients:
            return
        raw = json.dumps(message, ensure_ascii=False)
        dead = []
        for ws in list(self.clients):
            try:
                await ws.send(raw)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.clients.discard(ws)

    async def handle_ws_client(self, websocket) -> None:
        self.clients.add(websocket)
        try:
            await websocket.send(
                json.dumps(
                    {
                        "type": "init",
                        "data": {
                            "status": self.reader.status_dict(),
                            "config": self.config.to_dict(),
                            "is_windows": IS_WINDOWS,
                            "startup_enabled": is_startup_enabled(),
                        },
                    },
                    ensure_ascii=False,
                )
            )

            async for raw_msg in websocket:
                try:
                    msg = json.loads(raw_msg)
                except json.JSONDecodeError:
                    continue

                mtype = msg.get("type")
                if mtype == "update_config":
                    merged = {**self.config.to_dict(), **msg.get("data", {})}
                    self.config = DriverConfig.from_dict(merged)
                    self.engine.update_config(self.config)
                    self.mouse_hook.update_config(self.config)
                    save_config(self.config)
                    await self.broadcast({"type": "config", "data": self.config.to_dict()})

                elif mtype == "set_startup":
                    enabled = set_startup_enabled(bool(msg.get("enabled", False)))
                    await self.broadcast({"type": "startup", "enabled": enabled})

                elif mtype == "reset_config":
                    self.config = DriverConfig()
                    self.engine.update_config(self.config)
                    self.mouse_hook.update_config(self.config)
                    save_config(self.config)
                    await self.broadcast({"type": "config", "data": self.config.to_dict()})

                elif mtype == "simulate_touches":
                    sim_data = msg.get("data", {})
                    tps = []
                    for item in sim_data.get("touches", []):
                        nx = float(item.get("nx", 0.5))
                        ny = float(item.get("ny", 0.5))
                        rx, ry = denormalize_coords(nx, ny)
                        tps.append(
                            TouchPoint(
                                id=int(item.get("id", 0)),
                                x=rx,
                                y=ry,
                                nx=nx,
                                ny=ny,
                                touch_major=int(item.get("major", 24)),
                                touch_minor=int(item.get("minor", 18)),
                                size=int(item.get("size", 16)),
                                orientation=0,
                                state=int(item.get("state", 0x40)),
                                down=True,
                            )
                        )
                    raw_report = encode_mouse2_report(
                        touches=tps,
                        left_button=bool(sim_data.get("left_button", False)),
                        right_button=bool(sim_data.get("right_button", False)),
                    )
                    for pkt in parse_hid_report(raw_report):
                        self._handle_packet(pkt)

                elif mtype == "test_action":
                    act = GestureAction(
                        kind=msg.get("kind", "hotkey"),
                        value=msg.get("value"),
                        label=msg.get("label", "Test action"),
                        source="test",
                    )
                    self.injector.execute(act)
                    await self.broadcast(
                        {
                            "type": "actions",
                            "data": [{"kind": act.kind, "value": act.value, "label": act.label, "source": "test"}],
                        }
                    )
        finally:
            self.clients.discard(websocket)

    def serve_http_request(self, connection, request):
        from websockets.datastructures import Headers
        from websockets.http11 import Response

        path = request.path.split("?", 1)[0]
        if path == "/ws":
            return None
        if path == "/" or path == "":
            path = "/index.html"

        target = (WEB_DIR / path.lstrip("/")).resolve()
        if not str(target).startswith(str(WEB_DIR.resolve())) or not target.is_file():
            return Response(404, "Not Found", Headers({"Content-Type": "text/plain"}), b"404 Not Found")

        mime, _ = mimetypes.guess_type(str(target))
        content_type = mime or "application/octet-stream"
        if content_type.startswith("text/") or content_type == "application/javascript":
            content_type += "; charset=utf-8"

        return Response(
            200,
            "OK",
            Headers({
                "Content-Type": content_type,
                "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
                "Pragma": "no-cache",
            }),
            target.read_bytes(),
        )

    def _toggle_enabled_from_tray(self) -> None:
        self.config.enabled = not self.config.enabled
        self.engine.update_config(self.config)
        self.mouse_hook.update_config(self.config)
        save_config(self.config)
        if self.loop:
            asyncio.run_coroutine_threadsafe(
                self.broadcast({"type": "config", "data": self.config.to_dict()}),
                self.loop,
            )

    @staticmethod
    def _free_stale_port_on_windows(host: str, port: int) -> None:
        """If an older MagicTouch Win python process is still holding port 8765, stop it cleanly."""
        if not IS_WINDOWS:
            return
        import socket
        import subprocess

        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(0.3)
            if sock.connect_ex((host, port)) != 0:
                return  # Port is already free

        my_pid = os.getpid()
        try:
            out = subprocess.check_output(
                ["netstat", "-ano", "-p", "TCP"],
                text=True,
                timeout=3,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            for line in out.splitlines():
                if f"{host}:{port}" in line and "LISTENING" in line.upper():
                    parts = line.split()
                    if parts and parts[-1].isdigit():
                        old_pid = int(parts[-1])
                        if old_pid != my_pid and old_pid > 4:
                            logger.info("Stopping previous MagicTouch Win instance (PID %d) on port %d...", old_pid, port)
                            subprocess.run(
                                ["taskkill", "/PID", str(old_pid), "/F"],
                                capture_output=True,
                                timeout=3,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                            )
                            time.sleep(0.4)
        except Exception as exc:
            logger.debug("Port cleanup check skipped: %s", exc)

    async def start(self) -> None:
        try:
            import websockets
        except ImportError:
            logger.error("Missing `websockets` package. Install with: pip install websockets")
            sys.exit(1)

        self._free_stale_port_on_windows(HOST, PORT)

        self.loop = asyncio.get_running_loop()
        self.reader.start()
        self.mouse_hook.start()
        asyncio.create_task(self.momentum_loop())

        start_tray_icon(
            url=f"http://{HOST}:{PORT}",
            get_status=self.reader.status_dict,
            on_toggle_enabled=self._toggle_enabled_from_tray,
            on_quit=lambda: os._exit(0),
        )

        async with websockets.serve(
            self.handle_ws_client,
            HOST,
            PORT,
            process_request=self.serve_http_request,
        ):
            url = f"http://{HOST}:{PORT}"
            logger.info("MagicTouch Win v1.4 running at %s", url)
            if IS_WINDOWS and os.environ.get("MAGICTOUCH_NO_BROWSER") != "1":
                import webbrowser
                webbrowser.open(url)
            await asyncio.Future()


if __name__ == "__main__":
    server = MagicTouchServer()
    try:
        asyncio.run(server.start())
    except KeyboardInterrupt:
        server.mouse_hook.stop()
        server.reader.stop()
