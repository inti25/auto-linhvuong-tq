"""Tab con Thủ Quận Thành & Thủ Huyện Thành Liên Minh trên Desktop Tkinter (ADR-0062).

Chỉ hỗ trợ phạm vi cấp Thành viên (Member-only):
- Tab `🏰 Thủ Quận Thành`: hiển thị `Common.ashx?id=144`, tướng đã báo danh (`tag=1`),
  báo danh thủ công/tự động (`OPT.ashx?id=182`), tự dừng & khôi phục Bình Man / Thảo Phạt / Gọi Man.
- Tab `🏯 Thủ Huyện Thành`: tải DS từ `/Interfaces/Alliance_npc_cities.aspx`, Watchlist,
  quét `Common.ashx?id=18`, chi viện (`OPT.ashx?id=53 lType=2`) & triệu hồi (`OPT.ashx?id=40`).
"""

from __future__ import annotations

import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk
from typing import Any, Optional

from ..alliance_cities import (
    MIN_REINFORCE_TROOPS,
    AllianceCityCache,
    CountyAlarmState,
    CountyCitySummary,
    ShireEventState,
    ShireTroopEntry,
    dispatch_reinforce,
    enroll_shire_general,
    fetch_alliance_county_cities,
    fetch_county_alarm,
    fetch_county_defend_info,
    fetch_shire_eligible_generals,
    fetch_shire_enrolled_troops,
    fetch_shire_event,
    fetch_stationed_out_troops,
    preview_reinforce,
    recall_general,
    resolve_county_mid_to_nid,
)
from ..notifications import format_duration_hms
from ..profile import CountyDefenseConfig, ShireDefenseConfig
from ..tasks.base import CaptchaRequired
from ..tasks.county_defense import CountyDefenseTask, compute_county_window_status
from ..tasks.shire_defense import ShireDefenseTask
from .shared import BG, CARD, FG, MUTED, resolve_dashboard_symbol, safe_int_var


def _parse_int_csv(raw: str, default: list[int]) -> list[int]:
    out: list[int] = []
    for part in str(raw or "").replace(";", ",").split(","):
        s = part.strip()
        if s.lstrip("-").isdigit():
            val = int(s)
            if val > 0 and val not in out:
                out.append(val)
    return out or list(default)


