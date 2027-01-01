# LinhVuong

Công cụ tự động hóa (bot) cho game web Linh Vương, xây dựng và chuẩn hóa từ phân tích dịch ngược ZMan.exe và ZBuild.exe.
Phạm vi v1: Gọi Man, Thảo Phạt, Bình Man, Xây Dựng, Nghiên Cứu Kỹ Thuật, Chuyển Quân Giới, An Dân.

## Language

**Thành**:
Căn cứ chính hoặc phân thành kiên cố của người chơi, có cấp độ, tài nguyên khoáng sản, kiến trúc nội thành và tường thành bảo vệ (ID dương).
_Avoid_: Thành trì (khi cần phân biệt với Doanh trại), base

**Doanh trại**:
Căn cứ dã ngoại hoặc đồn trú lưu động của người chơi trên bản đồ thế giới, có thể đóng quân, xuất kích đánh Man và di chuyển vị trí (ID âm hoặc định danh qua `lTentID`).
_Avoid_: Trại tạm, Trại Di Chuyển, camp, tent

**Căn Cứ**:
Đơn vị địa bàn thuộc quyền sở hữu của người chơi trên bản đồ, bao gồm cả **Thành** (ID dương) và **Doanh trại** (ID âm).
_Avoid_: Danh sách thành (khi có cả Doanh trại), sở hữu, node bản đồ

**Võ tướng**:
Tướng chuyên về quân sự (loại 2), có chỉ số dũng võ, thể lực, sĩ khí; trực tiếp thống lĩnh binh mã xuất chinh dã ngoại, tham gia Thảo Phạt, Bình Man, Gọi Man.
_Avoid_: Tướng võ, martial

**Văn quan**:
Tướng chuyên về mưu trí, nội chính và điều hành (loại 1), đảm nhiệm chức vụ **Thái thú**, **Quân sư**, nghiên cứu Kỹ Thuật Đại Học hoặc **Mưu sĩ** hỗ trợ, không tham gia đánh ải Thảo Phạt.
_Avoid_: Quan văn, Văn tướng, mưu sĩ (khi chỉ chung văn chức)

**Mưu sĩ**:
Văn quan được biên chế đi theo hỗ trợ trực tiếp cho một Võ tướng cụ thể trong tác chiến (`special_status = 3`).
_Avoid_: Partner, quân sư (khi chỉ Mưu sĩ đi theo Võ tướng)

**Thái thú**:
Chức vụ điều hành nội chính của một Thành do một Văn quan đảm nhiệm (`special_status = 1`); khi đang giữ chức vụ này thì không thể đồng thời làm **Quân sư** hay **Mưu sĩ**.
_Avoid_: Chủ thành, mayor

**Quân sư**:
Chức vụ cố vấn cấp Thành do một Văn quan đảm nhiệm (`special_status = 2`), tách biệt với **Mưu sĩ** đi theo Võ tướng (`special_status = 3`); khi đang giữ chức vụ này thì không thể đồng thời làm **Thái thú** hay **Mưu sĩ**.
_Avoid_: Mưu sĩ (khi chỉ chức vụ cấp Thành), advisor

**Lòng trung thành**:
Chỉ số gắn bó của Văn quan hoặc Võ tướng (thang 0–100), khác với Sĩ khí của đạo quân.
_Avoid_: Độ trung thành, loyalty (khi nói tiếng Việt)

**Ban thưởng**:
Hành động dùng Vàng khôi phục Lòng trung thành của Văn quan hoặc Võ tướng lên mức tối đa (100).
_Avoid_: Thưởng vàng, tăng trung thành, reward

**Điểm Tiềm Năng**:
Điểm thuộc tính chưa phân bổ của **Văn quan** hoặc **Võ tướng** nhận được khi thăng cấp.
_Avoid_: skill point, free points, điểm tự do

**Cộng Điểm Tướng**:
Hành động phân bổ **Điểm Tiềm Năng** vào 3 chỉ số cơ bản của **Võ tướng** (Sức Mạnh, Nhanh Nhẹn, Thống Lĩnh) hoặc **Văn quan** (Mị Lực, Mưu Trí, Nội Chính).
_Avoid_: add points, nâng điểm, tăng thuộc tính

**Di trại**:
Hành động dời Doanh trại dã ngoại từng bước trên bản đồ tọa độ về hướng mục tiêu trước khi xuất kích hoặc theo tọa độ chỉ định.
_Avoid_: Dời trại, di chuyển trại, relocate

**Di Trại Độc Lập**:
Hành động điều khiển Doanh trại dời vị trí tuần tự từng bước trên bản đồ tọa độ đến vị trí đích (X, Y) chỉ định mà không gắn liền với chu trình Bình Man.
_Avoid_: Dời trại thủ công, di chuyển trại tự do, camp navigation

**Lách Vật Cản**:
Cơ chế tự động dò tìm các ô phụ cận có cự ly Chebyshev gần đích nhất khi bước di chuyển thẳng của Doanh trại bị chặn bởi chướng ngại vật địa hình hoặc công trình (mã lỗi 39).
_Avoid_: Dò đường tránh vật cản, bypass obstacle, detour

**Tăng tốc**:
Hành động sử dụng đạo cụ (Lệnh bài tăng tốc / Vàng) để giảm thời gian hoặc hoàn tất tức thì một tiến trình nâng cấp công trình hoặc nghiên cứu.
_Avoid_: Speedup, cắn bùa tăng tốc

**DS kiến trúc** (Đại Sư Kiến Trúc / Kích hoạt kiến trúc):
Đặc quyền đạo cụ mở rộng hàng đợi thi công từ 1 công trình mặc định lên tối đa 3 công trình xây dựng cùng lúc (`OPT.ashx?id=69, type=3`), đồng thời tăng 20% tốc độ xây dựng. Thời hạn hiệu lực được kiểm tra qua trường `plus_finish` từ `GET /api/city/pagebuilding` (legacy: `Common.ashx?id=77`).
_Avoid_: Boost 20%, kích hoạt bonus

**Chuyển quân giới**:
Hoạt động điều chuyển binh lính (bộ binh, kỵ binh, cung binh) và khí tài giữa các Thành và Doanh trại của người chơi.
_Avoid_: Vận chuyển lính, gửi quân, logistics

**Chuyển Tài Nguyên**:
Hoạt động điều chuyển trực tiếp 5 loại tài nguyên (Gỗ, Sắt, Đá, Thực, Vàng) từ một **Thành** có Chợ hoặc Tập Thị sang **Căn Cứ** khác hoặc tọa độ đích bằng **Thương Đội** (riêng Vàng không áp dụng cho **Doanh trại**).
_Avoid_: Bơm tài nguyên, ship đồ, gửi tài nguyên, **Chuyển quân giới**

**Thương Đội**:
Đơn vị vận tải của Chợ hoặc Tập Thị tại một **Thành**, có tải trọng cố định mỗi chuyến và tự động quay về sau khi giao hàng.
_Avoid_: Xe hàng, thương nhân, caravan, trader

**Man**:
Mục tiêu NPC trên bản đồ (trại quái) mà tướng xuất quân đánh, có loại (`man_type`) và `target_id`.
_Avoid_: Quái, monster

**Mục tiêu**:
Một Man cụ thể đang tồn tại trên bản đồ, định danh bằng `target_id`.
_Avoid_: Target (khi nói tiếng Việt), địch

**Man Thường**:
Các đạo quân **Man** tự nhiên từ Cấp 1 đến Cấp 10 phân bố trên bản đồ thế giới (Uy Quốc đến Hổ Báo Kỵ), có thể bị kéo về ô trống sát **Thành** qua **Gọi Man**.
_Avoid_: Dân thường, Man hoang dã, quái thường

**Gọi Man**:
Hành động triệu hồi hoặc kéo **Man** (gồm **Man Thường** từ phạm vi toàn bản đồ hoặc lân cận về sát **Thành**, và **Vong Linh** triệu hồi tại chỗ quanh Thành) để đánh luyện tướng.
_Avoid_: Gọi dân, summon

**Võ tướng xuất kích**:
Các Võ tướng có vai trò võ quan (`role == "vo"`) được người chơi tích chọn tham gia đạo quân viễn chinh đánh Man, Gọi Man hoặc Thảo Phạt.
_Avoid_: Tướng đánh, active general, selected general

**Đợt xuất quân**:
Một lệnh xuất kích tấn công mục tiêu dã ngoại (`OPT.ashx?id=53`), mang tối đa 3 đạo quân (3 Võ tướng). Khi danh sách Võ tướng xuất kích vượt quá 3, hệ thống tự động chia thành nhiều đợt xuất quân liền nhau tới cùng một mục tiêu.
_Avoid_: Attack wave, đợt đánh

**Thảo Phạt**:
Chiến dịch tấn công các cứ điểm dã ngoại theo 8 cấp độ chiến dịch, chỉ sử dụng tối đa 5 Võ tướng.
_Avoid_: Đánh ải, càn quét

**Bình Man**:
Chế độ tự động quét và tấn công Man quanh Thành hoặc Doanh trại lưu động.

**Thiên Thành**:
Thành cấp 5 hoặc 6; vùng phụ cận quanh nó bị loại khỏi phạm vi quét đánh Man.

