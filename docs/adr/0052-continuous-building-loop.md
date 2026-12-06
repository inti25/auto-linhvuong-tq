# Xây Liên Tục Công Trình Theo Khoảng Min–Max (Continuous Building Loop)

Status: accepted

## Bối cảnh

Trong quá trình chơi Linh Vương (ví dụ hoàn thành nhiệm vụ lặp, tiêu hao tài nguyên hoặc giữ nhịp thi công), người chơi có nhu cầu chọn một hoặc nhiều ô công trình cụ thể để bot tự động nâng cấp lên đến một **Cấp tối đa** (`max`), sau đó **Hạ Cấp Công Trình** xuống **Cấp tối thiểu** (`min`), rồi lại nâng cấp lên `max` và lặp lại vô tận.

Các phương án đã cân nhắc:
1. **Tạo một tác vụ nền và hàng đợi riêng cho Xây Liên Tục**: Tách khỏi `BuildingTask` khiến phải nhân đôi logic kiểm tra `max_slots` (tối đa 3 slot thi công song song của **DS kiến trúc**), **Tăng tốc**, **An dân**, **Mở Rương Khi Toàn Bộ Thiếu Tài Nguyên** và dễ xảy ra tranh chấp slot xây dựng với **Hàng Đợi Xây Dựng** chính.
2. **Cho phép `min = 0` (Dỡ Bỏ Công Trình rồi xây lại)**: Khi hạ về cấp 0, máy chủ game xóa hoàn toàn công trình khỏi ô đất (`pid`), khiến ô đất đó biến mất khỏi phản hồi `City.ashx?id=5` và bị `_sync_city_buildings_data` loại bỏ; lệnh nâng cấp `OPT.ashx?id=65` không tự chọn loại công trình mới để xây lại từ đầu.
3. **Cho phép bật hàng loạt ở cấp dòng Nhóm (ADR-0016)**: Một thao tác nhầm trên dòng Nhóm (ví dụ 10 ô Nhà Dân hoặc Kho) có thể khiến toàn bộ cụm nhà bị hạ cấp hàng loạt, gây thiệt hại lớn cho tài nguyên và sức chứa kho.
4. **Không lưu chiều đang chạy (`loop_direction`)**: Nếu chỉ suy luận hướng từ `Cấp Hiện Tại`, khi người dùng tạm dừng giữa lúc đang hạ cấp (ví dụ đang hạ từ 20 xuống 10, hiện ở cấp 15) rồi chạy lại hoặc khởi động lại ứng dụng, bot sẽ quay đầu nâng ngược lên 20 thay vì tiếp tục hạ xuống 10.

## Quyết định

1. **Tích hợp trực tiếp vào `BuildingTask` và Hàng Đợi Xây Dựng**:
   - **Xây Liên Tục** là thuộc tính cấu hình trên từng ô công trình (`BuildingPlan`: `loop_enabled`, `loop_min`, `loop_max`, `loop_direction`), chạy chung động cơ, thứ tự ưu tiên, `max_slots`, Tăng tốc, DS kiến trúc, An dân và Mở rương của **Xây Dựng**, đồng thời lưu trực tiếp trong **Hồ Sơ Tài Khoản Riêng Biệt** (`auto_profile_{username}_{server_id}.json`).
2. **Cấu hình theo từng ô đất cụ thể (`pid`) và khóa cận `1 ≤ min < max ≤ 40`**:
   - Cho phép bật độc lập nhiều ô trên một hoặc nhiều căn cứ; cấm bật trực tiếp trên dòng Nhóm (`group_{gid}`), buộc người dùng mở rộng nhóm và chọn từng ô cụ thể.
   - Ràng buộc chặt `1 ≤ loop_min < loop_max ≤ 40` (nguyên) để không bao giờ **Dỡ Bỏ Công Trình** về cấp 0 làm mất ô đất khỏi `City.ashx?id=5`.
3. **Máy trạng thái chiều chạy bền vững (`up` / `down`) & xử lý lỗi máy chủ**:
   - Khi vừa bật mới: nếu `Cấp HT ≥ max` thì khởi tạo chiều `"down"`; các trường hợp còn lại (`Cấp HT ≤ min` hoặc đang ở lưng chừng `min < Cấp HT < max`) ưu tiên `"up"` (lên `max` trước). Nếu chỉnh sửa lại mốc `[min, max]` khi đang bật mà `min < Cấp HT < max`, giữ nguyên chiều hiện tại để không đứt nhịp.
   - Mọi lần đảo chiều (chạm `>= max` chuyển `"down"`, chạm `<= min` chuyển `"up"`, hoặc gặp `ret = 36` "đã đạt cấp tối thiểu" khi đang hạ ở chế độ **Xây Liên Tục**) đều cập nhật tức thì qua callback `on_loop_direction_change` để ghi vào hồ sơ và đồng bộ giao diện.
   - Các mã lỗi `245`, `261` vẫn dùng cơ chế **Hoãn Kiểm Tra Công Trình** và `32`, `37` vẫn dùng cơ chế **Mở Rương Khi Toàn Bộ Thiếu Tài Nguyên** (không tự đảo chiều).
4. **Bảo vệ ô Xây Liên Tục & thứ tự ưu tiên nội bộ nhóm**:
   - Trong cùng một loại công trình (`gid`), các ô chế độ thường được ưu tiên thi công trước các ô **Xây Liên Tục** (giữa các loại khác nhau vẫn giữ thứ tự trên cây); khi còn slot trống trong chu kỳ, ô **Xây Liên Tục** vẫn chạy song song.
   - Các thao tác hàng loạt ở cấp Nhóm hoặc toàn bảng (`Nâng`/`Hạ` trên dòng Nhóm, đặt cấp tất cả, **Tự Động Kế Thừa Quy Hoạch Nhóm** cho ô mới) bỏ qua/bảo vệ các ô đang bật **Xây Liên Tục**; chỉ khi người dùng chỉnh trực tiếp ô đó (bấm `Nâng`/`Hạ`, sửa Cấp MT trực tiếp, đặt cấp 0 cho ô đó hoặc tắt trong hộp thoại) mới tắt chế độ **Xây Liên Tục**.
   - Dòng Nhóm khi thu gọn hiển thị biểu tượng `🔁` ở cột Cấp MT và không đánh dấu hoàn tất (`completed`) nếu bên trong có ô đang **Xây Liên Tục**.
5. **Đồng bộ Desktop Tkinter & Bảng Điều Khiển Web (ADR-0042)**:
   - Cả hai giao diện đều cung cấp nút **`🔁 Xây liên tục`**, hộp thoại cấu hình Min–Max + Bật/Tắt, hiển thị trực quan dạng `min⇄max ↑/↓` trên cột Cấp MT và đồng bộ trạng thái hai chiều với `AccountSession`.

## Đánh đổi và Hệ quả

- **Đạt được**: Tái sử dụng trọn vẹn hạ tầng đa căn cứ, kiểm soát slot, tăng tốc và mở rương sẵn có; bảo vệ an toàn trước các tai nạn xóa nhà về cấp 0 hoặc hạ nhầm cả cụm nhà; giữ đúng nhịp tăng/giảm qua các lần dừng/khởi động lại.
- **Chấp nhận**: Mỗi ô **Xây Liên Tục** yêu cầu đã tồn tại công trình ở cấp tối thiểu `≥ 1` trước khi bật chế độ lặp, và giao diện dòng Nhóm không hỗ trợ bật lặp hàng loạt một lần cho nhiều ô cùng lúc.
