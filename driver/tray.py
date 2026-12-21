"""
Optional Windows System Tray Icon (like Magic Utilities tray icon).
Requires `pystray` + `pillow` on Windows; gracefully skipped if not installed.
"""

from __future__ import annotations

import logging
import sys
import threading
import webbrowser
from typing import Callable, Optional

logger = logging.getLogger("magictouch.tray")


def start_tray_icon(
    url: str,
    get_status: Callable[[], dict],
    on_toggle_enabled: Callable[[], None],
    on_quit: Callable[[], None],
) -> Optional[threading.Thread]:
    if sys.platform != "win32":
        return None
    try:
        import pystray  # type: ignore
        from PIL import Image, ImageDraw  # type: ignore
    except ImportError:
        logger.info("pystray/pillow not installed; running without system tray icon.")
        return None

    def create_icon_image():
        img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        draw.rounded_rectangle((14, 4, 50, 60), radius=18, fill=(245, 245, 247, 255), outline=(0, 113, 227, 255), width=4)
        draw.line((32, 14, 32, 26), fill=(0, 113, 227, 255), width=3)
        return img

    def run_tray():
        def open_ui(icon, item):
            webbrowser.open(url)

        def toggle_driver(icon, item):
            on_toggle_enabled()

        def quit_app(icon, item):
            icon.stop()
            on_quit()

        menu = pystray.Menu(
            pystray.MenuItem("Mở bảng điều khiển MagicTouch Win", open_ui, default=True),
            pystray.MenuItem("Bật / Tạm dừng Driver", toggle_driver),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Thoát MagicTouch Win", quit_app),
        )
        icon = pystray.Icon("MagicTouchWin", create_icon_image(), "MagicTouch Win — Magic Mouse 2", menu)
        icon.run()

    t = threading.Thread(target=run_tray, name="MagicTouchTray", daemon=True)
    t.start()
    return t