**Mid**:
Mã số định danh một ô trên bản đồ thế giới, tương ứng một tọa độ (x, y).
_Avoid_: Map ID, ô số

**Quét**:
Thu thập thông tin các Man và thực thể trong một vùng bản đồ ô lưới.
_Avoid_: Scan (khi nói tiếng Việt)

**Khóa mục tiêu**:
Đánh dấu tạm thời một Mục tiêu đã có nhiệm vụ nhận để nhiệm vụ khác không đánh trùng.
_Avoid_: Lock

**Ưu Tiên Căn Cứ Gần Nhất**:
Quy tắc giải quyết xung đột mục tiêu trong Bình Man Đa Căn Cứ: Khi một Mục tiêu Man nằm trong phạm vi quét của nhiều Căn Cứ cùng lúc, quyền khóa và xuất kích được ưu tiên tuyệt đối cho Căn Cứ có cự ly gần Mục tiêu nhất.
_Avoid_: Gần nhất đánh trước, tranh mục tiêu

**Trận hình**:
Thế trận xuất binh và giao chiến của đạo quân (Trùy hình, Câu hình, Kê hình, Hạc dực, Ngư lân) quyết định hiệu quả tương khắc ngũ hành.
_Avoid_: Đội hình

**Chiến trường**:
Không gian diễn ra trận giao chiến giữa quân ta và quân địch theo từng hiệp đấu.

**Bắt sống BOSS**:
Hành động nhận diện BOSS dã ngoại / Thất Man (định danh qua cờ hiệu đặc biệt `0x20` / `flag = 32` hoặc danh hiệu Boss tối cao, xuất hiện tại ô 11 hoặc các vị trí chỉ huy địch) và cô lập BOSS sống đến cuối trận (sau khi tiêu diệt hết lính bảo vệ có cờ thường `0x10`) bằng cách chuyển toàn bộ quân ta sang thế Phòng ngự để người chơi vào thi triển lệnh Cầm Hoạch (`action = 5` qua `Common.ashx?id=71`) bắt sống Boss.
_Avoid_: Giữ slot 19, đánh chết Boss, diệt sạch toàn bộ

**Tự Động Bắt Sống BOSS Bằng Coin**:
Tính năng tự động gửi lệnh Cầm Hoạch (`OPT.ashx?id=54, action=5`) để bắt sống BOSS Man bằng Coin (元宝 / Ngân bảo) ngay khi sĩ khí của BOSS giảm xuống dưới ngưỡng an toàn (< 60), đồng thời kiểm tra chi phí và tỷ lệ qua `Common.ashx?id=71`, điều chuyển các đạo quân khác sang thế Phòng Ngự (`action=3`) để tránh đánh chết Boss.
_Avoid_: Bắt mù quáng, cắn vcoin vô tội vạ, spam action 5 khi sĩ khí cao

**Thông Báo Đa Kênh**:
Cơ chế phát tín hiệu cảnh báo tức thì đồng thời qua thông báo cục bộ trên nền tảng vận hành (Windows Desktop Toast kèm âm thanh trên bản Desktop, hoặc Web Toast/Browser Notification kèm âm thanh Web Audio trên Bảng Điều Khiển Web), ghi nhật ký tác vụ và đẩy tin nhắn từ xa qua Telegram Bot khi phát hiện sự kiện quan trọng (như BOSS xuất hiện trên chiến trường, **Cảnh Báo Quân Tấn Công**, hết **Quân Giới** khi biên chế, tác vụ tạm dừng vì Captcha hoặc gián đoạn phiên kết nối).
_Avoid_: Báo lẻ kênh, notification đơn lẻ, log thông thường

**Cảnh Báo Quân Tấn Công** (`Incoming Attack Alert`):
Cơ chế giám sát thụ động định kỳ quân tình của toàn bộ **Căn Cứ** để phát **Thông Báo Đa Kênh** khi phát hiện đạo quân tấn công đang hành quân tới hoặc trận phòng thủ đang diễn ra tại căn cứ.
_Avoid_: Báo động chiến tranh, war ping, auto thủ thành

**An Dân**:
Hành động tế trời hoặc phát lương thực (`OPT.ashx?id=4`) khôi phục lòng dân và sĩ khí thành trì, triệt tiêu dân nộ để ngăn ngừa bạo loạn.
_Avoid_: Khuyên dân, vỗ về

**Tăng Nhân Khẩu**:
Hành động gọi Quan Phủ (`OPT.ashx?id=4`, `lType=4`) bổ sung dân số cho Thành khi thiếu dân chiêu mộ tân binh.
_Avoid_: Gọi dân, hồi dân

**Cống quận**:
Hoạt động đóng góp hoặc cống hiến từ một **Thành** cho công trình cấp quận tương ứng (Quan Phủ hoặc Tường Thành), không áp dụng cho **Doanh trại**.
_Avoid_: Cống hiến thành, tribute

**Kỹ Thuật Đại Học**:
29 công nghệ nâng cấp tại viện Đại Học quyết định sản lượng tài nguyên và năng lực tác chiến quân binh.
_Avoid_: Công nghệ, tech

**Binh Pháp**:
Đạo cụ tiêu hao giúp hoàn tất hoặc rút ngắn tức thì thời gian nghiên cứu Kỹ Thuật Đại Học (`OPT.ashx?id=180`).
_Avoid_: Sách tăng tốc

**Hàng Đợi Xây Dựng**:
Danh sách các công trình được người dùng tích chọn và sắp xếp thứ tự ưu tiên nâng cấp trong thành theo từng vị trí ô đất (`pid`).
_Avoid_: Queue xây, slot xây

**Hàng Đợi Nghiên Cứu**:
Danh sách các Kỹ Thuật Đại Học được tích chọn và xếp thứ tự ưu tiên nâng cấp tự động.

**Ngưỡng An Toàn**:
Trong Bình Man được tách thành hai ngưỡng độc lập theo `%` (`0` = tắt): **Thể Lực An Toàn** (`stamina_threshold`, mặc định `30%` — chờ hồi phục thể lực tại chỗ khi có tướng dưới ngưỡng) và **Ngưỡng Quân An Toàn** (`army_threshold`, mặc định `30%` — ngưỡng quân số rút Doanh trại về Thành mẹ khi hao quân ở Chế độ 1 hoặc giữ quân tại Thành khi chưa đạt ngưỡng). Riêng khi biên chế tại Thành có bật Biên Chế Quân Tự Động và Định Mức Biên Chế dương, hệ thống luôn chờ bổ sung đủ 100% Định Mức Biên Chế và đạt **Sĩ Khí Tối Thiểu** mới xuất quân.
_Avoid_: Mức an toàn, return threshold, threshold cũ

**Thời Gian Đóng Băng**:
Khoảng thời gian Doanh trại phải tạm dừng sau mỗi bước dời vị trí trước khi có thể dời tiếp hoặc xuất trận (`frozen_time`).
_Avoid_: Cooldown dời trại, frozen time

**Hồ Sơ Cấu Hình**:
File dữ liệu JSON duy nhất (lược đồ v2) lưu trữ toàn bộ trạng thái thiết lập và quy hoạch tự động hóa của tất cả các phân hệ theo đúng kiểu số chuẩn và ID miền thực tế (không lưu chỉ số dropdown UI, không giữ khóa cũ hay tệp quy hoạch rời).
_Avoid_: Config lẻ, file lưu cấu hình riêng, profile_settings, build_plans.json, tech_plans.json

**Luyện Sĩ Khí**:
Hành động tăng điểm sĩ khí cho tướng tại Điểm Tướng Đài (`OPT.ashx?id=47`), mỗi lần tăng tối đa 10 điểm và có thời gian đếm ngược hoàn tất.
_Avoid_: Nâng sĩ khí, tăng morale, buff sĩ khí

**Luyện Sĩ Khí Đa Thành**:
Tính năng điều phối luyện sĩ khí đồng loạt cho tất cả tướng có quân đội đồn trú tại các Thành và Doanh trại khác nhau theo cơ chế vòng lặp chu kỳ (Tick Scheduler), tự động kích hoạt song song và lặp các nhịp 10 điểm cho đến khi chạm Sĩ Khí Mục Tiêu mà không bị giới hạn số luồng worker.
_Avoid_: Buff morale hàng loạt, train sĩ khí đa thành, nâng sĩ khí hàng loạt

**Đếm Ngược Luyện Sĩ Khí**:
Khoảng thời gian (tính bằng giây) một Võ tướng đang trong tiến trình nâng sĩ khí máy chủ (`upgrading_time > 0`); trong thời gian này cấm gửi thêm lệnh nâng để tránh phát sinh mã lỗi 40 hoặc bị hệ thống máy chủ nhận diện tự động hóa.
_Avoid_: Timer sĩ khí, thời gian nâng dở

**Sĩ Khí Tối Thiểu**:
Ngưỡng sĩ khí hiện tại thấp nhất cho phép **Võ tướng xuất kích** ra trận ở Bình Man và Gọi Man, tách biệt với mục tiêu trần `100` của **Luyện Sĩ Khí** và cho phép xuất quân ngay khi sĩ khí hiện tại đạt ngưỡng kể cả lúc tướng còn đang **Đếm Ngược Luyện Sĩ Khí**.
_Avoid_: Sĩ khí mục tiêu (khi dùng để chặn xuất quân), min morale, trần luyện sĩ khí

