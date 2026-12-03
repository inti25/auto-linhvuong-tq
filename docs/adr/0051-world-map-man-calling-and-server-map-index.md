# Gọi Man Toàn Bản Đồ Và Chỉ Mục Bản Đồ Máy Chủ (Whole-Map Man Calling & Server Map Index)

Status: accepted

## Bối cảnh

Phân hệ **Gọi Man** kéo **Man Thường** (Cấp 1–10, `OPT.ashx?id=69`, `type=63`) từ bất kỳ vị trí nào trên bản đồ thế giới về ô đất trống sát **Thành** với chi phí đúng 1 đạo cụ và thời gian kéo tức thì. Tuy nhiên, triển khai trước đây giới hạn tìm kiếm nguồn trong bán kính tối đa `50` ô quanh Thành chính (và thành đầu tiên của **Tài Khoản Gọi Hộ**), khiến bot không tìm được Man khi khu vực xung quanh bị đánh cạn.

Trên máy chủ game Linh Vương, chưa có API liệt kê trực tiếp danh sách Man toàn bản đồ hay theo 16 Châu; chỉ có `Map.ashx?id=6` trả về thực thể (`citys`, `npc_tent`, `infos`) trong khung nhìn `13×13` ô (`±6` quanh tâm `Mid`). Toàn bản đồ `[-656..656] × [-656..656]` tương ứng `101 × 101 = 10.201` khung nhìn không chồng lấn (`step = 13`). Nếu mỗi lượt kéo đều quét mù toàn bộ `10.201` khung nhìn sẽ gây độ trễ rất lớn và tạo lưu lượng request không cần thiết lên máy chủ game.

## Quyết định

1. **Chỉ Mục Bản Đồ Máy Chủ theo tâm khung `13×13` (`map_index_s{server_id}.json`)**:
   - Đóng gói trong module `linhvuong/world_map_index.py` (`WorldMapIndex`), chia lưới chuẩn `WORLD_SCAN_STEP = 13` (tâm `-650..650`, 10.201 khung, sắp xếp đồng tâm từ `(0, 0)`) và lưu danh sách `active_mids` gồm các khung có ít nhất 1 thành (`citys`), Man (`npc_tent`) hoặc mỏ/ô đặc biệt (`infos` có `tile_type != 1`).
   - Lưu bằng ghi nguyên tử vào `LINHVUONG_DATA_DIR/map_index_s{server_id}.json` và chia sẻ cho mọi tài khoản chạy trên cùng máy chủ (`server_id`).
   - Lưu tâm khung `13×13` thay vì từng tọa độ mỏ/thành rời rạc giúp phủ 100% các khu vực hoạt động mà không phát sinh `Map.ashx?id=6` trùng lặp trên cùng một khung nhìn.

2. **Lập chỉ mục lũy tiến có lưu điểm dừng (Incremental & Resumable)**:
   - Khi chỉ mục chưa phủ hết 10.201 khung (`completed = False`), `WorldMapIndex` quét nối tiếp từ `cursor`, định kỳ lưu tiến độ xuống đĩa và **dừng sớm ngay khi thấy Man Thường hợp lệ đầu tiên** để kéo về đánh luôn, không bắt người dùng chờ quét hết bản đồ.
   - Sau khi lập chỉ mục xong (`completed = True`), mọi lượt quét sau chỉ duyệt tập `active_mids` đã lưu theo con trỏ xoay vòng (`scan_cursor`), loại bỏ hoàn toàn chi phí quét các vùng trống/biển/núi chết.
   - Cung cấp tùy chọn **"Quét toàn bản đồ"** (`GoiDanProfile.scan_full_map = True` mặc định; giữ `scan_full_map = False` mặc định ở constructor `GoiDan` để tương thích ngược) và nút **"🔄 Quét lại bản đồ"** đồng bộ trên Desktop Tkinter, Bảng Điều Khiển Web (`/api/accounts/{key}/tasks/goidan/map-index/reset`) và `AccountSession`.

3. **Bộ Đệm Mục Tiêu Toàn Bản Đồ & Chống Spam**:
   - Trong mỗi lần quét `Map.ashx?id=6`, mọi **Man Thường** (Cấp 1–10) nhìn thấy đều được nạp vào Bộ Đệm RAM theo `server_id` (TTL `300s`), giúp các lượt kéo kế tiếp lấy thẳng từ đệm mà không phải quét lại bản đồ; khi kéo gặp `ret=208/209` sẽ xóa khỏi đệm, khóa tạm và thử ứng viên kế tiếp.
   - Nếu quét trọn một vòng mà không thấy loại Man đang chọn, kích hoạt thời gian nghỉ `60s` (`EMPTY_SWEEP_COOLDOWN`) trước vòng quét mới; khi bị ngắt bởi `stop_event` hoặc `CaptchaRequired`, tiến độ chỉ mục vẫn được lưu nhưng không đặt cooldown rỗng.

4. **Ranh giới lọc Thiên Thành, Khóa mục tiêu & Tài Khoản Gọi Hộ**:
   - Giữ tôn trọng `shared_target_locks` (tránh kéo trùng mục tiêu mà **Bình Man** đang khóa) và ưu tiên đánh Man đã ở sát Thành (`<= 6 ô`) trước khi kéo mới.
   - Không loại trừ Man nguồn ở xa theo `skip_capital_radius` vì mục tiêu sẽ được kéo về sát Thành của người chơi; chỉ áp dụng `skip_capital_radius` khi chọn ô đất trống đích quanh Thành.
   - Khi bật **Tài Khoản Gọi Hộ** (ADR-0047), tài khoản chính đảm nhiệm quét `Map.ashx?id=6` và cập nhật chỉ mục, còn **Tài Khoản Gọi Hộ** chỉ gửi lệnh kéo `OPT.ashx?id=69`.
   - `AutomationEngine` gắn `stop_event` cho mọi task `run_once`/`run_step` để thao tác dừng từ Web Dashboard ngắt ngay vòng quét đang chạy.

## Đánh đổi và Hệ quả

- **Đạt được**: Giảm đáng kể số lượng request `Map.ashx?id=6` sau lượt lập chỉ mục đầu tiên, kéo được Man Thường trên phạm vi toàn bản đồ ngay từ những giây đầu tiên mà vẫn giữ khả năng dừng tức thì và chia sẻ chi phí quét giữa nhiều tài khoản cùng server.
- **Chấp nhận**: Cần duy trì một tệp JSON chỉ mục riêng theo `server_id` trên đĩa; nếu bản đồ server xuất hiện thành mới hoặc người chơi muốn lập lại vùng quét từ đầu, cần bấm **"🔄 Quét lại bản đồ"** để làm mới `map_index_s{server_id}.json`.
