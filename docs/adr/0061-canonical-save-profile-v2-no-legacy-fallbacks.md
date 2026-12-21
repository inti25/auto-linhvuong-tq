# Chuẩn hóa lược đồ lưu trữ v2 và loại bỏ hoàn toàn fallback cũ

## Status
accepted

## Context
Qua nhiều vòng phát triển (ADR-0004 đến ADR-0060), lớp lưu trữ phát sinh hơn 30 nhánh fallback/alias tương thích ngược (như `auto_profile.json` dùng chung, `goi_dan`, `weapon_crafting`, `building.plans`, `binh_man` phẳng, `threshold`, `mantypes`, `notify_*`, `speedup_paytype`, `build_plans.json`, `tech_plans.json`), các trường chỉ số dropdown UI (`*_idx`) gây lệch giữa Desktop và Web, kiểu số lẫn lộn chuỗi `StringVar`, bản sao trùng `NotificationProfile`/`NotificationConfig`, và `gui.py` ghi đè làm mất `auto_resume`/`auto_start_tasks` của Web trong `gui_settings.json`.

## Decision
1. **Nâng cấp lược đồ v2** cho cả **Hồ Sơ Tài Khoản Riêng Biệt** (`auto_profile_{username}_{server_id}.json`, `version: 2`) và **Danh Bạ Tài Khoản** (`gui_settings.json`, `version: 2`); giữ nguyên định dạng `vault.enc`, `web_auth.json` và `map_index_s{server_id}.json`.
2. **Dùng chung `AccountRegistryStore`** (`linhvuong/accounts.py`) với ghi nguyên tử (`atomic_write_text`) cho cả Desktop và Web; xóa `LoginWindow`/`ask_login()` đơn tài khoản cũ trong `gui.py`.
3. **Loại bỏ hoàn toàn mọi fallback/alias cũ** ở cả đọc lẫn ghi, và gỡ bỏ tệp quy hoạch rời (`build_plans.json`, `tech_plans.json`, `*.example.json`) khỏi Desktop và CLI. Khi nạp JSON, chỉ đọc các khóa chuẩn v2 và bỏ qua các khóa lạ/cũ không còn thuộc lược đồ mới (không ánh xạ ngược).
4. **Bắt buộc định danh riêng theo `(username, server_id)`** qua `paths.get_data_dir()` — xóa hoàn toàn fallback `auto_profile.json` dùng chung.
5. **Chuẩn hóa kiểu dữ liệu và ID miền**: toàn bộ trường số lưu `int`/`float`/`Optional[int]`; thay các chỉ số dropdown (`mission_idx`, `gold_box_idx`, `tn_box_idx`, `box_type_idx`, `action_combo_idx`, `stratagem_combo_idx`, `army_type_idx`, `mode_idx`) bằng ID/mã miền thực sự (`mission_id`, `gold_box_id`, `resource_box_id`, `attack_action_mode`, `stratagem_id`).
6. **Chấm dứt trùng lặp & lệch Desktop/Web**: gộp `NotificationProfile` và `NotificationConfig` thành một `NotificationConfig` duy nhất; bỏ `CityBuildingConfig.resource` (chỉ giữ `resource.resource_cities`); tách độc lập `building.auto_open_box` và `resource.auto_open_box`; đồng bộ `building.even_upgrade` và `logistics.tribute_enabled`/`tribute_building_gid` trên Desktop; mở rộng `Profile.sync_with_bases()` thanh lọc cả `logistics`.

## Considered Options
- **Từ chối cứng mọi tệp không có `version == 2`**: bị từ chối vì các tệp vừa lưu từ bản mới nhất (đang ghi `version: 1`) đã có đủ khóa chuẩn mới; từ chối cứng sẽ làm mất cấu hình ngay cả với người dùng vừa cập nhật.
- **Giữ shim/alias nội bộ và chỉ dọn JSON**: bị từ chối vì vẫn duy trì nợ kỹ thuật và nguy cơ ghi lệch schema trở lại.

## Consequences
- Các tệp hồ sơ rất cũ chỉ chứa khóa legacy (`goi_dan`, `binh_man` phẳng, `building.plans` ở root...) sẽ không còn được tự chuyển đổi; các tệp vừa lưu từ cấu hình mới nhất vẫn nạp đủ trường chuẩn và tự nâng lên `version: 2` ở lần lưu tiếp theo.
- Desktop và Web chia sẻ cùng một cấu trúc dữ liệu nhất quán, an toàn khi mở luân phiên cùng `LINHVUONG_DATA_DIR`.