**Giãn Cách Vi Mô**:
Khoảng trễ ngẫu nhiên (100ms - 250ms) chèn giữa các lệnh `OPT.ashx?id=47` gửi lên máy chủ trong cùng một nhịp kích hoạt đồng loạt nhằm phân tán gói tin và bảo vệ tài khoản khỏi cơ chế phát hiện bot theo tần suất.
_Avoid_: Sleep cứng, spam request

**Xuất Quân Sớm Theo Sĩ Khí**:
Cơ chế trong Thảo Phạt cho phép đạo quân xuất kích ngay khi lượt nâng sĩ khí cuối cùng đảm bảo đạt ngưỡng tối thiểu và thời gian đếm ngược còn lại nhỏ hơn hoặc bằng thời gian hành quân ($up\_t \le travel\_time$).
_Avoid_: Đi sớm, bỏ qua sĩ khí

**Định Mức Biên Chế**:
Quân số mục tiêu theo từng binh chủng (Bộ binh, Kỵ binh, Cung thủ) áp dụng chung cho các Võ tướng xuất kích của từng phân hệ; hệ thống chỉ bù phần quân số thiếu hụt và giữ nguyên nếu tướng đang mang nhiều quân hơn định mức.
_Avoid_: Mức lính mục tiêu, target army, biên chế cố định

**Biên Chế Quân Tự Động**:
Quy trình chuẩn bị quân lực trước khi xuất kích (Thảo Phạt, Bình Man, Gọi Man): trị thương Võ tướng, chiêu mộ tân binh tại Thành hoặc lấy từ quân đồn trú sẵn có tại Doanh trại để bù theo Định Mức Biên Chế, sau đó ưu tiên **Luyện Sĩ Khí** về `100` (hoặc đạt ngưỡng mục tiêu) và kiểm tra **Sĩ Khí Tối Thiểu**.
_Avoid_: Bổ sung lính, refill lính, auto recruit

**Biên Chế Từng Phần**:
Cơ chế khi không đủ tân binh hoặc dân nhàn rỗi cho toàn bộ Định Mức Biên Chế (kể cả sau khi thử Tăng Nhân Khẩu), bot tự động chiêu mộ hết số dân nhàn rỗi hiện có và biên chế ngay phần quân khả dụng cho Võ tướng xuất kích để kịp thời Luyện Sĩ Khí trong lúc chờ hồi Quan Phủ.
_Avoid_: biên chế thiếu rồi đi luôn, partial refill

**San Đều Quân**:
Cơ chế tự động cân bằng quân số hiện có theo từng binh chủng (Bộ binh, Kỵ binh, Cung binh) giữa các **Võ tướng xuất kích** đang rảnh rỗi trong cùng một **Căn Cứ** trước khi tiến hành **Biên Chế Quân Tự Động** và **Luyện Sĩ Khí**, sử dụng trực tiếp API điều động quân giữa hai tướng tại Binh trường (`OPT.ashx?id=39`) nhằm bảo toàn sĩ khí thay vì rút quân về kho.
_Avoid_: chia đều lính, cân bằng quân, rebalance troops

**Quân Số Không Xác Định**:
Trạng thái khi số liệu binh lực, sĩ khí, tân binh, dân nhàn rỗi hoặc **Quân Giới** của một **Căn Cứ** hoặc **Võ tướng** không đọc được tin cậy từ máy chủ, tách biệt hoàn toàn với giá trị `0` hợp lệ để ngăn hệ thống suy diễn thành `0` khi tính thiếu hụt hay điều quân.
_Avoid_: Coi lỗi là 0, fallback 0, dữ liệu rỗng là 0

**Quy Hoạch Đa Căn Cứ**:
Thiết lập hàng đợi công trình độc lập cho từng Thành và Doanh trại, cho phép bot giám sát và tự động nâng cấp đồng thời nhiều căn cứ cùng lúc.
_Avoid_: Xây đa thành, multi-city queue

**Căn Cứ Thi Công**:
Thành hoặc Doanh trại được người chơi tích chọn tham gia tiến trình tự động nâng cấp công trình.
_Avoid_: Thành được chọn, active base

**Bình Man Đa Căn Cứ**:
Cơ chế tự động điều phối tiến trình Bình Man qua danh sách các Căn Cứ (Thành hoặc Doanh trại) được người chơi bật chạy, vận hành song song đa luồng độc lập (Worker Threads), đồng thời kiểm tra trạng thái võ tướng, dời trại áp sát hoặc xuất kích theo hồ sơ cấu hình độc lập của từng căn cứ.
_Avoid_: Bình Man đa thành, multi-city binh man

**Căn Cứ Bình Man**:
Thành hoặc Doanh trại được người chơi tích chọn tham gia chiến dịch Bình Man tự động (`enabled = True`).
_Avoid_: Thành bình man, active binh man base

**Xây Xong Ngay** (Instant Speedup — S58):
Chế độ tăng tốc tức thì trong tác vụ Xây Dựng khi cấu hình ngưỡng giờ tăng tốc `speedup_hours <= 0` (`OPT.ashx?id=69`, `type=1|2` theo ngữ cảnh thành). Không áp dụng cho các công trình không hỗ trợ tăng tốc (`NON_SPEEDUP_BUILDING_IDS = {1, 2, 54, 55}`).
_Avoid_: Đốt coin mù, speedup=0 lỗi

**Danh Tướng Viếng Thăm** (S58):
Sự kiện xuất hiện danh tướng võ tại Tửu Quán (`gid=8`/`61`) hoặc danh sỹ văn tại Quán Trọ (`gid=7`/`60`), đọc từ trường `rumor` qua `Build.ashx?id=2` (`tab=2`, `pid=-1`, `tid=0`) ở một **Thành** đại diện và phát **Thông Báo Đa Kênh** (ADR 0060).
_Avoid_: Tướng lang bạt thường, quét lặp mọi thành

**Đổi Tên Tướng** (S58):
Hộp thoại đổi tên hàng loạt cho **Văn quan** và **Võ tướng** theo tiền tố/hậu tố và đánh số thứ tự (`DT_01`, `DT_02`, ...) qua `OPT.ashx?id=43`, có xem trước trực tiếp trước khi gửi lệnh.
_Avoid_: Rename tay, đổi tên từng tướng

**Hạ Cấp Công Trình**:
Hành động gửi lệnh giảm cấp độ công trình hoặc dỡ bỏ về cấp độ mong muốn (`POST /api/building/update`, `type=2`; legacy: `OPT.ashx?id=65, type=2`).
_Avoid_: Giảm cấp, downgrade

**Dỡ Bỏ Công Trình**:
Quy trình hạ cấp công trình liên tục về cấp 0 để xóa bỏ hoàn toàn công trình khỏi ô đất (`pid`), giải phóng vị trí cho việc tái quy hoạch kiến trúc mới.
_Avoid_: Đập nhà, phá hủy, demolish

**Xây Liên Tục**:
Chế độ thi công tuần hoàn vô tận cho từng ô công trình cụ thể trong **Hàng Đợi Xây Dựng** với cặp mốc **Cấp Min – Max** (`1 ≤ min < max ≤ 40`): khi đạt `max` tự động đảo chiều **Hạ Cấp Công Trình** xuống `min`, và khi chạm `min` tự động đảo chiều nâng cấp lên `max`.
_Avoid_: Lặp xây, build loop, dao động cấp, xây hạ xoay vòng

**Hoãn Kiểm Tra Công Trình**:
Cơ chế tự động đưa các công trình gặp mã lỗi 261 (bị chặn) hoặc 245 (chưa đủ điều kiện tiên quyết) xuống cuối hàng đợi duyệt trong các vòng lặp tiếp theo, ưu tiên thi công các công trình khác trước và tự động giải phóng khỏi danh sách hoãn ngay khi thi công thành công.
_Avoid_: Bỏ qua vĩnh viễn, skip queue, lặp lại lỗi đầu vòng

**Nâng Đồng Đều**:
Chế độ tự động điều phối thứ tự thi công công trình hoặc nghiên cứu kỹ thuật viện đại học ưu tiên các đối tượng có cấp độ hiện tại thấp nhất lên trước (`current_level` tăng dần), kết hợp sắp xếp ổn định (bảo toàn thứ tự hàng đợi khi bằng cấp độ) nhằm phát triển cân bằng hạ tầng công trình và năng lực công nghệ.
_Avoid_: Cân bằng cấp, level balance, round-robin



**Đạo Cụ Tài Nguyên**:
Vật phẩm dạng hòm/rương/đỉnh trong túi đồ của người chơi, khi mở sẽ cung cấp một lượng lớn tài nguyên xây dựng (Gỗ, Đá, Sắt, Lúa). Điển hình: Dân Sinh Bảo Đỉnh (ID: 24), Dân Sinh Bảo Độc (ID: 16), Dân Sinh Bảo Hạp (ID: 11), Dân Sinh Bảo Phiên (ID: 6), Dân Sinh Bảo Nang (ID: 1), Bạch Kim Tài Nguyên Lễ Hộp (ID: 35).
_Avoid_: Hộp quà, bùa tài nguyên, Dân Sinh Chi Độc/Hạp/Nang, resource chest

