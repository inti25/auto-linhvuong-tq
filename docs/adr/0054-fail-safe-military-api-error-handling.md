# Nguyên Tắc Fail-Safe Cho Các API Biên Chế Quân Đội (Không Ghi Nhận Lỗi Là 0)

Status: accepted

## Bối cảnh

Trong quy trình **Biên Chế Quân Tự Động**, **San Đều Quân**, **Luyện Sĩ Khí**, **Chuyển quân giới** và giám sát **Ngưỡng Quân An Toàn**, bot phụ thuộc vào nhiều API đọc trạng thái từ máy chủ game (`Common.ashx?id=76`, `27`, `16`, `12`, `32`, `29`, `40` và `City.ashx?id=6`, `7`) trước khi ra quyết định chiêu mộ (`OPT.ashx?id=41`), biên chế (`OPT.ashx?id=6`), điều quân (`OPT.ashx?id=39`, `50`), tăng nhân khẩu (`OPT.ashx?id=4`) hoặc luyện sĩ khí (`OPT.ashx?id=47`).

Trước đây, nhiều điểm trong mã nguồn dùng chung giá trị `None` / `{}` / `0` cho cả hai trường hợp: dữ liệu thực tế bằng `0` hợp lệ và lỗi từ máy chủ (`resp is None`, `ret != 0`, hoặc `ret == 0` nhưng thiếu cấu trúc dữ liệu bắt buộc / thiếu bản ghi Thành). Hệ quả là khi máy chủ trả về lỗi:
- `ThaoPhatAutoRunner`, `adjust_thaophat_troops`, `NienThuTask`, `ArmyProvisioner.adjust_troops` / `balance_troops` và bước đọc lại `post_roster` trong `adjust_binhman_troops` xem quân số hiện tại là `0`, dẫn tới chiêu mộ và biên chế vượt **Định Mức Biên Chế**.
- `BinhMan._evaluate_needs_return` và `_check_safety_thresholds` tính tỷ lệ quân là `0%`, gây rút **Doanh trại** nhầm về **Thành** mẹ hoặc treo chờ quân giả.
- `check_recruits` (`Common.ashx?id=27`) lỗi bị ép `known_avail = 0`; `check_idle_population` (`City.ashx?id=6`) lỗi bị quy thành `ret=34` (thiếu dân) và bật cờ chờ Quan Phủ.
- `MoraleTrainer` (`Common.ashx?id=76`) nuốt lỗi thành `{}` rồi cộng lạc quan hoặc dùng `loyalty` làm sĩ khí (`roster.py`), dẫn tới bỏ qua luyện sĩ khí hoặc spam lệnh gây lỗi `40`.
- `LogisticsTask.get_city_weapon_stocks` (`Common.ashx?id=16`) trả `[]` khi lỗi (coi tồn kho **Quân Giới** = `0`); `inspect_general_statuses` (`Common.ashx?id=32`) trả `{}` (coi mọi tướng rảnh rỗi); `get_incoming_move_duration` (`Common.ashx?id=40`) trả `0` (coi như đã hành quân tới nơi); `BattleEngine._change_formation_preserving_plan` (`Common.ashx?id=12`) cache tỷ lệ rút quân về `0`.
- `serialize_roster()` và các bảng tướng UI hiển thị `army is None` thành `0 / 0 / 0` hoặc ghi đè `self.roster` hợp lệ trước đó.

## Quyết định

1. **Phân loại lỗi máy chủ nghiêm ngặt trên toàn bộ API đọc quân sự**:
   - Coi là **lỗi / Quân Số Không Xác Định** mọi phản hồi `None`, không phải `dict`, `ret != 0`, thiếu `ret` (ở endpoint bắt buộc), sai kiểu dữ liệu hoặc `ret == 0` nhưng thiếu cấu trúc bắt buộc (ví dụ thiếu `"list"` ở `Common.ashx?id=76`/`16`/`32`, không tìm thấy `city_id` ở `Common.ashx?id=27`, thiếu cả `m_lpopulation_idle_man` và `population` ở `City.ashx?id=6`).
   - Chỉ ghi nhận giá trị `0` khi phản hồi đạt chuẩn hợp lệ (`ret == 0` kèm đầy đủ cấu trúc) và con số thực tế từ máy chủ bằng `0` (ví dụ tướng 0 quân vắng mặt trong `Common.ashx?id=76` khi `list` hợp lệ và căn cứ không nằm trong `_army_fetch_failed_bases`).

