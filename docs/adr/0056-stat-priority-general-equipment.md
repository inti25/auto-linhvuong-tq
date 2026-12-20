# Ưu Tiên Chỉ Số Trang Bị Cho Võ Tướng Và Văn Quan

Status: accepted

## Bối cảnh

Trong tính năng **Tự Động Trang Bị**, hệ thống mới chỉ đọc duy nhất chỉ số **Nội chính** (`row[6]`) từ `Common.ashx?id=24` để phục vụ riêng cho **Thái thú**; còn **Võ tướng**, **Quân sư**, **Mưu sĩ** và **Văn quan nhàn rỗi** đều đang ghép đồ thuần theo `(-level, -item_type_id, item_id)`.

Trong thực tế vận hành, người chơi thường muốn ưu tiên các chỉ số tác chiến hoặc hỗ trợ cụ thể thay vì chỉ nhìn vào cấp cường hóa hay mã loại trang bị — ví dụ **Võ tướng** ưu tiên `Sức Mạnh → Thống Lĩnh → Nhanh Nhẹn` và **Văn quan** ưu tiên `Mưu Trí → Mị Lực → Nội Chính`. Một món cấp thấp hơn nhưng đúng chỉ số chủ lực có thể phù hợp hơn một món cấp cao hơn nhưng cộng sai chỉ số.

## Quyết định

1. **Ánh xạ chỉ số từ `Common.ashx?id=24`**:
   - Đọc trực tiếp `row[4..6]` từ `Common.ashx?id=24` như chỉ số thực tế sau cường hóa của trang bị: `(Sức Mạnh, Nhanh Nhẹn, Thống Lĩnh)` cho **Võ tướng** và `(Mị Lực, Mưu Trí, Nội Chính)` cho **Văn quan**.
   - Không đưa Thể lực (`row[3]`) vào 3 chỉ số ưu tiên chính.

2. **So sánh tuần tự thuần (Lexicographic) và nhất quán nâng/thay đồ**:
   - Dùng khóa so sánh tuần tự thuần `(-stat_p1, -stat_p2, -stat_p3, -level, -item_type_id, item_id)` theo thứ tự 3 chỉ số đã chọn, và giữ thêm chế độ phụ `"Theo cấp trang bị (Cao → Thấp)"` với khóa `(-level, -item_type_id, item_id)`.
   - Áp dụng đồng nhất thứ tự ưu tiên chỉ số đã chọn cho cả 4 ô trang bị (`Mũ`, `Vũ khí`, `Giáp`, `Thú cưỡi`) của phân hệ tương ứng.
   - Khi `reassign_existing = False`, tiêu chí kiểm tra nâng/thay đồ đang mặc dùng **cùng một khóa ưu tiên** với lúc sắp xếp kho: một món trong kho xếp hạng cao hơn theo thứ tự chỉ số sẽ thay món đang mặc (kể cả khi món mới có cấp cường hóa thấp hơn nhưng hơn ở chỉ số ưu tiên cao hơn), và món cũ được trả lại kho cho các tướng phía sau.
   - Giữ nguyên thứ tự chia đồ giữa các tướng (**Võ tướng**: cấp `Cao → Thấp`; **Văn quan**: 3 tầng **Thái thú** → **Quân sư / Mưu sĩ đang biên chế** → **Văn quan nhàn rỗi**, trong mỗi tầng cấp `Cao → Thấp`).

3. **Bảo toàn luật riêng của Thái thú**:
   - **Thái thú** vẫn giữ luật riêng ở lượt đầu: ưu tiên chọn trang bị có `Nội chính > 0` cao nhất trước (dùng thứ tự **Ưu Tiên Chỉ Số Trang Bị** của **Văn quan** làm tiêu chí phụ khi bằng `Nội chính`), nhường các trang bị có `Nội chính = 0` cho **Quân sư / Mưu sĩ đang biên chế** và **Văn quan nhàn rỗi** (ghép theo **Ưu Tiên Chỉ Số Trang Bị** của **Văn quan**), rồi vét đồ còn dư ở lượt cuối theo thứ tự **Ưu Tiên Chỉ Số Trang Bị** của **Văn quan** (chỉ cho các ô chưa mặc đồ `Nội chính > 0`).