**Tự Động Mở Rương**:
Cơ chế tự động gửi lệnh mở đạo cụ tài nguyên qua API `Common.ashx?id=48` (`lBoxID`) ngay khi phát hiện căn cứ không đủ tài nguyên để tiến hành nâng cấp hoặc hạ cấp công trình.
_Avoid_: Cắn rương, auto open box

**Rương Đạo Cụ**:
Các vật phẩm dạng túi/phiên/hạp/độc/đỉnh trong túi đồ của người chơi được mở qua `Common.ashx?id=48` (`lBoxID`), bao gồm rương tài nguyên Dân Sinh (1, 6, 11, 16, 24), Bạch Kim Tài Nguyên Lễ Hộp (35), Cổ Khí (2, 7, 12, 17, 25, 73), Thần Vũ (3, 8, 13, 21, 26), Thiên Túc (4, 27), Phúc Khoán (5, 10, 15, 23, 28), Quân Giới Bổ Cấp (44, 72), Ngự Tứ Bảo Hạp (53), Long Phi Rương (75) và Thiên Mệnh Rương (76).
_Avoid_: Rương thường, Bạch Kim Tư Nguyên Lễ Hạp, box item

**Lễ Bao Đặc Biệt**:
Các gói lễ bao sự kiện đặc biệt mở qua `OPT.ashx?id=69` với `type=33`, `param2=0`, `paytype=1` và mã định danh gói truyền ở `param1` (`222`: Kim Bích Huy Hoàng Lễ Bao, `221`: Vạn Phu Mạc Khai Lễ Bao, `346`: Dược Mã Dương Đao Lễ Bao, `347`: Hổ Cứ Nhất Phương Lễ Bao).
_Avoid_: Rương 69, special chest, gói quà đặc biệt

**Mở Rương Hàng Loạt**:
Tiện ích do người chơi chủ động kích hoạt để mở liên tiếp một số lượng lớn Rương Đạo Cụ hoặc Lễ Bao Đặc Biệt theo số lượt chỉ định bằng đa luồng (hoặc `Optimization.ashx?action=bulk-start`/`bulk-status` trên Server 58+), tự động chuyển ngữ cảnh Thành (`POST /api/city/current`; legacy: `City.ashx?id=50`) đối với các loại rương cộng vật phẩm trực tiếp vào thành trì và tự động dừng ngay khi hết rương trong túi đồ (mã lỗi 10014/8108) hoặc phát sinh Captcha (mã lỗi 110).
_Avoid_: Spam mở rương, auto cắn rương thủ công, batch chest opener

**Chu Kỳ Lặp**:
Khoảng thời gian nghỉ (đơn vị: Giây) giữa các lượt thực thi hoặc kiểm tra định kỳ của các tác vụ chạy nền (Thảo Phạt, Gọi Man, Bình Man, Xây Dựng, Nghiên Cứu Kỹ Thuật), có ngưỡng sàn an toàn tối thiểu 3.0s.
_Avoid_: Tần suất, frequency, loop duration

**Độ Trễ Ngẫu Nhiên**:
Khoảng biến thiên thời gian ngẫu nhiên (± 1~2s) được cộng/trừ vào Chu Kỳ Lặp trước mỗi lượt chờ (`wait_cycle`), nhằm mô phỏng nhịp điệu thao tác của người thật và ngăn chặn các thuật toán phát hiện bot tự động từ phía máy chủ.
_Avoid_: Jitter, lag ngẫu nhiên, random sleep

**Hồ Sơ Tài Khoản Riêng Biệt**:
Tập tin cấu hình tổng hợp (`auto_profile_{username}_{server_id}.json`, lược đồ v2) bắt buộc gắn định danh duy nhất cho từng tài khoản và máy chủ trong thư mục dữ liệu cấu hình (`LINHVUONG_DATA_DIR`), tuyệt đối không dùng chung hay fallback về `auto_profile.json`.
_Avoid_: Profile độc lập, file cấu hình riêng, isolated profile, auto_profile.json dùng chung

**Danh Bạ Tài Khoản**:
Tệp `gui_settings.json` (lược đồ v2) lưu danh sách các tài khoản Linh Vương, máy chủ, cấu hình proxy và tùy chọn tự khởi chạy dùng chung giữa ứng dụng Desktop và Bảng Điều Khiển Web; tuyệt đối không lưu mật khẩu game.
_Avoid_: File cài đặt GUI lẻ, cấu hình tài khoản phẳng, settings cũ

**Trình Chuyển Đổi Tài Khoản**:
Cơ chế trên giao diện đăng nhập và thanh điều hướng cho phép lưu trữ và chuyển đổi nhanh giữa danh sách các tài khoản Linh Vương (kèm Server ID và Proxy riêng biệt tương ứng) mà không cần nhập lại thông tin thủ công.
_Avoid_: Account switcher, đổi acc, quản lý tài khoản

**Thanh Điều Hướng Tài Khoản**:
Khu vực menu dạng cột bên trái cửa sổ ứng dụng hiển thị danh sách các tài khoản đã lưu, kèm thẻ trạng thái hoạt động độc lập và nút ủng hộ tác giả.
_Avoid_: Account sidebar, menu trái, danh sách acc

**Ủng Hộ Tác Giả** (Buy Me A Coffee):
Nút bấm và cửa sổ tương tác (Modal Dialog) trên Thanh Điều Hướng Tài Khoản hiển thị mã QR thanh toán/ủng hộ (qrcode.png) kèm thông điệp tri ân người dùng đã tin tưởng và đồng hành cùng dự án Auto Linh Vương.
_Avoid_: Nút donate, quét mã ủng hộ, donate button

**Không Gian Đa Tài Khoản**:
Không gian điều hành hợp nhất (trên ứng dụng Desktop hoặc Bảng Điều Khiển Web) vận hành song song nhiều phiên làm việc cô lập của các tài khoản Linh Vương khác nhau trong cùng một tiến trình dịch vụ duy nhất.
_Avoid_: Multi-account window, trình chạy đa acc, gộp cửa sổ

**Thẻ Tài Khoản**:
Thành phần giao diện trên Thanh Điều Hướng đại diện cho một tài khoản, hiển thị tên nhân vật, máy chủ, huy hiệu kết nối và trạng thái tác vụ tóm tắt.
_Avoid_: Account card, mục tài khoản, item acc

**Giao Diện Đăng Nhập Cục Bộ**:
Khung biểu mẫu nhập mật khẩu và cấu hình kết nối hiển thị trực tiếp trong Khung Làm Việc đối với tài khoản chưa kết nối phiên.
_Avoid_: In-workspace login, form đăng nhập con, login frame

**Đồng Bộ Dữ Liệu Thực Tế**:
Tiến trình tự động cập nhật cấp độ và trạng thái kiến trúc, kỹ thuật từ phản hồi của máy chủ về bộ nhớ và giao diện bot sau mỗi chu kỳ thi công mà không phát sinh thêm lệnh truy vấn dư thừa.
_Avoid_: Refresh dữ liệu, reload thực tế, fetch lặp

**Đồng Bộ Danh Sách Căn Cứ**:
Tiến trình đối chiếu danh sách **Căn Cứ** thực tế đang tồn tại trên máy chủ với **Hồ Sơ Tài Khoản Riêng Biệt** để bổ sung căn cứ mới, cập nhật tên và loại bỏ các căn cứ không còn tồn tại.
_Avoid_: Xóa thành tay, giữ cấu hình thành ma, đồng bộ một chiều

**Bảo Toàn Thứ Tự Ưu Tiên**:
Nguyên tắc bất biến duy trì chính xác vị trí sắp xếp của các đối tượng trong Hàng Đợi Xây Dựng và Hàng Đợi Nghiên Cứu qua các lần nạp dữ liệu thực tế, chuyển đổi căn cứ hoặc nạp hồ sơ cấu hình.
_Avoid_: Reset thứ tự, xếp lại theo server, auto-sort mặc định

**Nhật Ký Tác Vụ**:
Bản ghi tuần tự các sự kiện, hành động và kết quả thực thi của các phân hệ tự động hóa (Thảo Phạt, Bình Man, Gọi Man, Xây Dựng, Nghiên Cứu, Hậu Cần) theo mốc thời gian thực.
_Avoid_: File log thô, console output

**Cắt Tỉa Nhật Ký**:
Cơ chế tự động giải phóng bộ nhớ bằng cách xóa một khối dòng nhật ký cũ nhất (batch pruning) trên giao diện khi đạt ngưỡng tối đa, và xoay vòng hoặc thanh lý các tệp log đã cũ trên ổ đĩa nhằm chống tràn RAM và làm chậm ứng dụng khi chạy dài hạn.
_Avoid_: Xóa log thủ công, purge log, trim log lẻ tẻ

**Quân Giới**:
Hệ thống trang thiết bị và khí giới quân sự gồm Binh khí (Đao, Thương, Cung, Kiếm, Kích), Khôi giáp (Giáp da, Giáp sắt, Chiến giáp), Chiến mã (Tuấn mã, Thiết kỵ) và Xe ném đá phục vụ việc chiêu mộ binh sĩ và gia tăng sức mạnh tác chiến của quân đội.
_Avoid_: Đồ lính, vũ khí thô, trang bị lính

