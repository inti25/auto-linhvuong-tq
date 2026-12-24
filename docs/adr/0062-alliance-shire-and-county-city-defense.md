# ADR 0062: Cảnh Báo Sớm, Thủ Quận Thành Và Thủ Huyện Thành Liên Minh

Status: accepted

> Tham chiếu nghiên cứu gốc & kiểm chứng live Server 57: [alliance-city-defense.md](../research/alliance-city-defense.md)

## Bối Cảnh & Phạm Vi Đã Chốt

Qua khảo sát mã nguồn client JS của `sg57.dipan.com` / CDN `map_sg58` và kiểm chứng read-only trên Server 57 (`inti00`, `uid=1067`, liên minh `ally_id=1` — `"盖世英雄"`), **Quận thành (`郡城`)** và **Huyện thành (`县城`)** vận hành theo hai cơ chế hoàn toàn khác nhau:

- **Quận thành (`EventShire`)**: Sự kiện đấu trường đóng theo máy trạng thái 5 pha (`stage=0..4`), `type=1/2/3`, theo dõi tập trung qua `Common.ashx?id=144` (1 request). Đưa quân vào thủ bằng báo danh tại chỗ (`OPT.ashx?id=182`), không hành quân, không tốn đồng tiền xuất chinh, hiệp `rule[6]=90s`.
- **Huyện thành (Bản đồ thế giới)**: Chiến tranh thời gian thực theo khung giờ hằng ngày (`Config.Time_type`, UTC+8; **Công chiếm huyện thành `20:00–22:00`** tương ứng `19:00–21:00` giờ VN). Giám sát qua Phong Hỏa Đài (`Common.ashx?id=18` theo từng `nid`); đưa quân vào thủ bằng hành quân chi viện thật (`OPT.ashx?id=53`, `lType=2`, tối thiểu **10.000 binh** — `ret=331`).

Ba quyết định phạm vi đã được người dùng chốt:

1. **Ưu tiên toàn diện**: Triển khai cả **Thủ Quận Thành**, **Thủ Huyện Thành**, và **hệ thống cảnh báo thời gian sớm** để chuẩn bị trước khi sự kiện/khung giờ bắt đầu.
2. **Phạm vi Thành viên (Member-only)**: Chỉ tự động hóa ở mức thành viên (báo danh `OPT.ashx?id=182`, chi viện `OPT.ashx?id=53 lType=2`, hủy hành quân `OPT.ashx?id=14`, triệu hồi `OPT.ashx?id=40`, điều khiển chiến trường `BattleEngine`). **Loại trừ hoàn toàn** nghiệp vụ quan chức (`OPT.ashx?id=183` chọn/hồi phái quân, `OPT.ashx?id=184` đấu giá Hổ Phù, `Common.ashx?id=146 tag=2`).
3. **Tự động tạm dừng & khôi phục PvE khi Thủ Quận Thành**: Tự động dừng **Bình Man / Thảo Phạt / Gọi Man** khi tài khoản nằm trong danh sách thủ quận, và tự động khôi phục nguyên trạng cấu hình cùng trạng thái chạy trước đó ngay khi sự kiện kết thúc.

## Quyết Định Kiến Trúc

### 1. Tách 2 phân hệ + Adapter dùng chung (`linhvuong/alliance_cities.py`)

