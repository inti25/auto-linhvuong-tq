# Server 58+ API Reference & Captured Samples

Tài liệu kỹ thuật tham chiếu cho kiến trúc **Linh Vương Server 58+** (`http://sg58.dipan.com/`), được kiểm chứng trực tiếp bằng tài khoản test (`quilia`, `uid=95`, `cid=10129`, thành `"inca"` tại `(202, 94)`, `mid=738765`) và đối chiếu với `adapter.js` / `Optimization.js` / `Map.js` của máy chủ.

---

## 1. Kiến trúc & Quy tắc chung

1. **Tách đôi tầng API**:
   - **REST `/api/*`**: Các API đọc danh sách thành, công trình, tài nguyên, bản đồ, hàng đợi, võ tướng, quân giới, thông báo lịch sử và 2 API ghi chính (`POST /api/city/current`, `POST /api/building/update`, `POST /api/oasis/exploit`). Phần lớn phản hồi thành công gói dữ liệu trong `{"ret": 0, "data": { ... }}`.
   - **Optimization `/GateWay/Optimization.ashx?action=*`**: Phân trang trang bị (`equipment`), phân trang hàng đợi sản xuất (`production`), năng lực mở rộng (`capabilities`), và mở rương theo lô bất đồng bộ (`bulk-start`, `bulk-status`).
   - **Legacy-compatible `/GateWay/*.ashx?id=*`**: Một số nghiệp vụ chiến đấu, an dân, luyện sĩ khí, nghiên cứu, chế tạo, chiêu mộ, Niên Thú, thám bảo và mở rương đơn vẫn gọi trực tiếp qua `/GateWay/*.ashx` (`POST application/x-www-form-urlencoded`).
2. **Định danh tài khoản (`userId`) và Thành trì (`cityTentId` / `cityId`)**:
   - Sau khi đăng nhập qua `/login` (chuyển hướng về `/city.html`), server cấp cookie `uid` (ví dụ `uid=95`).
   - Hầu hết `/api/*` yêu cầu truyền query/body `userId=<uid>` và `cityTentId=<cid>` (hoặc `cityId=<cid>`).
3. **HTTP 400 kèm JSON nghiệp vụ**:
   - Server 58 có thể trả **HTTP `400`** cùng body JSON có cấu trúc thay vì HTTP `200`, ví dụ `{"ret": 8105, "errMsg": "..."}` hoặc `{"ret": 8599, "errMsg": "..."}`. Client phải parse JSON cả ở status `400`.
4. **Kênh Thế Giới cũ đã gỡ bỏ**:
   - `SGWebIM.swf` / XMLSocket (`scs:scp`) không còn tồn tại (`ChatEnabled=false`). Thông báo hệ thống đọc qua `GET /api/notify/history`.

---

## 2. Bảng ánh xạ Endpoint (S1–S57 cũ vs Server 58+)

| Chức năng | Legacy S1–S57 (đã hỏng `ret=1` trên S58) | Server 58+ Endpoint | Method |
| :--- | :--- | :--- | :--- |
| Danh sách Thành & Trại | `Common.ashx?id=29` / `City.ashx?id=7` | `/api/city/list?userId=<uid>` | `GET` |
| Chuyển thành hiện tại | `City.ashx?id=50` | `/api/city/current` (`cityTentId`) | `POST` |
| Thông tin Thành (sĩ khí, vàng) | `City.ashx?id=6` *(còn chạy nhưng ở root)* | `/api/city/info?userId=<uid>&cityId=<cid>` | `GET` |
| Tài nguyên khoáng sản & kho | `City.ashx?id=20` *(mất `money`, trả list)* | `/api/resource/info?userId=<uid>&cityTentId=<cid>` | `GET` |
| Danh sách công trình | `City.ashx?id=5` | `/api/building/list?userId=<uid>&cityTentId=<cid>` | `GET` |
| Nâng / Hạ cấp công trình | `OPT.ashx?id=65` | `/api/building/update` (`userId, cityTentId, posId, gid, type`) | `POST` |
| Hàng đợi xây dựng & DS kiến trúc | `Common.ashx?id=77` | `/api/city/pagebuilding?userId=<uid>&cityTentId=<cid>` | `GET` |
| Danh sách Văn quan / Võ tướng | `Common.ashx?id=32` | `/api/city/pageofficial?userId=<uid>&heroType=<1\|2>` | `GET` |
| Quân số & Sĩ khí tướng trong thành | `Common.ashx?id=76` | `/api/city/pagemytroopslist?userId=<uid>&cityTentId=<cid>` | `GET` |
| Tân binh & Kho quân giới | `Common.ashx?id=27` | `/api/city/pagearmament?userId=<uid>` | `GET` |
| Quét bản đồ thế giới | `Map.ashx?id=6` | `/api/map/query?userId=<uid>&mid=<mid>` | `GET` |
| Danh sách trang bị (đủ >50 món) | `Common.ashx?id=24` *(bị cắt ở 50 món)* | `/GateWay/Optimization.ashx?action=equipment` | `POST` |
| Mở rương hàng loạt | Lặp `Common.ashx?id=48` | `/GateWay/Optimization.ashx?action=bulk-start` + `bulk-status` | `POST` |
| Thông báo hệ thống / Niên Thú | `SGWebIM.swf` XMLSocket | `/api/notify/history` | `GET` |

