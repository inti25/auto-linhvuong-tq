"""Điều phối Tự động lưu & Nạp/Lưu Hồ Sơ Cấu Hình Tổng Hợp trên Dashboard."""

import logging
from contextlib import contextmanager
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox as _default_messagebox, ttk
from typing import Optional

from ..notifications import NotificationConfig
from ..profile import PROFILE_SCHEMA_VERSION, Profile, ProfileStore
from .shared import resolve_dashboard_symbol

logger = logging.getLogger("linhvuong.dashboard")


class ProfileSyncMixin:
    """Quản lý auto-save debounce, nạp/lưu Profile JSON và gắn hooks tự động lưu."""

    @contextmanager
    def _suppress_auto_save(self):
        self._auto_save_suppress_depth = getattr(self, "_auto_save_suppress_depth", 0) + 1
        try:
            yield
        finally:
            self._auto_save_suppress_depth = max(0, getattr(self, "_auto_save_suppress_depth", 1) - 1)

    def _cancel_auto_save_timer(self) -> None:
        after_id = getattr(self, "_auto_save_after_id", None)
        if after_id is not None:
            try:
                self.after_cancel(after_id)
            except Exception:
                pass
            self._auto_save_after_id = None

    def _schedule_auto_save(self, *_args) -> None:
        if getattr(self, "_destroyed", False):
            return
        if not getattr(self, "_auto_save_enabled", True):
            return
        if getattr(self, "_auto_save_suppress_depth", 0) > 0:
            return
        self._auto_save_dirty = True
        self._cancel_auto_save_timer()
        delay_ms = max(0, int(getattr(self, "_auto_save_delay_ms", 400)))
        try:
            self._auto_save_after_id = self.after(delay_ms, self._flush_auto_save)
        except Exception:
            self._flush_auto_save()

    def _flush_auto_save(self) -> None:
        self._auto_save_after_id = None
        if getattr(self, "_destroyed", False):
            return
        if not getattr(self, "_auto_save_enabled", True):
            self._auto_save_dirty = False
            return
        if not getattr(self, "_auto_save_dirty", False):
            return
        if getattr(self, "_auto_save_suppress_depth", 0) > 0:
            return
        self._auto_save_dirty = False
        if hasattr(self, "_refresh_ad_config_snapshots"):
            self._refresh_ad_config_snapshots()
        try:
            self._save_unified_profile()
        except Exception as e:
            logger.debug(f"Tự động lưu hồ sơ thất bại: {e}")

    def _on_craft_form_var_changed(self, *_args) -> None:
        if getattr(self, "_auto_save_suppress_depth", 0) > 0:
            return
        if hasattr(self, "_save_current_craft_form_to_config"):
            self._save_current_craft_form_to_config()
        self._schedule_auto_save()

    def _bind_auto_save_hooks(self) -> None:
        """Gắn listener cho toàn bộ biến, combobox và dropdown cấu hình trên giao diện."""
        traced_vars = (
            # Xây dựng & Nội chính
            "bld_speedup_var",
            "bld_speedup_hours_var",
            "bld_even_var",
            "bld_open_box_var",
            "bld_interval_var",
            "bld_box_max_var",
            "bld_box_fallback_var",
            # Nghiên cứu
            "res_art_var",
            "res_even_var",
            "res_interval_var",
            # Tài nguyên & Phụ trợ
            "res_open_box_var",
            "res_gold_thresh_var",
            "res_wood_pct_var",
            "res_iron_pct_var",
            "res_stone_pct_var",
            "res_food_pct_var",
            "res_prefer_market_var",
            "res_auto_sell_var",
            "res_sell_pct_var",
            "aux_daily_reward_var",
            "aux_comfort_var",
            "aux_boost_var",
            "aux_tribute_var",
            "aux_general_visit_var",
            "aux_training_var",
            "aux_explore_var",
            "aux_explore_whip_var",
            "aux_explore_coin_var",
            "aux_explore_turns_var",
            "log_amount_var",
            "log_interval_var",
            "log_transfer_mode_var",
            "army_xfer_loop_var",
            # Dịch trại
            "dt_dest_x_var",
            "dt_dest_y_var",
            # Thảo phạt
            "tp_target_inf_var",
            "tp_target_cav_var",
            "tp_target_arc_var",
            "tp_auto_recruit_var",
            "tp_auto_morale_var",
            "tp_min_morale_var",
            "tp_interval_var",
            # Gọi man / Vong linh
            "gm_radius_var",
            "gm_interval_var",
            "gm_target_inf_var",
            "gm_target_cav_var",
            "gm_target_arc_var",
            "gm_auto_recruit_var",
            "gm_even_troops_var",
            "gm_auto_morale_var",
            "gm_min_morale_var",
            "gm_auto_swap_tactician_var",
            "gm_min_tactician_stamina_var",
            "gm_action_mode_var",
            "gm_caller_enabled_var",
            "gm_caller_user_var",
            "gm_scan_full_map_var",
            # Bình man
            "bm_mode_var",
            "bm_interval_var",
            "bm_camp_id_var",
            "bm_stamina_threshold_var",
            "bm_army_threshold_var",
            "bm_radius_var",
            "bm_mantypes_var",
            "bm_target_inf_var",
            "bm_target_cav_var",
            "bm_target_arc_var",
            "bm_auto_recruit_var",
            "bm_even_troops_var",
            "bm_auto_morale_var",
            "bm_min_morale_var",
            "bm_auto_swap_tactician_var",
            "bm_min_tactician_stamina_var",
            "bm_action_mode_var",
            # Chiến trường & Bắt Boss
            "bt_auto_counter_var",
            "bt_window_var",
            "bt_leave_boss_var",
            "bt_cleanse_var",
            "bt_action_mode_var",
            "bt_skip_confused_var",
            "bt_retreat_var",
            "bt_auto_capture_boss_var",
            "bt_capture_morale_var",
            # Niên thú
            "nt_target_inf_var",
            "nt_target_cav_var",
            "nt_target_arc_var",
            "nt_auto_recruit_var",
            "nt_auto_morale_var",
            "nt_min_morale_var",
            "nt_speedup_march_var",
            "nt_speedup_return_var",
            "nt_stop_jade_var",
            "nt_use_world_chat_var",
            "nt_run_immediately_var",
            # Chế tạo quân giới
            "craft_enable_var",
            # Luyện văn
            "cl_target_level_var",
            "cl_interval_var",
            # Thủ Quận Thành & Thủ Huyện Thành
            "sd_alert_only_var",
            "sd_auto_enroll_var",
            "sd_auto_prov_var",
            "sd_auto_battle_var",
            "sd_join_atk_var",
            "sd_pause_pve_var",
            "sd_pause_lead_var",
            "sd_pause_all_var",
            "sd_max_gen_var",
            "sd_min_troops_var",
            "sd_min_morale_var",
            "sd_early_var",
            "sd_closing_var",
            "sd_battle_alert_var",
            "sd_targets_var",
            "sd_general_ids_var",
            "sd_base_ids_var",
            "cd_alert_only_var",
            "cd_auto_reinf_var",
            "cd_auto_battle_var",
            "cd_auto_recall_var",
            "cd_recall_grace_var",
            "cd_in_time_var",
            "cd_source_base_var",
            "cd_general_ids_var",
            "cd_watchlist_var",
            "cd_min_troops_var",
            "cd_min_morale_var",
            "cd_max_travel_var",
            "cd_max_fee_var",
            "cd_alert_map_var",
            "cd_alert_sup_var",
            "cd_win_alert_var",
            "cd_int_normal_var",
            "cd_int_window_var",
        )
        for attr in traced_vars:
            var = getattr(self, attr, None)
            if var is not None and hasattr(var, "trace_add"):
                var.trace_add("write", self._schedule_auto_save)

        for attr in ("craft_amount_var", "craft_interval_var"):
            var = getattr(self, attr, None)
            if var is not None and hasattr(var, "trace_add"):
                var.trace_add("write", self._on_craft_form_var_changed)

        combo_attrs = (
            "bld_slots_combo",
            "bld_speedup_item_combo",
            "res_gold_box_combo",
            "res_tn_box_combo",
            "aux_tribute_bld_combo",
            "tp_city_combo",
            "tp_mission_combo",
            "gm_city_combo",
            "gm_action_mode_combo",
            "bm_city_combo",
            "bm_parent_city_combo",
            "bm_action_mode_combo",
            "log_army_combo",
            "army_xfer_from_combo",
            "army_xfer_to_combo",
            "army_xfer_weapon_combo",
            "bt_action_mode_combo",
            "bt_stratagem_combo",
            "nt_city_combo",
        )
        for attr in combo_attrs:
            combo = getattr(self, attr, None)
            if combo is not None and hasattr(combo, "bind"):
                combo.bind("<<ComboboxSelected>>", self._schedule_auto_save, add="+")

        if hasattr(self, "gm_target_dropdown") and self.gm_target_dropdown is not None:
            orig_gm_cmd = self.gm_target_dropdown.command

            def _gm_dd_cmd(sel, _orig=orig_gm_cmd):
                if _orig:
                    _orig(sel)
                self._schedule_auto_save()

            self.gm_target_dropdown.command = _gm_dd_cmd

        if hasattr(self, "bm_mantypes_dropdown") and self.bm_mantypes_dropdown is not None:
            orig_bm_cmd = self.bm_mantypes_dropdown.command

            def _bm_dd_cmd(sel, _orig=orig_bm_cmd):
                if _orig:
                    _orig(sel)
                self._schedule_auto_save()

            self.bm_mantypes_dropdown.command = _bm_dd_cmd

    # -------------------------------------------------------------------------
    # HỒ SƠ CẤU HÌNH TỔNG HỢP (UNIFIED PROFILE CONFIGURATION)
    # -------------------------------------------------------------------------
    def _collect_unified_profile(self) -> dict:
        return {
            "version": PROFILE_SCHEMA_VERSION,
            "building": self._collect_building_profile_dict(),
            "research": self._collect_research_profile_dict(),
            "resource": self._collect_resource_profile_dict(),
            "thao_phat": self._collect_thao_phat_profile_dict(),
            "goi_man": self._collect_goi_man_profile_dict(),
            "binh_man": self._collect_binh_man_profile_dict(),
            "logistics": self._collect_logistics_profile_dict(),
            "ditrai": self._collect_ditrai_profile_dict(),
            "combat": self._collect_combat_profile_dict(),
            "notifications": self.notification_config.to_dict() if hasattr(self, "notification_config") else {},
            "nien_thu": self._collect_nien_thu_profile_dict(),
            "crafting": self._collect_crafting_profile_dict(),
            "army_upgrade": self._collect_army_upgrade_profile_dict() if hasattr(self, "_collect_army_upgrade_profile_dict") else {"items": []},
            "training": self._collect_training_profile_dict(),
            "civil_leveling": self._collect_civil_leveling_profile_dict(),
            "equip": self._collect_equip_profile_dict() if hasattr(self, "_collect_equip_profile_dict") else {},
            "alliance_defense": self._collect_alliance_defense_profile_dict() if hasattr(self, "_collect_alliance_defense_profile_dict") else {},
        }

    def _apply_unified_profile(self, data: dict) -> list[str]:
        loaded_sections = []

        # 1. Xây Dựng
        bld_label = self._apply_building_profile_dict(data)
        if bld_label:
            loaded_sections.append(bld_label)

        # 2. Nghiên cứu Đại Học
        res_label = self._apply_research_profile_dict(data)
        if res_label:
            loaded_sections.append(res_label)

        # 2b. Thiết lập ngưỡng tài nguyên và rương
        if "resource" in data and isinstance(data["resource"], dict):
            res_cfg_label = self._apply_resource_profile_dict(data["resource"])
            if res_cfg_label:
                loaded_sections.append(res_cfg_label)

        # 3. Thảo Phạt
        if "thao_phat" in data and isinstance(data["thao_phat"], dict):
            self._apply_thao_phat_profile_dict(data["thao_phat"])
            loaded_sections.append("Thảo Phạt")

        # 4. Gọi Man & Vong Linh
        if isinstance(data.get("goi_man"), dict):
            self._apply_goi_man_profile_dict(data["goi_man"])
            loaded_sections.append("Gọi Man")

        # 5. Bình Man
        if "binh_man" in data and isinstance(data["binh_man"], dict):
            self._apply_binh_man_profile_dict(data["binh_man"])
            loaded_sections.append("Bình Man")

        # 6. Hậu Cần
        if "logistics" in data and isinstance(data["logistics"], dict):
            self._apply_logistics_profile_dict(data["logistics"])
            loaded_sections.append("Hậu Cần")

        # 7. Dịch Trại
        if "ditrai" in data and isinstance(data["ditrai"], dict):
            self._apply_ditrai_profile_dict(data["ditrai"])
            loaded_sections.append("Dịch Trại")

        # 8. Chiến Trường & Mưu Lược
        if "combat" in data and isinstance(data["combat"], dict):
            self._apply_combat_profile_dict(data["combat"])
            loaded_sections.append("Chiến Trường")

        # 9. Chế Tạo Quân Giới (ADR-0031)
        if isinstance(data.get("crafting"), dict):
            if self._apply_crafting_profile_dict(data["crafting"]):
                loaded_sections.append("Chế Tạo Quân Giới")

        # 9b. Nâng Cấp Quân Giới (ADR-0055)
        if "army_upgrade" in data and isinstance(data["army_upgrade"], dict):
            if hasattr(self, "_apply_army_upgrade_profile_dict") and self._apply_army_upgrade_profile_dict(data["army_upgrade"]):
                loaded_sections.append("Nâng Cấp Quân Giới")

        # 10. Thông Báo Đa Kênh (ADR-0036)
        if "notifications" in data and isinstance(data["notifications"], dict):
            notif_data = data["notifications"]
            if hasattr(self, "notification_config"):
                self.notification_config = NotificationConfig.from_dict(notif_data)
            loaded_sections.append("Thông Báo")

        # 11. Sự Kiện Niên Thú
        if "nien_thu" in data and isinstance(data["nien_thu"], dict):
            self._apply_nien_thu_profile_dict(data["nien_thu"])
            loaded_sections.append("Niên Thú")

        # 11b. Thủ Quận Thành & Huyện Thành Liên Minh (ADR-0062)
        if "alliance_defense" in data and isinstance(data["alliance_defense"], dict):
            if hasattr(self, "_apply_alliance_defense_profile_dict"):
                self._apply_alliance_defense_profile_dict(data["alliance_defense"])
                loaded_sections.append("Thủ Thành Liên Minh")

        # 12. Đào Tạo Tướng (Điểm Tướng Đài & Tụ Hiền Lâu)
        if "training" in data and isinstance(data["training"], dict):
            self._apply_training_profile_dict(data["training"])
            loaded_sections.append("Đào Tạo Tướng")

        # 13. Luyện Văn (Thái thú & Quân sư)
        if "civil_leveling" in data and isinstance(data["civil_leveling"], dict):
            self._apply_civil_leveling_profile_dict(data["civil_leveling"])
            loaded_sections.append("Luyện Văn")

        # 14. Trang Bị Tướng (Ưu tiên chỉ số)
        if "equip" in data and isinstance(data["equip"], dict):
            if hasattr(self, "_apply_equip_profile_dict"):
                self._apply_equip_profile_dict(data["equip"])
            loaded_sections.append("Trang Bị Tướng")

        return loaded_sections

    def _resolve_active_profile_target(self, filepath: Optional[Path] = None) -> Path:
        if filepath is not None:
            return Path(filepath)
        active_path = getattr(self, "_active_profile_path", None)
        cur_var_name = self.profile_path_var.get() if hasattr(self, "profile_path_var") else ""
        if active_path is not None and (not cur_var_name or active_path.name == cur_var_name):
            return active_path
        from ..paths import get_data_dir

        if cur_var_name:
            return get_data_dir() / cur_var_name
        return ProfileStore.resolve_profile_path(
            username=getattr(self, "username", ""),
            server_id=getattr(self, "server_id", 0),
        )

    def _sync_state_with_roster(self, roster) -> bool:
        """Đồng bộ bộ nhớ UI với danh sách Căn Cứ thực tế từ máy chủ (ADR-0040).

        Chỉ thanh lọc khi `roster.bases` khác rỗng; trả về True nếu phát hiện
        căn cứ bị xóa, thêm mới hoặc đổi tên so với hồ sơ đã nạp.
        """
        if not roster or not getattr(roster, "bases", None):
            return False

        valid_base_ids = {b.id for b in roster.bases}
        valid_city_ids = {b.id for b in roster.bases if not b.is_camp}
        base_name_map = {b.id: b.name for b in roster.bases}
        first_base_id = roster.bases[0].id
        first_city_id = next((b.id for b in roster.bases if not b.is_camp), None)

        changed = False

        loaded_names: Optional[dict[int, str]] = getattr(self, "_loaded_profile_city_names", None)
        if loaded_names is not None:
            if any(cid not in valid_base_ids for cid in loaded_names):
                changed = True
            for b in roster.bases:
                if b.id not in loaded_names or loaded_names[b.id] != b.name:
                    changed = True

        # 1. Xây Dựng & Tài Nguyên
        if hasattr(self, "_city_building_plans"):
            stale_bld = [cid for cid in self._city_building_plans if cid not in valid_base_ids]
            for cid in stale_bld:
                self._city_building_plans.pop(cid, None)
                changed = True

        if hasattr(self, "_selected_building_cities"):
            stale_sel = self._selected_building_cities - valid_base_ids
            if stale_sel:
                self._selected_building_cities -= stale_sel
                changed = True

        if hasattr(self, "_selected_resource_cities"):
            stale_res = self._selected_resource_cities - valid_base_ids
            if stale_res:
                self._selected_resource_cities -= stale_res
                changed = True

        if getattr(self, "_current_bld_city_id", None) is not None and self._current_bld_city_id not in valid_base_ids:
            self._current_bld_city_id = first_base_id
            if hasattr(self, "_render_bld_tree_from_plans"):
                self._render_bld_tree_from_plans(self._city_building_plans.get(first_base_id, []))

        # 2. Nghiên Cứu (chỉ Thành)
        if getattr(self, "_research_city_id", None) is not None and self._research_city_id not in valid_city_ids:
            self._research_city_id = first_city_id
            changed = True

        # 3. Bình Man (cả Thành và Doanh trại)
        if hasattr(self, "bm_base_configs") and isinstance(self.bm_base_configs, dict):
            stale_bm = [bid for bid in self.bm_base_configs if bid not in valid_base_ids]
            for bid in stale_bm:
                self.bm_base_configs.pop(bid, None)
                changed = True
            for bid, bcfg in self.bm_base_configs.items():
                bname = base_name_map.get(bid, "")
                if bname and bcfg.name != bname:
                    bcfg.name = bname
                    changed = True
                if bcfg.parent_city_id:
                    try:
                        pcid = int(str(bcfg.parent_city_id).strip())
                    except ValueError:
                        pcid = None
                    if pcid is None or pcid not in valid_city_ids:
                        bcfg.parent_city_id = str(first_city_id) if first_city_id is not None else ""
                        changed = True
                if bcfg.camp_id:
                    try:
                        camp_id = int(str(bcfg.camp_id).strip())
                    except ValueError:
                        camp_id = None
                    if camp_id is None or camp_id not in valid_base_ids:
                        bcfg.camp_id = ""
                        changed = True

        if getattr(self, "_current_bm_base_id", None) is not None and self._current_bm_base_id not in valid_base_ids:
            self._current_bm_base_id = first_base_id
            changed = True

        # 4. Chế Tạo Quân Giới (chỉ Thành)
        if hasattr(self, "craft_configs") and isinstance(self.craft_configs, dict):
            stale_craft = [cid for cid in self.craft_configs if cid not in valid_city_ids]
            for cid in stale_craft:
                self.craft_configs.pop(cid, None)
                changed = True

        # 4a. Nâng Cấp Quân Giới (chỉ Thành)
        if hasattr(self, "au_items") and isinstance(self.au_items, list):
            kept_au = [it for it in self.au_items if int(getattr(it, "city_id", 0) or 0) in valid_city_ids]
            if len(kept_au) != len(self.au_items):
                self.au_items = kept_au
                changed = True

        # 4b. Luyện Văn (chỉ Thành)
        if hasattr(self, "civil_leveling_configs") and isinstance(self.civil_leveling_configs, dict):
            stale_cl = [cid for cid in self.civil_leveling_configs if cid not in valid_city_ids]
            for cid in stale_cl:
                self.civil_leveling_configs.pop(cid, None)
                changed = True
            for cid, ccfg in self.civil_leveling_configs.items():
                cname = base_name_map.get(cid, "")
                if cname and getattr(ccfg, "name", "") != cname:
                    ccfg.name = cname
                    changed = True

        # 5. Tham chiếu chờ của Thảo Phạt / Niên Thú & Hậu Cần
        if getattr(self, "_pending_tp_city_id", None) is not None and self._pending_tp_city_id not in valid_base_ids:
            self._pending_tp_city_id = first_city_id if first_city_id is not None else first_base_id
            changed = True
        if getattr(self, "_pending_nt_city_id", None) is not None and self._pending_nt_city_id not in valid_city_ids:
            self._pending_nt_city_id = first_city_id
            changed = True
        if hasattr(self, "_market_xfer_orders") and isinstance(self._market_xfer_orders, list):
            kept_orders = [
                o for o in self._market_xfer_orders
                if o.get("from_city_id") in valid_city_ids and o.get("to_city_id") in valid_city_ids
            ]
            if len(kept_orders) != len(self._market_xfer_orders):
                self._market_xfer_orders = kept_orders
                changed = True
        if hasattr(self, "_res_xfer_orders") and isinstance(self._res_xfer_orders, list):
            kept_res_orders = [
                o for o in self._res_xfer_orders
                if o.get("from_city_id") in valid_city_ids
                and (o.get("dest_type") == "coord" or o.get("to_base_id") in valid_base_ids)
            ]
            if len(kept_res_orders) != len(self._res_xfer_orders):
                self._res_xfer_orders = kept_res_orders
                changed = True
        if getattr(self, "_pending_army_xfer_from_city_id", None) is not None and self._pending_army_xfer_from_city_id not in valid_city_ids:
            self._pending_army_xfer_from_city_id = None
            changed = True
        if getattr(self, "_pending_army_xfer_to_city_id", None) is not None and self._pending_army_xfer_to_city_id not in valid_city_ids:
            self._pending_army_xfer_to_city_id = None
            changed = True

        self._loaded_profile_city_names = dict(base_name_map)
        return changed

    def _save_unified_profile(self, filepath: Optional[Path] = None) -> Path:
        target = self._resolve_active_profile_target(filepath)
        profile_dict = self._collect_unified_profile()
        prof = Profile.from_dict(profile_dict)
        target = ProfileStore.save(prof, target)
        self._active_profile_path = target
        self._auto_save_dirty = False
        self._cancel_auto_save_timer()
        if hasattr(self, "profile_path_var"):
            self.profile_path_var.set(target.name)
        return target

    def _load_unified_profile(self, filepath: Optional[Path] = None) -> tuple[bool, str]:
        target = self._resolve_active_profile_target(filepath)
        if not target.exists():
            return False, f"Không tìm thấy file: {target.name}"
        try:
            prof = ProfileStore.load(target)
            with self._suppress_auto_save():
                sections = self._apply_unified_profile(prof.to_dict())
                if getattr(self, "roster", None) and getattr(self.roster, "bases", None):
                    if self._sync_state_with_roster(self.roster):
                        if hasattr(self, "bld_bases_tree"):
                            for iid in self.bld_bases_tree.get_children(""):
                                vals = list(self.bld_bases_tree.item(iid, "values"))
                                if len(vals) > 2:
                                    try:
                                        cid_int = int(iid)
                                        vals[0] = "☑" if cid_int in self._selected_building_cities else "☐"
                                        vals[1] = "☑" if cid_int in self._selected_resource_cities else "☐"
                                        vals[2] = "★" if self._research_city_id == cid_int else "☐"
                                        self.bld_bases_tree.item(iid, values=vals)
                                    except ValueError:
                                        pass
                        if hasattr(self, "_refresh_bm_bases_tree"):
                            self._refresh_bm_bases_tree()
                        if hasattr(self, "_refresh_craft_tree"):
                            self._refresh_craft_tree()
                if hasattr(self, "profile_path_var"):
                    self.profile_path_var.set(target.name)
            self._active_profile_path = target
            self._auto_save_dirty = False
            self._cancel_auto_save_timer()
            if hasattr(self, "profile_path_var"):
                self.profile_path_var.set(target.name)
            return True, f"Đã nạp thành công các phân hệ: {', '.join(sections)}"
        except Exception as e:
            return False, f"Lỗi đọc file cấu hình: {e}"

    def _save_unified_profile_dialog(self):
        msgbox = resolve_dashboard_symbol("messagebox", _default_messagebox)
        cur_name = (
            self.profile_path_var.get()
            if hasattr(self, "profile_path_var") and self.profile_path_var.get()
            else getattr(self, "default_profile_name", "")
        )
        fpath = filedialog.asksaveasfilename(
            title="Lưu Hồ Sơ Cấu Hình Tổng",
            defaultextension=".json",
            initialfile=cur_name,
            filetypes=[("JSON files", "*.json"), ("All files", "*.*")],
        )
        if fpath:
            p = self._save_unified_profile(Path(fpath))
            msgbox.showinfo("Thành công", f"Đã lưu hồ sơ cấu hình tổng vào:\n{p.name}")

    def _load_unified_profile_dialog(self):
        msgbox = resolve_dashboard_symbol("messagebox", _default_messagebox)
        fpath = filedialog.askopenfilename(
            title="Nạp Hồ Sơ Cấu Hình Tổng",
            filetypes=[("JSON files", "*.json"), ("All files", "*.*")],
        )
        if fpath:
            ok, msg = self._load_unified_profile(Path(fpath))
            if ok:
                msgbox.showinfo("Thành công", msg)
            else:
                msgbox.showerror("Lỗi", msg)