**Chế Tạo Quân Giới**:
Tiến trình tự động điều phối lệnh sản xuất trang thiết bị quân sự định kỳ tại các công xưởng chuyên trách trong thành trì (Xưởng Binh Khí, Xưởng Khôi Giáp, Xưởng Ngựa) theo chỉ định về chủng loại, số lượng mẻ và chu kỳ lặp lại.
_Avoid_: Rèn vũ khí, đúc kiếm, mua đồ quân sự

**Quân Giới Khố**:
Công trình quận thành của liên minh cho phép chuyển đổi một số loại **Quân Giới** bậc cao thành phiên bản cường hóa theo tỷ lệ chuyển đổi và tốc độ xử lý phụ thuộc cấp hiệu lực công trình.
_Avoid_: Xưởng quân giới thành (dành cho **Chế Tạo Quân Giới**), kho vũ khí, armory

**Nâng Cấp Quân Giới**:
Hoạt động chuyển đổi 10 loại **Quân Giới** đặc thù trong kho của một **Thành** sang phiên bản cường hóa tại **Quân Giới Khố**, bị giới hạn một lượt duy nhất toàn tài khoản tại cùng thời điểm theo khối thời gian 10 phút và tối đa 8 giờ mỗi lượt.
_Avoid_: **Chế Tạo Quân Giới** (rèn mới tại xưởng trong Thành), **Cường Hóa Trang Bị** (ép đồ tướng cấp 1→15), ép quân giới

**Ngưỡng Nhật Ký**:
Giới hạn số dòng tối đa trên khung hiển thị giao diện (mặc định 500 dòng cho tác vụ thường, 300 dòng cho chiến trường) hoặc dung lượng tệp log trên ổ đĩa (mặc định 2MB/tệp, giữ 3 bản sao và lưu giữ tối đa 7 ngày) trước khi kích hoạt Cắt Tỉa Nhật Ký.
_Avoid_: Max lines, log limit, dung lượng tối đa

**Vết Lỗi Thực Thi**:
Thông tin ngữ cảnh chi tiết (mã phản hồi máy chủ, tham số lệnh, vết ngăn xếp ngoại lệ) được ghi nhận khi phát sinh sự cố trong tiến trình tự động hóa nhằm phục vụ việc khoanh vùng nguyên nhân khi chạy dài hạn.
_Avoid_: Crash dump, log lỗi

**Quy Hoạch Theo Loại Công Trình**:
Cơ chế gom nhóm và điều phối thứ tự ưu tiên thi công theo từng chủng loại kiến trúc, cho phép thiết lập cấp mục tiêu chung và tự động nâng đồng đều các ô đất cùng loại.
_Avoid_: Gom nhóm nhà, group building, cây công trình

**Tự Động Kế Thừa Quy Hoạch Nhóm**:
Cơ chế tự động kết nạp các ô đất mới xây vào nhóm loại công trình tương ứng, tự động bật thi công và kế thừa cấp mục tiêu chung khi nhóm đó đang ở trạng thái chọn tất cả.
_Avoid_: Kế thừa cấp, auto inherit plot, tự add nhà

**Thành Nghiên Cứu**:
Thành trì được người chơi chỉ định (đánh dấu `NC` trên danh sách thành) làm trung tâm tiến hành nâng cấp 29 Kỹ Thuật Đại Học tại Đại Học Điện hoặc Thái Học Điện.
_Avoid_: Research city, thành học viện

**Ngưỡng Tài Nguyên**:
Mức Vàng tối thiểu và tỷ lệ phần trăm khoáng sản (Gỗ, Sắt, Đá, Thực) cài đặt làm mốc để bot tự động kiểm tra định kỳ để bù bằng **Ưu Tiên Mua Chợ** hoặc cắn mở rương tài nguyên khi tụt dưới ngưỡng, và **Treo Đơn Bán** khi vượt **Ngưỡng Bán Tài Nguyên**.
_Avoid_: Resource threshold, mức khoáng sản

**Đản**:
Đơn vị giao dịch tài nguyên trên Chợ hoặc Tập Thị, quy đổi cố định 1 đản bằng 1.000 tài nguyên (Thực, Gỗ, Đá, Sắt).
_Avoid_: Lô, gói, đơn vị chợ, dan

**Treo Đơn Bán**:
Hành động đăng bán tài nguyên dư lên sàn Chợ hoặc Tập Thị; tài nguyên bị trừ khỏi kho ngay khi treo, không thể hủy đơn mà chỉ có thể sửa giá trong biên độ giá máy chủ cho phép, và thu Vàng sau khi có người mua.
_Avoid_: Bán trực tiếp, bán NPC, xả kho tức thì

**Ưu Tiên Mua Chợ**:
Chế độ trong Giám sát Tài Nguyên ưu tiên mua trực tiếp loại tài nguyên thiếu từ sàn Chợ tại các Thành có Chợ hoặc Tập Thị trước khi fallback mở rương, và bỏ qua bước mua chợ (mở rương mặc định) ở các Căn Cứ không có Chợ.
_Avoid_: Chỉ mua chợ, bỏ qua thành không chợ

**Ngưỡng Bán Tài Nguyên**:
Tỷ lệ phần trăm sức chứa kho (mặc định 90%) làm mốc kích hoạt tự động Treo Đơn Bán phần tài nguyên dôi dư tại Thành có Chợ, đưa tồn kho về mức an toàn thấp hơn ngưỡng bán 10% nhưng không thấp hơn ngưỡng mua tương ứng.
_Avoid_: Trần kho, mức xả đồ, sell cap

**Cấp Hiện Tại** (Cấp HT):
Cấp độ thực tế của công trình kiến trúc hoặc công nghệ kỹ thuật Viện Đại Học đang hiện hữu trên máy chủ game tại căn cứ được chọn. Đối với nhóm công trình đa ô đất khi thu gọn, Cấp HT thể hiện dải cấp độ từ ô thấp nhất đến ô cao nhất (`min - max`).
_Avoid_: Cấp thực tế, level hiện tại, current level

**Cấp Mục Tiêu** (Cấp MT):
Cấp độ mong muốn do người chơi thiết lập trong hàng đợi quy hoạch để bot tự động điều phối tiến trình nâng cấp (hoặc hạ cấp/dỡ bỏ) đạt tới. Khi chọn công trình trong Hàng Đợi Xây Dựng, giá trị Cấp Mục Tiêu đang nhập được giữ nguyên độc lập và khi xác nhận Nâng hoặc Hạ thì công trình (hoặc toàn bộ nhóm công trình) tự động được tích chọn vào diện thi công.
_Avoid_: Cấp đích, target level, max level

**Trạng Thái Thi Công Mặc Định**:
Quy ước khi nạp công trình hoặc kỹ thuật mới (dữ liệu mặc định hoặc lấy từ server lần đầu), cột checkbox `Chạy` sẽ ở trạng thái chưa chọn (`☐` / uncheck / `enabled=False`) để người chơi chủ động lựa chọn công trình cần xây/nghiên cứu thay vì tự động bật tất cả.
_Avoid_: Check all mặc định, auto run all, bật sẵn

**Mở Rương Khi Toàn Bộ Thiếu Tài Nguyên**:
Chiến lược điều phối tài nguyên thông minh trong Hàng Đợi Xây Dựng: Khi một công trình báo thiếu tài nguyên (mã 32 hoặc 37), bot không mở rương ngay mà tạm thời chuyển sang công trình kế tiếp. Chỉ khi toàn bộ công trình hợp lệ trong lượt đều báo thiếu tài nguyên, bot mới mở đúng 1 rương tài nguyên và quay trở lại duyệt từ đầu hàng đợi theo đúng thứ tự ưu tiên.
_Avoid_: Mở rương tức thì, cắn rương liên tục, greedy box opening

**Động Cơ Tác Chiến**:
Bộ máy điều khiển và giám sát diễn biến chiến trường tập trung, hỗ trợ mọi hình thức giao tranh (Thảo Phạt, Bình Man, Gọi Man, hoặc giám sát độc lập qua `battle_id`), thay vì logic đơn lẻ phân tán theo từng nhiệm vụ.
_Avoid_: Battle controller riêng lẻ, script đánh trận

**Phương Thức Tấn Công Chi Tiết**:
Hành động chiến thuật được gửi qua `OPT.ashx?id=54` áp dụng cho từng đạo quân trong hiệp đấu, bao gồm: Phổ thông (1), Đơn chiến (2), Phòng ngự (3), Rút lui (4), Đột kích (10 - Kỵ binh), Mãnh công (11 - Bộ binh), Thủy công (12), Hỏa tiễn (13 - Cung thủ), Phản kích (14). Danh sách lựa chọn Chiêu tấn công (`ATTACK_ACTION_COMBO_OPTIONS`) hỗ trợ cấu hình độc lập trên từng phân hệ **Chiến Trường**, **Bình Man** (theo từng **Căn Cứ Bình Man**) và **Gọi Man**, gồm 6 chế độ: `Tự thích ứng theo binh chủng` (`adaptive`), `Cố định Hỏa tiễn (13 - Cung)`, `Cố định Đột kích (10 - Kỵ)`, `Cố định Mãnh công (11 - Bộ)`, `Cố định Phản kích (14)`, và `Tấn công phổ thông (1)`.
_Avoid_: Lệnh đánh, skill đánh thường