- Tách rõ `linhvuong/tasks/shire_defense.py` (event-driven theo `stage`) và `linhvuong/tasks/county_defense.py` (watchlist-driven theo khung giờ & `Common.ashx?id=18`), không gộp gượng gạo vào một luồng duy nhất.
- Tạo `linhvuong/alliance_cities.py` chứa domain models (`ShireEventState`, `ShireEntry`, `ShireTroopEntry`, `CountyCitySummary`, `CountyAlarmState`, `CountyMarch`, `ReinforcePreview`) và gateway adapter:
  - **Hàm đọc fail-safe** (`call_read_fn` / `call_read_api`, chuẩn ADR-0054): `Common.ashx?id=144`, `id=145`, `id=146 (tag=1)`, `id=60`, `id=18`, `id=42`, `id=49`, `City.ashx?id=5`, `GET /api/defend/info`, và parser `GET /Interfaces/Alliance_npc_cities.aspx` kèm cache ánh xạ `mid → nid` qua `GET /api/map/query`.
  - **Hàm ghi non-idempotent** (`retry_on_error=False` / đăng ký `NON_IDEMPOTENT_APIS` trong `linhvuong/gateway.py`): `OPT.ashx?id=182` (báo danh), `OPT.ashx?id=53` khi `lType=2` (chi viện), `OPT.ashx?id=14` (hủy hành quân), `OPT.ashx?id=40` (triệu hồi), `OPT.ashx?id=101` (bật/tắt tham chiến phòng thủ).
  - **Shared Read-Only Cache theo `(server_id, ally_id)`** trong `WorkspaceManager`: nhiều tài khoản cùng liên minh dùng chung kết quả `Common.ashx?id=144` và `Common.ashx?id=18` theo TTL ngắn để tránh gửi request trùng lặp và hạn chế Captcha.

### 2. Hệ thống Cảnh Báo Thời Gian Sớm (Pre-Event Early Alerts)

- Mở rộng `NotificationConfig` (`linhvuong/notifications.py`) với hai cờ:
  - `alliance_defense_alert_enabled: bool = True`
  - `telegram_alert_alliance_defense: bool = True`
- Chống lặp trong RAM theo khóa `(account_key, event_key, stage_or_kind, milestone)`.
- **Cảnh báo Quận thành (`EventShire`, bám `left` từ `Common.ashx?id=144`)**:
  - `detected`: Ngay khi phát hiện kỳ thủ quận (`type in (2, 3)` và `p[2] == ally_id`), báo danh sách tên quận, loại sự kiện (PvP hay NPC + **Siêu BOSS**) và thời gian còn lại.
  - Chuẩn bị trước Báo danh (`stage=1 → stage=2`): Nhắc sớm theo `shire_early_alert_minutes` (mặc định `[60, 30, 15]` phút).
  - Sắp đóng Báo danh (`stage=2`): Nhắc ở `[15, 5]` phút cuối nếu chưa báo danh đủ số tướng mục tiêu hoặc còn tướng bận / thiếu sĩ khí.
  - Trước Khai chiến (`stage=4 → stage=3`): Nhắc ở `[30, 10, 5]` phút kèm kết quả kiểm tra `Common.ashx?id=146 (tag=1)` (số tướng đã được quan chức chọn lên trận `selected == 1` vs đang dự bị `selected == 0`).
  - Trong trận (`stage=3`): Báo ngay khi mở chiến trường (`/battle/${battle_id}`) và cảnh báo khẩn nếu phát hiện **Siêu BOSS** (`type=3`).
- **Cảnh báo Huyện thành (`县城`, theo lịch `Config.Time_type` UTC+8 & `Common.ashx?id=18`)**:
  - Cảnh báo lịch sớm trước khung giờ **Công chiếm huyện thành** (`20:00–22:00` UTC+8 = `19:00–21:00` VN): mặc định nhắc ở `[30, 10]` phút (`18:30` và `18:50` VN) khi tài khoản có ít nhất 1 huyện trong Watchlist (cảnh báo cho Cướp địa đồ / Cướp lương đạo mặc định tắt).
  - Cảnh báo quân tình thời gian thực (`Common.ashx?id=18`): 3 nấc `initial` (kèm thời gian hành quân dự tính từ `Common.ashx?id=49` để biết còn kịp chi viện hay không), `urgent` (≤ 5 phút hoặc chạm mốc `travel_time + 120s` — cơ hội cuối kịp chi viện), và `battle` (`battle_id > 0`).

### 3. Luồng Tự Động Thủ Quận Thành (`linhvuong/tasks/shire_defense.py`)

