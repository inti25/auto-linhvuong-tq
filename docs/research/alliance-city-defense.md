# Nghiên Cứu Cơ Chế Thủ Quận Thành & Huyện Thành Liên Minh và Phương Án Thiết Kế

> **Ngày khảo sát:** 2026-12-24  
> **Môi trường kiểm chứng live (read-only):** Server 57 (`http://sg57.dipan.com/`) — tài khoản `inti00` (`uid=1067`, nhân vật `NguyenDao`, thuộc liên minh `ally_id=1` — `"盖世英雄"`, chức vụ thành viên thường `level=0`, liên minh đang chiếm **164 Huyện thành** và **32 Quận thành**).  
> **Mục tiêu:** Tổng hợp đầy đủ cơ chế gốc từ client JS và API thực tế của trò chơi, đối chiếu khoảng trống kiến trúc hiện tại của `auto-linhvuong-tq`, và đề xuất phương án thiết kế theo từng giai đoạn (chuẩn bị cho ADR-0062).

---

## 1. Tổng Quan & Nguồn Kiểm Chứng

### 1.1. Nguồn chính thống cấp 1 — Game Client JS (`sg57.dipan.com` / CDN `map_sg58`)

Các tệp JavaScript nạp trực tiếp từ `http://sg57.dipan.com/city.html`, `http://sg57.dipan.com/Interfaces/Alliance.aspx?id=1` và CDN `http://sgmap-cdn.dipan.com/map_sg58/public/Statics/JavaScripts/`:

- `Un/EventShire.js?v=20261215-shire-army` — Sự kiện **Quận thành công thủ chiến** (`郡城攻防战`), quản lý vòng đời 5 giai đoạn, đấu giá Hổ Phù, báo danh, chọn quân, xem danh sách quận chiếm đóng.
- `Un/EvtShireSendTroop.js` — Giao diện và API báo danh tướng (`OPT.ashx?id=182`) và quan chức liên minh chọn/hồi phái quân (`OPT.ashx?id=183`).
- `Dipan.SanGuo.NpcCity.js?v=20261126-6` — Thông tin Huyện thành / Quận thành / Châu thành trên bản đồ thế giới (`Map.ashx?id=3`, `GotoBarracks`, `Goto`, `GotoMarket`).
- `Build/npcwar.js` — **Phong Hỏa Đài** (`gid=32`) trong Huyện thành (tab `军情` gọi `Common.ashx?id=18`, tab `集结` gọi `Build.ashx?id=2`).
- `Build/npcwall.js` — **Tường thành Huyện** (`gid=23`), hiển thị và chế tạo 5 loại công trình thành phòng (`901–905` qua `OPT.ashx?id=38`).
- `Build/npcgovernment.js`, `Build/npcgreatwall.js`, `Build/diplomacy.js?v=20261126-6` — Quan phủ/Huyện nha (`gid=22`), Huyện trường thành (`gid=24`), Hồng Lô Tự.
- `Build/barracks.js?v=20261215-general-default` — Xem trước hành quân (`_fight` → `Common.ashx?id=49`) và gửi quân (`_fightGo` → `OPT.ashx?id=53`).
- `Build/barracks_ot.js` — Hủy hành quân (`CancelSendTroops` → `OPT.ashx?id=14`), triệu hồi tướng đồn trú (`RecallTroops` → `OPT.ashx?id=40`), kiểm tra quân trú đóng ngoài thành (`TroopThere` → `Common.ashx?id=42`), bật/tắt tham chiến phòng thủ (`SetBattleDefendAct` → `OPT.ashx?id=101`).
- `Dipan.SanGuo.City.js?v=20261208-city-page` — Ánh xạ `gid` công trình NPC (`case 32` Phong Hỏa Đài, `gid=22/23/24/33`) và xử lý cookie `nid`.
- `Dipan.SanGuo.Map.js?v=20261216-county-flag` — Hiển thị `npc` trên bản đồ (`tile_type` 62–65).
- `Dipan.SanGuo.Config.js?v=20261207-2` — Lịch sự kiện ngày (`Time_type`), giải đấu liên minh (`Time_union`), danh mục công trình NPC (`22–33`).
- `Global.js?v=20261216-county-flag` — Bảng mã lỗi `ResultInfo` (L2861–3126), `RetMoveStateHtml`, mẫu hiển thị lịch hoạt động ngày (`L1095–1106`).
- `http://sg57.dipan.com/Statics/JavaScripts/adapter.js?v=20261208-location-chrome` — `GATEWAY_MAP` ánh xạ REST `/api/*` và các endpoint passthrough `/GateWay/*.ashx` (L147–415).

### 1.2. Kiểm chứng thực tế (Read-Only Live trên Server 57)

- Xác thực qua `login(session, 57, "inti00", ...)` thành công; server trả cookie `uid=1067`, `ally_id=1`, `cid=15230`, `tid=0`.
- `GET /api/user/info`: `m_lally_id=1`, `m_szally_name="盖世英雄"`, `m_szname="NguyenDao"`.
- `GET /Interfaces/Alliance.aspx?id=1`: điều hướng liên minh gồm `/Interfaces/Alliance_npc_cities.aspx` (Huyện thành), `/Interfaces/alliance_shire.aspx` (Quận thành), `/Interfaces/Alliance_attacks.aspx` (Lịch sử chiến báo), `/Interfaces/Alliance_news.aspx` (Tin tức).
- Tất cả các lệnh kiểm tra trên S57 đều là **read-only** (không gửi lệnh báo danh, đấu giá, chọn quân hay xuất binh thật).

### 1.3. Nguồn kiến trúc nội bộ `auto-linhvuong-tq`