4. **Giao diện đồng bộ Desktop & Web, lưu Hồ Sơ, Nhật ký và Thuật ngữ**:
   - Mỗi phân hệ (**Võ tướng** và **Văn quan**) dùng 1 Combobox gồm đúng 6 hoán vị của 3 chỉ số cộng thêm 1 tùy chọn `"Theo cấp trang bị (Cao → Thấp)"`. Giá trị mặc định là `Sức Mạnh → Thống Lĩnh → Nhanh Nhẹn` cho **Võ tướng** và `Mưu Trí → Mị Lực → Nội Chính` cho **Văn quan**.
   - Cấu hình này được lưu tự động vào mục `equip` mới trong **Hồ Sơ Tài Khoản Riêng Biệt** (`Profile`), bảo đảm tương thích ngược hoàn toàn với hồ sơ cũ chưa có mục `equip`.
   - Ghi kèm các chỉ số khác 0 vào **Nhật Ký Tác Vụ** của hộp thoại Trang bị (ví dụ `Tên (Lv.X | ...)`) để người dùng dễ kiểm chứng lý do chọn đồ, trong khi giữ gọn 4 cột bảng trang bị ở dạng `Tên (Lv.X)`.
   - Chuẩn hóa thuật ngữ thống nhất là **Văn quan** và **Mưu Trí** trên toàn bộ giao diện và [GLOSSARY.md](../../GLOSSARY.md).

## Các phương án đã cân nhắc

- **Cố định cứng thứ tự chỉ số trong code**: Bị từ chối vì người chơi có nhiều đội hình/mục đích khác nhau (ví dụ Võ tướng đánh nhanh ưu tiên `Nhanh Nhẹn` trước, hoặc Văn quan ưu tiên `Mị Lực` / `Nội Chính`).
- **Ưu tiên `Cấp trang bị` trước rồi mới xét chỉ số, hoặc tính điểm tổng hợp có trọng số**: Bị từ chối vì khi đã chọn ưu tiên `Sức Mạnh → Thống Lĩnh → Nhanh Nhẹn`, người chơi kỳ vọng món cộng chỉ số ưu tiên #1 cao hơn sẽ thắng tuyệt đối, đồng nhất với quy tắc đang áp dụng cho **Thái thú**.
- **Bỏ luật riêng của Thái thú hoặc tách thêm bộ cấu hình thứ 3 riêng cho Thái thú**: Bị từ chối để tránh làm phức tạp giao diện và vẫn bảo vệ nguyên tắc không lấy nhầm đồ thuần tác chiến của **Quân sư / Mưu sĩ** khi **Thái thú** chỉ cần **Nội chính**.
- **Chỉ điền ô trống khi `reassign_existing = False`**: Bị từ chối để tránh sự bất nhất giữa lúc sắp xếp kho và lúc quyết định thay đồ đang mặc.
- **Dùng 3 Combobox `#1 / #2 / #3` cho mỗi phân hệ hoặc cấu hình riêng từng ô (`Mũ`, `Vũ khí`, `Giáp`, `Thú cưỡi`)**: Bị từ chối vì 3 chỉ số chỉ có 6 hoán vị; dùng 1 Combobox/phân hệ gọn trên cả Desktop lẫn Web và loại bỏ hoàn toàn khả năng chọn trùng chỉ số.

## Hệ quả

- **Tương thích ngược**: Hồ sơ cũ chưa có mục `equip` tự động nhận mặc định Võ `Sức Mạnh → Thống Lĩnh → Nhanh Nhẹn` và Văn `Mưu Trí → Mị Lực → Nội Chính`.
- **Hành vi thay đồ theo chỉ số**: Với so sánh tuần tự thuần, hệ thống có thể thay một món cấp cường hóa cao bằng một món cấp thấp hơn nếu món mới có chỉ số ưu tiên cao hơn; người chơi có thể chuyển về `"Theo cấp trang bị (Cao → Thấp)"` bất cứ lúc nào nếu muốn hành vi cũ.
- **Đồng bộ thuật ngữ**: Toàn bộ tài liệu và giao diện thống nhất dùng **Văn quan** và **Mưu Trí** theo [GLOSSARY.md](../../GLOSSARY.md).