class AllianceDefenseMixin:
    """Mixin giao diện & vòng lặp Thủ Quận Thành / Thủ Huyện Thành trên Dashboard Tkinter."""

    def _init_alliance_defense_state(self) -> None:
        if not hasattr(self, "_alliance_city_cache"):
            self._alliance_city_cache = AllianceCityCache()
        self._shire_running = False
        self._shire_stop_event = threading.Event()
        self._shire_state: Optional[ShireEventState] = None
        self._shire_enrolled: dict[int, list[ShireTroopEntry]] = {}
        self._shire_suspended_pve: Optional[dict[str, Any]] = None
        self._ad_internal_toggle = False
        self._sd_cfg_snapshot = ShireDefenseConfig()
        self._cd_cfg_snapshot = CountyDefenseConfig()
        self._ad_combat_cfg_snapshot = None
        self._desktop_pve_overlap_snapshot: dict[str, tuple[set[int], set[int]]] = {}

        self._county_running = False
        self._county_stop_event = threading.Event()
        self._county_cities: list[CountyCitySummary] = []
        self._county_alarms: dict[int, CountyAlarmState] = {}
        self._county_defends: dict[int, dict[str, Any]] = {}

    def _build_alliance_defense_tabs(self, notebook: ttk.Notebook) -> None:
        self._init_alliance_defense_state()

        shire_tab = tk.Frame(notebook, bg=BG)
        county_tab = tk.Frame(notebook, bg=BG)
        notebook.add(shire_tab, text="🏰 Thủ Quận Thành")
        notebook.add(county_tab, text="🏯 Thủ Huyện Thành")

        self._build_shire_tab_widgets(shire_tab)
        self._build_county_tab_widgets(county_tab)

    def _build_shire_tab_widgets(self, parent: tk.Widget) -> None:
        self.sd_alert_only_var = tk.BooleanVar(value=True)
        self.sd_auto_enroll_var = tk.BooleanVar(value=False)
        self.sd_auto_prov_var = tk.BooleanVar(value=False)
        self.sd_auto_battle_var = tk.BooleanVar(value=True)
        self.sd_join_atk_var = tk.BooleanVar(value=False)
        self.sd_pause_pve_var = tk.BooleanVar(value=True)
        self.sd_pause_lead_var = tk.StringVar(value="20")
        self.sd_pause_all_var = tk.BooleanVar(value=False)
        self.sd_max_gen_var = tk.StringVar(value="5")
        self.sd_min_troops_var = tk.StringVar(value="1000")
        self.sd_min_morale_var = tk.StringVar(value="80")
        self.sd_early_var = tk.StringVar(value="60, 30, 15")
        self.sd_closing_var = tk.StringVar(value="15, 5")
        self.sd_battle_alert_var = tk.StringVar(value="30, 10, 5")
        self.sd_targets_var = tk.StringVar(value="")
        self.sd_general_ids_var = tk.StringVar(value="")
        self.sd_base_ids_var = tk.StringVar(value="")
        self.sd_status_var = tk.StringVar(value="Đã dừng")

        top = tk.Frame(parent, bg=BG)
        top.pack(fill="x", padx=6, pady=4)
        ttk.Button(top, text="🔄 Tải trạng thái", style="Action.TButton", command=self._sd_refresh_async).pack(side="left", padx=(0, 6))
        self.sd_toggle_btn = ttk.Button(top, text="▶️ Bắt đầu Thủ Quận", style="Success.TButton", command=self._sd_toggle)
        self.sd_toggle_btn.pack(side="left", padx=(0, 8))
        ttk.Button(top, text="📝 Báo danh quận đang chọn", command=self._sd_enroll_selected).pack(side="left", padx=(0, 10))
        tk.Label(top, textvariable=self.sd_status_var, bg=BG, fg="#4da3ff", font=("Segoe UI", 9, "bold")).pack(side="left")

        cfg_box = ttk.LabelFrame(parent, text="Thiết lập Thủ Quận Thành (Thành viên)", style="Card.TLabelframe")
        cfg_box.pack(fill="x", padx=6, pady=3)

        r1 = tk.Frame(cfg_box, bg=CARD)
        r1.pack(fill="x", padx=6, pady=2)
        ttk.Checkbutton(r1, text="Chỉ cảnh báo sớm", variable=self.sd_alert_only_var).pack(side="left", padx=(0, 10))
        ttk.Checkbutton(r1, text="Tự báo danh (pha 2)", variable=self.sd_auto_enroll_var).pack(side="left", padx=(0, 10))
        ttk.Checkbutton(r1, text="Tự luyện sĩ khí", variable=self.sd_auto_prov_var).pack(side="left", padx=(0, 10))
        ttk.Checkbutton(r1, text="Tự đánh trận (hiệp 90s)", variable=self.sd_auto_battle_var).pack(side="left", padx=(0, 10))
        ttk.Checkbutton(r1, text="Tham gia cả công quận", variable=self.sd_join_atk_var).pack(side="left")

        r2 = tk.Frame(cfg_box, bg=CARD)
        r2.pack(fill="x", padx=6, pady=2)
        ttk.Checkbutton(r2, text="Tự dừng Bình Man / Thảo Phạt / Gọi Man trước", variable=self.sd_pause_pve_var).pack(side="left")
        ttk.Entry(r2, textvariable=self.sd_pause_lead_var, width=5).pack(side="left", padx=4)
        tk.Label(r2, text="phút (tự khôi phục sau event)", bg=CARD, fg=MUTED, font=("Segoe UI", 8)).pack(side="left", padx=(0, 10))
        ttk.Checkbutton(r2, text="Dừng cả 3 tác vụ", variable=self.sd_pause_all_var).pack(side="left")

        r3 = tk.Frame(cfg_box, bg=CARD)
        r3.pack(fill="x", padx=6, pady=2)
        tk.Label(r3, text="Tối đa:", bg=CARD, fg=FG).pack(side="left")
        ttk.Entry(r3, textvariable=self.sd_max_gen_var, width=4).pack(side="left", padx=(2, 8))
        tk.Label(r3, text="Binh ≥:", bg=CARD, fg=FG).pack(side="left")
        ttk.Entry(r3, textvariable=self.sd_min_troops_var, width=7).pack(side="left", padx=(2, 8))
        tk.Label(r3, text="Sĩ khí ≥:", bg=CARD, fg=FG).pack(side="left")
        ttk.Entry(r3, textvariable=self.sd_min_morale_var, width=5).pack(side="left", padx=(2, 8))
        tk.Label(r3, text="Cảnh báo sớm:", bg=CARD, fg=FG).pack(side="left")
        ttk.Entry(r3, textvariable=self.sd_early_var, width=12).pack(side="left", padx=(2, 8))
        tk.Label(r3, text="Đóng ĐK:", bg=CARD, fg=FG).pack(side="left")
        ttk.Entry(r3, textvariable=self.sd_closing_var, width=8).pack(side="left", padx=(2, 8))
        tk.Label(r3, text="Khai chiến:", bg=CARD, fg=FG).pack(side="left")
        ttk.Entry(r3, textvariable=self.sd_battle_alert_var, width=10).pack(side="left", padx=2)

        r4 = tk.Frame(cfg_box, bg=CARD)
        r4.pack(fill="x", padx=6, pady=(2, 4))
        tk.Label(r4, text="Lọc Quận ID:", bg=CARD, fg=FG).pack(side="left")
        ttk.Entry(r4, textvariable=self.sd_targets_var, width=14).pack(side="left", padx=(2, 8))
        tk.Label(r4, text="Căn cứ ID:", bg=CARD, fg=FG).pack(side="left")
        ttk.Entry(r4, textvariable=self.sd_base_ids_var, width=18).pack(side="left", padx=(2, 8))
        tk.Label(r4, text="Tướng ID:", bg=CARD, fg=FG).pack(side="left")
        ttk.Entry(r4, textvariable=self.sd_general_ids_var, width=22).pack(side="left", padx=2)

        cols = ("id", "name", "role", "owner", "challenger", "round", "enrolled")
        self.sd_tree = ttk.Treeview(parent, columns=cols, show="headings", height=7)
        for col, txt, w in (
            ("id", "ID", 60),
            ("name", "Quận thành", 110),
            ("role", "Vai trò", 90),
            ("owner", "LM sở hữu", 120),
            ("challenger", "Khiêu chiến", 120),
            ("round", "Hiệp kế", 70),
            ("enrolled", "Tướng đã báo danh (⭐=được chọn)", 260),
        ):
            self.sd_tree.heading(col, text=txt)
            self.sd_tree.column(col, width=w, anchor="center" if col != "enrolled" else "w")
        self.sd_tree.pack(fill="both", expand=True, padx=6, pady=4)

        self.ad_log = tk.Text(parent, height=6, bg="#161b22", fg="#e6edf3", font=("Consolas", 9), state="disabled")
        self.ad_log.pack(fill="x", padx=6, pady=(0, 6))

    def _build_county_tab_widgets(self, parent: tk.Widget) -> None:
        self.cd_alert_only_var = tk.BooleanVar(value=True)
        self.cd_auto_reinf_var = tk.BooleanVar(value=False)
        self.cd_auto_battle_var = tk.BooleanVar(value=True)
        self.cd_auto_recall_var = tk.BooleanVar(value=True)
        self.cd_recall_grace_var = tk.StringVar(value="8")
        self.cd_in_time_var = tk.BooleanVar(value=True)
        self.cd_source_base_var = tk.StringVar(value="")
        self.cd_general_ids_var = tk.StringVar(value="")
        self.cd_watchlist_var = tk.StringVar(value="")
        self.cd_min_troops_var = tk.StringVar(value="10000")
        self.cd_min_morale_var = tk.StringVar(value="80")
        self.cd_max_travel_var = tk.StringVar(value="60")
        self.cd_max_fee_var = tk.StringVar(value="0")
        self.cd_alert_map_var = tk.BooleanVar(value=False)
        self.cd_alert_sup_var = tk.BooleanVar(value=False)
        self.cd_win_alert_var = tk.StringVar(value="30, 10")
        self.cd_int_normal_var = tk.StringVar(value="300")
        self.cd_int_window_var = tk.StringVar(value="45")
        self.cd_status_var = tk.StringVar(value="Đã dừng")

        top = tk.Frame(parent, bg=BG)
        top.pack(fill="x", padx=6, pady=4)
        ttk.Button(top, text="🔄 Tải DS Huyện LM", style="Action.TButton", command=self._cd_load_cities_async).pack(side="left", padx=(0, 6))
        ttk.Button(top, text="🔍 Quét Watchlist", command=self._cd_check_watchlist_async).pack(side="left", padx=(0, 6))
        ttk.Button(top, text="🛡️ Chi viện huyện chọn", command=self._cd_reinforce_selected).pack(side="left", padx=(0, 6))
        ttk.Button(top, text="↩️ Triệu hồi", command=self._cd_recall_now).pack(side="left", padx=(0, 6))
        self.cd_toggle_btn = ttk.Button(top, text="▶️ Bắt đầu Thủ Huyện", style="Success.TButton", command=self._cd_toggle)
        self.cd_toggle_btn.pack(side="left", padx=(0, 8))
        tk.Label(top, textvariable=self.cd_status_var, bg=BG, fg="#4da3ff", font=("Segoe UI", 9, "bold")).pack(side="left")

        cfg_box = ttk.LabelFrame(parent, text="Thiết lập Thủ Huyện Thành (Watchlist)", style="Card.TLabelframe")
        cfg_box.pack(fill="x", padx=6, pady=3)

        r1 = tk.Frame(cfg_box, bg=CARD)
        r1.pack(fill="x", padx=6, pady=2)
        ttk.Checkbutton(r1, text="Chỉ cảnh báo", variable=self.cd_alert_only_var).pack(side="left", padx=(0, 8))
        ttk.Checkbutton(r1, text="Tự chi viện", variable=self.cd_auto_reinf_var).pack(side="left", padx=(0, 8))
        ttk.Checkbutton(r1, text="Tự đánh trận", variable=self.cd_auto_battle_var).pack(side="left", padx=(0, 8))
        ttk.Checkbutton(r1, text="Tự triệu hồi sau", variable=self.cd_auto_recall_var).pack(side="left")
        ttk.Entry(r1, textvariable=self.cd_recall_grace_var, width=4).pack(side="left", padx=2)
        tk.Label(r1, text="phút", bg=CARD, fg=MUTED).pack(side="left", padx=(0, 8))
        ttk.Checkbutton(r1, text="Chỉ đi nếu kịp giờ", variable=self.cd_in_time_var).pack(side="left")

        r2 = tk.Frame(cfg_box, bg=CARD)
        r2.pack(fill="x", padx=6, pady=2)
        tk.Label(r2, text="Căn cứ ID:", bg=CARD, fg=FG).pack(side="left")
        ttk.Entry(r2, textvariable=self.cd_source_base_var, width=8).pack(side="left", padx=(2, 8))
        tk.Label(r2, text="Binh ≥:", bg=CARD, fg=FG).pack(side="left")
        ttk.Entry(r2, textvariable=self.cd_min_troops_var, width=7).pack(side="left", padx=(2, 8))
        tk.Label(r2, text="Sĩ khí ≥:", bg=CARD, fg=FG).pack(side="left")
        ttk.Entry(r2, textvariable=self.cd_min_morale_var, width=5).pack(side="left", padx=(2, 8))
        tk.Label(r2, text="Nhắc giờ mở:", bg=CARD, fg=FG).pack(side="left")
        ttk.Entry(r2, textvariable=self.cd_win_alert_var, width=8).pack(side="left", padx=(2, 8))
        tk.Label(r2, text="Tướng ID:", bg=CARD, fg=FG).pack(side="left")
        ttk.Entry(r2, textvariable=self.cd_general_ids_var, width=20).pack(side="left", padx=2)

        r3 = tk.Frame(cfg_box, bg=CARD)
        r3.pack(fill="x", padx=6, pady=2)
        tk.Label(r3, text="Hành quân ≤ (phút):", bg=CARD, fg=FG).pack(side="left")
        ttk.Entry(r3, textvariable=self.cd_max_travel_var, width=5).pack(side="left", padx=(2, 8))
        tk.Label(r3, text="Phí ≤ (0=∞):", bg=CARD, fg=FG).pack(side="left")
        ttk.Entry(r3, textvariable=self.cd_max_fee_var, width=8).pack(side="left", padx=(2, 8))
        tk.Label(r3, text="Quét thường/chiến (s):", bg=CARD, fg=FG).pack(side="left")
        ttk.Entry(r3, textvariable=self.cd_int_normal_var, width=5).pack(side="left", padx=(2, 2))
        tk.Label(r3, text="/", bg=CARD, fg=MUTED).pack(side="left")
        ttk.Entry(r3, textvariable=self.cd_int_window_var, width=4).pack(side="left", padx=(2, 8))
        ttk.Checkbutton(r3, text="Nhắc Cướp Địa Đồ", variable=self.cd_alert_map_var).pack(side="left", padx=(0, 8))
        ttk.Checkbutton(r3, text="Nhắc Cướp Lương Đạo", variable=self.cd_alert_sup_var).pack(side="left")

        r4 = tk.Frame(cfg_box, bg=CARD)
        r4.pack(fill="x", padx=6, pady=(2, 4))
        tk.Label(r4, text="Watchlist (nid, cách dấu phẩy):", bg=CARD, fg=FG).pack(side="left")
        ttk.Entry(r4, textvariable=self.cd_watchlist_var, width=40).pack(side="left", padx=(4, 8))
        ttk.Button(r4, text="+ Thêm huyện chọn", command=self._cd_add_selected_to_watchlist).pack(side="left")

        cols = ("nid", "state", "coords", "gov", "wall", "alarm")
        self.cd_tree = ttk.Treeview(parent, columns=cols, show="headings", height=10)
        for col, txt, w in (
            ("nid", "NID", 70),
            ("state", "Châu", 100),
            ("coords", "Tọa độ", 110),
            ("gov", "Huyện nha", 80),
            ("wall", "Tường", 80),
            ("alarm", "Quân tình / Thành phòng", 260),
        ):
            self.cd_tree.heading(col, text=txt)
            self.cd_tree.column(col, width=w, anchor="center" if col != "alarm" else "w")
        self.cd_tree.pack(fill="both", expand=True, padx=6, pady=4)

    def _append_ad_log(self, msg: str) -> None:
        def _do():
            if not hasattr(self, "ad_log"):
                return
            self.ad_log.configure(state="normal")
            self.ad_log.insert("end", f"{msg}\n")
            self.ad_log.see("end")
            self.ad_log.configure(state="disabled")
        try:
            self.after(0, _do)
        except Exception:
            pass

    def _collect_alliance_defense_profile_dict(self) -> dict[str, Any]:
        return {
            "shire": ShireDefenseConfig(
                enabled=bool(getattr(self, "_shire_running", False)),
                alert_only=bool(self.sd_alert_only_var.get()) if hasattr(self, "sd_alert_only_var") else True,
                join_attack_events=bool(self.sd_join_atk_var.get()) if hasattr(self, "sd_join_atk_var") else False,
                auto_enroll=bool(self.sd_auto_enroll_var.get()) if hasattr(self, "sd_auto_enroll_var") else False,
                auto_provision=bool(self.sd_auto_prov_var.get()) if hasattr(self, "sd_auto_prov_var") else False,
                auto_battle=bool(self.sd_auto_battle_var.get()) if hasattr(self, "sd_auto_battle_var") else True,
                selected_base_ids=_parse_int_csv(self.sd_base_ids_var.get(), []) if hasattr(self, "sd_base_ids_var") else [],
                general_ids=_parse_int_csv(self.sd_general_ids_var.get(), []) if hasattr(self, "sd_general_ids_var") else [],
                target_shire_ids=_parse_int_csv(self.sd_targets_var.get(), []) if hasattr(self, "sd_targets_var") else [],
                max_generals_per_shire=safe_int_var(getattr(self, "sd_max_gen_var", None), 5),
                min_troops=safe_int_var(getattr(self, "sd_min_troops_var", None), 1000),
                min_morale=safe_int_var(getattr(self, "sd_min_morale_var", None), 80),
                early_alert_minutes=_parse_int_csv(self.sd_early_var.get(), [60, 30, 15]) if hasattr(self, "sd_early_var") else [60, 30, 15],
                closing_alert_minutes=_parse_int_csv(self.sd_closing_var.get(), [15, 5]) if hasattr(self, "sd_closing_var") else [15, 5],
                battle_alert_minutes=_parse_int_csv(self.sd_battle_alert_var.get(), [30, 10, 5]) if hasattr(self, "sd_battle_alert_var") else [30, 10, 5],
                pause_pve_for_shire_defense=bool(self.sd_pause_pve_var.get()) if hasattr(self, "sd_pause_pve_var") else True,
                pause_pve_lead_minutes=safe_int_var(getattr(self, "sd_pause_lead_var", None), 20),
                pause_all_pve_on_shire_defense=bool(self.sd_pause_all_var.get()) if hasattr(self, "sd_pause_all_var") else False,
            ).__dict__,
            "county": CountyDefenseConfig(
                enabled=bool(getattr(self, "_county_running", False)),
                alert_only=bool(self.cd_alert_only_var.get()) if hasattr(self, "cd_alert_only_var") else True,
                watchlist_nids=_parse_int_csv(self.cd_watchlist_var.get(), []) if hasattr(self, "cd_watchlist_var") else [],
                poll_interval_normal_sec=safe_int_var(getattr(self, "cd_int_normal_var", None), 300),
                poll_interval_window_sec=safe_int_var(getattr(self, "cd_int_window_var", None), 45),
                window_early_alert_minutes=_parse_int_csv(self.cd_win_alert_var.get(), [30, 10]) if hasattr(self, "cd_win_alert_var") else [30, 10],
                alert_map_rob_window=bool(self.cd_alert_map_var.get()) if hasattr(self, "cd_alert_map_var") else False,
                alert_supply_rob_window=bool(self.cd_alert_sup_var.get()) if hasattr(self, "cd_alert_sup_var") else False,
                auto_reinforce=bool(self.cd_auto_reinf_var.get()) if hasattr(self, "cd_auto_reinf_var") else False,
                auto_battle=bool(self.cd_auto_battle_var.get()) if hasattr(self, "cd_auto_battle_var") else True,
                auto_recall=bool(self.cd_auto_recall_var.get()) if hasattr(self, "cd_auto_recall_var") else True,
                recall_grace_minutes=safe_int_var(getattr(self, "cd_recall_grace_var", None), 8),
                source_base_id=safe_int_var(getattr(self, "cd_source_base_var", None), 0) or None,
                general_ids=_parse_int_csv(self.cd_general_ids_var.get(), []) if hasattr(self, "cd_general_ids_var") else [],
                min_troops=max(10000, safe_int_var(getattr(self, "cd_min_troops_var", None), 10000)),
                min_morale=safe_int_var(getattr(self, "cd_min_morale_var", None), 80),
                max_travel_minutes=safe_int_var(getattr(self, "cd_max_travel_var", None), 60),
                max_money_fee=max(0, safe_int_var(getattr(self, "cd_max_fee_var", None), 0)),
                only_if_arrives_in_time=bool(self.cd_in_time_var.get()) if hasattr(self, "cd_in_time_var") else True,
            ).__dict__,
        }

    def _apply_alliance_defense_profile_dict(self, data: dict[str, Any]) -> None:
        if not isinstance(data, dict):
            return
        sh = ShireDefenseConfig.from_dict(data.get("shire"))
        if hasattr(self, "sd_alert_only_var"):
            self.sd_alert_only_var.set(sh.alert_only)
            self.sd_auto_enroll_var.set(sh.auto_enroll)
            self.sd_auto_prov_var.set(sh.auto_provision)
            self.sd_auto_battle_var.set(sh.auto_battle)
            self.sd_join_atk_var.set(sh.join_attack_events)
            self.sd_pause_pve_var.set(sh.pause_pve_for_shire_defense)
            self.sd_pause_lead_var.set(str(sh.pause_pve_lead_minutes))
            self.sd_pause_all_var.set(sh.pause_all_pve_on_shire_defense)
            self.sd_max_gen_var.set(str(sh.max_generals_per_shire))
            self.sd_min_troops_var.set(str(sh.min_troops))
            self.sd_min_morale_var.set(str(sh.min_morale))
            self.sd_early_var.set(", ".join(str(x) for x in sh.early_alert_minutes))
            self.sd_closing_var.set(", ".join(str(x) for x in sh.closing_alert_minutes))
            self.sd_battle_alert_var.set(", ".join(str(x) for x in sh.battle_alert_minutes))
            self.sd_targets_var.set(", ".join(str(x) for x in sh.target_shire_ids))
            self.sd_base_ids_var.set(", ".join(str(x) for x in sh.selected_base_ids))
            self.sd_general_ids_var.set(", ".join(str(x) for x in sh.general_ids))
        ct = CountyDefenseConfig.from_dict(data.get("county"))
        if hasattr(self, "cd_alert_only_var"):
            self.cd_alert_only_var.set(ct.alert_only)
            self.cd_auto_reinf_var.set(ct.auto_reinforce)
            self.cd_auto_battle_var.set(ct.auto_battle)
            self.cd_auto_recall_var.set(ct.auto_recall)
            self.cd_recall_grace_var.set(str(ct.recall_grace_minutes))
            self.cd_in_time_var.set(ct.only_if_arrives_in_time)
            self.cd_source_base_var.set(str(ct.source_base_id or ""))
            self.cd_min_troops_var.set(str(ct.min_troops))
            self.cd_min_morale_var.set(str(ct.min_morale))
            self.cd_max_travel_var.set(str(ct.max_travel_minutes))
            self.cd_max_fee_var.set(str(ct.max_money_fee))
            self.cd_alert_map_var.set(ct.alert_map_rob_window)
            self.cd_alert_sup_var.set(ct.alert_supply_rob_window)
            self.cd_win_alert_var.set(", ".join(str(x) for x in ct.window_early_alert_minutes))
            self.cd_int_normal_var.set(str(ct.poll_interval_normal_sec))
            self.cd_int_window_var.set(str(ct.poll_interval_window_sec))
            self.cd_general_ids_var.set(", ".join(str(x) for x in ct.general_ids))
            self.cd_watchlist_var.set(", ".join(str(x) for x in ct.watchlist_nids))
        self._refresh_ad_config_snapshots()

    def _refresh_ad_config_snapshots(self) -> None:
        """Chụp snapshot cấu hình trên Tk main thread để worker thread đọc an toàn."""
        try:
            d = self._collect_alliance_defense_profile_dict()
            self._sd_cfg_snapshot = ShireDefenseConfig.from_dict(d["shire"])
            self._cd_cfg_snapshot = CountyDefenseConfig.from_dict(d["county"])
        except Exception:
            pass
        try:
            if hasattr(self, "_build_combat_config"):
                self._ad_combat_cfg_snapshot = self._build_combat_config()
        except Exception:
            pass
        overlap: dict[str, tuple[set[int], set[int]]] = {}
        try:
            if hasattr(self, "_collect_thao_phat_profile_dict"):
                tp = self._collect_thao_phat_profile_dict()
                overlap["thaophat"] = ({int(tp["city_id"])} if tp.get("city_id") else set(), {int(g) for g in (tp.get("generals") or [])})
            if hasattr(self, "_collect_goi_man_profile_dict"):
                gm = self._collect_goi_man_profile_dict()
                overlap["goiman"] = ({int(gm["city_id"])} if gm.get("city_id") else set(), {int(g) for g in (gm.get("generals") or [])})
            bm_bases: set[int] = set()
            bm_gens: set[int] = set()
            for bid, bcfg in (getattr(self, "bm_base_configs", None) or {}).items():
                if getattr(bcfg, "enabled", False):
                    bm_bases.add(int(bid))
                    bm_gens.update(int(g) for g in (getattr(bcfg, "generals", None) or []))
            overlap["binhman"] = (bm_bases, bm_gens)
        except Exception:
            pass
        self._desktop_pve_overlap_snapshot = overlap

    def _sd_render_state(self, st: ShireEventState, enrolled: dict[int, list[ShireTroopEntry]]) -> None:
        if not hasattr(self, "sd_tree"):
            return
        self.sd_tree.delete(*self.sd_tree.get_children(""))
        for s in st.shires:
            role = "PHẢI THỦ" if s.is_defending(st.ally_id, st.event_type) else ("CÔNG" if s.is_attacking(st.ally_id, st.event_type) else "-")
            en = enrolled.get(s.npccity_id, [])
            en_txt = ", ".join(f"{t.hero_name}{' ⭐' if t.selected else ''}" for t in en) or "-"
            self.sd_tree.insert("", "end", iid=str(s.npccity_id), values=(
                s.npccity_id, s.name, role, s.owner_ally_name or "-",
                s.challenger_ally_name or ("Châu binh NPC" if st.event_type == 3 else "-"),
                f"{s.next_round_left}s" if s.next_round_left > 0 else "-",
                en_txt,
            ))

    def _sd_refresh_async(self) -> None:
        def _worker():
            try:
                st = fetch_shire_event(self.gateway, cache=self._alliance_city_cache, force=True)
                if not st:
                    self._append_ad_log("⚠️ Không đọc được trạng thái Quận thành.")
                    return
                en_map: dict[int, list[ShireTroopEntry]] = {}
                for sh in st.joinable_shires():
                    tr = fetch_shire_enrolled_troops(self.gateway, sh.npccity_id)
                    if tr is not None:
                        en_map[sh.npccity_id] = tr
                self._shire_state = st
                self._shire_enrolled = en_map
                self.after(0, lambda: self._sd_render_state(st, en_map))
                self.after(0, lambda: self.sd_status_var.set(f"Pha {st.stage} | Còn {format_duration_hms(st.left_seconds)}"))
            except Exception as exc:
                self._append_ad_log(f"❌ Lỗi tải Quận thành: {exc}")
        threading.Thread(target=_worker, daemon=True).start()

    def _sd_enroll_selected(self) -> None:
        mb = resolve_dashboard_symbol("messagebox", messagebox)
        sel = self.sd_tree.selection() if hasattr(self, "sd_tree") else ()
        if not sel:
            mb.showwarning("Thiếu lựa chọn", "Vui lòng chọn 1 Quận thành trong bảng.")
            return
        sid = int(sel[0])
        hids = _parse_int_csv(self.sd_general_ids_var.get(), [])
        if not hids:
            mb.showwarning("Thiếu tướng", "Vui lòng nhập Tướng ID (cách nhau dấu phẩy).")
            return

        def _worker():
            for hid in hids[:5]:
                ok, _, err = enroll_shire_general(self.gateway, sid, hid)
                self._append_ad_log(f"✅ Báo danh tướng #{hid} → #{sid}" if ok else f"⚠️ Lỗi báo danh #{hid}: {err}")
            self._sd_refresh_async()
        threading.Thread(target=_worker, daemon=True).start()

    def _desktop_is_pve_running(self, task_name: str) -> bool:
        if task_name == "binhman":
            runner = getattr(self, "_bm_runner", None)
            return bool(runner is not None and runner.is_alive())
        if task_name == "goiman":
            runner = getattr(self, "_gm_runner", None)
            return bool(runner is not None and runner.is_alive())
        if task_name == "thaophat":
            return bool(getattr(self, "_tp_running", False))
        return False

    def _desktop_toggle_pve(self, task_name: str) -> None:
        self._ad_internal_toggle = True
        try:
            if task_name == "binhman" and hasattr(self, "_toggle_binhman"):
                self._toggle_binhman()
            elif task_name == "goiman" and hasattr(self, "_toggle_goiman"):
                self._toggle_goiman()
            elif task_name == "thaophat" and hasattr(self, "_toggle_tp"):
                self._toggle_tp()
        finally:
            self._ad_internal_toggle = False

    def _on_desktop_manual_pve_toggle(self, task_name: str) -> None:
        snap = getattr(self, "_shire_suspended_pve", None)
        if snap and task_name in snap.get("tasks", []):
            remaining = [t for t in snap["tasks"] if t != task_name]
            self._shire_suspended_pve = {**snap, "tasks": remaining} if remaining else None

    def _desktop_overlapping_pve_tasks(self, running: list[str], cfg: ShireDefenseConfig) -> list[str]:
        if cfg.pause_all_pve_on_shire_defense:
            return list(running)
        target_bases = {int(b) for b in (cfg.selected_base_ids or [])}
        target_gens = {int(g) for g in (cfg.general_ids or [])}
        if not target_bases and not target_gens:
            return list(running)
        snap = getattr(self, "_desktop_pve_overlap_snapshot", None) or {}
        out: list[str] = []
        for t in running:
            bases, gens = snap.get(t, (set(), set()))
            if (target_gens and (target_gens & gens)) or (target_bases and (target_bases & bases)):
                out.append(t)
        return out

    def _desktop_suspend_pve_for_shire(self, event_key: str, cfg: ShireDefenseConfig) -> list[str]:
        if self._shire_suspended_pve and self._shire_suspended_pve.get("event_key") == event_key:
            return []
        running = [t for t in ("binhman", "thaophat", "goiman") if self._desktop_is_pve_running(t)]
        to_stop = self._desktop_overlapping_pve_tasks(running, cfg)
        if not to_stop:
            return []
        self._shire_suspended_pve = {"tasks": to_stop, "event_key": event_key, "suspended_at": time.time()}

        def _stop_on_ui() -> None:
            for t in to_stop:
                try:
                    if self._desktop_is_pve_running(t):
                        self._desktop_toggle_pve(t)
                except Exception as exc:
                    self._append_ad_log(f"⚠️ Lỗi tạm dừng {t}: {exc}")

        try:
            self.after(0, _stop_on_ui)
        except Exception:
            pass
        self._append_ad_log(f"⏸️ Đã tạm dừng {', '.join(to_stop)} để Thủ Quận Thành.")
        return to_stop

    def _desktop_restore_pve_after_shire(self) -> list[str]:
        snap = self._shire_suspended_pve
        if not snap:
            return []
        self._shire_suspended_pve = None
        tasks = list(snap.get("tasks", []))

        def _resume_on_ui() -> None:
            for t in tasks:
                try:
                    if not self._desktop_is_pve_running(t):
                        self._desktop_toggle_pve(t)
                except Exception as exc:
                    self._append_ad_log(f"⚠️ Lỗi khôi phục {t}: {exc}")

        try:
            self.after(0, _resume_on_ui)
        except Exception:
            pass
        self._append_ad_log(f"▶️ Sự kiện Thủ Quận đã kết thúc — đã khôi phục: {', '.join(tasks)}")
        return tasks

    def _sd_toggle(self) -> None:
        if self._shire_running:
            self._shire_stop_event.set()
            self._shire_running = False
            self.sd_toggle_btn.configure(text="▶️ Bắt đầu Thủ Quận", style="Success.TButton")
            self.sd_status_var.set("Đã dừng")
            return
        self._refresh_ad_config_snapshots()
        stop_evt = threading.Event()
        self._shire_stop_event = stop_evt
        self._shire_running = True
        self.sd_toggle_btn.configure(text="⏹️ Dừng Thủ Quận", style="Danger.TButton")
        task = ShireDefenseTask(
            gateway=self.gateway,
            account_key=f"{getattr(self, 'username', '')} @ S{getattr(self, 'server_id', 0)}",
            get_config=lambda: self._sd_cfg_snapshot,
            get_notification_config=lambda: self.notification_config,
            get_combat_config=lambda: self._ad_combat_cfg_snapshot,
            get_base_ids=lambda: [b.id for b in getattr(getattr(self, "roster", None), "bases", [])],
            suspend_pve_cb=self._desktop_suspend_pve_for_shire,
            restore_pve_cb=self._desktop_restore_pve_after_shire,
            cache=self._alliance_city_cache,
            log_cb=self._append_ad_log,
            on_state_cb=lambda st, en: self.after(0, lambda: self._sd_render_state(st, en)),
            on_status_cb=lambda txt: self.after(0, lambda: self.sd_status_var.set(txt)),
        )

        def _runner():
            try:
                task.run_loop(stop_evt)
            finally:
                if self._shire_stop_event is stop_evt:
                    self._shire_running = False
                    self.after(0, lambda: self.sd_toggle_btn.configure(text="▶️ Bắt đầu Thủ Quận", style="Success.TButton"))
        threading.Thread(target=_runner, daemon=True).start()

    def _cd_render_cities(self) -> None:
        if not hasattr(self, "cd_tree"):
            return
        self.cd_tree.delete(*self.cd_tree.get_children(""))
        for c in self._county_cities[:120]:
            al = self._county_alarms.get(c.nid) if c.nid > 0 else None
            df = self._county_defends.get(c.nid) if c.nid > 0 else None
            info_parts = []
            if df:
                info_parts.append(f"Tường {df['wall_level']} ({df['current']}/{df['max']})")
            if al:
                info_parts.append(f"🚨 Địch {len(al.marches)} | Trận #{al.battle_id}" if al.under_attack else "An toàn")
            self.cd_tree.insert("", "end", iid=str(c.mid), values=(
                c.nid if c.nid > 0 else f"mid:{c.mid}",
                c.state_name,
                f"({c.x},{c.y})",
                c.gov_level,
                c.wall_level,
                " | ".join(info_parts) or "-",
            ))

    def _cd_load_cities_async(self) -> None:
        def _worker():
            items = fetch_alliance_county_cities(self.gateway, cache=self._alliance_city_cache, force=True)
            if items is None:
                self._append_ad_log("⚠️ Không tải được danh sách Huyện thành LM.")
                return
            self._county_cities = items
            self.after(0, self._cd_render_cities)
            self._append_ad_log(f"✅ Đã tải {len(items)} Huyện thành liên minh.")
        threading.Thread(target=_worker, daemon=True).start()

    def _cd_add_selected_to_watchlist(self) -> None:
        sel = self.cd_tree.selection() if hasattr(self, "cd_tree") else ()
        if not sel:
            return
        mid = int(sel[0])

        def _worker():
            nid = resolve_county_mid_to_nid(self.gateway, mid, cache=self._alliance_city_cache)
            if nid <= 0:
                self._append_ad_log(f"⚠️ Không giải được nid cho mid={mid}")
                return
            for c in self._county_cities:
                if c.mid == mid:
                    c.nid = nid
                    break
            cur = _parse_int_csv(self.cd_watchlist_var.get(), [])
            if nid not in cur:
                cur.append(nid)
                self.after(0, lambda: self.cd_watchlist_var.set(", ".join(str(x) for x in cur)))
            self.after(0, self._cd_render_cities)
        threading.Thread(target=_worker, daemon=True).start()

    def _cd_check_watchlist_async(self) -> None:
        watch = _parse_int_csv(self.cd_watchlist_var.get(), [])

        def _worker():
            for nid in watch:
                al = fetch_county_alarm(self.gateway, nid, cache=self._alliance_city_cache, force=True)
                if al:
                    self._county_alarms[nid] = al
                df = fetch_county_defend_info(self.gateway, nid)
                if df:
                    self._county_defends[nid] = df
            self.after(0, self._cd_render_cities)
        threading.Thread(target=_worker, daemon=True).start()

    def _cd_reinforce_selected(self) -> None:
        mb = resolve_dashboard_symbol("messagebox", messagebox)
        sel = self.cd_tree.selection() if hasattr(self, "cd_tree") else ()
        if not sel:
            mb.showwarning("Thiếu lựa chọn", "Vui lòng chọn 1 Huyện thành trong bảng.")
            return
        mid = int(sel[0])
        origin_id = safe_int_var(self.cd_source_base_var, 0)
        gens = _parse_int_csv(self.cd_general_ids_var.get(), [])
        if origin_id <= 0 or not gens:
            mb.showwarning("Thiếu thông tin", "Vui lòng nhập Căn cứ ID và Tướng ID.")
            return
        self._refresh_ad_config_snapshots()
        cfg = self._cd_cfg_snapshot
        target_city = next((c for c in self._county_cities if c.mid == mid), None)
        x, y = (target_city.x, target_city.y) if target_city else (0, 0)

        def _worker():
            if not (x or y):
                self._append_ad_log(f"❌ Không tìm thấy tọa độ cho Huyện thành mid={mid}.")
                return
            min_req = max(MIN_REINFORCE_TROOPS, int(cfg.min_troops))
            validated: list[int] = []
            total_fee = 0
            for i in range(0, len(gens), 3):
                batch = gens[i:i + 3]
                pv, ret, perr = preview_reinforce(self.gateway, origin_id, x, y, batch)
                if pv is None:
                    self._append_ad_log(f"❌ Lỗi xem trước chi viện (ret={ret}): {perr}")
                    return
                total_fee += int(pv.money_fee or 0)
                if cfg.max_money_fee > 0 and total_fee > cfg.max_money_fee:
                    self._append_ad_log(f"⏭️ Hủy chi viện: phí {total_fee:,} vượt hạn mức {cfg.max_money_fee:,}.")
                    return
                if pv.generals:
                    ok_batch = [
                        g["hero_id"]
                        for g in pv.generals
                        if (g["infantry"] + g["cavalry"] + g["bowman"] + g["mangonel"]) >= min_req
                        and g["morale"] >= cfg.min_morale
                    ]
                    if not ok_batch:
                        self._append_ad_log(f"⏭️ Hủy chi viện: không có tướng đạt ≥ {min_req:,} binh & sĩ khí ≥ {cfg.min_morale}.")
                        return
                    validated.extend(ok_batch)
                else:
                    validated.extend(batch)
            ok, _, err = dispatch_reinforce(self.gateway, origin_id, mid, validated)
            self._append_ad_log(
                f"🛡️ Đã gửi chi viện {len(validated)} tướng (phí {total_fee:,})!"
                if ok
                else f"❌ Lỗi chi viện: {err}"
            )
        threading.Thread(target=_worker, daemon=True).start()

    def _cd_recall_now(self) -> None:
        origin_id = safe_int_var(self.cd_source_base_var, 0)
        if origin_id <= 0:
            return

        def _worker():
            troops = fetch_stationed_out_troops(self.gateway, origin_id) or []
            for st in troops:
                ok, _, err = recall_general(self.gateway, st.general_id, origin_id)
                self._append_ad_log(f"↩️ Triệu hồi [{st.general_name}]: {'OK' if ok else err}")
        threading.Thread(target=_worker, daemon=True).start()

    def _cd_toggle(self) -> None:
        if self._county_running:
            self._county_stop_event.set()
            self._county_running = False
            self.cd_toggle_btn.configure(text="▶️ Bắt đầu Thủ Huyện", style="Success.TButton")
            self.cd_status_var.set("Đã dừng")
            return
        self._refresh_ad_config_snapshots()
        stop_evt = threading.Event()
        self._county_stop_event = stop_evt
        self._county_running = True
        self.cd_toggle_btn.configure(text="⏹️ Dừng Thủ Huyện", style="Danger.TButton")

        def _coords(nid: int) -> tuple[int, int, int, str]:
            for c in self._county_cities:
                if c.nid == nid:
                    return c.mid, c.x, c.y, f"{c.state_name} ({c.x},{c.y})"
            return 0, 0, 0, f"Huyện #{nid}"

        task = CountyDefenseTask(
            gateway=self.gateway,
            account_key=f"{getattr(self, 'username', '')} @ S{getattr(self, 'server_id', 0)}",
            get_config=lambda: self._cd_cfg_snapshot,
            get_notification_config=lambda: self.notification_config,
            get_combat_config=lambda: self._ad_combat_cfg_snapshot,
            get_county_coords=_coords,
            cache=self._alliance_city_cache,
            log_cb=self._append_ad_log,
            on_alarms_cb=lambda als: (self._county_alarms.update(als), self.after(0, self._cd_render_cities)),
            on_status_cb=lambda txt: self.after(0, lambda: self.cd_status_var.set(txt)),
        )

        def _runner():
            try:
                task.run_loop(stop_evt)
            finally:
                if self._county_stop_event is stop_evt:
                    self._county_running = False
                    self.after(0, lambda: self.cd_toggle_btn.configure(text="▶️ Bắt đầu Thủ Huyện", style="Success.TButton"))
        threading.Thread(target=_runner, daemon=True).start()
