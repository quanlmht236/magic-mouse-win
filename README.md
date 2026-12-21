# MagicTouch Win — Driver & Web App (Magic Utilities Style) cho Apple Magic Mouse 2 (2015 · A1657)

Bộ công cụ **miễn phí 100%** chạy trên **Windows 10 / 11** giúp dùng đầy đủ tính năng của **Apple Magic Mouse 2 (2015, A1657)** theo phong cách **Magic Utilities** — kết hợp driver **Apple Boot Camp (`AppleWirelessMouse64.exe`)** đã ký số chính chủ bởi Apple + lớp **Boot Camp Enhancer Hook (`WH_MOUSE_LL`)** của `MagicTouch Win`.

## Tính năng đầy đủ (Miễn phí 100%)
- **Cuộn mượt 2 chiều (Dọc & Ngang)** + **Natural Scrolling (macOS)** + **Quán tính / Momentum 60Hz** + **Tốc độ cuộn tùy chỉnh**.
- **Middle Click**: Giữ chuột phải + Click trái (mở/đóng tab trình duyệt, xoay camera 3D).
- **Cử chỉ cửa sổ & điều hướng (Giữ chuột phải + Kéo nhẹ)**:
  - Bấm nhanh chuột phải → **Menu chuột phải bình thường**.
  - Giữ chuột phải + Kéo **Trái / Phải** → Back / Forward (`Alt+←/→`), chuyển Virtual Desktop hoặc chuyển bài hát.
  - Giữ chuột phải + Kéo **Lên** → **Task View** (`Win+Tab`), Phóng to hoặc Tăng âm lượng.
  - Giữ chuột phải + Kéo **Xuống** → **Hiện Desktop** (`Win+D`), Thu nhỏ hoặc Giảm âm lượng.
- **Hồ sơ theo từng ứng dụng (Per-App Profiles)**: Tự đổi tốc độ cuộn & cử chỉ cho **Chrome/Edge**, **Excel**, **Figma/Photoshop**, **VS Code**.
- **Tích hợp Windows**: Biểu tượng **System Tray**, bật/tắt **Khởi động cùng Windows**, hiển thị **% Pin Magic Mouse 2**.

## Hướng dẫn cài đặt 2 bước (100% miễn phí)
### Bước 1: Cài driver cuộn chính chủ miễn phí của Apple (`AppleWirelessMouse64.exe`)
1. Gỡ Magic Utilities (nếu đang cài) và khởi động lại máy.
2. Tải **Brigadier** (`timsutton/brigadier` trên GitHub) + **7-Zip**, mở CMD trong thư mục `brigadier.exe` và chạy:
   ```bat
   brigadier.exe -m MacBookPro14,1
   ```
3. Vào thư mục `BootCamp-...\BootCamp\Drivers\Apple\` → chạy **`AppleWirelessMouse64.exe`** (Run as Administrator).
4. Khởi động lại máy, xóa Magic Mouse 2 trong **Settings → Bluetooth** rồi ghép nối lại.

### Bước 2: Chạy MagicTouch Win
1. Cài **Python 3.12** từ **Microsoft Store** (không cần quyền Admin).
2. Tải repo này (Code → Download ZIP), giải nén và nhấn đúp **`start_windows.bat`**.
3. *(Tùy chọn)* Muốn đóng gói thành 1 file `MagicTouchWin.exe` độc lập, chạy **`build_exe.bat`**.
