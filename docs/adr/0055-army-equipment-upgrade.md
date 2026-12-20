# Tự Động Nâng Cấp Quân Giới Tại Quân Giới Khố Quận Thành

Status: accepted

## Bối cảnh

Trong Linh Vương, liên minh chiếm đóng quận thành mở khóa công trình **Quân Giới Khố** cho phép chuyển đổi 10 loại **Quân Giới** bậc cao (`150` Đông dương đao, `151` Thú vương thương, `152` Đồ mã qua, `250` Ngưu giác cung, `251` Xạ ảnh cung, `252` Hồng vũ cung, `256` Long phi hỏa nộ, `351` Long phi chiến giáp, `450` Hung Nô phiêu kị, `452` Long phi thiết kỵ) thành các phiên bản cường hóa tương ứng.

Tuy nhiên, mỗi tài khoản chỉ được thực hiện **1 lượt nâng cấp duy nhất cùng lúc** trên toàn tài khoản, thời gian tính theo khối **10 phút (600 giây)** và bị chặn trần **8 giờ (48 khối)** mỗi lượt. Để nâng hàng trăm nghìn đến hàng triệu quân giới rải rác ở nhiều **Thành**, người chơi phải canh giờ gửi lệnh liên tục nhiều ngày liền. `ZFunction.exe` không có tính năng này; toàn bộ giao thức máy chủ được xác minh trực tiếp từ mã nguồn client game (`EventShire.js`, `Dipan.SanGuo.Config.js`, `Global.js`) và kiểm chứng thực tế trên server 53.

## Quyết định

1. **Giao thức máy chủ & đồng bộ ngữ cảnh Thành (`tid`/`cid` + `City.ashx?id=50`)**:
   - Đọc trạng thái qua `Common.ashx?id=149` trả về `p = [rate_per_1000, batch_per_10min]` và `q = [src_gid, src_amount, dst_amount, remain_sec]`.
   - Công thức tính của máy chủ: `SL nhận = floor(Amount * p[0] / 1000)`, `Thời gian = 600 * ceil(Amount / p[1])` giây, trần tối đa mỗi lượt là `48` khối (`max_amount = 48 * p[1]`).
   - Gửi lệnh nâng cấp qua `OPT.ashx?id=186` với `ArmyEquipGID` và `Amount`. Máy chủ định vị kho **Thành** trừ/nhận **Quân Giới** dựa trên cặp cookie `tid`/`cid` kết hợp `City.ashx?id=50` (nếu giữ nguyên cookie `tid=0` mặc định sau đăng nhập, máy chủ trả về `ret=42` dù đã gọi `City.ashx?id=50`). Vì vậy, khi thực thi lệnh nâng cấp, bot phải đặt cookie `tid` và `cid` về `city_id` đích dưới khóa đồng bộ luồng, gọi `City.ashx?id=50`, gọi `OPT.ashx?id=186`, rồi khôi phục lại giá trị cookie cũ để không ảnh hưởng tới các tác vụ chạy song song.
   - Chuẩn hóa đủ 10 cặp chuyển đổi (`150→153`, `151→154`, `152→155`, `250→253`, `251→254`, `252→255`, `256→257`, `351→352`, `450→451`, `452→453`) và bổ sung 11 mã mới (`252` và 10 mã cường hóa) vào danh mục **Quân Giới** dùng chung (`TRANSFER_WEAPONS_DATA` / hiển thị kho Thành).
   - Xử lý rõ các mã lỗi máy chủ: `42` (kho Thành không đủ quân giới), `48` (đang có lượt nâng cấp khác), `110` (Captcha), `321` (số lượng dưới mức tối thiểu), `323` (cấp hiệu lực **Quân Giới Khố** quận thành chưa đủ).

2. **Vị trí giao diện đồng bộ Desktop & Web**:
   - Chuyển khung **Chế Tạo Quân Giới** tại cột phải tầng dưới **Tab 5 (`Tổng quan & Quân đội`)** thành 2 tab con `🛠️ Chế Tạo Quân Giới` | `⬆️ Nâng Cấp Quân Giới` trên cả ứng dụng Desktop Tkinter và **Bảng Điều Khiển Web**, giữ gọn thanh công cụ Tab 5, không tạo Tab chính thứ 9 và hiển thị trực tiếp tỷ lệ chuyển đổi, công suất 10 phút, đồng hồ đếm ngược lượt đang chạy, dự tính SL nhận / thời gian và tồn kho thực tế từ `Common.ashx?id=16`.

