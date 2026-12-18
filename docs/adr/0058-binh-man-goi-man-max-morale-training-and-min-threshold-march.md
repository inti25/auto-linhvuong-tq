# 0058: Luyện Sĩ Khí Về 100 và Mở Cổng Xuất Quân Theo Sĩ Khí Tối Thiểu Cho Bình Man và Gọi Man

Status: accepted

Trong Bình Man và Gọi Man, trước đây `min_morale` vừa làm trần luyện sĩ khí vừa bị `MoraleTrainer.adjust_squad_morale` dùng làm điều kiện chặn xuất quân mỗi khi còn tướng có `upgrading_time > 0` ([ADR-0032](0032-unified-morale-training-across-combat-modules.md)). Để tối đa hóa sức chiến đấu mà không gây nghẽn nhịp đánh, chúng tôi cập nhật phần điều kiện chờ `upgrading_time == 0` của ADR-0032 cho Bình Man và Gọi Man: luôn ưu tiên kích hoạt luyện sĩ khí về `100` cho mọi **Võ tướng xuất kích** rảnh (`upgrading_time == 0` và `morale < 100`), đồng thời mở cổng xuất quân ngay trong cùng chu kỳ khi toàn bộ đạo quân đạt **Sĩ Khí Tối Thiểu** (`current_morale >= min_morale`) kể cả lúc đang **Đếm Ngược Luyện Sĩ Khí**.

## Considered Options

- **Giữ nguyên cơ chế chặn hoàn toàn `upgrading_time > 0` và tăng trần `target_morale = 100`**: loại bỏ vì người chơi phải chờ hết mọi nhịp đếm ngược đến 100 mới được xuất quân, làm chậm tốc độ cày Bình Man / Gọi Man dù sĩ khí hiện tại đã đạt ngưỡng an toàn.
- **Cho xuất quân ngay khi `current_morale >= min_morale` nhưng bỏ qua bảo vệ biên chế và san đều khi `upgrading_time > 0`**: loại bỏ vì máy chủ từ chối API bổ sung quân (`OPT.ashx?id=6`) và **San Đều Quân** (`OPT.ashx?id=39`) trong lúc `upgrading_time > 0`, dẫn tới xuất quân thiếu quân tại Thành hoặc đạo quân bị lệch binh lực dù người dùng đã bật biên chế / san đều.
- **Tách trần luyện `100` khỏi cổng `current_morale >= min_morale` kèm chốt bảo vệ biên chế tại Thành và San Đều Quân**: được chọn vì tận dụng được cơ chế kích hoạt luyện lên `100` trước khi hành quân, giữ nguyên chống lỗi `ret=40`, và bảo đảm không xuất kích với đạo quân thiếu hoặc lệch quân ngoài ý muốn.

## Consequences

- `MoraleTrainer.adjust_squad_morale` luôn luyện tới trần `MAX_MORALE = 100` và dùng tham số `target_morale` làm **Sĩ Khí Tối Thiểu**; chỉ đưa vào `wait_reasons` khi có tướng `current_morale < min_morale` (hoặc không đọc được dữ liệu tin cậy từ `Common.ashx?id=76`). Nếu lệnh `OPT.ashx?id=47` (vd mã lỗi `15` thiếu lúa/vàng) lỗi ở tướng đã đạt `current_morale >= min_morale`, hệ thống chỉ ghi log cảnh báo và vẫn cho xuất quân.
- Tại Thành (Bình Man Chế độ 2 và Gọi Man), khi bật **Luyện Sĩ Khí** (`auto_morale = True`) và **Biên Chế Quân Tự Động** với **Định Mức Biên Chế** dương mà có tướng còn thiếu quân nhưng đang vướng `upgrading_time > 0`, bot vẫn ưu tiên kích hoạt sĩ khí cho các tướng khác rồi trả `waiting_troops` chờ hết đếm ngược để bù đủ 100% định mức trước khi xuất kích. Tại Doanh trại (Bình Man Chế độ 1), tướng vẫn xuất kích nếu quân số đạt **Ngưỡng Quân An Toàn**; riêng khi Doanh trại cần rút về Thành mẹ (`needs_camp_army_retreat`) nhưng có tướng đang `upgrading_time > 0`, bot trả `waiting_troops` ngay mà không kích hoạt thêm `OPT.ashx?id=47` để tránh kéo dài vòng chờ rút.
- Khi bật **San Đều Quân** (cùng `auto_morale = True`) ở cả Thành lẫn Doanh trại, nếu sau bước biên chế vẫn còn chênh lệch binh chủng `> 1` giữa các Võ tướng rảnh và có tướng vướng `upgrading_time > 0`, bot trả `waiting_troops` chờ hết đếm ngược để san đều xong mới xuất quân.
- Các nhánh hồi phục sau trận và nút biên chế thủ công Desktop/Web bỏ qua lệnh biên chế/điều về Thành mẹ đối với tướng đang `upgrading_time > 0`, trong khi vẫn luyện sĩ khí về `100` cho các tướng rảnh.
- **Thảo Phạt** (**Xuất Quân Sớm Theo Sĩ Khí** theo thời gian hành quân) và **Niên Thú** giữ nguyên hành vi cũ, không bị ảnh hưởng.