2. **Thử lại tối đa 3 lần cho API đọc — giữ nguyên cấm auto-retry cho API ghi không idempotent**:
   - Với mọi API đọc liên quan đến biên chế (`Common.ashx?id=76`, `27`, `16`, `12`, `32`, `29`, `40`, `City.ashx?id=6`, `7`), nếu gặp lỗi tạm thời (mạng, HTTP lỗi hoặc `ret != 0`/payload thiếu, ngoại trừ Captcha `110`/`73` phải ném `CaptchaRequired` ngay và `198599` do `GatewayClient` tự relogin), thực hiện tối đa **3 lượt gọi** (1 lần đầu + 2 lần thử lại với giãn cách ngắn).
   - Các API ghi không idempotent (`OPT.ashx?id=6`, `OPT.ashx?id=39`, `OPT.ashx?id=41`) giữ nguyên quy tắc không tự retry khi mất mạng hoặc HTTP `502/503/504` sau khi đã gửi request, tránh biên chế hoặc chiêu mộ trùng lặp.

3. **Fail-safe ở tầng nghiệp vụ sau khi hết 3 lần thử**:
   - **Tác vụ tự động & nút Biên chế thủ công**: Bỏ qua chu kỳ hiện tại (hoặc dừng thao tác thủ công và báo lỗi rõ ràng), tuyệt đối không nội suy `0` để chiêu mộ, biên chế, san đều quân, luyện sĩ khí, đổi trận hình hay rút Doanh trại về Thành mẹ.
   - `ArmyProvisioner.adjust_troops` / `balance_troops`: Không tự diễn giải `current_army=None` là `0` khi căn cứ chưa đọc tin cậy; nếu `check_recruits` (`Common.ashx?id=27`) lỗi sau 3 lần thử thì dừng nhánh biên chế đó thay vì đặt `known_avail = 0`; nếu `check_idle_population` (`City.ashx?id=6`) lỗi sau 3 lần thử thì trả lỗi đọc dữ liệu và không bật `_waiting_population[cid] = True`.
   - `MoraleTrainer`: Phân biệt lỗi `Common.ashx?id=76` với dữ liệu hợp lệ; tuyệt đối không cộng lạc quan `curr += add_point` hay fallback về `0`/`loyalty` khi máy chủ lỗi.
   - `Roster` / `Logistics` / `Battle`: `inspect_general_statuses` báo lỗi/không xác định thay vì trả `{}` (tránh coi tướng bận là rảnh); `fetch_roster` không làm rỗng danh sách Thành hoặc cắt Doanh trại khỏi Hồ Sơ khi `Common.ashx?id=29` / `City.ashx?id=7` / `Common.ashx?id=32` lỗi; `get_city_weapon_stocks` (`Common.ashx?id=16`), `get_incoming_move_duration` (`Common.ashx?id=40`) và `_change_formation_preserving_plan` (`Common.ashx?id=12`) báo lỗi/hủy thao tác an toàn thay vì trả `[]`/`0` hoặc cache thông số `0`.

4. **Hiển thị UI / Web & bảo lưu dữ liệu hiển thị**:
   - Khi `Common.ashx?id=76` lỗi sau 3 lần thử trong `reload_roster()`, nếu phiên đang giữ `Army` đáng tin trước đó cho cùng tướng thì bảo lưu số liệu cũ kèm cờ `army_reliable: false` thay vì ghi đè thành `0`; nếu chưa từng có dữ liệu tin cậy thì giữ `army: null` (`army_reliable: false`) và hiển thị `-`/`?` trên giao diện Desktop/Web.
   - Các vòng lặp tự động và nút **Biên chế ngay** chỉ tin vào `fetch_roster` mới vừa đọc thành công (`has_reliable_armies(cid) == True`), không dùng dữ liệu cũ từ cache hiển thị để tính toán biên chế.

## Các phương án đã cân nhắc

- **Vẫn gửi thử lệnh `OPT.ashx?id=6` / `OPT.ashx?id=41` khi API đọc lỗi và chờ máy chủ từ chối**: Bị từ chối vì `OPT.ashx?id=6` chỉ cộng thêm quân và sẽ gây biên chế vượt **Định Mức Biên Chế** nếu giả định quân số hiện tại là `0`.
- **Không lưu lại dữ liệu cũ khi `reload_roster()` lỗi `76`**: Bị từ chối một phần; giữ `army: null` khi chưa có dữ liệu và bảo lưu giá trị cũ kèm cảnh báo `army_reliable: false` trên UI giúp người dùng không bị giật số về `0` khi mạng chập chờn, trong khi luồng tự động vẫn bị khóa an toàn bởi `has_reliable_armies`.

## Hệ quả

- Triệt tiêu hoàn toàn rủi ro mua thừa tân binh, biên chế tràn định mức, rút trại nhầm hoặc ghi đè hiển thị về `0` khi máy chủ game phản hồi lỗi cục bộ.
- Một số test mock tối giản trước đây (như mock trả `{"ret": 0}` không kèm `"list"` cho `Common.ashx?id=76` hoặc `Common.ashx?id=27`) cần được cập nhật payload chuẩn để phản ánh đúng hợp đồng dữ liệu máy chủ.
