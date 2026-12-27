# Nghiên Cứu Cơ Chế Chuyển Cố Cơ Mộc Trang (`固基木桩`) Giữa Các Tài Khoản

> **Ngày khảo sát:** 2026-12-26  
> **Phạm vi kiểm chứng:** Phân tích tĩnh mã nguồn client JavaScript gốc (CDN `map_sg58` & `sg57.dipan.com/Statics/JavaScripts/adapter.js`) và mã nguồn nội bộ `auto-linhvuong-tq` (read-only, **không** gửi gói tin ghi thử nghiệm lên máy chủ live).  
> **Mục tiêu:** Xác định chính xác mọi cơ chế chính thức và gián tiếp liên quan đến việc chuyển đạo cụ **Cố Cơ Mộc Trang** (`固基木桩`, `prop_id=267`) giữa các tài khoản.

---

## 1. Kết Luận Tóm Tắt (TL;DR)

- **Không có cơ chế hợp lệ nào để chuyển trực tiếp Cố Cơ Mộc Trang (`固基木桩`, `prop_id=267`) từ tài khoản cá nhân A sang tài khoản cá nhân B.**
- Trong cấu hình gốc của game (`Dipan.SanGuo.Config.prop`), đạo cụ `267` bị gắn cờ **không thể giao dịch** (`trade_price = 0`, `tradable = 0`) và không nằm trong danh sách hỗ trợ của bất kỳ kênh giao dịch, tặng trực tiếp, đấu giá, thương thành, chợ hay đóng góp liên minh nào.
- **Ngoại lệ 1 chiều cấp Liên Minh (không phải chuyển A → B):** Nếu **Minh Khố Liên Minh (`盟库`)** có sẵn `267` (từ phần thưởng sự kiện liên minh), Quan chức liên minh có thể phát xuống cho thành viên qua `OPT.ashx?id=91` vì `267` **không** nằm trong mảng chặn `cannotSong` của `Un/battle.js`. Ngược lại, thành viên **không thể** nộp `267` từ kho cá nhân vào Minh Khố (`OPT.ashx?id=84`).
- **Phân biệt quan trọng:** **Hợp Thành Chiếu Thư (`合城诏书`, `prop_id=266`)** thì **CÓ THỂ** giao dịch giữa các tài khoản qua sàn **`交易`** (`Sell/djsell.js`, giá tham chiếu `20` Nguyên bảo, biên độ `16–24`), còn **Cố Cơ Mộc Trang (`267`)** thì **KHÔNG**.

---

## 2. Nguồn Kiểm Chứng Cấp 1

### 2.1. Game Client JS (`http://sgmap-cdn.dipan.com/map_sg58/public/Statics/JavaScripts/`)

- `Dipan.SanGuo.Config.js?v=20261207-2` — Bảng cấu hình `Dipan.SanGuo.Config.prop` (`//名称 说明 交易价 可否交易`), `plus`, `newplus`.
- `Global.js?v=20261223-float-class` — Hàm nâng/hạ cấp công trình `UpdateBuilding` (quy tắc tiêu thụ `固基木桩`), trình nạp `djsell`, `sell`, `shop`, bảng mã lỗi `ResultInfo`.
- `Sell/djsell.js?v=20261126-6` — Sàn giao dịch đạo cụ (`交易`: `Common.ashx?id=81`, `OPT.ashx?id=115`, `OPT.ashx?id=165`).
- `Sell/sell.js?v=20261126-6` & `Sell/look.js?v=20261126-6` — Sàn đấu giá danh tướng (`拍卖`: `Common.ashx?id=68/94`, `OPT.ashx?id=94/95`).
- `Build/pack.js?v=20261223-retire1` — Quốc Khố (`国库`), tặng trang bị tướng (`DonateGeneralEquip`), tặng bái thiếp/phiếu (`GoSong`, `UseTick`), `UnsupportedOpenItem`.
- `Un/battle.js?v=20261126-6` — Minh Khố Liên Minh (`盟库`), đóng góp cá nhân (`contribution`, `OPT.ashx?id=84`), phát thưởng từ Minh Khố (`cannotSong`, `OPT.ashx?id=91`).
- `Build/government.js?v=20261126-5` — Quy trình hợp thành (`OPT.ashx?id=135/136`, template `hebin` & `checkhebin`).
- `Build/Build.js?v=20261223-char-hint` — Phá hủy công trình ngay (`OPT.ashx?id=89`, đạo cụ `252`).
- `Build/market.js?v=20261126-6` — Chợ thành (giao dịch/vận chuyển tài nguyên & quân giới).
- `Dipan.SanGuo.CityTents.js?v=20261126-6` — Tương tác thành trên bản đồ thế giới (vận chuyển tài nguyên, xuất binh/tuyên chiến `OPT.ashx?id=77`).
- `plus/shop.js`, `plus/gift.js?v=20261217-travel`, `plus/exchange.js` — Thương thành, nhận lễ bao theo danh vọng/mã quà tặng, đổi chữ sự kiện.
- `message_list.js` — Hệ thống thư tín (không có đính kèm vật phẩm).
- `layout.js?v=20261217-cursor` — Nút điều hướng cấp cao (`拍卖`, `交易`, `商城`).