- [battle.py](file:///d:/Game/linhvuong/auto-linhvuong-tq/linhvuong/battle.py) (`BattleState`, `BattleEngine`, `controllable_troops`, `track_battle`).
- [attack_monitor.py](file:///d:/Game/linhvuong/auto-linhvuong-tq/linhvuong/attack_monitor.py) và [0050-incoming-attack-monitoring-and-alerts.md](file:///d:/Game/linhvuong/auto-linhvuong-tq/docs/adr/0050-incoming-attack-monitoring-and-alerts.md).
- [base.py](file:///d:/Game/linhvuong/auto-linhvuong-tq/linhvuong/tasks/base.py) (`WORLD_ACTIVE_STATUSES`, `attack`).
- [army_upgrade.py](file:///d:/Game/linhvuong/auto-linhvuong-tq/linhvuong/tasks/army_upgrade.py) và [0055-army-equipment-upgrade.md](file:///d:/Game/linhvuong/auto-linhvuong-tq/docs/adr/0055-army-equipment-upgrade.md).
- [gateway.py](file:///d:/Game/linhvuong/auto-linhvuong-tq/linhvuong/gateway.py) (`NON_IDEMPOTENT_APIS`, `call_read_fn`, `call_read_api`).
- [world_map_index.py](file:///d:/Game/linhvuong/auto-linhvuong-tq/linhvuong/world_map_index.py) (`chunk_has_activity`, `WorldMapIndex`).
- [profile.py](file:///d:/Game/linhvuong/auto-linhvuong-tq/linhvuong/profile.py), [runtime.py](file:///d:/Game/linhvuong/auto-linhvuong-tq/linhvuong/runtime.py), [accounts.py](file:///d:/Game/linhvuong/auto-linhvuong-tq/linhvuong/accounts.py), [roster.py](file:///d:/Game/linhvuong/auto-linhvuong-tq/linhvuong/roster.py).
- [0059-server58-rest-gateway-rewrite.md](file:///d:/Game/linhvuong/auto-linhvuong-tq/docs/adr/0059-server58-rest-gateway-rewrite.md), [0061-canonical-save-profile-v2-no-legacy-fallbacks.md](file:///d:/Game/linhvuong/auto-linhvuong-tq/docs/adr/0061-canonical-save-profile-v2-no-legacy-fallbacks.md), [server58-reference.md](file:///d:/Game/linhvuong/auto-linhvuong-tq/docs/api/server58-reference.md).

---

## 2. So Sánh Cốt Lõi: Thủ Quận Thành vs Thủ Huyện Thành

Phát hiện quan trọng nhất từ mã nguồn game là **Quận thành (`郡城`)** và **Huyện thành (`县城`)** vận hành theo **hai cơ chế hoàn toàn khác nhau**, không thể ép chung vào một luồng xử lý đơn giản:

| Tiêu chí | Thủ Quận Thành (`郡城` — `EventShire`) | Thủ Huyện Thành (`县城` — Bản đồ thế giới) |
| :--- | :--- | :--- |
| **Bản chất** | **Sự kiện theo pha / đấu trường đóng** (`郡城攻防战`), quản lý tại `/Interfaces/alliance_shire.aspx` | **Chiến tranh thời gian thực trên bản đồ thế giới**, quản lý qua Bản đồ + `/Interfaces/Alliance_npc_cities.aspx` + Phong Hỏa Đài (`gid=32`) |
| **Cách đưa quân vào thủ** | **Báo danh tướng tại chỗ** (`OPT.ashx?id=182`) — không hành quân, không tốn đồng tiền xuất chinh, không phụ thuộc khoảng cách; sau đó **Quan chức liên minh chọn lên trận** (`OPT.ashx?id=183`, tối đa `rule[4]=30` đội/liên minh) | **Hành quân chi viện thật** (`OPT.ashx?id=53`, `lType=2`, tối thiểu **10.000 binh** — `ret=331`), tốn thời gian di chuyển (`duration`) + đồng tiền (`money-fee`), tiêu hao lương huyện thành khi đồn trú |
| **Khung giờ / Kích hoạt** | Theo vòng đời 5 pha (`stage=0..4`) và 3 loại sự kiện (`type=1..3`), truy vấn tập trung qua `Common.ashx?id=144` (chỉ **1 request**) | Theo khung giờ cố định mỗi ngày (`Config.Time_type`, UTC+8): Cướp lương `15:00–18:00`, Cướp địa đồ `13:00–14:00` & `21:00–22:00`, **Công chiếm huyện thành `20:00–22:00`** (19:00–21:00 giờ VN) + quân tình từng huyện qua `Common.ashx?id=18` |
| **Giới hạn quân lực** | Mỗi thành viên báo danh tối đa `rule[3]=5` tướng/trận; liên minh chọn tối đa `rule[4]=30` đội/trận | Không có trần báo danh liên minh qua API, nhưng bị ràng buộc thể lực, tiền xuất chinh, ngưỡng ≥10.000 binh (`ret=331`) và sức chứa/lương huyện thành |
| **Luật thắng/thua & Hiệp đấu** | Hiệp `rule[6]=90s` (`type=2` PvP: công phải diệt sạch hoặc hơn điểm sát địch khi hết giờ; `type=3` NPC + 1 quận có **Siêu BOSS**: thủ phải diệt sạch địch) | Chiến trường thế giới (`/battle/<battle_id>`), hỗ trợ `OPT.ashx?id=101` (rút/tái tham chiến cho tướng trú đóng) và công trình thành phòng Tường thành huyện (`901–905`) |
| **Điều khiển chiến trường** | Chung giao thức `/battle/${p[0]}` (`OPT.ashx?id=24/26/54/57/70`), nhiều người chơi cùng phe phòng thủ (`position 11..20`) | Chung giao thức `/battle/${battle_id}` (`OPT.ashx?id=24/26/54/57/70`), nhiều người chơi cùng phe phòng thủ (`position 11..20`) |

---

## 3. Cơ Chế Chi Tiết: Thủ Quận Thành (`郡城` — `EventShire`)

### 3.1. Ba loại hoạt động (`type`)

Nguồn: `Un/EventShire.js` (L92–102, L815–824, L950–973).

1. **`type=1` — Chiếm quận thành vô chủ (`抢占未被占领的郡城`)**:
   - Hệ thống chọn ngẫu nhiên `rule[0]` quận thành chưa có chủ.
   - Phe ta chỉ tham gia khi là liên minh khiêu chiến (`p[4] == ally_id`).
   - Điều kiện thắng: phe khiêu chiến phải tiêu diệt toàn bộ quân thủ NPC để chiếm quận thành.
2. **`type=2` — Tranh đoạt quận thành PvP (`抢夺其他联盟占领的郡城`)**:
   - Hệ thống chọn ngẫu nhiên `rule[0]%` (hoặc `0–4`) quận thành đã có liên minh chiếm.
   - Phe ta **THỦ** khi `p[2] == ally_id`, **CÔNG** khi `p[4] == ally_id`.
   - Điều kiện thắng: phe công thắng nếu tiêu diệt toàn bộ quân thủ **hoặc** khi hết thời gian quy định có tổng số địch tiêu diệt cao hơn phe thủ.
3. **`type=3` — Bảo vệ quận thành trước NPC Châu binh (`保卫已经占领的郡城`)**:
   - Chọn ngẫu nhiên `rule[0]%` (hoặc `0–4`) quận thành đã có chủ; không có giai đoạn đấu giá Hổ Phù (`CanVote` trả `false`).
   - Phe ta **THỦ** khi `p[2] == ally_id` (địch hiển thị là `${state_name}兵`).
   - Điều kiện thắng: phe thủ bắt buộc **tiêu diệt toàn bộ** quân tiến công để giữ quận thành.
   - Lưu ý đặc biệt: **Mỗi kỳ có 1 quận thành xuất hiện Siêu BOSS (`超级BOSS`)** (`EventShire.js:100`).

### 3.2. Máy trạng thái 5 giai đoạn (`stage`)

Nguồn: `Un/EventShire.js` (L60–85, L825–836).

```mermaid
stateDiagram-v2
    [*] --> Stage0: "stage=0 (Tu chỉnh / 修整)"
    Stage0 --> Stage1: "type=1,2 (Đấu giá Hổ Phù)"
    Stage0 --> Stage2: "type=3 (Phòng thủ NPC)"
    Stage1 --> Stage2: "Kết thúc đấu giá (left → 0)"
    Stage2 --> Stage4: "Chốt đội hình (tối đa 30 đội/LM)"
    Stage4 --> Stage3: "Khai chiến (left → 0)"
    Stage3 --> Stage0: "p[7] ≤ 0 (p[2]==ally_id thắng)"
```

- **`stage=0` — Tu chỉnh (`修整`)**: Không có trận đang mở.
- **`stage=1` — Đấu giá tư cách (`资格竞投`)**: Quan chức có quyền `(level & 16) > 0` gọi `OPT.ashx?id=184` với tối thiểu `rule[2]=100` **Hổ Phù** (`gem_id=213`). Chỉ khả dụng khi `CanVote(type, ally_id, p)` là `true` (`type in {1, 2}` và `p[2] != ally_id`).
- **`stage=2` — Báo danh & Phái binh (`报名派兵`)**:
  - Thành viên (khi `CanJoin(type, ally_id, p)` đúng): báo danh tối đa `rule[3]=5` Võ tướng/trận qua `OPT.ashx?id=182`.
  - Quan chức `(level & 16) > 0`: chọn quân từ danh sách báo danh đưa vào đội hình ra trận (tối đa `rule[4]=30` đội/liên minh) hoặc hồi phái về thành qua `OPT.ashx?id=183`.
- **`stage=4` — Chờ khai chiến (`等待开战`)**: Đếm ngược `left` giây tới lúc trận bắt đầu.
- **`stage=3` — Đang chiến đấu (`正在战斗`)**: Hiển thị đếm ngược hiệp `p[7]` giây và liên kết `/battle/${p[0]}`. Khi `p[7] <= 0`: nếu `p[2] == ally_id` → thắng, ngược lại → thua.

### 3.3. Danh mục API Quận Thành & Mẫu Phản Hồi Live (S57)

Tất cả các endpoint dưới đây đều nằm trong danh sách passthrough của `adapter.js` (L150–164).

| Endpoint | Tham số | Vai trò & Nguồn |
| :--- | :--- | :--- |
| `POST /GateWay/Common.ashx?id=144` | *(rỗng)* | Trạng thái sự kiện quận thành hiện tại (`EventShire.js:787`) |
| `POST /GateWay/Common.ashx?id=145` | *(rỗng)* | Danh sách 169 quận thành toàn máy chủ & số huyện/quận liên minh chiếm (`EventShire.js:700`) |
| `POST /GateWay/Common.ashx?id=60` | `status=0&tid=<city_or_camp_id>` | Danh sách tướng đang rảnh tại căn cứ `tid` đủ điều kiện báo danh (`EvtShireSendTroop.js:291`) |
| `POST /GateWay/Common.ashx?id=146` | `npccityID=<id>&tag=<1\|2>` | `tag=1`: tướng của mình đã báo danh; `tag=2`: toàn bộ tướng liên minh đã báo danh (cần quyền `(level & 16) > 0`) (`EvtShireSendTroop.js:260`) |
| `POST /GateWay/OPT.ashx?id=182` | `NpcCityID=<id>&HeroID=<hero_id>` | Báo danh Võ tướng tham gia công/thủ quận thành (`EvtShireSendTroop.js:312`) — *non-idempotent* |
| `POST /GateWay/OPT.ashx?id=183` | `seqno=<seqno>&status=<0\|1\|2>` | Quan chức điều chỉnh danh sách: `1`=lên trận, `0`=đưa về chờ, `2`=hồi phái trả tướng về thành (`EvtShireSendTroop.js:195, 361, 374, 403`) — *non-idempotent* |
| `POST /GateWay/OPT.ashx?id=184` | `NpcCityID=<id>&Votes=<n>` | Quan chức đấu giá/bổ sung Hổ Phù (`EventShire.js:878`) — *non-idempotent* |

**Mẫu phản hồi live (Server 57, ngày 24/12/2026):**

- `Common.ashx?id=144`:
```json
{
  "ret": 0,
  "rule": [4, 213, 100, 5, 30, 100, 90],
  "type": 1,
  "stage": 1,
  "left": 32162,
  "ally_id": 1,
  "shire": [
    [107, "云中", 0, "", 0, "", 0, 0, 2, 197505],
    [422, "咸阳", 0, "", 0, "", 0, 0, 6, 860368],
    [717, "临川", 0, "", 0, "", 0, 0, 14, 1391527],
    [247, "乐平", 0, "", 0, "", 0, 0, 4, 462933]
  ],
  "level": 0
}
```
  Giải nghĩa `rule`: `[count_or_pct, bid_prop_id(213=Hổ Phù), min_bid(100), max_per_member(5), max_per_ally(30), param5(100), bout_seconds(90)]`.  
  Giải nghĩa mỗi dòng `shire`: `[id, name, owner_ally_id, owner_ally_name, challenger_ally_id, challenger_ally_name, bid_votes, next_round_left, state_id, mid]`.

- `Common.ashx?id=145` (rút gọn):
```json
{
  "ret": 0,
  "ally_id": 1,
  "npccity2": 164,
  "npccity3": 32,
  "shire": [
    [3, 1, 3, 64589, 1, "盖世英雄"],
    [5, 2, 3, 64791, 12, "种田世家"]
  ]
}
```
  Giải nghĩa mỗi dòng `shire`: `[shire_idx, state_id, level(3), mid, owner_ally_id, owner_ally_name]`.

- `Common.ashx?id=60` (`status=0&tid=15230`):
```json
{
  "ret": 0,
  "generals": [
    ["NB07", 514167, "", 149, 0, 10000, 0, 0, 20, "荆想", 524052]
  ]
}
```
  Giải nghĩa mỗi dòng `generals`: `[name, hero_id, hist_series, level, inf, cav, bow, mag, morale, tactician_name, tactician_id]`. Client chỉ cho báo danh tướng có `inf + cav + bow > 0` (`EvtShireSendTroop.js:126`).

- `Common.ashx?id=146`:
  - `npccityID=107, tag=1` → `{"ret": 0, "troops": []}`. Theo `EvtShireSendTroop.js:54-65, 191-196`, mỗi phần tử `troops` có cấu trúc: `[seqno, uid, uname, hero_id, hero_name, hist_series, selected(0|1), level, inf, cav, bow, mag, morale]`.
  - `npccityID=107, tag=2` → `{"ret": 318}` (`您的权限不足` vì tài khoản kiểm tra có `level=0`).

- `Common.ashx?id=59`:
  - `type=1` → `{"ret": 0, "Table": [{"gem_id": 213, "counts": 755}]}` (số Hổ Phù cá nhân).
  - `type=2` → `{"ret": -102}` (xem kho liên minh đòi quyền quan chức).

### 3.4. Các điểm chưa kiểm chứng live được (do S57 đang ở `stage=1`)

1. Ở `stage=3`, cần xác nhận trực tiếp xem giá trị `p[0]` trong `Common.ashx?id=144` (được `EventShire.js:79` gắn vào `/battle/${p[0]}`) có truyền thẳng làm `battleid` vào `OPT.ashx?id=24` được hay phải lấy thêm từ `Common.ashx?id=40` / `Common.ashx?id=4`.
2. Cần kiểm chứng xem `OPT.ashx?id=182` có phụ thuộc cặp cookie `cid`/`tid` (như `OPT.ashx?id=186` trong ADR-0055) khi báo danh tướng từ nhiều Thành/Trại hay chỉ cần `HeroID`.
3. Cần kiểm chứng trạng thái tướng (thể lực, binh lực, sĩ khí, thương tích) sau khi trận Quận thành kết thúc để quyết định có cần bước tự hồi quân/luyện sĩ khí trước mỗi kỳ báo danh hay không.

---

## 4. Cơ Chế Chi Tiết: Thủ Huyện Thành (`县城` — Bản Đồ Thế Giới)

### 4.1. Liệt kê & nhận diện Huyện thành của liên minh

1. **`GET /Interfaces/Alliance_npc_cities.aspx`**:
   - Trả HTML liệt kê toàn bộ Huyện thành liên minh đang chiếm (live S57: **164 dòng**).
   - Mỗi dòng gồm: STT, Châu (`<td class="yellow11">`), `mid` (trong `Dipan.SanGuo.Map.GoToMap(<mid>)`), cấp Huyện nha (`等级N`), cấp Tường thành (`等级M`).
   - **Quan trọng:** Trang này **không có cột cảnh báo bị tấn công** hay trạng thái chiến sự (đã quét toàn bộ 164 dòng trên S57).
2. **Ánh xạ `mid → nid` (ID Huyện thành)**:
   - Gọi `GET /api/map/query?userId=<uid>&mid=<mid>`, đọc mảng `npc` với phần tử có `level == 2` (`[nid, "县城", 2, ally_id, ally_name, ...]`, tương ứng `infos` có `tile_type == 62` — `Dipan.SanGuo.Map.js:57, 721, 1039-1050`).
   - Live S57 xác nhận:
     - `mid=97490` → `nid=34`, `[-329, 582]`, `ally_id=1` (`"盖世英雄"`).
     - `mid=1025932` → `nid=496` (Kinh Châu, Huyện nha cấp 33, Tường cấp 1), `(-178, -125)`.
     - `mid=64589` → Quận thành `nid=27` (`"武威"`, `level=3`), `(-405, 607)`.
3. **`POST /GateWay/Map.ashx?id=3`** (`nid=<nid>`):
   - Live S57 (`nid=496`):
     ```json
     {"ret": 0, "name": "县城", "id": 496, "x_pos": -178, "y_pos": -125, "level": 2, "open": 0, "ally_id": 1, "ally_name": "盖世英雄", "map_rob": [0, 0, -1], "occupy_mode": [0], "tents": []}
     ```
   - `map_rob[0]==1` cho biết đang mở sự kiện Cướp địa đồ; `occupy_mode[0]==1` cho biết đang mở khung giờ **Công chiếm huyện thành** (`NpcCity.js:104-105`).

### 4.2. Công trình nội thành & thành phòng Huyện thành

- **`POST /GateWay/City.ashx?id=5`** (`tid=<nid>`):
  - Live S57 (`nid=496`): `[[0,23,"城墙",1,0,0], [1,22,"县衙",33,0,0], [2,24,"县长城",33,0,0], [3,32,"烽火台",1,0,0], [4,33,"军械铺",21,0,0]]`.
  - **Cảnh báo S57/S58+:** `GET /api/building/list?userId=<uid>&cityTentId=<nid>` trả dữ liệu cho `nid=34` nhưng trả `null` cho `nid=496`, trong khi `City.ashx?id=5` chạy ổn định cho cả hai. Vì vậy nên ưu tiên `City.ashx?id=5` khi đọc công trình Huyện thành.
- **`GET /api/defend/info?userId=<uid>&cityTentId=<nid>`** (ánh xạ từ `Common.ashx?id=17` tại `adapter.js:304`):
  - Live S57 (`nid=496`): `{"ret":0,"data":{"m_lwall_level":1,"m_lcurrent":0,"m_lmax":250,"m_ltrap":0,"m_larrow_tower":0,"m_lroll_wood":0,"m_lfall_stone":0,"m_lanti_horse":0}}`.
  - Lưu ý: `GET /api/troops/info` (cũng như `Common.ashx?id=39/40` và `City.ashx?id=6/20`) trả lỗi `ret=5` (`非法营寨编号`) hoặc `ret=4` với NPC city.
- **Chế tạo thành phòng Tường thành huyện (`gid=23`)** (`Build/npcwall.js:97, 158`):
  - Đọc hàng đợi & chi phí: `POST /GateWay/Build.ashx?id=2` (`pid=-1&gid=23&tab=2&tid=<nid>`). Live S57 (`nid=34`) trả đủ 5 mục: `901` (Hãm tĩnh), `902` (Cự mã), `903` (Cổn mộc), `904` (Tiễn tháp), `905` (Lôi thạch).
  - Chế tạo: `POST /GateWay/OPT.ashx?id=38` (`pos=-1&gid=<901..905>&count=<n>&lFaster=1&tid=<nid>`).

### 4.3. Giám sát quân tình Huyện thành (Phong Hỏa Đài `gid=32`)

- **`POST /GateWay/Common.ashx?id=18`** (`nid=<nid>` — `Build/npcwar.js:149`):
  - Live S57 trả `{"ret": 0, "battle_id": 0, "next_bout_left": 0, "list": []}` cho cả `nid=34`, `nid=496`, và Quận thành `nid=27`.
  - Theo `Build/npcwar.js:11-41`, khi có chiến sự:
    - `battle_id > 0` và `next_bout_left > 0`: có trận đánh đang diễn ra tại `/battle/${battle_id}`.
    - `list`: danh sách đạo quân đang tiến tới huyện thành, cấu trúc `[move_type, attacker_uid, attacker_name, src_id, src_name, src_x, src_y, remain_sec]`.
- **Hạn chế thực nghiệm quan trọng trên S57/S58+:**
  1. **Không xem được danh sách quân đồng minh đồn trú trong Huyện thành**: Tab `集结` trong `Build/npcwar.js:112` gọi `Build.ashx?id=2` (`pid=-1&gid=32&tab=2&tid=<nid>`) đều trả `{"ret": 1}` trên S57 (kể cả khi `nid=496` có Phong Hỏa Đài cấp 1 và đã đặt cookie `nid=496`, có hay không truyền `ttid`/`optQueues`). Tương tự `Common.ashx?id=39/40` và `/api/troops/info` đều trả `ret=5` (`非法营寨编号`). Người chơi chỉ đọc được **quân của chính mình** đang đồn trú ngoài thành qua `Common.ashx?id=42` (`tid=<origin_base_id>` → `inothers[]`).
  2. **Không có API gom quân tình cho toàn bộ Huyện thành** (khác với `Common.ashx?id=41` cho căn cứ cá nhân). Với liên minh nắm 164 huyện thành, tuyệt đối **không được poll mù 164 request/chu kỳ**; bắt buộc thiết kế theo **Watchlist Huyện thành trọng điểm**.

### 4.4. Chi viện (`增援`), Đồn trú, Hủy hành quân & Triệu hồi

| Hành động | Endpoint & Tham số | Ghi chú / Xác minh |
| :--- | :--- | :--- |
| **Xem trước chi viện** (read-only) | `POST /GateWay/Common.ashx?id=49` (`lType=2`, `lDestX`, `lDestY`, `lGeneralID1..3`, `lBout=-1`, `lTarget1GID..3=0`, `lPlusFuncID=0`, `lPlusDestX=-1000`, `lPlusDextY=-1000`, `tid=<origin_base_id>`) | **Đã xác minh live S57**: trả `ret=0` cho cả Huyện `nid=496` (`duration=2235s`, `money-fee=6418`) và Quận `nid=27` (`duration=3264s`, `money-fee=9735`). |
| **Gửi quân chi viện** | `POST /GateWay/OPT.ashx?id=53` (`lDestID=<dest_mid>`, `lType=2`, `lGeneralID1..3`, `lBout=-1`, `lTarget1GID..3=0`, `lPlusFuncID=0`, `lPlusDestID=0`, `tid=<origin_base_id>`) | `Build/barracks.js:966-988`. Tối đa 3 tướng/đợt; tối thiểu **10.000 binh/đạo** (`ret=331`). *Non-idempotent.* |
| **Hủy hành quân đang đi** | `POST /GateWay/OPT.ashx?id=14` (`tid=<origin_base_id>&lMoveID=<move_id>`) | `Build/barracks_ot.js:484-487`. |
| **Xem quân của mình đồn trú ngoài thành** | `POST /GateWay/Common.ashx?id=42` (`tid=<origin_base_id>`) | `Build/barracks_ot.js:616-620`. Live S57 trả `{"ret":0,"inothers":[]}`. |
| **Triệu hồi tướng đồn trú về thành mẹ** | `POST /GateWay/OPT.ashx?id=40` (`lGeneralID=<gid>&lOwnerCityTentID=<origin_base_id>`) | `Build/barracks_ot.js:510-514`. |
| **Bật/tắt tham chiến khi đang đồn trú** | `POST /GateWay/OPT.ashx?id=101` (`BattleID=<bid>&General=<gid>&Act=<1\|0>`) | `Build/barracks_ot.js:642-662`. `Act=1` tái tham chiến, `Act=0` rút khỏi chiến trường. |

### 4.5. Khung giờ sự kiện Huyện thành (`Config.Time_type`, giờ server UTC+8)

Nguồn: `Dipan.SanGuo.Config.js` (L1224–1229) và `Global.js` (L1099–1106).

| Sự kiện | Giờ server (UTC+8) | Giờ Việt Nam (UTC+7) | Ghi chú |
| :--- | :---: | :---: | :--- |
| Cướp địa đồ (`县城抢地图`) | `13:00–14:00` | `12:00–13:00` | Mở `map_rob[0]==1` |
| Cướp lương đạo (`县城抢劫粮道`) | `15:00–18:00` | `14:00–17:00` | Chặn/cướp đoàn lương |
| **Công chiếm huyện thành (`攻占县城`)** | **`20:00–22:00`** | **`19:00–21:00`** | Mở `occupy_mode[0]==1`; ngoài khung giờ này `lType=1` trả `ret=239` (đã xác minh live S57) |
| Cướp địa đồ (`县城抢地图`) | `21:00–22:00` | `20:00–21:00` | Mở `map_rob[0]==1` |

### 4.6. Bảng mã lỗi liên quan (`Global.js:2861-3126`)

| `ret` | Thông báo gốc | Ý nghĩa |
| :---: | :--- | :--- |
| `73` / `110` | Captcha | Máy chủ yêu cầu xác thực Captcha (tạm dừng & cảnh báo) |
| `204` | `无法增援` | Không thể chi viện mục tiêu này |
| `211` | `报名尚未开始` | Chưa đến giờ báo danh Quận thành |
| `214` | `该武将体力不足` | Võ tướng không đủ thể lực |
| `215` | `没有带兵，无法出征` | Võ tướng không mang binh |
| `218` | `您加入联盟的时间没有满足规则要求` | Thời gian gia nhập liên minh chưa đủ điều kiện |
| `219` | `个人派遣队伍总数已达到最大限制` | Vượt trần số đội cá nhân được phép báo danh |
| `220` | `联盟派遣队伍总数已达到最大限制` | Vượt trần số đội liên minh (`rule[4]=30`) |
| `236` | `当前没有相关活动` | Hiện không có sự kiện Quận thành đang mở |
| `239` | `目标尚未开放` | Mục tiêu chưa mở (ví dụ tấn công huyện ngoài giờ `20:00–22:00`) |
| `246` | `免战期间不能出兵` | Đang trong trạng thái miễn chiến |
| `251` | `报名截止` | Đã hết hạn báo danh Quận thành |
| `253` | `报名人数已满` | Danh sách báo danh đã đầy |
| `284` | `城主已经设置部队动作，无法更改` | Thành chủ đã thiết lập hành động cho quân |
| `318` | `您的权限不足` | Không đủ quyền quan chức liên minh (`level & 16 == 0`) |
| `319` | `已占领的县城数量不足，无法占领更多的郡城` | Thiếu số Huyện thành tối thiểu để chiếm thêm Quận thành |
| `331` | `增援军队少于10000` | Quân số chi viện dưới ngưỡng tối thiểu 10.000 binh |
| `332` | `兵力不足，无法出征` | Không đủ binh lực xuất chinh |
| `198599` | Hết hạn phiên | Cần đăng nhập lại |

---

## 5. Đánh Giá Khoảng Trống Trong `auto-linhvuong-tq` Hiện Tại

### 5.1. Hạ tầng sẵn có có thể tái sử dụng ngay

- **`BattleEngine` ([battle.py](file:///d:/Game/linhvuong/auto-linhvuong-tq/linhvuong/battle.py))**: Đã phân biệt phe phòng thủ (`position > 10`) và đã có `controllable_troops(current_user_id)` (L283–290) để trong trận liên minh nhiều người chơi chỉ điều khiển tướng của tài khoản hiện tại.
- **`ArmyProvisioner` ([troops.py](file:///d:/Game/linhvuong/auto-linhvuong-tq/linhvuong/troops.py)) & `MoraleTrainer` ([morale.py](file:///d:/Game/linhvuong/auto-linhvuong-tq/linhvuong/tasks/morale.py))**: Tái sử dụng để trị thương, biên chế và luyện sĩ khí trước giờ báo danh/chi viện.
- **`NotificationConfig` ([notifications.py](file:///d:/Game/linhvuong/auto-linhvuong-tq/linhvuong/notifications.py))**: Cảnh báo đa kênh (Desktop Toast, Web Toast/Audio, Telegram Bot) kèm chống lặp RAM.
- **`call_read_fn` / `call_read_api` ([gateway.py](file:///d:/Game/linhvuong/auto-linhvuong-tq/linhvuong/gateway.py#L31-L90))**: Mẫu đọc fail-safe chuẩn ADR-0054.
- **`WorkspaceManager` ([runtime.py](file:///d:/Game/linhvuong/auto-linhvuong-tq/linhvuong/runtime.py#L4546-L4984))**: Hạ tầng sẵn sàng để chia sẻ cache read-only và điều phối nhiều tài khoản trong cùng liên minh.

### 5.2. Lỗ hổng & điểm cần vá bắt buộc trước khi triển khai

1. **Nhận diện sai phe khi tướng còn ở hàng chờ `defend_wait`**: Trong `BattleState.from_json` ([battle.py:314-326](file:///d:/Game/linhvuong/auto-linhvuong-tq/linhvuong/battle.py#L314-L326)), nếu `my_defend == 0 and my_attack == 0` (tướng vẫn đang chờ vào sân), cờ `is_attacker` mặc định là `True`. Cần bổ sung tham số `expected_side: Optional[str]` (`"defender"` / `"attacker"`) hoặc xác minh qua `Common.ashx?id=4` (`atside == 2`).
2. **Độ dài hiệp `90s` & an toàn điều khiển phe ta**: Cần đảm bảo `BattleEngine.track_battle` tôn trọng thời gian hiệp thực tế (`rule[6] = 90s` trong Quận thành), đồng thời sửa `battle_defend_all` ([runtime.py:2447](file:///d:/Game/linhvuong/auto-linhvuong-tq/linhvuong/runtime.py#L2447)) dùng `controllable_troops()` thay vì `our_troops` để không gửi lệnh đè lên tướng đồng minh.
3. **Thiếu trạng thái hành quân chi viện / trú đóng**: `WORLD_ACTIVE_STATUSES` ([base.py:20](file:///d:/Game/linhvuong/auto-linhvuong-tq/linhvuong/tasks/base.py#L20)) mới chỉ chứa `{16, 26}`, chưa gồm `17` (*Tăng viện*) và `29` (*Trú đóng*) đã định nghĩa trong [roster.py:37-57](file:///d:/Game/linhvuong/auto-linhvuong-tq/linhvuong/roster.py#L37-L57). Thiếu hai trạng thái này sẽ khiến tác vụ PvE nhầm tướng đang đi chi viện/trú đóng là rảnh.
4. **Chưa có adapter API Quận/Huyện liên minh**: Chưa có wrapper cho `Common.ashx?id=144/145/146/60/18/42/49`, `OPT.ashx?id=182/183/184/14/40/101`, `OPT.ashx?id=53 (lType=2)` và parser `/Interfaces/Alliance_npc_cities.aspx`.
5. **Chưa lập chỉ mục `npc` trên bản đồ**: `WorldMapIndex` ([world_map_index.py:70-83](file:///d:/Game/linhvuong/auto-linhvuong-tq/linhvuong/world_map_index.py#L70-L83)) chưa parse trường `data.get("npc")` từ `/api/map/query`.
6. **Bảo vệ non-idempotent ([gateway.py:15-22](file:///d:/Game/linhvuong/auto-linhvuong-tq/linhvuong/gateway.py#L15-L22))**: Các lệnh ghi mới (`OPT.ashx?id=53` khi `lType=2`, `OPT.ashx?id=182`, `OPT.ashx?id=183`, `OPT.ashx?id=184`) bắt buộc chạy với `retry_on_error=False` hoặc đăng ký vào `NON_IDEMPOTENT_APIS` để tránh gửi trùng khi mạng chập chờn.

---

## 6. Phương Án Thiết Kế Đề Xuất

### 6.1. Nguyên tắc thiết kế

1. **Tách rõ 2 phân hệ nghiệp vụ**: `ShireDefense` (hướng sự kiện, theo máy trạng thái `Common.ashx?id=144`) và `CountyDefense` (hướng Watchlist, theo `Common.ashx?id=18` + `OPT.ashx?id=53 lType=2`). Không gộp gượng gạo vào một mô hình duy nhất.
2. **An toàn mặc định (Safe-by-default)**: Mọi thao tác tốn tài nguyên quý hoặc ảnh hưởng cả liên minh (`OPT.ashx?id=184` đấu giá Hổ Phù, `OPT.ashx?id=183` chọn quân quan chức, `OPT.ashx?id=53 lType=2` tự động chi viện) đều **tắt mặc định (opt-in)** và có giới hạn cứng (số tướng, ngưỡng binh, hạn mức chi phí/thời gian hành quân).
3. **Cảnh báo thụ động trước, tự động hóa sau**: Kế thừa triết lý của ADR-0050 — triển khai tầng giám sát read-only & cảnh báo đa kênh ổn định trước khi bật các bước tự gửi quân.
4. **Bảo vệ tải máy chủ & tránh Captcha**: Không quét mù 164 huyện thành liên tục; giới hạn Watchlist (đề xuất ≤ 10–15 huyện trọng điểm), tăng tần suất quét chỉ trong khung giờ `攻占县城` (`19:00–21:00` VN), và chia sẻ cache read-only theo `(server_id, ally_id)` trong `WorkspaceManager`.

### 6.2. Kiến trúc module đề xuất

```text
linhvuong/
├── alliance_cities.py          # Adapter API & domain models dùng chung (Quận + Huyện)
└── tasks/
    ├── shire_defense.py        # Dedicated daemon thread thủ Quận thành (EventShire)
    └── county_defense.py       # Monitor Watchlist + chi viện/triệu hồi Huyện thành
```

#### A. `linhvuong/alliance_cities.py`
- **Data classes**: `ShireEventState`, `ShireEntry`, `ShireTroopEntry`, `CountyCitySummary`, `CountyAlarmState`, `CountyMarch`, `ReinforcePreview`.
- **Hàm đọc fail-safe (`call_read_fn` / `call_read_api`)**:
  - `fetch_shire_event()` (`Common.ashx?id=144`)
  - `fetch_occupied_shires()` (`Common.ashx?id=145`)
  - `fetch_shire_enrolled_troops(npccity_id, tag=1|2)` (`Common.ashx?id=146`)
  - `fetch_shire_eligible_generals(base_id)` (`Common.ashx?id=60`)
  - `fetch_alliance_county_cities()` (parse `/Interfaces/Alliance_npc_cities.aspx` + cache ánh xạ `mid → nid` qua `/api/map/query`)
  - `fetch_county_alarm(nid)` (`Common.ashx?id=18`)
  - `fetch_county_defend_info(nid)` (`/api/defend/info`)
  - `fetch_stationed_out_troops(base_id)` (`Common.ashx?id=42`)
  - `preview_reinforce(...)` (`Common.ashx?id=49`, `lType=2`)
- **Hàm ghi non-idempotent**:
  - `enroll_shire_general(npccity_id, hero_id)` (`OPT.ashx?id=182`)
  - `set_shire_troop_status(seqno, status)` (`OPT.ashx?id=183`)
  - `dispatch_reinforce(...)` (`OPT.ashx?id=53`, `lType=2`, kiểm tra trước ≥10.000 binh/đạo)
  - `cancel_march(base_id, move_id)` (`OPT.ashx?id=14`)
  - `recall_general(general_id, base_id)` (`OPT.ashx?id=40`)
  - `set_battle_defend_act(battle_id, general_id, act)` (`OPT.ashx?id=101`)
- **Bộ đệm chia sẻ đa tài khoản**: Cache TTL cho `Common.ashx?id=144` và `Common.ashx?id=18` theo khóa `(server_id, ally_id)`.

#### B. `linhvuong/tasks/shire_defense.py`
Vận hành bằng **Dedicated Daemon Thread** (tương tự `army_upgrade` / `battle_tracker`) vì thời gian ngủ phụ thuộc động vào `left` của từng giai đoạn:
- **`stage=0` / `stage=1`**: Ngủ dài (10–15 phút hoặc tự đánh thức tại `left + 5s`). Nếu có quận liên minh bị nhắm tới (`type in (2, 3)` và `p[2] == ally_id`), phát **Thông Báo Đa Kênh** báo trước.
- **`stage=2` (Báo danh & Phái binh)**:
  1. Lọc danh sách quận cần **THỦ** (tùy chọn mở rộng cả **CÔNG** nếu bật `join_attack_events`).
  2. Tùy chọn khóa/tạm dừng Bình Man, Thảo Phạt, Gọi Man trước khi bước vào `stage=2` để tướng không bị bận `status!=0`.
  3. Tùy chọn gọi `ArmyProvisioner` + `MoraleTrainer` chuẩn bị đủ quân số và sĩ khí.
  4. Tự động báo danh (`auto_enroll`): kiểm tra `Common.ashx?id=146 (tag=1)` để trừ số tướng đã đăng ký, chọn từ `Common.ashx?id=60` theo danh sách ưu tiên (hoặc top N quân số/sĩ khí cao nhất, không vượt `min(user_max, rule[3])`), gọi `OPT.ashx?id=182` kèm giãn cách vi mô.
  5. Hỗ trợ Quan chức chọn quân (`officer_auto_select`, opt-in, chỉ khi `(level & 16) > 0`): đọc `tag=2`, chấm điểm minh bạch (quân số + sĩ khí + cấp độ + danh sách ưu tiên thành viên), chọn tối đa `rule[4]=30` đội qua `OPT.ashx?id=183`, đẩy bản tóm tắt lên Telegram để kiểm tra lại.
- **`stage=4`**: Ngủ chính xác đến mốc khai chiến (`left`), gửi thông báo nhắc trước 5 phút.
- **`stage=3`**: Gắn `BattleEngine` vào `/battle/${battle_id}` với chế độ phòng thủ liên minh (`expected_side="defender"`, `controllable_troops`, tôn trọng hiệp `90s`); phát cảnh báo khẩn nếu phát hiện **Siêu BOSS** ở `type=3`.

#### C. `linhvuong/tasks/county_defense.py`
Chia làm 2 tầng rõ ràng:
- **Tầng 1 — `CountyDefenseMonitor` (Read-Only)**:
  - Quản lý Watchlist Huyện thành (chọn từ `/Interfaces/Alliance_npc_cities.aspx`, lọc theo Châu / cấp Huyện nha / khoảng cách tới căn cứ).
  - Chu kỳ quét thích ứng: 5–10 phút ngoài khung giờ `攻占县城`, tăng lên 30–60 giây trong khung giờ `19:00–21:00` VN (hoặc khi `occupy_mode[0]==1`), hẹn đánh thức sớm ≤ 5 phút giống ADR-0050.
  - Chống lặp thông báo theo chữ ký nguồn + cửa sổ thời gian khi phát hiện `move_type == 1` hoặc `battle_id > 0`.
- **Tầng 2 — Chi viện & Tác chiến (1-click hoặc tự động opt-in)**:
  - Trước khi gửi chi viện, bắt buộc gọi `Common.ashx?id=49 (lType=2)` kiểm tra: (a) `duration` kịp tới trước lúc địch chạm thành / hết trận, (b) từng tướng đủ **≥10.000 binh** (`ret=331`) và đạt ngưỡng sĩ khí, (c) `money-fee` nằm trong ngân sách.
  - Gửi quân theo đợt 3 tướng qua `OPT.ashx?id=53 (lType=2)`.
  - Gắn `BattleEngine` khi `battle_id > 0` (`expected_side="defender"`, `controllable_troops`).
  - Tự động triệu hồi (`auto_recall`): khi `Common.ashx?id=18` sạch chiến sự và sạch quân địch sau `recall_grace_minutes` (mặc định 5–10 phút), kiểm tra `Common.ashx?id=42` và gọi `OPT.ashx?id=40` rút quân về thành mẹ tránh cạn lương huyện thành.
  - Tiện ích bổ trợ (tùy chọn): xem & chế tạo thành phòng Huyện thành (`901–905`) qua `/api/defend/info` + `OPT.ashx?id=38`.

### 6.3. Lược đồ Hồ Sơ Cấu Hình v2 (`linhvuong/profile.py`)

Tuân thủ ADR-0061 (canonical v2, không alias cũ) và đồng bộ ID căn cứ trong `Profile.sync_with_bases()` (ADR-0040):

- **`AllianceDefenseProfile`**:
  - `shire: ShireDefenseConfig` — `enabled`, `alert_only`, `join_attack_events`, `auto_enroll`, `officer_auto_select`, `auto_battle`, `selected_base_ids`, `general_ids`, `max_generals_per_shire`, `min_troops`, `min_morale`, `auto_provision`, `pause_pve_before_minutes`, `officer_selection_policy`.
  - `county: CountyDefenseConfig` — `enabled`, `alert_only`, `watchlist_nids`, `poll_interval_normal_sec`, `poll_interval_window_sec`, `auto_reinforce`, `auto_battle`, `auto_recall`, `recall_grace_minutes`, `source_base_id`, `general_ids`, `min_troops` (mặc định `>= 10000`), `min_morale`, `max_travel_minutes`, `only_if_arrives_in_time`.
- Đăng ký vào `RESUMABLE_TASKS` ([accounts.py](file:///d:/Game/linhvuong/auto-linhvuong-tq/linhvuong/accounts.py#L21-L34)), `AUTO_START_TASK_LABELS` & `LOG_CHANNELS` (`"alliance_defense"`, [runtime.py](file:///d:/Game/linhvuong/auto-linhvuong-tq/linhvuong/runtime.py#L199-L234)), `resume_tasks()`, `get_status_snapshot()`, và `stop_all_tasks()`.

### 6.4. Giao diện người dùng (Đồng bộ Desktop Tkinter & Web Dashboard — ADR-0042)

Không tạo thêm tab chính mới gây rối thanh điều hướng; đặt thành panel **`🛡️ Thủ Thành Liên Minh`** gồm 2 tab con:
- **`🏰 Quận Thành`**: Hiển thị `type`, `stage`, đồng hồ `left`, danh sách quận trong kỳ (đánh dấu nổi bật quận liên minh phải THỦ), trạng thái tướng đã báo danh (`tag=1`), nút `Báo danh ngay` / bật `Tự động`, và khu vực `Chọn quân (Quan chức)` chỉ hiển thị khi `(level & 16) > 0`.
- **`🏯 Huyện Thành`**: Bảng nạp danh sách từ `/Interfaces/Alliance_npc_cities.aspx` (lọc theo Châu, cấp Huyện nha/Tường, cự ly tới căn cứ), quản lý Watchlist, hiển thị quân tình live (`Common.ashx?id=18`) + cấp tường/thành phòng (`/api/defend/info`), nút `Chi viện nhanh` / `Triệu hồi` / bật `Giám sát & Tự động`.

### 6.5. Lộ trình triển khai theo Phase

| Phase | Phạm vi | Rủi ro & Giá trị |
| :--- | :--- | :--- |
| **Phase 1 (MVP)** | 1) Vá `BattleState.from_json` (`expected_side`), `battle_defend_all` (`controllable_troops`), `WORLD_ACTIVE_STATUSES` (`17, 29`), non-idempotent guards.<br>2) Xây dựng `linhvuong/alliance_cities.py` + parser `Alliance_npc_cities.aspx` + cache chia sẻ `(server_id, ally_id)`.<br>3) Giám sát & cảnh báo đa kênh read-only cho Quận thành (`id=144`) và Watchlist Huyện thành (`id=18`) + UI Web/Desktop. | **Rủi ro thấp, giá trị tức thì** — nắm bắt kịp thời mọi đợt công quận/huyện. |
| **Phase 2 (Thủ Quận Thành)** | 1) Tự chuẩn bị quân + báo danh (`OPT.ashx?id=182`) ở `stage=2`, hỗ trợ tạm dừng PvE cho tướng đã chọn.<br>2) Tự gắn `BattleEngine` ở `stage=3` (hiệp 90s, cảnh báo Siêu BOSS `type=3`).<br>3) Hỗ trợ Quan chức chọn quân (`OPT.ashx?id=183`, opt-in) kèm tóm tắt Telegram. | **ROI cao nhất** — không phụ thuộc khoảng cách hay hành quân, dùng chung được cả nhiều thành viên. |
| **Phase 3 (Thủ Huyện Thành & Đa tài khoản)** | 1) Chi viện 1-click & tự động (`Common.ashx?id=49` + `OPT.ashx?id=53 lType=2`, kiểm tra kịp giờ & ≥10.000 binh).<br>2) Tự gắn `BattleEngine` khi `battle_id > 0` + tự triệu hồi (`OPT.ashx?id=40`) sau grace period.<br>3) Điều phối đa tài khoản qua `WorkspaceManager` (tránh dồn trùng slot `rule[4]=30` hoặc thừa quân cùng 1 huyện). | **Giá trị cao cho liên minh lớn**, cần kiểm thử thực chiến kỹ càng. |

---

## 7. Điểm Cần Xác Minh Live Bổ Sung & Câu Hỏi Chốt Trước Khi Viết ADR-0062

### 7.1. Cần xác minh live khi vào đúng khung giờ sự kiện
1. **`Common.ashx?id=144` ở `stage=2` & `stage=3`**: Xác nhận `p[0]` có dùng trực tiếp làm `battleid` cho `OPT.ashx?id=24` hay cần tra qua `Common.ashx?id=40` / `Common.ashx?id=4`, và kiểm tra hành vi cookie `tid`/`cid` của `OPT.ashx?id=182`.
2. **`Common.ashx?id=18` khi Huyện thành thực sự bị tấn công** (khung giờ `20:00–22:00` UTC+8 / `19:00–21:00` VN): Kiểm chứng chính xác kiểu dữ liệu từng phần tử mảng `list[]` và `next_bout_left`.

### 7.2. Các quyết định đã chốt (đã chuẩn hóa tại ADR-0062)

Thiết kế chi tiết đã được chốt tại [0062-alliance-shire-and-county-city-defense.md](../adr/0062-alliance-shire-and-county-city-defense.md) (`Status: proposed`) theo 3 quyết định của người dùng:

1. **Ưu tiên toàn diện**: Triển khai cả **Thủ Quận Thành**, **Thủ Huyện Thành**, và **hệ thống cảnh báo thời gian sớm** để chuẩn bị trước khi bắt đầu.
2. **Phạm vi Thành viên (Member-only)**: Chỉ tự động hóa ở mức thành viên (báo danh `OPT.ashx?id=182`, chi viện `OPT.ashx?id=53 lType=2`, triệu hồi `OPT.ashx?id=40`, điều khiển chiến trường `BattleEngine`); loại trừ hoàn toàn nghiệp vụ quan chức (`OPT.ashx?id=183/184`, `Common.ashx?id=146 tag=2`).
3. **Tự động tạm dừng & khôi phục PvE khi Thủ Quận Thành**: Tự động dừng **Bình Man / Thảo Phạt / Gọi Man** khi tài khoản nằm trong danh sách thủ quận và khôi phục nguyên trạng sau khi sự kiện kết thúc qua bản chụp `shire_suspended_pve` trong `runtime_state.json` (không chỉnh sửa `auto_profile_{user}_{server}.json`).