**Mưu Kế Chiến Trường**:
Các mưu lược đặc biệt được thi triển trong chiến trường thông qua `OPT.ashx?id=70`, gồm: Kim thiền thoát xác (92), Phản khách vi chủ (93), Quan môn tróc tặc (94), Cầm tặc cầm vương (95), Hủy bỏ trạng thái (96).
_Avoid_: Bùa chiến đấu, phép chiến trường

**Cửa Sổ Đổi Trận Cuối Hiệp**:
Quy tắc chỉ thực hiện đổi trận hình (`OPT.ashx?id=57`) ở 10~15 giây cuối của hiệp đấu (`bout_left <= 15s`), nhằm triệt tiêu khả năng đối phương quan sát và đổi trận ngược lại để phản khắc quân ta.
_Avoid_: Đổi trận đầu hiệp, đổi trận tức thì

**Tự Động Hủy Bỏ Trạng Thái**:
Cơ chế phản xạ tự động của bot: khi phát hiện đạo quân phe ta rơi vào trạng thái Hỗn loạn (`TrangThaiQuanDoi == 1`), bot lập tức kích hoạt mưu kế 96 ("Hủy bỏ trạng thái") để giải phóng hiệu ứng bất lợi và phục hồi năng lực chiến đấu bình thường.
_Avoid_: Tự cắn giải, auto cleanse

**Thích Ứng Binh Chủng**:
Cơ chế tự động phân tích và gán Phương Thức Tấn Công tối ưu tương ứng theo loại quân chiếm đa số của từng đạo quân (Cung thủ → Hỏa tiễn 13, Kỵ binh → Đột kích 10, Bộ binh/Xe → Mãnh công 11).
_Avoid_: Auto skill, ép chiêu chung

**Cô Lập BOSS**:
Chiến thuật tác chiến khi bật chế độ bắt sống danh tướng (`leave_boss_last`): Bot tập trung tiêu diệt toàn bộ các đạo lính bảo vệ phụ cận, và ngay khi chỉ còn lại duy nhất BOSS trên chiến trường, bot tự động chuyển toàn bộ quân ta sang thế Phòng ngự (3) và dừng tấn công để người chơi vào chiêu hàng.
_Avoid_: Giữ boss thụ động, không đánh boss từ đầu

**Rút Lui Khẩn Cấp**:
Quy tắc tự động kích hoạt mưu kế Kim thiền thoát xác (`OPT.ashx?id=70`, `lPlusFunc=92`) khi quân số hoặc thể lực của tướng rơi xuống dưới Ngưỡng An Toàn, nhằm rút lui bảo toàn 100% sĩ khí và quân lực còn lại mà không chịu phạt bại trận.
_Avoid_: Emergency retreat, chạy trốn

**Kho Lưu Trữ Hồ Sơ** (`ProfileStore`):
Module miền độc lập chịu trách nhiệm nạp, ghi nguyên tử (`atomic write-and-replace`), kiểm định lược đồ v2 và chuẩn hóa kiểu dữ liệu của **Hồ Sơ Tài Khoản Riêng Biệt** (`auto_profile_{username}_{server_id}.json`) mà không phụ thuộc giao diện Tkinter và không chứa nhánh tương thích ngược cũ.
_Avoid_: Config parser, profile manager, json helper

**Động Cơ Điều Phối Tác Vụ** (`AutomationEngine`):
Module điều hành vòng đời thực thi nền tập trung cho tất cả các phân hệ tự động hóa (Thảo Phạt, Xây Dựng, Nghiên Cứu, Bình Man, Gọi Man), quản lý luồng chạy ngầm, áp dụng Độ Trễ Ngẫu Nhiên, phát hiện và tạm dừng khi gặp Captcha qua một giao diện thống nhất duy nhất (`start`, `stop`, `status`, `resume`).
_Avoid_: ThreadManager, RunnerPool, task daemon

**Tác Vụ Tự Động Hóa** (`ExecutableTask`):
Seam chuẩn hóa cho mọi nhiệm vụ có thể thực thi tuần tự trong bot, cung cấp phương thức `run_step() -> str` và `reset()` để Động Cơ Điều Phối Tác Vụ có thể vận hành đa hình mà không cần biết chi tiết logic nội tại của từng nghiệp vụ.
_Avoid_: Runnable, TaskWrapper, WorkerJob

**Bể Proxy** (`ProxyPool`):
Module tập trung quản lý danh sách các Điểm Cầu Proxy được nạp từ URL hoặc tệp cấu hình, duy trì trạng thái hoạt động (Sống/Chết), độ trễ phản hồi và điều phối cấp phát proxy an toàn luồng cho toàn bộ phiên làm việc.
_Avoid_: ProxyList, ProxyArray, danh sách IP

**Điểm Cầu Proxy** (`ProxyEndpoint`):
Thực thể biểu diễn một địa chỉ proxy cụ thể gồm máy chủ (`host`), cổng (`port`), giao thức mạng (`http`/`socks5h`) và chứng thực truy cập (`username`, `password`), gắn liền với trạng thái kiểm định và độ trễ đo được.
_Avoid_: ProxyItem, ProxyAddress, chuỗi proxy

**Kiểm Tra Trạng Thái Proxy** (`ProxyHealthCheck`):
Tiến trình kiểm tra kết nối đồng thời đa luồng qua Điểm Cầu Proxy tới trực tiếp cổng xác thực của máy chủ game (`http://pass.dipan.com/`) với ngưỡng timeout chặt chẽ (3-5 giây) để loại trừ các proxy chết hoặc bị tường lửa game chặn.
_Avoid_: Ping proxy, test ip, proxy check

**Hoán Đổi Proxy Tự Động** (`ProxyFailover`):
Cơ chế tự động phát hiện lỗi gián đoạn kết nối proxy (`ProxyError`, `ConnectTimeout`) trong lúc bot đang vận hành, tức thì đánh dấu proxy hỏng, kích hoạt Điểm Cầu Proxy sống kế tiếp vào phiên kết nối và tự động thử lại yêu cầu dở dang.
_Avoid_: Chuyển proxy thủ công, restart session, switch proxy

**Nguồn Proxy Công Cộng** (`PublicProxySource`):
Nguồn cung cấp danh sách proxy miễn phí được tích hợp sẵn (như ProxyScrape SOCKS5 JSON) hoặc qua liên kết ngoài, hỗ trợ cơ chế tiền lọc chất lượng (độ trễ, tỷ lệ hoạt động) trước khi đưa vào bể kiểm định.
_Avoid_: FreeProxyList, ProxyScrapeFeed, danh sách proxy chùa

**Thám Bảo**:
Hoạt động tầm phỏng và khám phá báu vật, danh tướng định kỳ cấp tài khoản (`Common.ashx?id=140`), vận hành theo hai chế độ: chờ hết thời gian đếm ngược tự nhiên (`lAction=0`, `lAction=1`) hoặc xóa thời gian chờ cưỡng bức bằng đạo cụ Roi (`lAction=2, lParam=1`) / Coin (`lAction=2, lParam=2`) theo số lượt chỉ định.
_Avoid_: Đào bảo, quay thưởng, explore

**Tự Động Trang Bị** (`Auto-Equip Generals`):
Cơ chế truy vấn kho đồ đạc và trang bị đang mặc của toàn bộ tướng qua `Optimization.ashx?action=equipment` (phân trang `page` bắt đầu từ `0`, thử lại từ đầu khi `ret=8102`; legacy: `Common.ashx?id=24`, `lType` ∈ {`1: Mũ`, `2: Vũ khí`, `3: Giáp`, `4: Thú cưỡi`}), đọc 3 chỉ số thực tế tại `row[4..6]` (Sức Mạnh / Nhanh Nhẹn / Thống Lĩnh cho **Võ tướng** và Mị Lực / Mưu Trí / Nội Chính cho **Văn quan**) và tự động phân bổ hoặc tháo trang bị qua `OPT.ashx?id=58` (`lCityTentID`, `lGeneralID`, `lEquipType`, `lEquipID`; với `lEquipID=0` là tháo đồ). Mã loại `item_type_id = XYZZ` (`item[2]`) quy định ô trang bị ở `X` (`1..4`) và phân hệ ở `Y` (`Y=1` cho **Võ tướng**, `Y=2` cho **Văn quan**). Hệ thống chỉ thao tác trên tướng rảnh (`status == 0`), tách riêng từng hệ và hỗ trợ tùy chọn **Đổi trang bị** (tháo về kho chia lại từ đầu) và **Tháo trang bị**. Với **Võ tướng**, ưu tiên theo cấp độ giảm dần (`Cao → Thấp`) và ghép trang bị theo **Ưu Tiên Chỉ Số Trang Bị** (hoặc chế độ theo cấp trang bị). Với **Văn quan**, phân bổ thông minh theo 3 tầng ưu tiên (**Thái thú** → **Quân sư / Mưu sĩ đang biên chế** → **Văn quan nhàn rỗi**, trong mỗi tầng xếp theo cấp độ giảm dần `Cao → Thấp`): **Thái thú** giữ luật riêng ưu tiên trang bị có chỉ số **Nội chính** (`row[6]`) cao nhất trước (dùng **Ưu Tiên Chỉ Số Trang Bị** của **Văn quan** làm tiêu chí phụ khi bằng Nội chính), nhường trang bị có `Nội chính = 0` cho **Quân sư / Mưu sĩ đang biên chế** và **Văn quan nhàn rỗi** (ghép theo **Ưu Tiên Chỉ Số Trang Bị** của **Văn quan**), sau đó mới vét đồ còn dư trong kho vào các ô chưa mặc đồ Nội chính của Thái thú.
_Avoid_: Mặc đồ ngẫu nhiên, auto-gear chung hệ, đồng bộ đồ mù quáng

