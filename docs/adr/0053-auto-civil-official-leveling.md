# Tự Động Luyện Văn (Xoay Vòng Thái Thú & Quân Sư Theo Cấp Mục Tiêu)

Status: accepted

## Bối cảnh

Trong Linh Vương, bên cạnh chức năng **Đào Tạo Tướng** định kỳ 24 giờ tại Tụ Hiền Lâu, người chơi thường xuyên dùng ghế **Thái thú** (`special_status = 1`) và **Quân sư** (`special_status = 2`) ở nhiều **Thành** để cho **Văn quan** nhận kinh nghiệm thụ động cho đến khi chạm một ngưỡng cấp độ mong muốn rồi mới đổi sang Văn quan mới. Trước đây việc theo dõi cấp độ và thay người phải làm thủ công trên từng thành.

Đồng thời, mã nguồn trước đây gộp `special_status in (2, 3)` trong `Roster` thành một cờ `is_tactician` ("Mưu sĩ") và gọi `Common.ashx?id=14` cho mọi Văn quan có `special_status in (2, 3)` khi Võ tướng 0 quân, dù `special_status = 2` thực chất là chức vụ **Quân sư** cấp Thành chứ không phải **Mưu sĩ** đi theo Võ tướng (`special_status = 3`).

## Quyết định

1. **Tách rõ `Quân sư` (`special_status == 2`) khỏi `Mưu sĩ` (`special_status == 3`)**:
   - Trên `General` (`linhvuong/roster.py`), bổ sung `is_advisor` (`special_status == 2`), thu hẹp `is_tactician` về `special_status == 3`, và hiển thị `status_text` tương ứng `"Thái thú"` / `"Quân sư"` / `"Mưu sĩ"`.
   - `_resolve_missing_tacticians` chỉ truy vấn `Common.ashx?id=14` cho `special_status == 3`, tránh gửi request thừa cho **Quân sư**.
   - Trong **Tự Động Trang Bị** (`civil_priority_tier`), giữ **Quân sư** ở tầng ưu tiên 1 (cùng tầng **Mưu sĩ**, sau **Thái thú** tầng 0 và trước **Văn quan** nhàn rỗi tầng 2) để bảo toàn hành vi mặc đồ hiện có.

2. **Giao thức bổ nhiệm/bãi nhiệm 2 bước có hoàn tác trên `OPT.ashx?id=5`**:
   - Cung cấp `set_city_official(gateway, city_id, civilian_id, office_type)` dùng `OPT.ashx?id=5` với `lFollowGeneralID = "0"` và `lType`: `0` (bãi nhiệm), `1` (**Thái thú**), `2` (**Quân sư**).
   - Khi thay đương nhiệm đã đạt `level >= target_level`: chỉ bãi nhiệm người cũ (`lType=0`) sau khi đã xác nhận có ít nhất một ứng viên hợp lệ `< target_level`; sau đó thử bổ nhiệm lần lượt theo thứ tự ưu tiên và **hoàn tác** bổ nhiệm lại người cũ nếu mọi ứng viên mới đều thất bại (phát `CaptchaRequired` ngay nếu gặp mã `110`/`73`).

3. **Cấu hình `CivilLevelingProfile` & đồng bộ danh sách Thành**:
   - Lưu trong `Profile.civil_leveling` với 1 **Cấp Mục Tiêu** chung (`target_level`, mặc định `"100"`), 1 **Chu Kỳ Lặp** chung theo phút (`interval`, mặc định `"10"`), và cấu hình bật/tắt độc lập `mayor_enabled` (**Thái thú**) và `advisor_enabled` (**Quân sư**) trên từng **Thành** (`ID > 0`, bỏ qua **Doanh trại**).
   - `Profile.sync_with_bases()` chỉ giữ lại các Thành còn tồn tại (`valid_city_ids`) và tự động cập nhật tên thành nếu đổi tên.

4. **Quy tắc lọc, thứ tự ưu tiên và bất biến an toàn**:
   - Chỉ chọn ứng viên là **Văn quan** đang ở sẵn trong **cùng Thành** (không tự điều chuyển tướng giữa các thành bằng `OPT.ashx?id=50`), rảnh rỗi (`status == 0`), chưa giữ chức vụ (`special_status == 0`, không thuộc `active_tactician_ids()`), và `level < target_level`.
   - Xử lý **Thái thú trước, Quân sư sau** trong từng Thành để ưu tiên lấp ghế Thái thú khi chỉ còn 1 ứng viên.
   - Sắp xếp ứng viên theo cấp **Cao → Thấp** (đẩy nhanh từng tướng hoàn thành mốc thay vì luyện dàn trải), tie-break theo sở trường (`stat3` Nội Chính cao hơn cho **Thái thú**, `stat2` Mưu Trí cao hơn cho **Quân sư**, cuối cùng theo `id` tăng dần).
   - Tự động bổ nhiệm vào ô đang trống; **giữ nguyên** đương nhiệm nếu hết ứng viên `< target_level`; bỏ qua khi đương nhiệm đang bận (`status != 0`); duy trì vòng lặp chạy nền (`CivilLevelingTask.run_step()` luôn trả `"ok"`) khi tạm hết ứng viên để tự nhận diện ngay khi người chơi chiêu mộ/điều thêm Văn quan mới.
   - Giới hạn ranh giới trách nhiệm: **Luyện Văn** không tự động tháo/mặc trang bị hay ban thưởng lòng trung thành.

5. **Kiến trúc một lõi & đồng bộ Desktop / Web**:
   - Đóng gói nghiệp vụ thuần túy trong `linhvuong/tasks/civil_leveling.py`, tích hợp vào `AutomationEngine` / `AccountSession` (`civil_leveling` thuộc `RESUMABLE_TASKS`) và mở hộp thoại chuyên biệt **📜 Luyện Văn** từ Tab **Tổng Quan & Quân Đội** trên cả Desktop Tkinter và **Bảng Điều Khiển Web** theo [ADR-0042](0042-web-desktop-parity-and-logistics-tribute.md).

## Các phương án đã cân nhắc

- **Giữ nguyên `special_status in (2, 3)` gộp chung làm `is_tactician`**: Bị từ chối vì không phân biệt được **Quân sư** cấp Thành với **Mưu sĩ** đi theo Võ tướng trên UI lẫn khi lọc/kiểm tra chức vụ Thành, đồng thời gây truy vấn thừa `Common.ashx?id=14`.
- **Tự động dừng vòng lặp nền khi tất cả Thành đã chọn tạm hết Văn quan `< Cấp Mục Tiêu`**: Bị từ chối vì người chơi thường điều chuyển hoặc chiêu mộ thêm Văn quan mới vào Thành trong lúc treo máy; duy trì chu kỳ kiểm tra tự động (với khoảng nghỉ theo phút) an toàn và tiện lợi hơn.
- **Tự động tháo trang bị trước khi bãi nhiệm Thái thú / Quân sư**: Bị từ chối để giữ tách bạch trách nhiệm với phân hệ **Tự Động Trang Bị**, tránh thao tác ngoài ý muốn lên kho đồ của người chơi.

## Hệ quả

- **Tương thích ngược**: Hồ sơ JSON cũ không có khóa `civil_leveling` nạp mặc định an toàn (chưa bật thành nào), không ảnh hưởng hành vi hiện tại.
- **Nhất quán Domain**: Ba vai trò của **Văn quan** (`Thái thú`, `Quân sư`, `Mưu sĩ`) được phân định rõ ràng xuyên suốt từ `GLOSSARY.md`, `Roster`, `generals.py`, `AccountSession` đến giao diện Desktop và Web.
