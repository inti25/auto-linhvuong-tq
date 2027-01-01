# Chuyển Tài Nguyên Bằng Thương Đội Chợ

Status: accepted

## Bối cảnh

Sau [ADR-0042](0042-web-desktop-parity-and-logistics-tribute.md) (vòng lặp **Chuyển quân giới**) và [ADR-0046](0046-market-auto-trade-resources.md) (mua/bán tài nguyên trên sàn Chợ), người dùng cần chuyển trực tiếp 5 loại tài nguyên (Gỗ, Sắt, Đá, Thực, Vàng) bằng **Thương Đội** của Chợ (`gid=11`) hoặc Tập Thị (`gid=64`) giữa các **Căn Cứ** nội bộ hoặc tới tọa độ ngoài tài khoản (`(X, Y)`).

Theo mã nguồn client `Build/market.js`, `adapter.js` và kiểm chứng thực tế trên `sg57`:
- Đọc số **Thương Đội** rảnh và buff tăng tải trọng: `Build.ashx?id=2` (`pid`, `gid`, `tab=1`, **`ttid`**, `optQueues=0`) trả `trader` và `plus_left2` (`10.000`/thương đội, hoặc `20.000` khi `plus_left2 > 0`). **Bắt buộc** chuyển ngữ cảnh thành hiện tại (`gateway_city_context` + `POST /api/city/current` qua `switch_city_verified`) trước khi gọi, nếu không server trả `ret=8`.
- Phân giải tọa độ đích ngoài thành ID nội bộ và lấy thông tin xác nhận: `OPT.ashx?id=59` (`pos_x`, `pos_y`, `res_1..res_5`) trả `dest = [tên_thành, dest_id, ..., chủ_thành, giây_hành_quân]` (cũng thực hiện trong `gateway_city_context` + `switch_city_verified`).
- Thực thi vận chuyển: `OPT.ashx?id=52` (`dest`, `tid`, `gid=0`, `gamount=0`, `times=1`, `Food`, `Wood`, `Stone`, `Iron`, `Money`, bọc trong `gateway_city_context` + `switch_city_verified`). Game cấm gửi Vàng (`Money > 0`) vào **Doanh trại** (`dest_id < 0`).

## Quyết định

1. **Dùng chung `OPT.ashx?id=52` (non-idempotent) và phân giải đích 2 bước `OPT.ashx?id=59` → `id=52`**:
   - Đánh dấu `("OPT.ashx", 52)` trong `NON_IDEMPOTENT_APIS` để tránh retry mạng gửi trùng 2 chuyến.
   - Đích nội bộ (`dest_type="base"`) dùng trực tiếp `to_base_id`; đích ngoài (`dest_type="coord"`) hỗ trợ nút kiểm tra trước qua `OPT.ashx?id=59` để hiển thị tên thành, chủ thành và thời gian hành quân, đồng thời tự phân giải nếu lúc chạy chưa có `dest_id` cache.
   - Luôn gửi `times=1` (không dùng chế độ `times=2..9` của đạo cụ game để tránh khóa **Thương Đội** nhiều lượt ngoài tầm kiểm soát của bot).
   - Chặn gửi Vàng khi đích là **Doanh trại** (`dest_id < 0`) cả ở bước chuẩn hóa dữ liệu lẫn bước thực thi (bao gồm đích tọa độ ngoài phân giải ra `dest_id < 0`).

2. **Tự kiểm tra Thương Đội rảnh và tự cắt theo tỷ lệ**:
   - Trước mỗi chuyến, kiểm tra `CityMarketCache.get_market_building` và `Build.ashx?id=2` (`ttid`). Nếu tổng lượng hàng cần gửi vượt `số_thương_đội_rảnh × tải_trọng_mỗi_thương_đội`, tự động cắt theo tỷ lệ cả 5 loại để bảo toàn đúng tổng tải trọng khả dụng.
   - Nếu gặp `ret=232`, tự vô hiệu hóa cache Chợ của **Thành** nguồn.

