# Bảng Thống Kê Chỉ Số Toàn Bộ Quân Giới Linh Vương (Server 58)

- **Nguồn dữ liệu**: `Dipan.SanGuo.Config.Defence` trong `Dipan.SanGuo.Config.js` (cập nhật `25/11/2026`, khớp bản `?v=20261125-1` trên `sg58.dipan.com/city.html`) và cấu trúc hiển thị từ `Dipan.SanGuo.City.js` (`FindConfigDefence`) & `Build/character.js` (`ShowMess`).
- **Tổng số mục**: **81 quân giới chiến đấu** (Binh khí: 20, Cung nỗ: 22, Khôi giáp: 17, Chiến mã: 18, Xe ném đá: 4) + **5 công trình thành phòng** (`901–905`).
- **Lưu ý về bộ Thiên Mệnh**: Trong `linhvuong/tasks/logistics.py` (`EXTRA_WEAPONS_DATA`) có ghi nhận thêm `258` (*Thiên mệnh thần cung*), `353` (*Thiên mệnh thần giáp*) và `454` (*Thiên mệnh bảo câu*), tuy nhiên 3 mã này không có trong `Dipan.SanGuo.Config.js` và tại thời điểm kiểm tra (`01/12/2026`), cổng đăng nhập `sg58.dipan.com` trả về `HTTP 502` (*đang bảo trì*) nên chưa thể đọc thêm từ API tài khoản.

## Quy tắc lắp đặt & Sức mang vác đơn vị (`Build/character.js`)

| Binh chủng | Quân giới bắt buộc (Ô 1) | Ô phụ (Ô 2 & Ô 3) | Sức mang vác / lính |
|---|---|---|---:|
| Bộ binh | Khôi giáp (`mask = 4`) | Mọi quân giới trừ Xe ném đá | 25 |
| Kỵ binh | Chiến mã (`mask = 8`) | Mọi quân giới trừ Xe ném đá | 50 |
| Cung binh | Cung nỗ (`mask = 2`) | Mọi quân giới trừ Xe ném đá | 15 |
| Xe ném đá | Xe ném đá (`mask = 16`) | Không có | 25 |

## 1. Binh khí (Đao, Thương, Kiếm, Kích — `mask = 1`) — 20 loại

| ID | Tên tiếng Việt | Tên gốc (TQ) | Công kích | Bộ phòng | Kỵ phòng | Cung phòng | Tốc độ | Phân nhóm |
|---:|---|---|---:|---:|---:|---:|---:|---|
| 101 | Thấu giáp thương | 透甲枪 | 20 | 10 | 15 | 5 | 0 | Cơ bản |
| 102 | Hậu bối đao | 厚背刀 | 24 | 12 | 18 | 6 | 0 | Cơ bản |
| 103 | Hổ bí đao | 虎贲刀 | 29 | 14 | 22 | 7 | -1 | Cơ bản |
| 104 | Cổ đồng đao | 古铜刀 | 35 | 17 | 26 | 9 | -1 | Cơ bản |
| 105 | Đại khảm đao | 大砍刀 | 41 | 21 | 31 | 10 | -2 | Cơ bản |
| 106 | Khoan nhận kiếm | 宽刃剑 | 50 | 25 | 37 | 12 | -2 | Cơ bản |
| 107 | Tam hoàn đại đao | 三环大刀 | 60 | 30 | 45 | 15 | -3 | Cơ bản |
| 108 | Bách thắng trường đao | 百胜长刀 | 72 | 36 | 54 | 18 | -3 | Cơ bản |
| 111 | Đoản thiết kiếm | 短铁剑 | 68 | 56 | 64 | 34 | -3 | Cao cấp / Huyện thành |
| 112 | Hổ ảnh đao | 虎影刀 | 70 | 34 | 52 | 17 | -3 | Cao cấp / Huyện thành |
| 121 | Huyền thiết kiếm | 玄铁剑 | 77 | 38 | 57 | 19 | -4 | Cao cấp / Quận thành |
| 122 | Phá thiên kích | 破天戟 | 85 | 42 | 62 | 21 | -5 | Cao cấp / Quận thành |
| 131 | Thôn nhật trảm | 吞日斩 | 93 | 46 | 69 | 23 | -5 | Cao cấp / Châu thành |
| 132 | Liệt hỏa kiếm | 烈火剑 | 102 | 50 | 75 | 25 | -5 | Cao cấp / Châu thành |
| 150 | Đông dương đao | 东洋刀 | 65 | 30 | 22 | 31 | -4 | Man / Đặc biệt |
| 151 | Thú vương thương | 兽王枪 | 80 | 12 | 35 | 14 | -4 | Man / Đặc biệt |
| 152 | Đồ mã qua | 屠马戈 | 75 | 14 | 40 | 23 | -4 | Man / Đặc biệt |
| 153 | Đông dương đao (Cường hóa) | 强化东洋刀 | 72 | 30 | 22 | 31 | -4 | Cường hóa |
| 154 | Thú vương thương (Cường hóa) | 强化兽王枪 | 88 | 12 | 35 | 14 | -4 | Cường hóa |
| 155 | Đồ mã qua (Cường hóa) | 强化屠马戈 | 83 | 14 | 40 | 23 | -4 | Cường hóa |