---

## 3. Sample Request & Response (Captured Live trên Server 58)

### 3.1. Tài khoản, Thành trì & Công trình

#### `GET /api/user/info`
```json
{
  "ret": 0,
  "data": {
    "m_lhead_img": 1,
    "m_llevel": 1,
    "m_lcredit": 97,
    "m_lally_id": 0,
    "m_lbullion": 5999,
    "m_lticket": 7724,
    "m_lbattle_exp_infantry": 0,
    "m_lbattle_exp_cavalry": 0,
    "m_lbattle_exp_bowman": 0,
    "m_lfamous": 0,
    "m_lvip_level": 0,
    "m_lpeace_status": 0,
    "m_lbullion_bonus": 6100,
    "m_lrecommend_ticket": 0,
    "m_lCurrentUserTitle": 0,
    "m_szname": "inti",
    "m_szally_name": "",
    "m_szFlag": ""
  }
}
```

#### `GET /api/city/list?userId=95`
```json
{
  "ret": 0,
  "data": {
    "items": [
      {
        "m_ltype": 1,
        "m_lid": 10129,
        "m_lmap_id": 738765,
        "m_lx_pos": 202,
        "m_ly_pos": 94,
        "m_lowner_cityid": 0,
        "m_llevel": 1,
        "m_szname": "inca"
      }
    ]
  }
}
```
> Lưu ý: Nếu gọi trực tiếp `City.ashx?id=7`, server trả list theo thứ tự `[cid, type, name, mid, x, y, owner, level]` (`[[10129, 1, "inca", 738765, 202, 94, 0, 1]]`), bị đảo `[0]` và `[1]` so với code cũ; luôn ưu tiên `/api/city/list`.

#### `POST /api/city/current`
- Request form: `cityTentId=10129`
```json
{
  "ret": 0,
  "data": {
    "head": {
      "m_dwTcpFlag": 3435973633,
      "m_dwLen": 20,
      "m_dwMsgID": 18890,
      "m_dwMsgType": 192,
      "m_lRet": 0
    },
    "bodyLen": 0
  }
}
```

#### `GET /api/building/list?userId=95&cityTentId=10129`
```json
{
  "ret": 0,
  "data": {
    "m_lsize": 1,
    "m_lbg": 0,
    "m_larch_type": 0,
    "items": [
      {"m_lpos": 0, "m_lgid": 2, "m_llevel": 1, "m_lstatus": 0, "m_tleft": 0, "m_szname": "城墙"},
      {"m_lpos": 1, "m_lgid": 4, "m_llevel": 2, "m_lstatus": 0, "m_tleft": 0, "m_szname": "仓库"},
      {"m_lpos": 5, "m_lgid": 6, "m_llevel": 1, "m_lstatus": 0, "m_tleft": 0, "m_szname": "大学殿"},
      {"m_lpos": 8, "m_lgid": 1, "m_llevel": 4, "m_lstatus": 0, "m_tleft": 0, "m_szname": "官府"}
    ]
  }
}
```

#### `POST /api/building/update`
- Request form: `userId=95&cityTentId=10129&posId=9&gid=3&type=1` (`type=1` nâng cấp, `type=2` hạ cấp)
```json
{"ret": 0, "data": {"m_tduration": 12}}
```

#### `GET /api/city/pagebuilding?userId=95&cityTentId=10129`
- Đang thi công:
```json
{
  "ret": 0,
  "data": {
    "ret": 0,
    "plus_finish": 3019848,
    "list": [[10129, "inca", 738765, 2792887, [[9, 3, 1, 1, 11]], []]]
  }
}
```
> **Cảnh báo schema**: `list[i][2]` (`738765`) là **`map_id`**, không phải thời gian speedup! Chỉ đọc `data.plus_finish` ở root (`3019848` giây sau khi kích hoạt DS kiến trúc: `3624615`).

---

### 3.2. Thành nội, Tài nguyên & Hành chính

#### `GET /api/city/info` & `City.ashx?id=6`
- Trường chuẩn trên `/api/city/info` (`adapter.js` case 6): `m_lmorale_current`, `m_lmorale_complaint`, `m_lmoney_balance`, `m_lsize`, `m_szname`.
- `POST /GateWay/City.ashx?id=6` (`tid=10129`) trả ở root (không có `data`):
```json
{
  "ret": 0,
  "name": "inca",
  "size": 1,
  "morale": [90, 0, 0],
  "tax": 10,
  "money": [3456186, 315, 300, 0, 0, 0],
  "population": [120, 264, 0, 0, 120, 0, 1, 0, 120, 100, 100, 0, 0]
}
```

#### `GET /api/resource/info` & `City.ashx?id=20`
- `/api/resource/info` (`adapter.js` case 20): `m_lfood_balance`, `m_lwood_balance`, `m_lstone_balance`, `m_liron_balance`, `m_lmax_storage`.
- `POST /GateWay/City.ashx?id=20` (`tid=10129`) trả ở root và không có `money`:
```json
{
  "ret": 0,
  "food": [4150, 10, 30],
  "wood": [2452, 40],
  "stone": [3353, 40],
  "iron": [4259, 40],
  "max_storage": 19400
}
```