3. **Tách biệt hành vi vòng lặp `resource_transfer_loop` khỏi `transfer_loop` (Chuyển quân giới)**:
   - Khác với `transfer_loop` dừng hẳn khi thiếu hàng (theo [ADR-0042](0042-web-desktop-parity-and-logistics-tribute.md)), vòng lặp `resource_transfer_loop` **không dừng** khi hết **Thương Đội** rảnh (`ret=52`), chưa đủ tài nguyên hoặc đích chạm trần kho — chỉ chờ chu kỳ kế tiếp vì sản lượng tài nguyên tăng liên tục và **Thương Đội** tự quay về. Chỉ dừng khi người dùng bấm Dừng, bảng lệnh rỗng hoặc gặp Captcha (`110`).
   - Hỗ trợ `auto_resume` trong `RESUMABLE_TASKS` nhưng loại trừ khỏi nút `Chạy tất cả` để tránh vô tình **Chuyển Tài Nguyên** khi khởi chạy hàng loạt tác vụ.
   - Trên các endpoint Chợ (`Build.ashx?id=2`, `OPT.ashx?id=59`, `OPT.ashx?id=52`), chỉ mã `110` là Captcha (không nhầm `ret=73` đơn bận trên sàn Chợ); `Build.ashx?id=2` bắt buộc kiểm tra có khóa `trader` trong phản hồi `ret=0` (fail-safe theo [ADR-0054](0054-fail-safe-military-api-error-handling.md)).

4. **Ngưỡng bảo vệ nguồn và trần kho đích xử lý độc lập từng loại**:
   - Khi chạy lặp (`enforce_caps=True`): áp dụng `resource_transfer_keep_source_pct` (mặc định `0%`, không áp dụng cho Vàng) và `resource_transfer_max_dest_pct` (mặc định `95%`, chỉ áp dụng cho **Căn Cứ** nội bộ). Cắt vừa khít tới trần đích, bỏ qua phần trống `< 1.000` để tránh phí nguyên 1 **Thương Đội**, và từng loại vẫn được gửi độc lập nếu loại khác đã đầy hoặc chưa đủ số lượng.
   - Khi bấm **`Chuyển ngay`** (`enforce_caps=False`): bỏ qua hai ngưỡng `%` trên, chỉ tôn trọng tồn kho thực tế, tải trọng **Thương Đội** rảnh và quy tắc chặn Vàng vào **Doanh trại**.

## Các phương án đã cân nhắc

- **Dừng vòng lặp khi thiếu tài nguyên giống `transfer_loop`**: Bị từ chối vì tài nguyên tự sinh mỗi chu kỳ và **Thương Đội** cần thời gian đi–về; dừng ngay sẽ buộc người dùng phải canh bật lại thủ công.
- **Gửi `times > 1` qua đạo cụ liên tục của game**: Bị từ chối để giữ quyền kiểm soát ngưỡng kho và hủy/đổi tuyến từng chuyến tại bot.
- **Chỉ hỗ trợ 4 loại khoáng sản, tách Vàng riêng**: Bị từ chối vì `OPT.ashx?id=52` đóng gói sẵn đủ 5 trường `Food/Wood/Stone/Iron/Money` trong một chuyến **Thương Đội**.

## Hệ quả

- `LogisticsProfile` (lược đồ v2) bổ sung 4 trường mới (`resource_transfer_orders`, `resource_transfer_interval`, `resource_transfer_keep_source_pct`, `resource_transfer_max_dest_pct`) và được đồng bộ trong `Profile.sync_with_bases`.
- Cả **Bảng Điều Khiển Web** và ứng dụng Desktop Tkinter có thẻ riêng **Chuyển Tài Nguyên (Chợ)** tách biệt khỏi **Chuyển Quân Giới**.