3. **Hàng đợi ưu tiên đa Thành / đa loại & cấu hình riêng theo từng mục**:
   - Sử dụng danh sách hàng đợi ưu tiên gồm các mục `(enabled, city_id, weapon_id, batch_mode, amount, reserve)`, trong đó `batch_mode` hỗ trợ `"max_8h"` (mặc định, tự tính `48 * p[1]`) hoặc `"fixed"` (số lượng cố định nhập tay, tự kẹp trần `48 * p[1]` và tồn kho khả dụng), và `reserve` (mặc định `0`) giữ lại tối thiểu trong kho Thành.
   - Hỗ trợ tải tồn kho `Common.ashx?id=16` để thêm nhanh mục vào hàng đợi, bật/tắt, đổi thứ tự ưu tiên và chỉnh sửa trực tiếp thông số của từng dòng.
   - Lưu cấu hình vào **Hồ Sơ Cấu Hình** (`auto_profile_{user}_{server}.json`), bảo đảm tương thích ngược hoàn toàn với hồ sơ cũ và đồng bộ danh sách Thành trong `Profile.sync_with_bases()`.

4. **Chế độ vận hành (`Nâng cấp ngay` & Tác vụ nền tự động)**:
   - **⚡ Nâng cấp ngay**: Thực thi đúng 1 lượt theo cấu hình đang nhập trên form (`Thành`, `Loại Quân Giới`, `SL/lượt`, `Giữ lại`), kiểm tra trước trạng thái rảnh qua `Common.ashx?id=149` và tồn kho qua `Common.ashx?id=16`.
   - **▶️ Bắt đầu / ⏹️ Dừng**: Tích hợp vào `AccountSession` (hỗ trợ `auto_resume` và `auto_start` trên **Bảng Điều Khiển Web**), duyệt tuần tự hàng đợi trên 1 ô nâng cấp duy nhất của tài khoản. Nếu máy chủ đang chạy sẵn lượt đếm ngược (`q[3] > 0`), bot ngủ chờ hết `q[3] + 5s` (ngắt được ngay khi dừng) rồi tiếp tục; ở cuối tồn kho của một mục vẫn nâng nốt phần lẻ miễn `floor(khả_dụng * p[0] / 1000) >= 1`; tự động dừng gọn khi toàn bộ các mục đang bật đều hết tồn kho khả dụng (`"Hoàn tất / Hết kho"`) hoặc khi chưa đủ cấp **Quân Giới Khố** (`ret=323` / `p[0] <= 0`).
   - Khi gặp **Captcha (`ret=110`)**, tạm dừng tác vụ và đẩy cảnh báo qua **Thông Báo Đa Kênh**; các sự kiện vận hành thông thường chỉ ghi vào **Nhật Ký Tác Vụ**.

## Các phương án đã cân nhắc

- **Đặt dạng Modal Dialog trên thanh công cụ Tab 5 hoặc tạo Tab chính thứ 9**: Bị từ chối vì làm chật thanh công cụ / phình số lượng tab chính, trong khi đặt làm tab con cạnh **Chế Tạo Quân Giới** cho phép theo dõi trực tiếp đồng hồ đếm ngược ngay tại Tab 5.
- **Chỉ chạy on-demand (không lưu Hồ Sơ, không `auto_resume`)**: Bị từ chối vì nâng số lượng lớn quân giới kéo dài nhiều ngày, người dùng cần tự động nối tiếp liên tục sau mỗi 8 giờ hoặc khi khởi động lại máy chủ Web.
- **Giữ vòng lặp chạy nền kiểm tra kho định kỳ mỗi 5 phút khi hết kho**: Bị từ chối để đồng nhất với quy tắc dừng gọn khi hết nguồn của **Chuyển Quân Giới** và tránh gửi request đọc kho thừa khi hàng đợi đã xử lý xong.
- **Cấu hình `SL/lượt` và `Giữ lại tối thiểu` toàn cục cho cả hàng đợi**: Bị từ chối vì người dùng thường muốn giữ lại lượng dự phòng khác nhau cho từng loại quân giới hoặc từng Thành.

## Hệ quả

- **Tương thích ngược**: Các tệp `auto_profile_{user}_{server}.json` cũ thiếu cấu hình **Nâng Cấp Quân Giới** vẫn nạp bình thường với hàng đợi rỗng mặc định.
- **Đồng bộ danh mục Quân Giới**: Bổ sung 11 mã mới (`252` và 10 mã cường hóa) giúp hiển thị tên chuẩn đồng nhất cả ở kho Thành, **Chuyển Quân Giới** và **Nâng Cấp Quân Giới**.
