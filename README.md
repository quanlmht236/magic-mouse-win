# MagicTouch Win — Driver & Web App (Magic Utilities Style) cho Apple Magic Mouse 2 (2015 · A1657)

Bộ công cụ mã nguồn mở chạy trên **Windows 10 / 11** giúp sử dụng đầy đủ tính năng cảm ứng đa điểm của **Apple Magic Mouse 2 (2015, A1657)** — thiết kế theo phong cách **Magic Utilities**, chỉ cần **Python từ Microsoft Store** (không cần quyền Admin, không cần tải file `.exe` lạ).

## Tính năng đầy đủ
- **Cuộn mượt 2 chiều (Dọc & Ngang)** + **Natural Scrolling** + **Khóa trục thông minh (Scroll Axis Lock)** chống trượt ngang khi đang cuộn dọc.
- **Quán tính / Momentum 60Hz**: Trang tiếp tục trôi mượt sau khi nhấc ngón tay.
- **Con trỏ & Click**: Chế độ **Thuận tay trái/phải**, **Tap to Click**, **Click chuột giữa (Middle Click)** (nhấn vùng giữa tùy chỉnh độ rộng, nhấn 2 ngón, chạm 3 ngón hoặc chạm 2 ngón), **Smart Zoom** (chạm đúp 1 ngón).
- **Cử chỉ đa điểm**:
  - Vuốt 2 ngón trái/phải → Back/Forward (`Alt+←/→`), Virtual Desktop, Chuyển bài hát (`Prev/Next`), hoặc `Alt+Tab`.
  - Vuốt 3 ngón lên/xuống/trái/phải → Task View (`Win+Tab`), Hiện Desktop (`Win+D`), Phóng to/Thu nhỏ, Tăng/Giảm âm lượng, hoặc Chuyển Virtual Desktop (`Win+Ctrl+←/→`).
- **Hồ sơ theo từng ứng dụng (Per-App Profiles)**: Tự nhận diện cửa sổ Windows đang mở để dùng tốc độ cuộn & cử chỉ riêng cho **Chrome/Edge**, **Excel**, **Figma/Photoshop**, **VS Code**.
- **Tích hợp Windows**: Biểu tượng **System Tray**, bật/tắt **Khởi động cùng Windows**, hiển thị **% Pin** và **Live Touch Visualizer**.

## Cách cài đặt & chạy trên Windows 10 / 11 (thân thiện với máy công ty)
1. Mở **Microsoft Store**, tìm và cài **Python 3.12** (của *Python Software Foundation* — cài không cần quyền Admin).
2. Ghép nối **Apple Magic Mouse 2 (2015)** qua **Settings → Bluetooth & devices**.
3. Tải repo này về (nhấn nút **Code → Download ZIP** trên GitHub và giải nén).
4. Nhấn đúp vào `start_windows.bat`:
   - Script tự tạo môi trường ảo `.venv` cục bộ, cài `hidapi`, `websockets`, `pystray`, `pillow`.
   - Khởi động Companion Driver chạy ngầm dưới System Tray và tự mở giao diện điều khiển tại `http://127.0.0.1:8765`.

*(Tùy chọn: Nếu muốn đóng gói thành 1 file `MagicTouchWin.exe` độc lập, chạy `build_exe.bat`.)*