### 2.2. Gateway Adapter & Mã Nguồn Nội Bộ

- `http://sg57.dipan.com/Statics/JavaScripts/adapter.js?v=20261208-location-chrome` — `GATEWAY_MAP` ánh xạ toàn bộ các `OPT.ashx` và `Common.ashx` hợp lệ (bao gồm `Common.ashx?id=1, 59, 68, 81, 94, 106, 118` và `OPT.ashx?id=19, 65, 84, 89, 91, 92, 94, 95, 115, 135, 136, 165`).
- [i18n.py](file:///d:/Game/linhvuong/auto-linhvuong-tq/linhvuong/i18n.py#L774) — Ánh xạ Việt hóa: `"固基木桩": "Cố Cơ Mộc Trang"` (và `"合城诏书": "Hợp Thành Chiếu Thư"`).
- [building.py](file:///d:/Game/linhvuong/auto-linhvuong-tq/linhvuong/tasks/building.py#L612) — Hằng số `MAX_LOOP_LEVEL` và luồng nâng/hạ cấp công trình hiện tại của bot.

---

## 3. Định Danh & Cơ Chế Tiêu Thụ Của Cố Cơ Mộc Trang (`prop_id = 267`)

### 3.1. Định nghĩa trong `Dipan.SanGuo.Config.prop`

Lược đồ chú thích ngay trong `Dipan.SanGuo.Config.js`:

```js
//道具
//名称 说明 交易价 可否交易
266: ['合城诏书', '召集各城民众共同发展高级城池。主公合并城池时需消耗一个合城诏书。', 20, 1],
267: ['固基木桩', '在建筑周围打上木桩以牢固地基。高级城池可以使用固基木桩来提升建筑等级上限，进一步升级建筑。', 0, 0],
```

| `prop_id` | Tên gốc | Tên tiếng Việt ([i18n.py](file:///d:/Game/linhvuong/auto-linhvuong-tq/linhvuong/i18n.py)) | Giá tham chiếu (`[2]`) | Cờ giao dịch (`[3]`) |
| :---: | :--- | :--- | :---: | :---: |
| `266` | `合城诏书` | Hợp Thành Chiếu Thư | `20` Nguyên bảo | `1` (Cho phép) |
| **`267`** | **`固基木桩`** | **Cố Cơ Mộc Trang** | **`0`** | **`0` (Cấm giao dịch)** |

### 3.2. Công thức tiêu thụ khi nâng cấp công trình

Nguồn: `Global.js` (`Dipan.SanGuo.Common.UpdateBuilding`, gửi `POST /GateWay/OPT.ashx?id=65` hoặc `POST /api/building/update` với `type=1`):

```js
var cc = 0;
var ll = level * 1;
if (ll >= 39) {
    cc = ll - 37;
} else if (ll > 32) {
    cc = 1;
}
if (cc > 0) {
    var cf = confirm("要达到更高的建筑等级，需是消耗" + cc + " 固基木桩 道具！");
    ...
}
```

- Nâng cấp từ cấp **33→34** đến **38→39** (`32 < level < 39`): tiêu hao **`1`** Cố Cơ Mộc Trang mỗi cấp.
- Nâng cấp từ cấp **39→40** trở lên (`level >= 39`): tiêu hao **`level - 37`** Cố Cơ Mộc Trang (ví dụ 39→40 tốn **`2`** cái).

### 3.3. Hành vi trong Quốc Khố & nguồn chứa trong cấu hình client

- Trong `Build/pack.js` (`UnsupportedOpenItem`), `267` nằm ngoài danh sách cho phép bấm mở/sử dụng trực tiếp (`id >= 209 && [...].indexOf(id*1) < 0`). Vật phẩm chỉ bị tiêu thụ bị động khi gọi lệnh nâng cấp công trình vượt mốc cấp 33.
- Trong `Dipan.SanGuo.Config.prop`, `267` xuất hiện bên trong 2 lễ bao:
  - `271` (`崛起礼包`): chứa `合城诏书*1`, `固基木桩*3` — **`[2]=0, [3]=0`** (cấm giao dịch).
  - `272` (`觉醒礼包`): chứa `合城诏书*1`, `固基木桩*3` — **`[2]=0, [3]=0`** (cấm giao dịch).
- Ngoài ra có ghi chú (comment) về bảng quà sự kiện chứa `固基木桩` trong `Build/pack.js`.

---

## 4. Kiểm Toán Toàn Diện 7 Kênh Chuyển Giao Tài Sản

### 4.1. Bảng tổng hợp

| # | Kênh | Module JS | API chính | Hỗ trợ `267` (`固基木桩`)? | Hỗ trợ `266` (`合城诏书`)? |
| :-: | :--- | :--- | :--- | :---: | :---: |
| 1 | **Sàn Giao Dịch Đạo Cụ (`交易`)** | `Sell/djsell.js` | `Common.ashx?id=81`, `OPT.ashx?id=115`, `OPT.ashx?id=165` | **Không** (`[3]=0`, `[2]=0`) | **Có** (`16–24` NB) |
| 2 | **Sàn Đấu Giá (`拍卖`)** | `Sell/sell.js`, `Sell/look.js` | `Common.ashx?id=68/94`, `OPT.ashx?id=94/95` | **Không** (chỉ Danh tướng) | **Không** |
| 3 | **Tặng trực tiếp Quốc Khố (`国库`)** | `Build/pack.js` | `Common.ashx?id=1`, `OPT.ashx?id=19/91/92` | **Không** (chỉ Trang bị / Bái thiếp) | **Không** |
| 4 | **Minh Khố Liên Minh (`盟库`)** | `Un/battle.js` | `Common.ashx?id=59`, `OPT.ashx?id=84/91` | **Nạp: Không** / **Phát 1 chiều: Có thể** (nếu Minh Khố có sẵn) | **Nạp: Không** / **Phát 1 chiều: Có thể** |
| 5 | **Thương Thành / Quà / Đổi đồ** | `plus/shop.js`, `gift.js`, `exchange.js` | `OPT.ashx?id=165/1/144/69` | **Không** | **Không** |
| 6 | **Chợ Thành & Thư Tín** | `Build/market.js`, `message_list.js` | `OPT.ashx?id=9/48/49/52/68` | **Không** (chỉ Tài nguyên & Quân giới) | **Không** |
| 7 | **Đường vòng gián tiếp** (Hạ cấp / Chiếm thành) | `Build/Build.js`, `Build/government.js` | `OPT.ashx?id=65/89/135/136` | **Không** | — |

### 4.2. Chi tiết bằng chứng từng kênh

#### Kênh 1 — Sàn Giao Dịch Đạo Cụ (`交易` — `Sell/djsell.js`)
- Danh sách đồ được phép treo bán được lọc cứng theo cờ `Config.prop[gem_id][3] == 1`:
  ```js
  for (i = 0; i < JsonData.Table.length; i++) {
      if (Dipan.SanGuo.Config.prop[JsonData.Table[i].gem_id][3] == 1) {
          temp += "{text:\"" + Config.prop[gem_id][0] + "\",value:\"" + gem_id + "|" + counts + "|" + Config.prop[gem_id][2] + "\"},";
      }
  }
  ```
- Giá bán phải nằm trong biên độ `[0.8 × price, 1.2 × price]` (thuế 20% trên phần vượt giá tham chiếu `price`), gửi qua `POST /GateWay/OPT.ashx?id=115` (`type=1&gid=<id>&count=<n>&price=<p>`). Mua qua `POST /GateWay/OPT.ashx?id=165` (`id=<seqno>&count=<n>&ptype=1&lBuyType=5&lPrice=<p>`). Không thể hủy hoặc sửa giá trong 24 giờ.
- Toàn bộ **12 đạo cụ duy nhất** có `tradable == 1` trong `Dipan.SanGuo.Config.prop`:

| `prop_id` | Tên gốc | Giá tham chiếu | Biên độ (`0.8×`–`1.2×`) |
| :---: | :--- | :---: | :---: |
| `52` | `香火` | `2` | `1–2` |
| `209` | `传声符` | `4` | `3–4` |
| `210` | `初级蛮族令` | `20` | `16–24` |
| `211` | `中级蛮族令` | `30` | `24–36` |
| `212` | `高级蛮族令` | `40` | `32–48` |
| `213` | `虎符` | `10` | `8–12` |
| **`266`** | **`合城诏书`** | **`20`** | **`16–24`** |
| `543` | `桂花` | `2` | `1–2` |
| `544` | `莲蓉` | `2` | `1–2` |
| `545` | `百果` | `2` | `1–2` |
| `546` | `面粉` | `2` | `1–2` |
| `547` | `砂糖` | `2` | `1–2` |

- `267` (`固基木桩`) có `price = 0, tradable = 0` nên bị loại hoàn toàn khỏi dropdown bán.

#### Kênh 2 — Sàn Đấu Giá (`拍卖` — `Sell/sell.js`, `Sell/look.js`)
- `OPT.ashx?id=94` (`SellFarmousGeneral`: `lGeneralID, lPrice, lDays, strDesc, pass, lSellType`) và `OPT.ashx?id=95` (trả giá) chỉ xử lý **Danh tướng lịch sử** (không mặc trang bị, không cầm quân, không giữ chức vụ, không dùng ấn thụ — mã lỗi `ret=224`). Không có giao diện hay API đấu giá đạo cụ.

#### Kênh 3 — Tặng trực tiếp trong Quốc Khố (`国库` — `Build/pack.js`)
- **Tặng Trang bị tướng (`DonateGeneralEquip`)**: `Common.ashx?id=1` (`lEquipID, szRecvUser`) → `OPT.ashx?id=19` (`lEquipID, lRecvUserID`). Chỉ áp dụng cho 4 tab Trang bị tướng (Mũ/Vũ khí/Giáp/Ngựa), bị ẩn (`display="none"`) ở tab Đạo cụ/Rương; một số trang bị khóa còn bị chặn bằng mã lỗi `ret=223` (`该装备只能自己使用，无法赠送`).
- **Tặng bái thiếp/phiếu (`GoSong`, `UseTick`)**:
  - `OPT.ashx?id=91` (`count=0&content=...`) chỉ gắn cho các vật phẩm `228`, `229`, `237` (bái thiếp sự kiện).
  - `OPT.ashx?id=92` chỉ dùng cho `220` (`水镜之荐`).

#### Kênh 4 — Minh Khố Liên Minh (`盟库` — `Un/battle.js`)
- **Chiều nạp từ cá nhân → Minh Khố (`OPT.ashx?id=84`, `id=<gem_id>&count=<n>`)**: Chỉ mở cho đúng **7 vật phẩm** trong mảng `contribution`:
  - `213` (`虎符`, `1000`), `219` (`建筑师`, `3000`), `232–235` (`县城地形图 东/南/西/北`, `1000`), `247` (`免赋令`, `50000`).
  - Thành viên **không thể** đóng góp `267` từ kho cá nhân vào Minh Khố.
- **Chiều phát từ Minh Khố → thành viên (`OPT.ashx?id=91`, `name=<user>&gemid=<id>&count=<n>`)**:
  - Xem Minh Khố đòi quyền Quan chức (`Common.ashx?id=59 type=2`; tài khoản thường bị trả `ret=-102`).
  - Client chỉ chặn phát các ID nằm trong:
    ```js
    cannotSong: [213, 219, 232, 233, 234, 235, 247, 238]
    ```
  - Vì `267` **không** nằm trong `cannotSong`, **nếu Minh Khố Liên Minh đang có sẵn `267`** (từ phần thưởng hoạt động/sự kiện cấp Liên Minh), Quan chức có thể phát xuống 1 chiều cho thành viên chỉ định. Đây là con đường phân phối 1 chiều từ Liên Minh, **không phải** chuyển giữa hai tài khoản cá nhân A → B.

#### Kênh 5 — Thương Thành (`plus/shop.js`), Quà Tặng (`plus/gift.js`), Đổi Đạo Cụ (`plus/exchange.js`)
- `plus/shop.js` (`OPT.ashx?id=165`): chỉ mua cho chính tài khoản đang đăng nhập (`id, count, ptype, lBuyType, lPrice`), không có tham số người nhận hay tính năng mua tặng.
- `plus/gift.js` (`Common.ashx?id=106`, `OPT.ashx?id=1` với `szCode`, `OPT.ashx?id=144` với `seqno`): chỉ nhận gói quà danh vọng/mã giftcode của chính mình.
- `plus/exchange.js` (`Common.ashx?id=118`, `OPT.ashx?id=69 type=33`): chỉ đổi ngẫu nhiên bộ 8 đạo cụ chữ sự kiện (`563–570`).

#### Kênh 6 — Chợ Thành (`Build/market.js`) & Thư Tín (`message_list.js`)
- Chợ (`OPT.ashx?id=9, 13, 29, 48, 49, 52, 59, 68`) chỉ hỗ trợ 4 loại tài nguyên (Thực, Gỗ, Đá, Sắt) và Quân Giới.
- Hệ thống thư tín (`message_list.js`) chỉ gửi văn bản, không có API đính kèm vật phẩm.

#### Kênh 7 — Đường vòng gián tiếp (Hạ cấp/Dỡ bỏ hoàn trả hoặc Chiếm thành)
- **Hạ cấp / Dỡ bỏ công trình**: `OPT.ashx?id=65` (`type=2`) và phá hủy tức thì `OPT.ashx?id=89` (dùng bùa `252`) không có thông báo hay cơ chế hoàn trả `267`.
- **Chiếm thành đã đóng mộc trang**: Theo `Build/government.js` (`OPT.ashx?id=135/136`, quy tắc `hebin` & `checkhebin`), để tạo ra thành cấp cao (`高级城池` / Thiên Thành) phải hợp 5 thành cấp 3 (Quan Phủ cấp 33, toàn bộ công trình còn lại ≥ 30). Theo tài liệu phát hành gốc 《兵临城下》 (nguồn thứ cấp tham khảo: 17173, 4399, gamer.com.tw), thành cấp cao có cơ chế bảo hộ kiên cố không bị người chơi khác chiếm đoạt như thành thường, nên không thể dùng làm đường vòng chuyển giao công trình đã đóng mộc trang sang tài khoản khác.

---

## 5. Các Điểm Chưa Kiểm Chứng Live Phía Server & Rủi Ro

Các điểm dưới đây mới xác minh qua mã nguồn client JS & `adapter.js`, **chưa** gửi thử nghiệm ghi (bypass lọc UI) lên máy chủ live:

1. **`POST /GateWay/OPT.ashx?id=115` với `gid=267`**: Chưa thử gọi trực tiếp để xem mã lỗi server trả về. Dự kiến bị từ chối vì `267` không có giá tham chiếu (`trade_price=0`) và cờ `tradable=0`.
2. **`POST /GateWay/OPT.ashx?id=84` với `id=267`**: Chưa thử gọi trực tiếp. Dự kiến bị từ chối vì `267` không có trong bảng `contribution` (không có điểm đóng góp `贡献值`).
3. **`POST /GateWay/OPT.ashx?id=91` với `gemid=267` từ tài khoản thường**: Chưa thử gọi trực tiếp. Dự kiến bị từ chối quyền (`ret=-102`) hoặc giới hạn đúng loại đạo cụ (`228/229/237` cho cá nhân; vật phẩm phải tồn tại trong Minh Khố cho Quan chức).

> [!WARNING]
> **Không** khuyến nghị gửi lệnh ghi bypass kiểm tra UI client trên tài khoản chính vì có rủi ro phát sinh cảnh báo/khóa tài khoản từ hệ thống kiểm soát giao dịch phía máy chủ.

---

## 6. Khuyến Nghị Thực Tế & Điểm Chạm Với `auto-linhvuong-tq`

### 6.1. Hướng xử lý cho người chơi
- **Tích lũy trực tiếp trên tài khoản đích:** Vì `267` gắn chặt theo tài khoản cá nhân, cần nhận thưởng sự kiện/mua trực tiếp hoặc mở Lễ bao `271/272` ngay trên tài khoản cần nâng công trình cấp > 32.
- **Tận dụng kênh hợp lệ duy nhất liên quan:** Nếu chỉ cần gom **Hợp Thành Chiếu Thư (`266`)** (hoặc 11 đạo cụ trong bảng ở Mục 4.2), có thể chuyển qua sàn **`交易`** (`djsell`) trong biên độ giá quy định.
- **Nếu thuộc Liên Minh có thưởng `267` trong Minh Khố:** Nhờ Quan chức liên minh kiểm tra tab `盟库` (`Common.ashx?id=59 type=2`) và phát trực tiếp xuống tài khoản cần dùng qua `OPT.ashx?id=91`.

### 6.2. Ghi chú kỹ thuật cho bot (`auto-linhvuong-tq`)
- Hiện tại `linhvuong/tasks/building.py` gửi lệnh nâng cấp trực tiếp qua `POST /api/building/update` / `OPT.ashx?id=65` mà chưa kiểm kê trước số lượng `267`.
- Khi cần tránh gửi lệnh nâng cấp dư thừa ở các thành cấp cao (mốc > cấp 32), có thể bổ sung bước đọc tồn kho `Common.ashx?id=2` (`nid=1`, lọc `gem_id == 267`) để tính trước số lượng Cố Cơ Mộc Trang cần (`1` cái/cấp với `32 < level < 39`; `level - 37` cái với `level >= 39`) trước khi thi công.