- Vận hành bằng **Dedicated Daemon Thread** (tương tự `army_upgrade` / `battle_tracker`) vì thời gian ngủ phụ thuộc động vào `left` của từng giai đoạn.
- **`stage=0` / `stage=1`**: Ngủ dài (10–15 phút hoặc tự đánh thức đúng mốc cảnh báo sớm / `pause_pve_lead_minutes` / `left + 5s`).
- **`stage=2` (Báo danh)**:
  1. Tùy chọn chuẩn bị quân (`ArmyProvisioner` + `MoraleTrainer`: trị thương, biên chế, luyện sĩ khí).
  2. Đọc `Common.ashx?id=146 (tag=1)` để trừ số tướng đã báo danh.
  3. Lấy danh sách tướng rảnh (`Common.ashx?id=60`, `inf + cav + bow > 0`) theo các căn cứ / tướng đã cấu hình.
  4. Gửi báo danh `OPT.ashx?id=182` (không vượt `min(user_max, rule[3])`), chèn giãn cách vi mô, xử lý rõ các mã `ret=218/219/251/253`.
- **`stage=4`**: Ngủ chính xác theo `left`, phát thông báo nhắc ở các mốc đã cấu hình.
- **`stage=3`**: Tự động gắn `BattleEngine` vào `/battle/${battle_id}` với `expected_side="defender"`, chỉ điều khiển `controllable_troops(current_user_id)`, tôn trọng độ dài hiệp `rule[6]=90s`.

### 4. Cơ Chế Tạm Dừng & Khôi Phục PvE (`Bình Man / Thảo Phạt / Gọi Man`)

- **Điều kiện kích hoạt**: `pause_pve_for_shire_defense = True` (mặc định bật) **và** liên minh có quận thành nằm trong danh sách thủ (`type in (2, 3)` và `p[2] == ally_id`, khớp bộ lọc quận nếu người dùng chỉ định).
- **Thời điểm tạm dừng**: Ở mốc `pause_pve_lead_minutes` (mặc định **20 phút**) trước khi mở `stage=2` (hoặc ngay lập tức khi phát hiện đang ở `stage=2/4/3` với `type=3`) để các đạo đang đánh dở kịp hồi thành về trạng thái `status == 0`.
- **Phạm vi tác vụ dừng**: Trong 3 tác vụ `("binhman", "thaophat", "goiman")` đang chạy:
  - Mặc định chỉ dừng các tác vụ có **Võ tướng hoặc Căn cứ giao nhau** với đội hình Thủ Quận Thành (nếu `general_ids` để trống / tự chọn toàn căn cứ thì dừng các tác vụ giao căn cứ đó).
  - Hỗ trợ cờ tùy chọn `pause_all_pve_on_shire_defense: bool = False` để dừng toàn bộ cả 3 tác vụ bất kể trùng tướng.
- **Bảo toàn 100% Hồ Sơ Cấu Hình & An Toàn Qua Restart**:
  - Tuyệt đối **không sửa** `auto_profile_{user}_{server}.json`.
  - Lưu bản chụp tạm dừng vào `runtime_state.json` dưới khóa tài khoản:
    ```json
    "shire_suspended_pve": {
      "tasks": ["binhman", "goiman"],
      "event_key": "shire:type3:107,247",
      "suspended_at": 1798068551
    }
    ```
  - Nếu người dùng tự bật lại hoặc dừng thủ công một tác vụ trong lúc diễn ra sự kiện, loại tác vụ đó khỏi `shire_suspended_pve` để tôn trọng thao tác thủ công.
  - Khi Web server khởi động lại giữa kỳ sự kiện (`auto_restore_on_startup()`), giữ nguyên trạng thái tạm dừng và không tự bật lại các tác vụ trong `shire_suspended_pve` cho đến khi sự kiện kết thúc.
- **Điều kiện & hành động khôi phục**: Khi kỳ thủ quận kết thúc (`stage == 0`, hoặc không còn quận nào cần thủ / toàn bộ trận có tướng ta đã `p[7] <= 0`), tự động gọi lại `start_binhman()` / `start_thaophat()` / `start_goiman()` cho đúng các tác vụ còn lại trong `shire_suspended_pve`, xóa bản chụp và phát thông báo hoàn tất.

### 5. Luồng Giám Sát & Thủ Huyện Thành (`linhvuong/tasks/county_defense.py`)