## 2. Cung nỗ (`mask = 2`) — 22 loại

| ID | Tên tiếng Việt | Tên gốc (TQ) | Công kích | Bộ phòng | Kỵ phòng | Cung phòng | Tốc độ | Phân nhóm |
|---:|---|---|---:|---:|---:|---:|---:|---|
| 201 | Thiết thai cung | 铁胎弓 | 18 | 5 | 9 | 6 | -2 | Cơ bản |
| 202 | Bá vương nỗ | 霸王弩 | 22 | 6 | 11 | 7 | -2 | Cơ bản |
| 203 | Ly tần cung | 离秦弓 | 27 | 7 | 13 | 9 | -3 | Cơ bản |
| 204 | Bảo điêu cung | 宝雕弓 | 33 | 9 | 16 | 10 | -3 | Cơ bản |
| 205 | Ngọc giác cung | 玉角弓 | 40 | 10 | 19 | 12 | -4 | Cơ bản |
| 206 | Trường huyền giáp cung | 长玄夹弓 | 49 | 12 | 22 | 15 | -4 | Cơ bản |
| 207 | Thần diên cung | 神鸢弓 | 59 | 15 | 27 | 18 | -5 | Cơ bản |
| 208 | Phá phong cung | 破风弓 | 71 | 18 | 32 | 21 | -5 | Cơ bản |
| 211 | Nhật nguyệt canh cung | 日月庚弓 | 65 | 30 | 54 | 44 | -6 | Cao cấp / Huyện thành |
| 212 | Nhận mộc hồ cung | 韧木弧弓 | 71 | 15 | 14 | 10 | -6 | Cao cấp / Huyện thành |
| 221 | Thấu bối cách cung | 透背格弓 | 78 | 21 | 64 | 43 | -7 | Cao cấp / Quận thành |
| 222 | Mông cổ cường cung | 蒙古强弓 | 86 | 26 | 77 | 52 | -7 | Cao cấp / Quận thành |
| 231 | Thu nguyệt hành thiên cung | 秋月行天弓 | 95 | 31 | 93 | 62 | -8 | Cao cấp / Châu thành |
| 232 | Sáp huyết vương cung | 歃血王弓 | 104 | 37 | 111 | 74 | -8 | Cao cấp / Châu thành |
| 250 | Ngưu giác cung | 牛角弓 | 70 | 21 | 38 | 27 | -5 | Man / Đặc biệt |
| 251 | Xạ ảnh cung | 射影弓 | 77 | 23 | 35 | 33 | -6 | Man / Đặc biệt |
| 252 | Hồng vũ cung | 红羽弓 | 90 | 60 | 64 | 66 | -6 | Man / Đặc biệt |
| 253 | Ngưu giác cung (Cường hóa) | 强化牛角弓 | 77 | 21 | 38 | 27 | -5 | Cường hóa |
| 254 | Xạ ảnh cung (Cường hóa) | 强化射影弓 | 85 | 23 | 35 | 33 | -6 | Cường hóa |
| 255 | Hồng vũ cung (Cường hóa) | 强化红羽弓 | 99 | 60 | 64 | 66 | -6 | Cường hóa |
| 256 | Long phi hỏa nộ | 龙飞火怒 | 105 | 37 | 111 | 74 | -8 | Long Phi |
| 257 | Long phi hỏa nộ (Cường hóa) | 强化龙飞火怒 | 115 | 37 | 111 | 74 | -8 | Cường hóa Long Phi |

