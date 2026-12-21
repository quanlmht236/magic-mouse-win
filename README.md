# MagicTouch Win — Driver & Web App (Magic Utilities Style) cho Apple Magic Mouse 2 (2015 · A1657)

Bộ công cụ **miễn phí 100%** chạy trên **Windows 10 / 11** cho **Apple Magic Mouse 2 (2015, A1657)** — kết hợp driver chính chủ đã ký WHQL của Apple (`AppleWirelessMouse.sys`) với bộ **Touch-Scroll Gesture Engine (`WH_MOUSE_LL` 64-bit)** của `MagicTouch Win` để vuốt cử chỉ trực tiếp trên mặt kính mà **không cần nhấn giữ nút chuột**.

## Tính năng đầy đủ (Miễn phí 100%)
- **Vuốt nhẹ mặt kính Trái / Phải → Cử chỉ (Không cần bấm nút)**:
  - Chuyển trang **Back / Forward** (`Alt+←/→`), **Chuyển Virtual Desktop** (`Win+Ctrl+←/→`), **Chuyển bài hát**, hoặc `Alt+Tab`.
  - **Tự động nhận diện ứng dụng (Per-App Profiles)**: Khi mở **Excel, Google Sheets, Figma, Photoshop, Blender**, vuốt ngang mặt kính tự động trả lại thành **cuộn ngang bảng tính / canvas** mượt mà!
  - **Khóa trục thông minh (Scroll Axis Lock)**: Khi đang đọc báo / cuộn dọc, mọi dao động ngang lệch tay đều bị khóa để không nhảy trang nhầm.
- **Giữ phím `Alt` + Vuốt nhẹ mặt kính (Không cần bấm nút chuột)**:
  - `Alt` + Vuốt mặt kính **Lên** → **Task View (`Win+Tab`)** giống Mission Control.
  - `Alt` + Vuốt mặt kính **Xuống** → **Hiện Desktop (`Win+D`)**.
  - `Alt` + Vuốt mặt kính **Trái / Phải** → **Chuyển Virtual Desktop (`Win+Ctrl+←/→`)** mọi lúc (kể cả trong Excel/Chrome).
- **Cuộn dọc mượt + Quán tính 60Hz (Momentum) + Tùy chọn đảo chiều Natural Scrolling**.
- **Middle Click**: Nhấn đồng thời **Trái + Phải** để mở/đóng tab nhanh.
- **System Tray + Khởi động cùng Windows + Báo % Pin + Giao diện Web App trực quan**.

## Hướng dẫn cài đặt 2 bước
1. **Cài driver cảm ứng cuộn chính chủ Apple (`AppleWirelessMouse.inf`)**:
   - Tải gói `AppleWirelessMouse` (Boot Camp 6.1.7000.0 đã ký Microsoft WHQL) → chuột phải vào `AppleWirelessMouse.inf` → **Install** → Khởi động lại máy → ghép nối lại Bluetooth Magic Mouse 2.
2. **Chạy `MagicTouch Win`**:
   - Cài **Python 3.12** từ **Microsoft Store**.
   - Tải repo này về (Code → Download ZIP), giải nén và chạy **`start_windows.bat`**.