- Sử dụng **Watchlist Huyện thành** chọn từ `/Interfaces/Alliance_npc_cities.aspx` (đề xuất ≤ 15 huyện trọng điểm; tuyệt đối không quét mù 164 huyện).
- **Tần suất quét thích ứng**: 5–10 phút ngoài giờ, tự tăng lên 30–60 giây trong khung giờ `攻占县城` (`19:00–21:00` VN) hoặc khi `occupy_mode[0]==1`, kèm hẹn đánh thức sớm ≤ 5 phút (tương tự ADR-0050).
- **Chi viện 1-click & tự động (opt-in)**: Trước khi gửi bắt buộc gọi `Common.ashx?id=49 (lType=2)` để kiểm tra:
  - Mỗi đạo đủ **≥ 10.000 binh** (`ret=331`) và đạt sĩ khí tối thiểu.
  - Chi phí `money-fee` nằm trong hạn mức cấu hình.
  - `duration` hành quân kịp tới trước khi địch chạm thành / trận kết thúc (khi bật `only_if_arrives_in_time`).
  - Sau khi hợp lệ mới gửi `OPT.ashx?id=53 (lType=2)` theo đợt 3 tướng.
- **Điều khiển trận thủ**: Khi `battle_id > 0` và có quân ta tham chiến/đợi vào trận, tự gắn `BattleEngine` (`expected_side="defender"`, `controllable_troops`).
- **Tự động triệu hồi (`auto_recall`)**: Khi `Common.ashx?id=18` sạch chiến sự và hết quân địch qua khoảng đệm `recall_grace_minutes` (mặc định 5–10 phút), kiểm tra `Common.ashx?id=42` và gọi `OPT.ashx?id=40` rút tướng về thành mẹ tránh cạn lương huyện thành.

### 6. Vá Nền Tảng Chiến Trường & Trạng Thái Tướng