**Ưu Tiên Chỉ Số Trang Bị**:
Thứ tự so sánh tuần tự theo 3 chỉ số thực của trang bị (hoặc chế độ theo cấp trang bị) được cấu hình độc lập cho **Võ tướng** (mặc định `Sức Mạnh → Thống Lĩnh → Nhanh Nhẹn`) và **Văn quan** (mặc định `Mưu Trí → Mị Lực → Nội Chính`), áp dụng đồng nhất cho cả 4 ô khi chạy **Tự Động Trang Bị**.
_Avoid_: ưu tiên cấp cứng, điểm trọng số trang bị, lọc chỉ số thủ công

**Cường Hóa Trang Bị**:
Hoạt động nâng cấp bậc cường hóa của trang bị tướng trong kho từ cấp 1 đến cấp 15, chia làm hai giai đoạn (cấp 1→9 dùng Huyền Thiết, Phôi Cường Hóa, Búa Bảo Hộ; cấp 9→15 dùng Pha Lê).
_Avoid_: Ép đồ, đập đồ, rèn đồ, chế tạo quân giới

**Phôi Cường Hóa**:
Trang bị phụ chưa sử dụng trong kho được ghép kèm (tối đa 3 ô) vào mỗi lượt cường hóa giai đoạn cấp 1→9 nhằm gia tăng tỷ lệ thành công.
_Avoid_: Đồ mồi, nguyên liệu ép, fodder

**Huyền Thiết**:
Vật phẩm tiêu hao cơ bản dùng cho mỗi lượt Cường Hóa Trang Bị ở giai đoạn cấp 1→9.
_Avoid_: Sắt, đá cường hóa, iron

**Búa Bảo Hộ**:
Vật phẩm bảo vệ ghép kèm khi Cường Hóa Trang Bị ở giai đoạn cấp 1→9 giúp giữ nguyên cấp độ hiện tại nếu cường hóa thất bại.
_Avoid_: Bùa chống tụt, bảo hộ phù, hammer

**Pha Lê**:
Vật phẩm tiêu hao dùng cho mỗi lượt Cường Hóa Trang Bị ở giai đoạn cấp 9→15 với chi phí tăng dần theo cấp độ và không tụt cấp khi thất bại.
_Avoid_: Ngọc cường hóa, đá tím, crystal

**Hủy Trang Bị**:
Hành động tiêu hủy vĩnh viễn một hoặc nhiều trang bị chưa mặc trong kho để giải phóng chỗ chứa.
_Avoid_: Xóa đồ, bán đồ, rã đồ

**Bảng Điều Khiển Web** (`Web Dashboard`):
Giao diện điều khiển từ xa trên trình duyệt phục vụ quản lý Không Gian Đa Tài Khoản và điều phối các phân hệ tự động hóa khi vận hành bot trên máy chủ không màn hình.
_Avoid_: Web GUI, trang quản trị, web panel

**Phiên Quản Trị Web** (`Web Admin Session`):
Phiên xác thực dành riêng cho người vận hành khi truy cập Bảng Điều Khiển Web qua mạng, tách biệt hoàn toàn với phiên kết nối máy chủ game của từng tài khoản Linh Vương.
_Avoid_: Game session, token đăng nhập game

**Két Mật Khẩu Mã Hóa** (`Encrypted Credential Vault`):
Kho lưu trữ tùy chọn bảo vệ mật khẩu tài khoản game ở trạng thái mã hóa trên ổ đĩa, cho phép dịch vụ nền tự động khôi phục kết nối sau khi khởi động lại máy chủ khi được mở khóa.
_Avoid_: Lưu mật khẩu thô, auto-login cache, file password

**Tự Động Đổi Mưu Sĩ**:
Cơ chế kiểm tra tỷ lệ thể lực của **Mưu sĩ** đang biên chế cho **Võ tướng xuất kích** (trong **Bình Man** và **Gọi Man**) và tự động thay thế bằng **Văn quan** rảnh rỗi cùng căn cứ đạt ngưỡng thể lực tối thiểu, ưu tiên theo cấp độ giảm dần.
_Avoid_: Đổi quân sư tự động, auto swap partner

**Đào Tạo Tướng**:
Hoạt động huấn luyện nhận điểm kinh nghiệm định kỳ cấp tài khoản tại **Điểm Tướng Đài** (`lType=2`, cho **Võ tướng**) và **Tụ Hiền Lâu** (`lType=1`, cho **Văn quan**). Hệ thống kiểm tra trạng thái tối đa 5 ô đào tạo qua `Common.ashx?id=141` (trên Server 58+ dùng tham số `tid` chọn Thành cho `hero`; legacy: `lCityID > 0`) và gửi lệnh đào tạo qua `OPT.ashx?id=178` cho các tướng theo thứ tự ưu tiên đã chọn; mỗi ô sau khi kích hoạt sẽ vào chu kỳ hồi **24 giờ (86.400 giây)** và không làm tướng bị bận.
_Avoid_: Train tướng tự động, mở khóa ô bằng Nguyên bảo (`OPT.ashx?id=177`)

**Tài Khoản Gọi Hộ** (`Helper Caller Account`):
Tài khoản Linh Vương cùng máy chủ được cấu hình tùy chọn trong chế độ **Gọi Man** để thay tài khoản chính tiêu thụ đạo cụ kéo **Man Thường** (Cấp 1–10) về ô đất trống sát thành đã chọn của tài khoản chính; tài khoản chính sau đó xuất quân tiêu diệt, hồi phục quân số và sĩ khí rồi tiếp tục vòng lặp. Không áp dụng cho **Vong Linh** vì bùa Vong Linh chỉ triệu hồi quanh thành của chính tài khoản kích hoạt.
_Avoid_: account phụ, acc phụ, alt account, helper account

**Chỉ Mục Bản Đồ Máy Chủ**:
Danh sách các khung nhìn bản đồ có chứa mỏ tài nguyên, thành trì hoặc **Man** trên một máy chủ, được lập lũy tiến và lưu dùng chung giữa mọi tài khoản cùng máy chủ để bỏ qua các vùng bản đồ trống ở các lượt quét sau.
_Avoid_: Bản đồ cache, full grid dump, tọa độ mỏ rời rạc

**Bộ Đệm Mục Tiêu Toàn Bản Đồ**:
Hàng đợi tạm thời trong bộ nhớ dùng chung theo máy chủ, lưu giữ các **Man Thường** vừa bắt gặp trong quá trình quét để phục vụ các lượt kéo **Gọi Man** kế tiếp mà không phải quét lại bản đồ.
_Avoid_: Target cache lẻ, danh sách quái tạm

**Luyện Văn**:
Tính năng tự động kiểm tra định kỳ cấp độ của **Thái thú** và **Quân sư** tại các **Thành** được chọn; khi đương nhiệm đạt hoặc vượt **Cấp Mục Tiêu** (hoặc ô chức vụ đang trống), tự động bổ nhiệm **Văn quan** nhàn rỗi cùng Thành có cấp thấp hơn **Cấp Mục Tiêu** (ưu tiên cấp Cao → Thấp).
_Avoid_: Đào Tạo Tướng (dành cho Điểm Tướng Đài & Tụ Hiền Lâu), train văn

**Luân Phiên Ô Gọi Man**:
Cơ chế trong **Gọi Man** chọn ngẫu nhiên không lặp theo chu kỳ một ô trống khác nhau sát **Thành** cho mỗi lượt kéo **Man Thường**, ưu tiên các ô liền kề sát vách trước khi mở rộng khi thiếu ô trống.
_Avoid_: Kéo 1 ô cố định, random mù, xoay vòng cố định

**Ngọc Thỏ Trình Tường**:
Vật phẩm phần thưởng sự kiện thu thập từ hoạt động săn Niên Thú, làm mốc điều kiện tùy chọn để tự động dừng chiến dịch Niên Thú ngay khi sở hữu.
_Avoid_: 玉兔呈祥, thỏ ngọc, vật phẩm Niên Thú

**Quận thành** (`郡城`):
Thành cấp 3 trên bản đồ thế giới thuộc quyền kiểm soát liên minh, mở khóa **Quân Giới Khố** và tham gia sự kiện công thủ chiến theo 5 giai đoạn (`EventShire` qua `Common.ashx?id=144`).
_Avoid_: thành quận, shire city, thành cấp 3 (khi nói đến cơ chế liên minh)

**Huyện thành** (`县城`):
Thành cấp 2 trên bản đồ thế giới thuộc quyền kiểm soát liên minh (liệt kê tại `/Interfaces/Alliance_npc_cities.aspx`), diễn ra chiến tranh thời gian thực và khung giờ công chiếm `20:00–22:00` UTC+8 (`19:00–21:00` giờ VN).
_Avoid_: thành huyện, county city, npc city (khi chỉ riêng huyện thành)