#### `GET /api/city/pagefinance?userId=95&cityId=10129`
```json
{"ret": 0, "data": {"ret": 0, "city": [[10129, "inca", 3455055, 176, 10, 50, 0, 125, 0, 5, 0]]}}
```

#### `GET /api/city/manager?userId=95&cityId=10129`
```json
{
  "ret": 0,
  "data": {
    "ret": 0,
    "city": ["inca", 10129, 202, 94, 1],
    "morale": [90, 0, 0, 10],
    "manager": [0, "", 0, 0, 0],
    "military": [0, "", 0, 0, 0],
    "others": [0, 1],
    "resource_plus": [[0, 0, 0, 0], [0, 0, 0, 0]],
    "population": [120, 270, 0, 0, 50, 70, 0, 1],
    "market": [[120, 120], [480, 480], [480, 480], [480, 480]],
    "supply_line": [[24998, 0, 0], [25304, 0, 0], [25343, 0, 0], [25347, 0, 0]]
  }
}
```

---

### 3.3. Võ tướng, Quân đội & Trang bị

#### `GET /api/city/pageofficial?userId=95&heroType=2`
- `heroType=1` (Văn quan), `heroType=2` (Võ tướng):
```json
{
  "ret": 0,
  "data": {
    "ret": 0,
    "list": [[10129, "inca", 202, 94, [[4880, "吴沛祖", "", 2, 0, 0, 1, 80, 110, 110, 11, 11, 13, 10, 0]]]]
  }
}
```
> Lưu ý khi chiêu mộ từ Tửu quán (`OPT.ashx?id=33`, `lGeneralID=21639`): ID trong tửu quán (`21639`) khác ID chính thức sau khi chiêu mộ (`4880`).

#### `GET /api/city/pagemytroopslist?userId=95&cityTentId=10129`
```json
{"ret": 0, "data": {"ret": 0, "list": [[10129, "inca", []]]}}
```

#### `GET /api/troops/info?userId=95&cityTentId=10129`
```json
{
  "ret": 0,
  "data": {
    "items": [
      {
        "m_lgeneral_id": 4880,
        "m_linfantry": 0,
        "m_lcavalry": 0,
        "m_lbowman": 0,
        "m_lmangonel": 0,
        "m_szgeneral_name": "吴沛祖"
      }
    ]
  }
}
```

#### `GET /api/city/pagearmament?userId=95`
```json
{
  "ret": 0,
  "data": {
    "ret": 0,
    "list": [
      [
        10129,
        "inca",
        50,
        [[519180, "破风弓"], [521659, "百胜长刀"]],
        [[447380, "雷霆战甲"], [14294, "龙飞战甲"]],
        []
      ]
    ]
  }
}
```

#### `POST /GateWay/Optimization.ashx?action=equipment`
- Request form (**`page` đánh số từ `0`**): `kind=1&type=<lType>&target=0&page=0&pageSize=50&revision1=0&revision2=0`
- Response (`type=0` tổng hợp hoặc `type=1..4` theo slot):
```json
{
  "ret": 0,
  "list": [[14645, 1, 1132, 100, 18, 5, 16, 0, 0, ""]],
  "page": 0,
  "pageSize": 50,
  "total": 25,
  "revision": [3539695417, 2935716831],
  "totalItems": 36,
  "p": [0, 0]
}
```
- Khi gọi `page=1` vượt quá số trang: `"list": []`. Khi không có trang bị ở `kind=2`: `{"ret": 21, "errMsg": "装备ID不存在"}`. Khi revision thay đổi giữa chừng: `ret=8102` (reset về `page=0, revision1=0, revision2=0`).

---

### 3.4. Bản đồ thế giới (`GET /api/map/query`)

- Request: `GET /api/map/query?userId=95&mid=738765`
- Response trích xuất từ Server 58:
```json
{
  "citys": [
    [10129, "inca", 1, 95, 0, 0, 1, ""],
    [10158, "6", 1, 32, 0, 0, 0, ""]
  ],
  "infos": [
    [738765, 71, 0, 111, 738765, 10129]
  ],
  "npc": [
    [382, "濮阳", 3, 0, "", 0]
  ],
  "npc_tent": [
    [1326, 1, 755817, 51]
  ]
}
```
> **Thay đổi quan trọng cho `scan.py`**:
> - `citys[i]` = `[city_id, name, size, user_id, face, style, flag, banner]`: chỉ số `[3]` là **`user_id`** (`95`), không phải `cmid`.
> - `size` (`citys[i][2]`): `1` (1×1), `2` (2×2), `3` (3×3), **`4` (4×4 Thiên Thành)**.
> - `cmid` nằm ở `infos[n][4]` (với `infos[n][1]` trong khoảng `71..74` và `infos[n][5] == city_id`).

---

### 3.5. Rương & Optimization Bulk Open

#### `POST /GateWay/Optimization.ashx?action=capabilities`
```json
{
  "ret": 0,
  "serverTime": 1798333865,
  "version": 1,
  "capabilities": 15,
  "queueLimit": 50,
  "equipmentPageSize": 50,
  "equipmentPageMax": 100,
  "queuePageSize": 50,
  "queuePageMax": 100,
  "bulkEnabled": true,
  "bulkDefault": 10,
  "bulkMax": 99,
  "bulkChunk": 10,
  "policyVersion": 31,
  "storageMode": "merged",
  "bulkAllowed": [1,2,3,4,5,6,7,8,10,11,12,13,15,16,17,21,23,24,25,26,28,35,36,37,44,72,73,75,76]
}
```