1. **`BattleState.from_json` ([battle.py](file:///d:/Game/linhvuong/auto-linhvuong-tq/linhvuong/battle.py#L314-L326))**: Thêm tham số `expected_side: Optional[str] = None` (hoặc đối chiếu `Common.ashx?id=4`, `atside == 2`) để không rơi về mặc định `is_attacker = True` khi tướng còn đang chờ trong hàng đợi `defend_wait`.
2. **`BattleEngine.track_battle`**: Tôn trọng độ dài hiệp thực tế (`rule[6] = 90s` trong Quận thành) thay vì mặc định 30s.
3. **`AccountSession.battle_defend_all` ([runtime.py](file:///d:/Game/linhvuong/auto-linhvuong-tq/linhvuong/runtime.py#L2447))**: Đổi `st.our_troops` thành `st.controllable_troops(uid)` để tránh ra lệnh đè lên tướng đồng minh.
4. **`WORLD_ACTIVE_STATUSES` ([base.py](file:///d:/Game/linhvuong/auto-linhvuong-tq/linhvuong/tasks/base.py#L20))**: Mở rộng `{16, 26}` → `{16, 17, 26, 29}` (bổ sung *Tăng viện* và *Trú đóng*).

### 7. Lược Đồ Hồ Sơ Cấu Hình v2 & Đồng Bộ UI Desktop/Web (ADR-0042, ADR-0061)

- Bổ sung `AllianceDefenseProfile` vào `Profile` (`linhvuong/profile.py`, chuẩn schema v2, không alias cũ; đồng bộ & thanh lọc `base_id` trong `Profile.sync_with_bases()`):
  - **`shire: ShireDefenseConfig`**: `enabled`, `alert_only`, `join_attack_events`, `auto_enroll`, `auto_battle`, `selected_base_ids`, `general_ids`, `target_shire_ids`, `max_generals_per_shire`, `min_troops`, `min_morale`, `auto_provision`, `early_alert_minutes`, `closing_alert_minutes`, `battle_alert_minutes`, `pause_pve_for_shire_defense`, `pause_pve_lead_minutes`, `pause_all_pve_on_shire_defense`.
  - **`county: CountyDefenseConfig`**: `enabled`, `alert_only`, `watchlist_nids`, `poll_interval_normal_sec`, `poll_interval_window_sec`, `window_early_alert_minutes`, `auto_reinforce`, `auto_battle`, `auto_recall`, `recall_grace_minutes`, `source_base_id`, `general_ids`, `min_troops` (mặc định `>= 10000`), `min_morale`, `max_travel_minutes`, `max_money_fee`, `only_if_arrives_in_time`.
- Đăng ký tác vụ vào `RESUMABLE_TASKS` (`"shire_defense"`, `"county_defense"`), `AUTO_START_TASK_LABELS`, `LOG_CHANNELS` (`"alliance_defense"`), `AccountSession`, và `WorkspaceManager`.
- Giao diện đồng bộ Desktop Tkinter & Web Dashboard: panel **`🛡️ Thủ Thành Liên Minh`** gồm 2 tab con **`🏰 Quận Thành`** | **`🏯 Huyện Thành`**, chỉ hiển thị điều khiển cấp thành viên (không có nút/bảng quan chức).

## Các Phương Án Đã Cân Nhắc

- **Đưa nghiệp vụ quan chức (`OPT.ashx?id=183/184`) vào cùng đợt**: Bị từ chối để loại bỏ rủi ro thao tác ảnh hưởng toàn liên minh và đúng với nhu cầu thành viên đã chốt.
- **Sửa trực tiếp `Profile` (tắt cờ `enabled` của Bình Man/Thảo Phạt/Gọi Man) khi tạm dừng PvE**: Bị từ chối vì dễ làm lệch cấu hình gốc nếu crash/mất điện giữa sự kiện; dùng bản chụp `shire_suspended_pve` trong `runtime_state.json` đảm bảo an toàn và giữ nguyên `auto_profile_{user}_{server}.json`.
- **Quét toàn bộ 164 huyện thành mỗi chu kỳ**: Bị từ chối vì tạo quá nhiều request gây Captcha và tải máy chủ; thay bằng Watchlist trọng điểm + shared cache `(server_id, ally_id)`.

## Kế Hoạch Triển Khai & Kiểm Chứng

1. **Đợt 1 — Nền tảng, Adapter & Cảnh báo sớm**: Vá `battle.py`, `base.py`, `gateway.py`, `runtime.py`; xây `linhvuong/alliance_cities.py`; mở rộng `NotificationConfig`; triển khai cảnh báo sớm Quận thành + Huyện thành kèm unit test (mock giao thức S57/S58+).
2. **Đợt 2 — Thủ Quận Thành & Tạm dừng/Khôi phục PvE**: Xây `linhvuong/tasks/shire_defense.py`; tích hợp cơ chế `shire_suspended_pve` vào `AccountSession` & `runtime_state.json`; đồng bộ UI Web & Desktop; viết unit test phủ đủ máy trạng thái 5 pha, thao tác thủ công giữa sự kiện và restart recovery.
3. **Đợt 3 — Thủ Huyện Thành & Điều phối Đa tài khoản**: Xây `linhvuong/tasks/county_defense.py` (Watchlist, chi viện 1-click & tự động kiểm tra kịp giờ & ≥10.000 binh, `BattleEngine`, tự triệu hồi sau grace period); shared cache `WorkspaceManager`; đồng bộ UI Web & Desktop; kiểm chứng live đúng khung giờ `stage=2/3` và `19:00–21:00` VN.

## Hệ Quả

- Tài khoản thành viên được cảnh báo sớm đầy đủ mốc thời gian cho cả Quận thành lẫn Huyện thành, kịp chuẩn bị tướng và tài nguyên trước giờ khai chiến.
- Không bị mất suất báo danh Thủ Quận Thành do tướng kẹt đi Bình Man / Thảo Phạt / Gọi Man; đồng thời khôi phục nguyên trạng hoạt động PvE ngay khi sự kiện kết thúc mà không chạm tới `auto_profile_{user}_{server}.json`.
- Giảm thiểu rủi ro Captcha và gửi trùng lệnh nhờ Watchlist giới hạn, shared cache liên minh và bảo vệ non-idempotent.