**Thủ Quận Thành**:
Cơ chế phòng thủ **Quận thành** ở cấp thành viên trong sự kiện `EventShire`: nhận cảnh báo sớm theo từng pha, báo danh Võ tướng tại chỗ (`OPT.ashx?id=182`) ở `stage=2` (không hành quân, không tốn phí) và tự động điều khiển trận thủ qua `BattleEngine` ở `stage=3` (hiệp 90 giây).
_Avoid_: đánh quận (khi nói về phòng thủ), auto quan chức quận

**Thủ Huyện Thành**:
Cơ chế giám sát **Watchlist Huyện thành** qua Phong Hỏa Đài (`Common.ashx?id=18`), cảnh báo sớm trước khung giờ công chiếm và khi có quân tấn công, hỗ trợ **Chi viện** (`OPT.ashx?id=53, lType=2`), điều khiển chiến trường phòng thủ và tự triệu hồi (`OPT.ashx?id=40`) sau khi yên trận.
_Avoid_: quét toàn bộ 164 huyện, thủ thành cá nhân

**Chi viện** (`增援`):
Lệnh hành quân hỗ trợ phòng thủ tới thành đồng minh hoặc **Huyện thành** liên minh (`OPT.ashx?id=53`, `lType=2`, xem trước qua `Common.ashx?id=49`), yêu cầu mỗi đạo quân mang tối thiểu **10.000 binh** (`ret=331`) và tiêu tốn đồng tiền cùng thời gian hành quân thực tế.
_Avoid_: tiếp viện mù, dispatch (khi nói về `OPT.ashx?id=50` nội bộ)

**Tạm Dừng PvE Thủ Quận**:
Cơ chế tự động tạm dừng các tác vụ **Bình Man / Thảo Phạt / Gọi Man** đang giao tướng hoặc căn cứ với đội hình **Thủ Quận Thành** trước khi mở báo danh, lưu bản chụp vào `runtime_state.json` (`shire_suspended_pve`) và tự động khôi phục nguyên trạng khi sự kiện kết thúc mà không chỉnh sửa **Hồ Sơ Cấu Hình**.
_Avoid_: tắt hẳn tác vụ PvE, sửa file profile tạm thời


## Danh Mục Công Trình (Nhà)

Hệ thống tên kiến trúc song ngữ Trung - Việt chuẩn hóa theo ZBuild và ZMan:

| GID | Tên Kiến Trúc Chuẩn (ZBuild / ZMan) | Chức Năng |
|:---:|:---|:---|
| 1 | `官府 - Quan Phủ` | Trung tâm chỉ huy thành, mở khóa ô đất và công trình |
| 2 | `城墙 - Tường Thành` | Phòng thủ thành trì, xây cạm bẫy tên nỏ |
| 3 | `民房 - Nhà Dân` | Tăng trần dân số và sản lượng thuế |
| 4 | `仓库 - Kho` | Bảo vệ và dự trữ lương thực, tài nguyên |
| 5 | `鸿胪寺 - Hồng Lư Tự` | Thiết lập liên minh, bang hội và bang giao |
| 6 | `大学殿 - Đại Học Điện` | Nghiên cứu 29 Kỹ Thuật Đại Học |
| 7 | `客栈 - Quán Trọ` | Tiếp nhận và theo dõi tướng lang bạt |
| 8 | `酒馆 - Tửu Quán` | Chiêu mộ tướng tài bằng tiệc rượu |
| 9 | `聚贤楼 - Tụ Hiền Lâu` | Quản lý danh sách văn võ tướng của thành |
| 10 | `点将台 - Điểm Tướng Đài` | Điều binh phái tướng, biên chế đạo quân |
| 11 | `市场 - Chợ` | Mua bán tài nguyên, điều động xe buôn |
| 12 | `驿站 - Dịch Trạm` | Tăng tốc độ hành quân và chi viện |
| 13 | `兵器铺 - Xưởng Binh Khí` | Sản xuất vũ khí đao, thương, cung |
| 14 | `防具铺 - Xưởng Khôi Giáp` | Sản xuất áo giáp, khiên |
| 15 | `车马间 - Xưởng Ngựa` | Nuôi dưỡng và huấn luyện chiến mã |
| 16 | `校场 - Binh Trường` | Huấn luyện và mở rộng trần quân số |
| 17 | `营寨栅栏 - Tường` | Tường phòng thủ của Doanh trại |
| 18 | `中军大帐 - Trung Quân Đại Trướng` | Đầu não chỉ huy của Doanh trại |
| 19 | `营寨校场 - Binh Trường` | Doanh trại dã ngoại |
| 20 | `营寨驿站 - Dịch Trạm` | Trạm liên lạc của Doanh trại |
| 21 | `营寨仓库 - Kho` | Kho dã ngoại của Doanh trại |
| 22 | `县衙 - Huyện Nha` | Trung tâm hành chính của Huyện thành (cấp độ giới hạn các công trình huyện) |
| 23 | `县城墙 - Huyện Thành Tường` | Tường thành phòng thủ Huyện thành, chế tạo 5 loại thành phòng (`901–905`) |
| 24 | `县长城 - Huyện Trường Thành` | Tường thành ngoài của Huyện thành, cộng chỉ số phòng thủ cho thành viên trong quận |
| 32 | `烽火台 - Phong Hỏa Đài` | Giám sát quân tình và trận đánh đang diễn ra tại Huyện thành (`Common.ashx?id=18`) |
| 33 | `军械铺 - Quân Giới Phố` | Xưởng chế tạo quân giới cao cấp tại Huyện thành dùng chung cho liên minh |
| 54 | `宫殿 - Cung Điện` | Đầu não chỉ huy Thiên Thành / Châu Thành (cấp cao của Quan Phủ) |
| 55 | `壁垒 - Bích Lũy` | Phòng thủ Thiên Thành (cấp cao của Tường Thành) |
| 56 | `高级民居 - Cao Cấp Dân Cư` | Nhà dân cao cấp (cấp cao của Nhà Dân) |
| 57 | `国库 - Quốc Khố` | Kho dự trữ cao cấp (cấp cao của Kho) |
| 58 | `使节殿 - Sứ Tiết Điện` | Sứ quán bang giao Thiên Thành (cấp cao của Hồng Lư Tự) |
| 59 | `太学殿 - Thái Học Điện` | Viện nghiên cứu 29 Kỹ Thuật Đại Học tại Thiên Thành / Châu Thành (cấp cao của Đại Học Điện) |
| 60 | `水镜庐 - Thủy Kính Lư` | Chiêu mộ và theo dõi danh tướng (cấp cao của Quán Trọ) |
| 61 | `酒肆 - Tửu Tứ` | Yến tiệc chiêu hiền đãi sĩ (cấp cao của Tửu Quán) |
| 62 | `幕僚邸 - Mạc Liêu Để` | Dinh thự quân sư, tướng lĩnh (cấp cao của Tụ Hiền Lâu) |
| 63 | `将帅府 - Tướng Soái Phủ` | Bộ chỉ huy quân sự (cấp cao của Điểm Tướng Đài) |
| 64 | `集市 - Tập Thị` | Chợ giao thương cao cấp (cấp cao của Chợ) |
| 65 | `中央驿所 - Trung Ương Dịch Sở` | Trung tâm trạm dịch cấp cao (cấp cao của Dịch Trạm) |
| 66 | `兵器司 - Binh Khí Ty` | Xưởng vũ khí cấp cao (cấp cao của Xưởng Binh Khí) |
| 67 | `防具司 - Phòng Cụ Ty` | Xưởng khôi giáp cấp cao (cấp cao của Xưởng Khôi Giáp) |
| 68 | `车马司 - Xa Mã Ty` | Trại ngựa chiến cấp cao (cấp cao của Xưởng Ngựa) |
| 69 | `督军场 - Đốc Quân Trường` | Doanh trại huấn luyện cao cấp (cấp cao của Binh Trường) |


## Danh Mục Man Tộc (Cấp Độ & Tên Tương Ứng)

Phân loại cấp độ Man và cứ điểm dã ngoại chuẩn hóa theo game Linh Vương và ZMan:

| Cấp Độ (`man_type`) | Tên Man Tộc Chuẩn | Đặc Điểm / Binh Chủng |
|:---:|:---|:---|
| 1 | `Uy Quốc` | Man cấp 1, binh lực cơ bản |
| 2 | `Tiên Ti` | Man cấp 2, kỵ xạ phương Bắc |
| 3 | `Ô Hoàn` | Man cấp 3, kỵ binh du mục |
| 4 | `Sơn Việt` | Man cấp 4, bộ binh sơn địa |
| 5 | `Khương Để` | Man cấp 5, quân Tây Lương thiện chiến |
| 6 | `Mạnh Hoạch` | Man cấp 6, bộ binh & tượng binh Nam Man |
| 7 | `Hung Nô` | Man cấp 7, thiết kỵ thảo nguyên |
| 8 | `Đột Quyết` | Man cấp 8, kỵ binh tinh nhuệ |
| 9 | `Long Phi` | Man cấp 9, tinh anh dã ngoại |
| 10 | `Hổ Báo Kỵ` | Man cấp 10, kỵ binh tối thượng |
| 301 | `Vong Linh` | Mục tiêu triệu hồi đặc biệt bằng Bùa Vong Linh (ID 268) |