## 3. Khôi giáp (`mask = 4`) — 17 loại

| ID | Tên tiếng Việt | Tên gốc (TQ) | Công kích | Bộ phòng | Kỵ phòng | Cung phòng | Tốc độ | Phân nhóm |
|---:|---|---|---:|---:|---:|---:|---:|---|
| 301 | Ngư lân giáp | 鱼鳞甲 | 0 | 70 | 60 | 80 | -5 | Cơ bản |
| 302 | Tinh cương giáp | 精钢甲 | 0 | 84 | 72 | 96 | -5 | Cơ bản |
| 303 | Minh quang chiến giáp | 明光战甲 | 0 | 101 | 86 | 115 | -6 | Cơ bản |
| 304 | Địa long chiến giáp | 地龙战甲 | 0 | 121 | 104 | 138 | -6 | Cơ bản |
| 305 | Thiên hộ giáp | 千户甲 | 0 | 145 | 124 | 166 | -7 | Cơ bản |
| 306 | Thảo nghịch khôi giáp | 讨逆盔甲 | 0 | 174 | 149 | 199 | -7 | Cơ bản |
| 307 | Xích nhật chiến giáp | 赤日战甲 | 0 | 209 | 179 | 239 | -8 | Cơ bản |
| 308 | Lôi đình chiến giáp | 雷霆战甲 | 0 | 251 | 215 | 287 | -8 | Cơ bản |
| 311 | Tướng quân chiến giáp | 将军战甲 | 0 | 252 | 182 | 286 | -9 | Cao cấp / Huyện thành |
| 312 | Hổ ủng giáp trụ | 虎甏甲胄 | 0 | 192 | 226 | 299 | -9 | Cao cấp / Huyện thành |
| 321 | Cấm vệ giáp | 禁卫甲 | 0 | 212 | 249 | 329 | -10 | Cao cấp / Quận thành |
| 322 | Huyền thiết giáp trụ | 玄铁甲胄 | 0 | 233 | 273 | 361 | -10 | Cao cấp / Quận thành |
| 331 | Chiến nguyện hộ giáp | 战月护甲 | 0 | 256 | 301 | 398 | -11 | Cao cấp / Châu thành |
| 332 | Chiến thần chi trụ | 战神之胄 | 0 | 282 | 331 | 437 | -11 | Cao cấp / Châu thành |
| 350 | Đằng du giáp | 藤油甲 | 0 | 270 | 255 | 310 | -9 | Man / Đặc biệt |
| 351 | Long phi chiến giáp | 龙飞战甲 | 0 | 282 | 331 | 437 | -11 | Long Phi |
| 352 | Long phi chiến giáp (Cường hóa) | 强化龙飞战甲 | 0 | 298 | 350 | 456 | -11 | Cường hóa Long Phi |

## 4. Chiến mã (`mask = 8`) — 18 loại