#### `POST /GateWay/Optimization.ashx?action=bulk-start` & `bulk-status`
- Request form `bulk-start`: `requestId=<timestamp-v8-UUID>&boxId=<id>&limit=<1..99>&cityId=<cid>`
  - Theo `Optimization.js?v=20261223-retire1`, `requestId` phải là UUID 36 ký tự nhúng Unix timestamp (giây, đồng bộ với `capabilities.serverTime`) ở `[:8]` + `[9:11]` và chữ số `'8'` ở vị trí index `14` (ví dụ `17983339-11a1-8eaf-956a-3a10356d4eba`). UUIDv4 thuần sẽ bị từ chối với `ret=8111`.
- Nếu UUID không hợp lệ hoặc thiếu tham số (HTTP 400):
```json
{"ret": 8105, "errMsg": "请求参数不一致或无效，请查询原任务。"}
```
- Nếu hết rương hoặc thiếu chìa khóa:
```json
{"ret": 8108, "errMsg": "没有可用宝箱或配套钥匙。"}
```
- Trạng thái bất đồng bộ (`bulk-status`, gửi `requestId=<UUID4>`):
  - `state == 0`: Đang chạy (poll lại sau `250ms..1500ms`).
  - `state == 1`: Hoàn thành đủ `completed == planned`.
  - `state == 2`: Đã dừng sớm, phần dư hoàn trả.
  - Ngoại lệ không thuộc `bulkAllowed`: Box `53` dùng `Common.ashx?id=48`, các lễ bao đặc biệt dùng `OPT.ashx?id=69` (`type=33`, nếu hết trả `{"ret": 90, "errMsg": "道具已经用完"}`).

#### `POST /GateWay/Common.ashx?id=48` (`lBoxID=53`)
```json
{"ret": 0, "bonus_type": 128, "bonus": [0, 0, 0, 0, 0, 0, "", 0, 0, "", 0, "", 0, "", 0, 0, 0, 209, 5, 0]}
```

---

### 3.6. Thông báo hệ thống & Sự kiện

#### `GET /api/notify/history`
```json
{
  "ret": 0,
  "items": [
    {
      "kind": "notice",
      "text": "恭喜玩家 张志文 通过游历探索获得：名将【陈泰】",
      "color": "",
      "size": 18,
      "link": null,
      "sourceId": 1776,
      "createdAt": 1794805570913,
      "id": "notice-1776",
      "cursor": 1776
    }
  ]
}
```

#### `GET /api/user/notify` & `GET /api/active/list`
```json
{"ret": 0, "data": {"m_tsystem_time": 1794805855, "m_lnewreport": 1, "m_lnewmsg": 0, "m_lwar": 0, "m_lchatid": 0, "m_lcitylist": 0}}
```
```json
{
  "ret": 0,
  "data": {
    "m_lunion_arena": 0,
    "m_lnpc2_step1_open": 1,
    "m_lnpc2_step2_open": 1,
    "m_lnpc2_step3_open": 0,
    "m_dwCount": 4,
    "items": [
      {"m_ltype": 1, "m_tstart": 45000, "m_tend": 50400},
      {"m_ltype": 2, "m_tstart": 43200, "m_tend": 54000}
    ]
  }
}
```

---

### 3.7. Các `/GateWay/*.ashx` còn hoạt động trực tiếp (đã test live trên S58)

