# 0057: Từ điển Việt hóa nội bộ chọn lọc cho Trang bị tướng và Thuật ngữ game

Status: accepted

Khi đối chiếu với kho từ điển của extension trình duyệt `ZLV-Ultility-1.0B` (`dict.js`, ~861 KB), chúng tôi quyết định trích xuất có chọn lọc sang module nội bộ `linhvuong/i18n.py` thay vì nhúng toàn bộ `dict.js`, giữ `GLOSSARY.md` làm nguồn chân lý cao nhất, chuẩn hóa 297 trang bị tướng sang thuần Tiếng Việt kèm hỗ trợ lọc không dấu/chữ Hán gốc, và chỉ dịch ở tầng hiển thị nhằm bảo toàn nguyên vẹn các chuỗi nhận diện giao thức máy chủ.

## Considered Options

- **Nhúng nguyên `dict.js` và chạy engine so khớp giống extension trình duyệt**: loại bỏ vì kéo theo ~861 KB chuỗi HTML/mô tả dài không phục vụ bot, làm phình bản đóng gói `.exe`, và tự động ghi đè nhiều thuật ngữ đã chuẩn hóa trong `GLOSSARY.md` (ví dụ `Sắt Rèn` / `Búa Rèn` / `Pha Lê Rèn` thay cho `Huyền Thiết` / `Búa Bảo Hộ` / `Pha Lê`, hay lỗi dịch máy ở 24 món trang bị tướng).
- **Dùng `linhvuong/i18n.py` chọn lọc với thứ tự ưu tiên `GLOSSARY.md` > bản dịch ZLV đã hiệu đính**: được chọn để giữ gói gọn, dễ kiểm thử đơn vị, và đồng nhất chính tả/thuật ngữ trên cả Desktop lẫn Web.

## Consequences

- Mọi hiển thị tên Trang bị tướng dùng thuần Tiếng Việt để bảng và log gọn gàng, trong khi giữ ánh xạ tên Hán gốc nội bộ (`EQUIPMENT_ZH_NAMES`) phục vụ lọc tìm kiếm đa chế độ (có dấu, không dấu, chữ Hán gốc, cấp, ID).
- Tên 29 Kỹ Thuật Đại Học giữ dạng song ngữ `"Trung - Việt"` nhưng được chuẩn hóa theo tên gọn và ưu tiên ghi đè từ `TECH_NAMES` khi nạp hồ sơ cũ để tài khoản nâng cấp tự động nhận tên mới mà không mất thứ tự hàng đợi.
- Các chuỗi Hán dùng để phân tích giao thức máy chủ (`登录成功`, `获得：`, `年兽`, `STATE_NAMES`) và dữ liệu thô trong model (như `IncomingAttack.source_name`) không được dịch tại nguồn; việc dịch chỉ diễn ra ở tầng hiển thị và thông báo.