| ID | Tên tiếng Việt | Tên gốc (TQ) | Công kích | Bộ phòng | Kỵ phòng | Cung phòng | Tốc độ | Phân nhóm |
|---:|---|---|---:|---:|---:|---:|---:|---|
| 401 | Tuyệt địa mã | 绝地马 | 10 | 12 | 8 | 4 | 10 | Cơ bản |
| 402 | Phiên vũ mã | 翻羽马 | 12 | 14 | 10 | 5 | 11 | Cơ bản |
| 403 | Bôn tiêu mã | 奔宵马 | 14 | 17 | 12 | 6 | 12 | Cơ bản |
| 404 | Dã hành mã | 野行马 | 17 | 21 | 14 | 7 | 13 | Cơ bản |
| 405 | Việt ảnh mã | 越影马 | 21 | 25 | 17 | 8 | 14 | Cơ bản |
| 406 | Du huy mã | 逾辉马 | 25 | 30 | 20 | 10 | 15 | Cơ bản |
| 407 | Thiết kị mã | 铁骑马 | 30 | 36 | 24 | 12 | 18 | Cơ bản |
| 408 | Xích ký mã | 赤骥马 | 36 | 43 | 29 | 14 | 18 | Cơ bản |
| 411 | Siêu quang mã | 超光马 | 32 | 53 | 39 | 25 | 19 | Cao cấp / Huyện thành |
| 412 | Đằng vụ mã | 腾雾马 | 36 | 30 | 16 | 10 | 19 | Cao cấp / Huyện thành |
| 421 | Hiệp dực mã | 挟翼马 | 40 | 32 | 17 | 11 | 21 | Cao cấp / Quận thành |
| 422 | Đạo ly mã | 盗骊马 | 44 | 36 | 19 | 12 | 23 | Cao cấp / Quận thành |
| 431 | Hoa lưu mã | 骅骝马 | 48 | 39 | 21 | 13 | 25 | Cao cấp / Châu thành |
| 432 | Truy phong mã | 追风马 | 53 | 43 | 23 | 15 | 28 | Cao cấp / Châu thành |
| 450 | Hung Nô phiêu kị | 匈奴膘骑 | 45 | 40 | 35 | 22 | 22 | Man / Đặc biệt |
| 451 | Hung Nô phiêu kị (Cường hóa) | 强化匈奴膘骑 | 50 | 40 | 35 | 22 | 22 | Cường hóa |
| 452 | Long phi thiết kỵ | 龙飞铁骑 | 55 | 42 | 22 | 16 | 28 | Long Phi |
| 453 | Long phi thiết kỵ (Cường hóa) | 强化龙飞铁骑 | 63 | 42 | 22 | 16 | 28 | Cường hóa Long Phi |

## 5. Xe ném đá (`mask = 16`) — 4 loại

| ID | Tên tiếng Việt | Tên gốc (TQ) | Công kích | Bộ phòng | Kỵ phòng | Cung phòng | Tốc độ | Phân nhóm |
|---:|---|---|---:|---:|---:|---:|---:|---|
| 501 | Xe ném đá loại nhẹ | 轻型投石车 | 8 | 20 | 20 | 20 | 5 | Cơ bản |
| 511 | Xe ném đá loại vừa | 中型投石车 | 18 | 80 | 80 | 80 | 4 | Cao cấp / Huyện thành |
| 521 | Xe ném đá loại nặng | 重型投石车 | 50 | 80 | 80 | 80 | 3 | Cao cấp / Quận thành |
| 531 | Xe ném đá hỏa diêm | 火焰投石车 | 125 | 80 | 80 | 80 | 2 | Cao cấp / Châu thành |

## 6. Thành phòng (Công sự tường thành — `mask = 32`) — 5 loại

| ID | Tên tiếng Việt | Tên gốc (TQ) | Công kích | Bộ phòng | Kỵ phòng | Cung phòng | Tốc độ | Phân nhóm |
|---:|---|---|---:|---:|---:|---:|---:|---|
| 901 | Hầm bẫy | 陷阱 | 40 | 200 | 100 | 150 | 0 | Thành phòng |
| 902 | Cự mã | 拒马 | 40 | 100 | 200 | 150 | 0 | Thành phòng |
| 903 | Gỗ lăn | 滚木 | 60 | 60 | 90 | 30 | 0 | Thành phòng |
| 904 | Tháp tiễn | 箭塔 | 90 | 30 | 60 | 90 | 0 | Thành phòng |
| 905 | Đá lăn | 礌石 | 120 | 90 | 30 | 60 | 0 | Thành phòng |