| Endpoint | Tham số test | Sample Response |
| :--- | :--- | :--- |
| `Build.ashx?id=2` (Tửu quán) | `pid=28, gid=8, tab=1, ttid=10129, optQueues=0` | `{"ret":0,"list":[[21639,"吴沛祖",1,110,11,11,13,10,100], ...]}` |
| `Build.ashx?id=2` (Đại Học Điện) | `pid=5, gid=6, tab=1, ttid=10129, optQueues=0` | `{"ret":0,"current":[0,"",0,0,0],"list":[[1,"种植技巧",0,6,...]]}` |
| `Build.ashx?id=2` (Binh Khí Phủ) | `pid=10, gid=13, tab=1, ttid=10129, optQueues=0` | `{"ret":0,"current":[],"list":[[101,"透甲枪",0,15,...]]}` |
| `Build.ashx?id=2` (Điểm Tướng Đài) | `pid=18, gid=10, tab=1, ttid=10129, optQueues=0` | `{"ret":0,"incity":[[4880,"吴沛祖","",0,0,1,100,...]],"healing":[],"tents":[]}` |
| `Build.ashx?id=2` (Chợ / Tập Thị) | `pid=<pid>, gid=11\|64, tab=1, ttid=10129, optQueues=0` *(bắt buộc `gateway_city_context` + `POST /api/city/current` trước khi gọi — không chuyển sẽ trả `ret=8`, đã xác minh live trên `sg57`)* | `{"ret":0,"trader":30,"plus_left":0,"plus_left2":0,"come":[],"goto":[],"back":[]}` *(`trader`: số Thương Đội rảnh; `plus_left2 > 0`: x2 tải trọng từ `10.000` lên `20.000`/Thương Đội)* |
| `City.ashx?id=37` (Nghiên cứu) | `tid=10129` | `{"ret":0,"list":[[10129,"inca",738765,2792887,[],[],[],-1]],"tech":[0,0,0],"task":[0,"",0,0],"soul":[0,"","",0]}` |
| `Common.ashx?id=3` | `tid=10129` | `{"ret":0,"status":0,"current":[0,0,[]],"task":[[0,"踏征程",0,0,300,3]]}` |
| `Common.ashx?id=12` | `lGeneralID=4880, lCityID=10129` | `{"ret":0,"infantry_equip":[0,301,"鱼鳞甲",101,"透甲枪",...],"battle_array":1,...}` |
| `Common.ashx?id=13` | `lGeneralID=4880, lCityID=10129` | `{"ret":0,"type":2,"city_tent_id":10129,"hp_max":110,"equip_helm":[14645,"1132",1132,100,18,5,16,0],...}` |
| `Common.ashx?id=14` | `lGeneralID=4880, lCityID=10129` | `{"ret":0,"head_img":4006,"type":2,"job":0,"status":0,"level":1,"loyalty":80,...}` |
| `Common.ashx?id=15` | `lType=2, tid=10129` | `{"ret":0,"generals":[[4880,"吴沛祖","",0,2,0,1,80,110,110,11,11,13,0,4006]]}` |
| `Common.ashx?id=16` | `tid=10129` | `{"ret":0,"list":[[308,"雷霆战甲",4,447380],[208,"破风弓",2,519180],[108,"百胜长刀",1,521659],[351,"龙飞战甲",4,14294]]}` |
| `Common.ashx?id=38` (Sổ lệnh Chợ) | `stab=1\|2, type=1\|2\|3\|4, tid=10129` (`stab=1`: top 10 đơn bán rẻ nhất; `stab=2`: đơn đang treo bán của thành `tid`; `type`: `1=Thực, 2=Gỗ, 3=Đá, 4=Sắt`) | Trả boolean `false` khi trống; `stab=1`: `{"infos":[{"seqno":"80","seller":"10544","count":"32968","price":"500"},...]}`; `stab=2`: `{"infos":[{"seqno":"89","city":"11082","count":"5","price":"500","type":"4","time":"..."}]}` |
| `Common.ashx?id=40` | `tid=10129` | `{"ret":0,"come":[],"goto":[],"battle":[]}` *(trên S53 khi có quân quay về: `come` chứa mảng 14 phần tử với `row[0]=3`, `row[12]=remain_sec`)* |
| `Common.ashx?id=41` (Tổng hợp cảnh báo tấn công) | `lCityCampID=0` | `{"ret":0,"infos":[[21936,"Sylveon",[0,0],[0,0],[0,0],[0,0],[10,86],[0,0],[0,0]],...]}` *(9 cột/dòng; khớp đủ 7/7 căn cứ; `row[2]=[số_đợt_đánh, giây_sớm_nhất]`, `row[6]=[số_đoàn_quay_về, giây_sớm_nhất]`, `row[9]` chưa có trên S53 nên `is_fighting=false` — đã test live trên `sg53`)* |
| `Common.ashx?id=126` | `lStatID=1` | `{"ret":0,"list":[[2949,357,0,"宋宪"]]}` |
| `Common.ashx?id=140` | `lAction=0/1/2, lParam=0/2` | `action=1`: `{"ret":0,"left":86400,"bonus":"遇名士司马徽...</br>获得：破匣剪×1"}` / `action=2`: `{"ret":0,"left":0,"bonus":""}` |
| `Common.ashx?id=141` (Trạng thái Đào Tạo Tướng) | `lType=1\|2, tid=10129` (`1`: Tụ Hiền Lâu/Văn quan, `2`: Điểm Tướng Đài/Võ tướng; dùng `tid` chọn Thành cho `hero`) | `{"ret":0,"slots":2,"hero":[[6330,2050,"I_01"],...],"list":[[1,86398,6351,2050,"I_10"]]}` (`slots`/`list` dùng chung toàn tài khoản) |
| `Common.ashx?id=142` | `{}` | `{"ret":0,"curr":[0,0,0,0],"list":[]}` |
| `Common.ashx?id=149` (Trạng thái Quân Giới Khố) | `{}` | Rảnh: `{"ret":0,"p":[824,3340],"q":[0,0,0,0]}` / Đang nâng: `{"ret":0,"p":[824,3340],"q":[151,2,1,600]}` *(`p=[rate_per_1000, batch_per_10min]`, `q=[src_gid, src_amount, dst_amount, remain_sec]` — đã test live trên `sg53`)* |
| `OPT.ashx?id=4` | `lType=1, tid=10129` | `{"ret":0}` |
| `OPT.ashx?id=5` (Luyện Văn — Thái thú / Quân sư) | `lGeneralID, lType=0\|1\|2, lFollowGeneralID=0, lCityID` | `{"ret":0}` *(đã test live trên `sg53`: `lType=1` bổ nhiệm đè trực tiếp lên slot đang có người rảnh trả `{"ret":0}` không cần `lType=0` trước; `lType=0` bãi nhiệm trả `{"ret":0}`; `lType=2` và đổi người đang bận chưa kích hoạt live)* |
| `OPT.ashx?id=6` | `lGeneralID=4880, lSoldierType=1, lAmount=10, tid=10129` | `{"ret":42}` *(thiếu trang bị mặc định của tướng)* |
| `OPT.ashx?id=9` (Mua tài nguyên Chợ) | `tid, buyinprice, count, buyincount, seqno, seller, countprice` *(đơn giá)*, `type3` (`1..4`) | `{"ret":0}` thành công; `26` đơn đã hết/bị mua; `73` đơn hàng đang giao dịch (`RET_ORDER_BUSY`, không phải Captcha); `232` thành chưa có Chợ |
| `OPT.ashx?id=29` (Giá TB Chợ hôm qua) | `type=1\|2\|3\|4` | Số nguyên thô (`64` Thực, `480` Gỗ, `499` Đá, `521` Sắt, hoặc `-1` nếu chưa có) |
| `OPT.ashx?id=33` | `lGeneralID=21639, tid=10129` | `{"ret":0}` *(cấp ID mới `4880`)* |
| `OPT.ashx?id=38` / `89` | `pos=10, gid=101, count=1, tid=10129` | `{"ret":0}` |
| `OPT.ashx?id=41` | `lAmount=50, tid=10129` | `{"ret":0}` |
| `OPT.ashx?id=43` (Đổi tên tướng) | `lCityID=10129, lGeneralID=4880, szNewName=DT_01` | `{"ret":0}`; mã `15` nếu tên rỗng hoặc vượt giới hạn (`< 18`, ký tự không phải ASCII tính 2) |
| `OPT.ashx?id=44` / `12` / `180` | `techid=1, tid=10129` | `{"ret":0}` |
| `OPT.ashx?id=46` / `47` / `58` | `lGeneralID=4880, ...` | `{"ret":0}` |
| `OPT.ashx?id=49` (Treo bán Chợ) | `tid, type1` (`1..4`), `sellcount1` *(đản = 1.000)*, `sellprice1`, `countprice1` *(tổng giá = `sellcount1 * sellprice1`)* | `{"ret":0}` thành công; `74` giá ngoài biên độ; `232` thành chưa có Chợ; `249` đạt giới hạn số đơn treo bán tối đa |
| `OPT.ashx?id=52` (Vận chuyển Chợ — non-idempotent) | `dest, tid, gid, gamount, times=1, Food, Wood, Stone, Iron, Money` *(cần `gateway_city_context` + `POST /api/city/current` về Thành nguồn; Quân giới: `gid/gamount > 0`, tài nguyên = 0; Tài nguyên: `gid=0, gamount=0`, cấm `Money > 0` khi `dest < 0`)* | `{"ret":0}` thành công; `4` đích không hợp lệ/trùng nguồn; `32` kho không đủ tài nguyên; `52` hết Thương Đội rảnh; `232` thành chưa xây Chợ/Tập Thị |
| `OPT.ashx?id=59` (Kiểm tra/phân giải đích Chợ) | `tid, dest="", pos_x, pos_y, res_1..res_5` *(1=Gỗ, 2=Sắt, 3=Đá, 4=Thực, 5=Vàng)*, `gid=0, gamount=0, _float_float_hidden=1` *(cần `gateway_city_context` + `POST /api/city/current` về Thành nguồn)* | `{"ret":0,"dest":[tên_thành, dest_id, ..., chủ_thành, giây_hành_quân]}` *(đã xác minh live trên `sg57`: `['K4', 17227, 4751760, 189, 205, 1067, 'NguyenDao', 923, 1]`; `dest_id < 0` là Doanh trại)* |
| `OPT.ashx?id=68` (Hủy đơn bán Chợ) | `tid, seqno` | `{"ret":0}` |
| `OPT.ashx?id=56` (Lưu quân giới tướng) | `lGeneralID, lInfantryEID1..3, lCavalryEID1..3, lBowmanEID1..3, lMangonelEID` (cần đủ 10 ô; id `46` thực chất là Ban thưởng `lCityID, lGeneralID, lMoney`) | `{"ret":0}`; `42` thiếu quân giới khi tướng đã có lính, `71` thiếu quân giới chính ô 1 khi đã có lính, `20` sai căn cứ, `40` tướng bận. Ô 1: Bộ=Giáp(4), Kỵ=Ngựa(8), Cung=Cung(2); ô 2–3 nhận mọi loại trừ Xe(16). Chỉ ô 1 cần > 0 khi ô 2/3 > 0. |
| `OPT.ashx?id=57` (Trận hình & tỷ lệ) | `lGeneralID, lRatioAttack, lRatioPK, lRatioStra (tổng 100), lBattleArray, lWithdrawLoss, lWithdrawMorale` | `{"ret":0}` |
| `OPT.ashx?id=55` | `tid=10129` | `{"ret":0}` |
| `OPT.ashx?id=63` | `{}` | `{"ret":86}` *(đã nhận chuyên cần trong ngày)* |
| `OPT.ashx?id=67` (Cộng điểm tướng) | `lCityID=10129, lGeneralID=25702, lAttribType=1\|2\|3, lAdd=1` | `{"ret":0}` (cộng được cả khi tướng đang bận `status!=0`); `ret=1` tham số sai (`lAdd<=0` hoặc `lAttribType` ngoài `1..3`), `ret=20` sai căn cứ/ID, `ret=38` (`没有可分配技能点`) hết điểm hoặc `lAdd > skill_point`, `ret=77` (`人物属性点分配过于悬殊`) vượt tổng 2 thuộc tính gốc còn lại |
| `OPT.ashx?id=69` (`type=1,2,3,33`) | `type=1`/`2`/`3` (`param1=slot, param2=city_id, paytype=1\|2`) | `type=1`: giảm 50% thời gian xây dựng (`10` Coin/Ngân Bảo); `type=2`: giảm 1 giờ (`10` Coin/Ngân Bảo); `{"ret":0,"errMsg":"成功"}`; Quan Phủ/Thành Tường (`gid=1,2,54,55`) hoặc công trình NPC (`22..53`) trả `{"ret":1,"errMsg":"操作失败，请稍后再试"}`; `type=33` khi hết: `{"ret":90,"errMsg":"道具已经用完"}` |
| `Common.ashx?id=2` (Tài nguyên cường hóa) | `nid=1` | `{ret:0,Table:[{gem_id:341|342|354,counts:...}]}` (`341`=Huyền Thiết, `342`=Búa Bảo Hộ, `354`=Pha Lê; phản hồi relaxed-JSON không ngoặc kép) |
| `Common.ashx?id=117` (Phôi cường hóa) | `eid=<item_id>` | `{"ret":0,"list":[[id, qty, type_id, ..., row[7]=0based_level],...]}` |
| `OPT.ashx?id=154` (Cường hóa 1→9) | `lDstEquipID, lSrcEquipID1..3, lPropProtect (342\|0), lPropUpgrade=341` | `{"ret":0}` thành công (+1 cấp); `{"ret":299,"errMsg":"装备锻造没有成功"}` thất bại |
| `OPT.ashx?id=188` (Cường hóa 9→15) | `EquipID` | Tiêu tốn Pha Lê (`5/10/20/30/40/50`); `{"ret":0}` thành công; `ret=325` thất bại giữ cấp; `{"ret":27,"errMsg":"联盟编号不存在"}` nếu chưa vào Liên Minh |
| `OPT.ashx?id=17` (Hủy trang bị) | `lEquipID` | `{"ret":0}` xóa vĩnh viễn trang bị khỏi kho |
| `OPT.ashx?id=177` (Mở ô đào tạo tướng) | `lType=1\|2` | **TRÁNH GỌI TỰ ĐỘNG**: tiêu tốn `slots * 50` Nguyên bảo để mở khóa ô tiếp theo |
| `OPT.ashx?id=178` (Đào tạo tướng) | `lType=1\|2, lPos=1..5, lHeroID=..., tid=10129` | `{"ret":0,"exp":1930}` (xuyên thành, cả khi tướng bận `status!=0`, hồi 24h); ô đang bận/chưa mở: `{"ret":1,"errMsg":"操作失败，请稍后再试"}`; sai ID: `{"ret":20,"errMsg":"人物ID不存在"}` |
| `OPT.ashx?id=186` (Nâng cấp Quân Giới Khố) | `ArmyEquipGID=151, Amount=2` *(sau `POST /api/city/current` + cookie `tid`/`cid`)* | Thành công: `{"ret":0}`; đang bận: `{"ret":48,"errMsg":"升级队列已满"}`; số lượng quá nhỏ (`Amount=1`, `floor(1*824/1000)=0`): `{"ret":1,"errMsg":"操作失败，请稍后再试"}` *(không phải `321` — đã test live trên `sg53`, non-idempotent)* |

---

## 4. Bảng mã lỗi đặc trưng Server 58+

| Mã `ret` | `errMsg` / Ý nghĩa | Bối cảnh |
| :--- | :--- | :--- |
| `0` | Thành công | Chung |
| `1` | Tham số sai, ô bận/chưa mở hoặc endpoint cũ đã bị vô hiệu hóa | Các `/GateWay/*` bị chuyển sang `/api/*`, `OPT.ashx?id=178` |
| `20` | Võ tướng không tồn tại / sai ID (`"人物ID不存在"`) | `Common.ashx?id=12,13,14`, `OPT.ashx?id=67`, `OPT.ashx?id=178` |
| `21` | `"装备ID不存在"` | `Optimization.ashx?action=equipment` (`kind=2`) |
| `26` | Đơn rao bán trên Chợ không còn tồn tại (đã bị mua hoặc hủy) | `OPT.ashx?id=9` (Mua tài nguyên Chợ) |
| `27` | `"联盟编号不存在"` (Tài khoản chưa gia nhập Liên Minh) | `OPT.ashx?id=188` (Cường hóa Pha Lê 9→15) |
| `38` | `"没有可分配技能点"` (Không đủ Điểm Tiềm Năng) | `OPT.ashx?id=67` |
| `42` | Tướng chưa đủ vũ khí/điều kiện biên chế hoặc cooldown | `OPT.ashx?id=6`, `Common.ashx?id=55` |
| `73` | Captcha (trên tác vụ chung/rương) hoặc `"正在交易"` đơn hàng Chợ đang giao dịch (`RET_ORDER_BUSY`) | Chung (`Common.ashx?id=48`, ...); riêng `OPT.ashx?id=9` chỉ `110` là Captcha |
| `74` | Giá treo bán Chợ vượt ngoài biên độ cho phép | `OPT.ashx?id=49` |
| `77` | `"人物属性点分配过于悬殊"` (Thuộc tính gốc vượt tổng 2 thuộc tính gốc còn lại) | `OPT.ashx?id=67` |
| `86` | Đã nhận thưởng chuyên cần hôm nay | `OPT.ashx?id=63` |
| `90` | `"道具已经用完"` (Hết đạo cụ) | `OPT.ashx?id=69` (`type=33`) |
| `232` | Thành chưa xây Chợ / Tập Thị (`gid=11/64`) | `OPT.ashx?id=9`, `OPT.ashx?id=49` |
| `249` | Đạt giới hạn số đơn treo bán tối đa trên Chợ | `OPT.ashx?id=49` |
| `299` | `"装备锻造没有成功"` (Cường hóa thất bại ở chặng 1→9) | `OPT.ashx?id=154` |
| `301` | `"该装备仅限女性名(蛮)将使用"` (Trang bị chỉ dành cho nữ danh tướng hoặc tướng Man) | `OPT.ashx?id=58` (mặc trang bị) |
| `315` | Tướng đã đạt cấp độ tối đa | `OPT.ashx?id=178` |
| `316` | Tướng không thể đào tạo (trọng thương/dưỡng thương/đấu giá/phụ thể) | `OPT.ashx?id=178` |
| `325` | Cường hóa Pha Lê thất bại ở chặng 9→15 (giữ nguyên cấp) | `OPT.ashx?id=188` |
| `8102` | Revision phân trang thay đổi, cần tải lại từ `page=0` | `Optimization.ashx?action=equipment` / `production` |
| `8104` / `8105` / `8107` | Trạng thái tiếp nhận bulk open chưa chắc chắn / sai tham số | `Optimization.ashx?action=bulk-start` |
| `8108` | `"没有可用宝箱或配套钥匙。"` (Hết rương hoặc thiếu chìa) | `Optimization.ashx?action=bulk-start` |
| `8109` | Job `requestId` chưa tồn tại trong hàng đợi | `Optimization.ashx?action=bulk-status` |
| `8110` / `8111` | `"旧版或已过期请求不能重新提交，请核对库存后重新操作。"` (`requestId` phiên bản cũ UUIDv4 hoặc đã quá hạn so với `serverTime`) | `Optimization.ashx?action=bulk-start` / `bulk-status` |
| `8398` | `"操作过于频繁，本次请求未执行，请稍后再试。"` (HTTP 429 rate limit, yêu cầu chưa được thực thi; client giãn nhịp `/api/map/query` và thử lại với backoff) | `GET /api/map/query` và giới hạn tần suất chung |
| `8599` | `"请求处理失败，请稍后重试"` (HTTP 400 JSON) | `Common.ashx?id=45`, hệ thống bận |
| `8601` | `"操作结果尚未确认..."` | `Build.ashx?id=1` trực tiếp |
| `198599` | Hết hạn phiên đăng nhập | Cần relogin |

---

## 5. Endpoint từ nhánh `main` — Trạng thái kiểm chứng trên backend S58+ (`sg53`)

Các endpoint hợp nhất từ nhánh `main` (v2.1.0) đã được kiểm chứng trực tiếp trên **`sg53.dipan.com`** (chạy cùng backend REST S58+) ngày `2026-12-21` với tài khoản `quilia` (`uid=4954`):

| Endpoint | Chức năng | Trạng thái & Kết quả thực tế |
| :--- | :--- | :--- |
| `Common.ashx?id=41` | Tổng hợp cảnh báo quân tấn công (`lCityCampID=0`) | **Đã xác minh live (`sg53`)**: trả `ret=0`, 9 cột/dòng, khớp đủ 7/7 căn cứ với `fetch_roster` (không kích hoạt fallback `id=40`). Lưu ý: khi chưa có đợt đánh, mảng `infos` dài 9 phần tử (không có `row[9]` cờ giao chiến). |
| `Common.ashx?id=149` | Truy vấn trạng thái Quân Giới Khố | **Đã xác minh live (`sg53`)**: rảnh `{"ret":0,"p":[824,3340],"q":[0,0,0,0]}`; đang nâng `{"ret":0,"p":[824,3340],"q":[151,2,1,600]}` — khớp 100% schema `ArmyEquipmentUpgrader`. |
| `OPT.ashx?id=186` | Thực thi nâng cấp quân giới tại Quân Giới Khố | **Đã xác minh live (`sg53`)**: `Amount=2` (`151 → 154`) trả `ret=0` (600s); khi bận trả `{"ret":48,"errMsg":"升级队列已满"}`; khi `Amount=1` (sản lượng 0) trả `{"ret":1,"errMsg":"操作失败，请稍后再试"}` (không phải `321`). Giữ đánh dấu non-idempotent trong `NON_IDEMPOTENT_APIS`. |
| `OPT.ashx?id=5` (`lType=0\|1\|2`) | Luyện Văn — bổ nhiệm / bãi nhiệm Thái thú & Quân sư | **Đã xác minh live (`sg53`, `lType=0\|1`)**: bổ nhiệm đè trực tiếp `lType=1` lên slot đang có người rảnh trả `{"ret":0}` (không cần `lType=0` trước); bãi nhiệm `lType=0` trả `{"ret":0}`; đã hoàn nguyên chính xác. *Còn lại `lType=2` và đổi đương nhiệm đang bận chưa test trực tiếp.* |
