"""Tab Gọi Man & Vong Linh trên giao diện Dashboard."""

from contextlib import nullcontext
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk
from typing import Optional

from ..generals import auto_swap_low_stamina_tacticians, parse_stamina_threshold
from ..helper_caller import HelperCallerSession, canonical_account_key
from ..locks import TargetLocks
from ..paths import get_data_dir
from ..roster import fetch_roster as _default_fetch_roster
from ..scan import Scanner
from ..security import CredentialVault, VaultError, resolve_or_create_vault_key
from ..tasks.base import CaptchaRequired, TaskContext
from ..tasks.binh_man import MAN_TARGET_OPTIONS
from ..tasks.goi_man import VONG_LINH, DestTileRotator, GoiMan
from ..tasks.morale import MoraleTrainer as _DefaultMoraleTrainer
from ..tasks.thao_phat import ERROR_MESSAGES, TargetArmy
from ..troops import format_morale_blocked_generals, partition_morale_blocked_generals
from ..battle import ATTACK_ACTION_COMBO_OPTIONS
from ..world_map_index import get_world_map_index, reset_world_map_index
from .runners import GoiManAutoRunner
from .shared import (
    BG,
    CARD,
    FG,
    MultiSelectDropdown,
    _LegacyComboAdapter,
    apply_action_mode_widgets,
    format_army_cells,
    resolve_dashboard_symbol,
    sync_action_mode_from_combo,
)


class GoiManMixin:
    """Quản lý giao diện, cấu hình hồ sơ và tác vụ Gọi Man / Vong Linh."""

    def _collect_goi_man_profile_dict(self) -> dict:
        gm_city_id = None
        if hasattr(self, "gm_city_combo") and self.roster and self.roster.cities:
            gm_idx = self.gm_city_combo.current()
            if 0 <= gm_idx < len(self.roster.cities):
                gm_city_id = self.roster.cities[gm_idx].id
        elif getattr(self, "_pending_gm_city_id", None) is not None:
            gm_city_id = self._pending_gm_city_id

        gm_gens = []
        if hasattr(self, "gm_gen_tree") and self.gm_gen_tree.get_children():
            gm_gens = [int(iid) for iid in self.gm_gen_tree.get_children() if self.gm_gen_tree.item(iid, "values")[0] == "☑"]
        elif getattr(self, "_pending_gm_generals", None):
            gm_gens = sorted(self._pending_gm_generals)

        return {
            "city_id": gm_city_id,
            "mode_idx": self.gm_mode_combo.current() if hasattr(self, "gm_mode_combo") else 0,
            "target_type": self._get_gm_target_type() if hasattr(self, "_get_gm_target_type") else 301,
            "target_types": self.gm_target_dropdown.get_selected() if hasattr(self, "gm_target_dropdown") else [301],
            "radius": self.gm_radius_var.get() if hasattr(self, "gm_radius_var") else "5",
            "auto_recover": bool(self.gm_recover_var.get()) if hasattr(self, "gm_recover_var") else True,
            "interval": self.gm_interval_var.get() if hasattr(self, "gm_interval_var") else "10",
            "generals": gm_gens,
            "target_infantry": self.gm_target_inf_var.get() if hasattr(self, "gm_target_inf_var") else "0",
            "target_cavalry": self.gm_target_cav_var.get() if hasattr(self, "gm_target_cav_var") else "0",
            "target_archers": self.gm_target_arc_var.get() if hasattr(self, "gm_target_arc_var") else "0",
            "auto_recruit": bool(self.gm_auto_recruit_var.get()) if hasattr(self, "gm_auto_recruit_var") else True,
            "even_troops": bool(self.gm_even_troops_var.get()) if hasattr(self, "gm_even_troops_var") else False,
            "auto_morale": bool(self.gm_auto_morale_var.get()) if hasattr(self, "gm_auto_morale_var") else True,
            "min_morale": self.gm_min_morale_var.get() if hasattr(self, "gm_min_morale_var") else "95",
            "auto_swap_tactician": bool(self.gm_auto_swap_tactician_var.get()) if hasattr(self, "gm_auto_swap_tactician_var") else False,
            "min_tactician_stamina": self.gm_min_tactician_stamina_var.get() if hasattr(self, "gm_min_tactician_stamina_var") else "30",
            "attack_action_mode": self.gm_action_mode_var.get() if hasattr(self, "gm_action_mode_var") else "adaptive",
            "action_combo_idx": self.gm_action_mode_combo.current() if hasattr(self, "gm_action_mode_combo") else 0,
            "caller_enabled": bool(self.gm_caller_enabled_var.get()) if hasattr(self, "gm_caller_enabled_var") else False,
            "caller_username": (self.gm_caller_user_var.get() or "").strip() if hasattr(self, "gm_caller_user_var") else "",
            "scan_full_map": bool(self.gm_scan_full_map_var.get()) if hasattr(self, "gm_scan_full_map_var") else True,
        }

    def _apply_goi_man_profile_dict(self, gm_data: dict) -> None:
        if hasattr(self, "gm_target_dropdown"):
            if "target_types" in gm_data and gm_data["target_types"]:
                self.gm_target_dropdown.set_selected(gm_data["target_types"])
            elif "target_type" in gm_data:
                self.gm_target_dropdown.set_selected([int(gm_data["target_type"])])
            elif "mode_idx" in gm_data:
                try:
                    self.gm_mode_combo.current(int(gm_data["mode_idx"]))
                except Exception:
                    pass
        elif hasattr(self, "gm_mode_combo"):
            if "target_type" in gm_data:
                ttype = int(gm_data["target_type"])
                for idx, (t, _) in enumerate(getattr(self, "gm_target_options", [])):
                    if t == ttype:
                        self.gm_mode_combo.current(idx)
                        break
            elif "mode_idx" in gm_data:
                try:
                    self.gm_mode_combo.current(int(gm_data["mode_idx"]))
                except Exception:
                    pass
        if hasattr(self, "gm_radius_var") and "radius" in gm_data:
            self.gm_radius_var.set(str(gm_data["radius"]))
        if hasattr(self, "gm_recover_var") and "auto_recover" in gm_data:
            self.gm_recover_var.set(bool(gm_data["auto_recover"]))
        if hasattr(self, "gm_interval_var") and "interval" in gm_data:
            self.gm_interval_var.set(str(gm_data["interval"]))
        if hasattr(self, "gm_target_inf_var") and "target_infantry" in gm_data:
            self.gm_target_inf_var.set(str(gm_data["target_infantry"]))
        if hasattr(self, "gm_target_cav_var") and "target_cavalry" in gm_data:
            self.gm_target_cav_var.set(str(gm_data["target_cavalry"]))
        if hasattr(self, "gm_target_arc_var") and "target_archers" in gm_data:
            self.gm_target_arc_var.set(str(gm_data["target_archers"]))
        if hasattr(self, "gm_auto_recruit_var") and "auto_recruit" in gm_data:
            self.gm_auto_recruit_var.set(bool(gm_data["auto_recruit"]))
        if hasattr(self, "gm_even_troops_var") and "even_troops" in gm_data:
            self.gm_even_troops_var.set(bool(gm_data["even_troops"]))
        if hasattr(self, "gm_auto_morale_var") and "auto_morale" in gm_data:
            self.gm_auto_morale_var.set(bool(gm_data["auto_morale"]))
        if hasattr(self, "gm_min_morale_var") and "min_morale" in gm_data:
            self.gm_min_morale_var.set(str(gm_data["min_morale"]))
        if hasattr(self, "gm_auto_swap_tactician_var") and "auto_swap_tactician" in gm_data:
            self.gm_auto_swap_tactician_var.set(bool(gm_data["auto_swap_tactician"]))
        if hasattr(self, "gm_min_tactician_stamina_var") and "min_tactician_stamina" in gm_data:
            self.gm_min_tactician_stamina_var.set(str(gm_data["min_tactician_stamina"]))
        if hasattr(self, "gm_caller_enabled_var") and "caller_enabled" in gm_data:
            self.gm_caller_enabled_var.set(bool(gm_data["caller_enabled"]))
        if hasattr(self, "gm_caller_user_var") and "caller_username" in gm_data:
            self.gm_caller_user_var.set(str(gm_data.get("caller_username") or ""))
        if hasattr(self, "gm_scan_full_map_var") and "scan_full_map" in gm_data:
            self.gm_scan_full_map_var.set(bool(gm_data["scan_full_map"]))
            self._sync_gm_radius_state()
        if hasattr(self, "gm_map_index_lbl"):
            self._refresh_gm_map_index_label()
        apply_action_mode_widgets(
            getattr(self, "gm_action_mode_var", None),
            getattr(self, "gm_action_mode_combo", None),
            gm_data.get("attack_action_mode") if "attack_action_mode" in gm_data else None,
            gm_data.get("action_combo_idx") if "action_combo_idx" in gm_data else None,
        )
        if "city_id" in gm_data and gm_data["city_id"] is not None:
            try:
                self._pending_gm_city_id = int(gm_data["city_id"])
            except (ValueError, TypeError):
                pass
        if "generals" in gm_data and isinstance(gm_data["generals"], list):
            gm_gens = [int(x) for x in gm_data["generals"] if str(x).isdigit()]
            self._pending_gm_generals = set(gm_gens)
            target_cid = getattr(self, "_pending_gm_city_id", None)
            if not target_cid and gm_gens and self.roster and self.roster.cities:
                for c in self.roster.cities:
                    c_gens = {g.id for g in self.roster.generals_of(c.id)}
                    if any(gid in c_gens for gid in gm_gens):
                        target_cid = c.id
                        break
            if target_cid and hasattr(self, "gm_city_combo") and self.roster and self.roster.cities:
                for idx, c in enumerate(self.roster.cities):
                    if c.id == target_cid:
                        if self.gm_city_combo.current() != idx:
                            self.gm_city_combo.current(idx)
                            self._on_gm_city_selected()
                        break
            if hasattr(self, "gm_gen_tree") and self.gm_gen_tree.get_children():
                for iid in self.gm_gen_tree.get_children():
                    vals = list(self.gm_gen_tree.item(iid, "values"))
                    vals[0] = "☑" if int(iid) in self._pending_gm_generals else "☐"
                    self.gm_gen_tree.item(iid, values=vals)
                self._update_gm_gen_count_label()
        elif getattr(self, "_pending_gm_city_id", None) and hasattr(self, "gm_city_combo") and self.roster and self.roster.cities:
            for idx, c in enumerate(self.roster.cities):
                if c.id == self._pending_gm_city_id:
                    if self.gm_city_combo.current() != idx:
                        self.gm_city_combo.current(idx)
                        self._on_gm_city_selected()
                    break

    def _build_goiman_tab(self, parent):
        top = tk.Frame(parent, bg=BG)
        top.pack(fill="x", pady=6)

        tk.Label(top, text="Thành trì:", bg=BG, fg=FG, font=("Segoe UI", 10, "bold")).grid(row=0, column=0, sticky="w", padx=4, pady=4)
        self.gm_city_combo = ttk.Combobox(top, state="readonly", width=20)
        self.gm_city_combo.grid(row=0, column=1, sticky="w", padx=4, pady=4)
        self.gm_city_combo.bind("<<ComboboxSelected>>", self._on_gm_city_selected)

        tk.Label(top, text="Loại Man mục tiêu:", bg=BG, fg=FG, font=("Segoe UI", 10, "bold")).grid(row=0, column=2, sticky="w", padx=4, pady=4)
        self.gm_target_options = MAN_TARGET_OPTIONS
        self.gm_target_dropdown = MultiSelectDropdown(top, options=self.gm_target_options, default_selected=[301], width=22)
        self.gm_target_dropdown.grid(row=0, column=3, sticky="w", padx=4, pady=4)
        self.gm_mode_combo = _LegacyComboAdapter(self.gm_target_dropdown)

        tk.Label(top, text="Bán kính quét:", bg=BG, fg=FG).grid(row=1, column=0, sticky="w", padx=4, pady=4)
        rad_f = tk.Frame(top, bg=BG)
        rad_f.grid(row=1, column=1, sticky="w", padx=4, pady=4)
        self.gm_radius_var = tk.StringVar(value="5")
        self.gm_radius_entry = ttk.Entry(rad_f, textvariable=self.gm_radius_var, width=6)
        self.gm_radius_entry.pack(side="left", padx=(0, 6))
        self.gm_scan_full_map_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(
            rad_f,
            text="Quét toàn bản đồ",
            variable=self.gm_scan_full_map_var,
            style="TCheckbutton",
            command=self._on_gm_scan_full_map_toggled,
        ).pack(side="left")

        tk.Label(top, text="Chu kỳ (s):", bg=BG, fg=FG, font=("Segoe UI", 9, "bold")).grid(row=1, column=2, sticky="w", padx=4, pady=4)
        self.gm_interval_var = tk.StringVar(value="10")
        ttk.Entry(top, textvariable=self.gm_interval_var, width=8).grid(row=1, column=3, sticky="w", padx=4, pady=4)

        tk.Label(top, text="Bộ MT:", bg=BG, fg=FG, font=("Segoe UI", 9, "bold")).grid(row=2, column=0, sticky="w", padx=4, pady=4)
        self.gm_target_inf_var = tk.StringVar(value="0")
        ttk.Entry(top, textvariable=self.gm_target_inf_var, width=8).grid(row=2, column=1, sticky="w", padx=4, pady=4)

        army_f = tk.Frame(top, bg=BG)
        army_f.grid(row=2, column=2, columnspan=2, sticky="w", padx=4, pady=4)
        tk.Label(army_f, text="Kỵ MT:", bg=BG, fg=FG, font=("Segoe UI", 9, "bold")).pack(side="left", padx=(0, 2))
        self.gm_target_cav_var = tk.StringVar(value="0")
        ttk.Entry(army_f, textvariable=self.gm_target_cav_var, width=6).pack(side="left", padx=(0, 6))

        tk.Label(army_f, text="Cung MT:", bg=BG, fg=FG, font=("Segoe UI", 9, "bold")).pack(side="left", padx=(0, 2))
        self.gm_target_arc_var = tk.StringVar(value="0")
        ttk.Entry(army_f, textvariable=self.gm_target_arc_var, width=6).pack(side="left", padx=(0, 8))

        self.gm_adjust_troops_btn = ttk.Button(army_f, text="⚔️ Biên chế ngay", style="Action.TButton", command=self._manual_adjust_gm_troops)
        self.gm_adjust_troops_btn.pack(side="left", padx=(0, 4))

        gm_rec_f = tk.Frame(top, bg=BG)
        gm_rec_f.grid(row=3, column=0, columnspan=2, sticky="w", padx=4, pady=4)
        self.gm_auto_recruit_var = tk.BooleanVar(value=True)
        self.gm_recover_var = self.gm_auto_recruit_var
        ttk.Checkbutton(
            gm_rec_f,
            text="Tự động bổ sung lính",
            variable=self.gm_auto_recruit_var,
            style="TCheckbutton",
        ).pack(side="left", padx=(0, 8))
        self.gm_even_troops_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            gm_rec_f,
            text="San đều quân",
            variable=self.gm_even_troops_var,
            style="TCheckbutton",
        ).pack(side="left")

        mor_f = tk.Frame(top, bg=BG)
        mor_f.grid(row=3, column=2, columnspan=2, sticky="w", padx=4, pady=4)
        self.gm_auto_morale_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(mor_f, text="Tự động nâng sĩ khí", variable=self.gm_auto_morale_var, style="TCheckbutton").pack(side="left", padx=(0, 8))
        tk.Label(mor_f, text="Sĩ khí tối thiểu:", bg=BG, fg=FG, font=("Segoe UI", 9)).pack(side="left", padx=(0, 4))
        self.gm_min_morale_var = tk.StringVar(value="95")
        ttk.Entry(mor_f, textvariable=self.gm_min_morale_var, width=5).pack(side="left")

        tac_f = tk.Frame(top, bg=BG)
        tac_f.grid(row=4, column=0, columnspan=4, sticky="w", padx=4, pady=4)
        self.gm_auto_swap_tactician_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            tac_f,
            text="Tự động đổi mưu sĩ",
            variable=self.gm_auto_swap_tactician_var,
            style="TCheckbutton",
        ).pack(side="left", padx=(0, 8))
        tk.Label(tac_f, text="Thể lực MS tối thiểu (%):", bg=BG, fg=FG, font=("Segoe UI", 9)).pack(side="left", padx=(0, 4))
        self.gm_min_tactician_stamina_var = tk.StringVar(value="30")
        ttk.Entry(tac_f, textvariable=self.gm_min_tactician_stamina_var, width=5).pack(side="left")

        tk.Label(top, text="Chiêu tấn công:", bg=BG, fg=FG, font=("Segoe UI", 9, "bold")).grid(row=5, column=0, sticky="w", padx=4, pady=4)
        self.gm_action_mode_var = tk.StringVar(value="adaptive")
        self.gm_action_mode_combo = ttk.Combobox(top, state="readonly", width=24)
        self.gm_action_mode_combo["values"] = list(ATTACK_ACTION_COMBO_OPTIONS)
        self.gm_action_mode_combo.current(0)
        self.gm_action_mode_combo.grid(row=5, column=1, columnspan=3, sticky="w", padx=4, pady=4)
        self.gm_action_mode_combo.bind("<<ComboboxSelected>>", self._on_gm_action_mode_changed)

        # Row 6: Tài Khoản Gọi Hộ (Man Thường Cấp 1–10)
        self.gm_caller_enabled_var = tk.BooleanVar(value=False)
        self.gm_caller_user_var = tk.StringVar(value="")
        self.gm_caller_pass_var = tk.StringVar(value="")
        self.gm_caller_save_vault_var = tk.BooleanVar(value=False)
        caller_f = tk.Frame(top, bg=BG)
        caller_f.grid(row=6, column=0, columnspan=4, sticky="w", padx=4, pady=4)
        ttk.Checkbutton(
            caller_f,
            text="Tài khoản gọi hộ:",
            variable=self.gm_caller_enabled_var,
            style="TCheckbutton",
        ).pack(side="left", padx=(0, 6))
        tk.Label(caller_f, text="TK:", bg=BG, fg=FG, font=("Segoe UI", 9)).pack(side="left", padx=(0, 2))
        ttk.Entry(caller_f, textvariable=self.gm_caller_user_var, width=14).pack(side="left", padx=(0, 6))
        tk.Label(caller_f, text="MK:", bg=BG, fg=FG, font=("Segoe UI", 9)).pack(side="left", padx=(0, 2))
        ttk.Entry(caller_f, textvariable=self.gm_caller_pass_var, width=12, show="•").pack(side="left", padx=(0, 6))
        ttk.Checkbutton(
            caller_f,
            text="Lưu Két",
            variable=self.gm_caller_save_vault_var,
            style="TCheckbutton",
        ).pack(side="left", padx=(0, 6))
        self.gm_caller_test_btn = ttk.Button(
            caller_f,
            text="🔑 Kiểm tra",
            style="Secondary.TButton",
            command=self._test_gm_caller_login,
        )
        self.gm_caller_test_btn.pack(side="left")

        # Row 7: Chỉ Mục Bản Đồ Máy Chủ (Gọi Man Toàn Bản Đồ)
        map_idx_f = tk.Frame(top, bg=BG)
        map_idx_f.grid(row=7, column=0, columnspan=4, sticky="w", padx=4, pady=4)
        self.gm_reset_map_btn = ttk.Button(
            map_idx_f,
            text="🔄 Quét lại bản đồ",
            style="Secondary.TButton",
            command=self._reset_gm_map_index,
        )
        self.gm_reset_map_btn.pack(side="left", padx=(0, 8))
        self.gm_map_index_lbl = tk.Label(map_idx_f, text="Chỉ mục bản đồ: chưa lập", bg=BG, fg=FG, font=("Segoe UI", 9))
        self.gm_map_index_lbl.pack(side="left")
        self._sync_gm_radius_state()
        self._refresh_gm_map_index_label()

        ctrl_frame = tk.Frame(top, bg=BG)
        ctrl_frame.grid(row=0, column=4, rowspan=8, padx=16)
        self.gm_start_btn = ttk.Button(ctrl_frame, text="▶️ Bắt đầu Gọi Man", style="Success.TButton", command=self._toggle_goiman)
        self.gm_start_btn.pack(side="top", pady=2)
        self.gm_once_btn = ttk.Button(ctrl_frame, text="⚡ Chạy 1 Lượt", style="Action.TButton", command=self._run_goiman_once)
        self.gm_once_btn.pack(side="top", pady=2)

        body = tk.Frame(parent, bg=BG)
        body.pack(fill="both", expand=True, pady=4)
        body.columnconfigure(0, weight=1)
        body.rowconfigure(0, weight=3)
        body.rowconfigure(1, weight=2)

        f_top = ttk.LabelFrame(body, text="Võ tướng xuất kích", style="Card.TLabelframe")
        f_top.grid(row=0, column=0, sticky="nsew", pady=(0, 4))

        btn_bar = tk.Frame(f_top, bg=BG)
        btn_bar.pack(fill="x", padx=4, pady=2)
        ttk.Button(btn_bar, text="✅ Chọn tất cả", style="Secondary.TButton", command=self._select_all_gm_gens).pack(side="left", padx=2)
        ttk.Button(btn_bar, text="❌ Bỏ chọn tất cả", style="Secondary.TButton", command=self._deselect_all_gm_gens).pack(side="left", padx=2)
        self.gm_gen_count_lbl = tk.Label(btn_bar, text="Đã chọn: 0 tướng (0 đợt xuất kích)", bg=BG, fg=FG, font=("Segoe UI", 9, "bold"))
        self.gm_gen_count_lbl.pack(side="left", padx=8)

        self.gm_gen_tree = ttk.Treeview(
            f_top,
            columns=("select", "lv", "stamina", "morale", "infantry", "cavalry", "archers", "total_army"),
            show="tree headings",
            selectmode="browse",
            height=5,
        )
        self.gm_gen_tree.heading("#0", text="Tên võ tướng")
        self.gm_gen_tree.heading("select", text="Chọn")
        self.gm_gen_tree.heading("lv", text="Cấp")
        self.gm_gen_tree.heading("stamina", text="Thể lực")
        self.gm_gen_tree.heading("morale", text="Sĩ khí")
        self.gm_gen_tree.heading("infantry", text="Bộ binh")
        self.gm_gen_tree.heading("cavalry", text="Kỵ binh")
        self.gm_gen_tree.heading("archers", text="Cung binh")
        self.gm_gen_tree.heading("total_army", text="Tổng quân")

        self.gm_gen_tree.column("#0", width=140)
        self.gm_gen_tree.column("select", width=50, anchor="center")
        self.gm_gen_tree.column("lv", width=50, anchor="center")
        self.gm_gen_tree.column("stamina", width=75, anchor="center")
        self.gm_gen_tree.column("morale", width=65, anchor="center")
        self.gm_gen_tree.column("infantry", width=80, anchor="e")
        self.gm_gen_tree.column("cavalry", width=80, anchor="e")
        self.gm_gen_tree.column("archers", width=80, anchor="e")
        self.gm_gen_tree.column("total_army", width=85, anchor="e")

        gen_scroll = ttk.Scrollbar(f_top, orient="vertical", command=self.gm_gen_tree.yview)
        self.gm_gen_tree.configure(yscrollcommand=gen_scroll.set)
        self.gm_gen_tree.pack(side="left", fill="both", expand=True, padx=(4, 0), pady=(0, 4))
        gen_scroll.pack(side="right", fill="y", padx=(0, 4), pady=(0, 4))
        self.gm_gen_tree.bind("<ButtonRelease-1>", self._on_gm_gen_toggle)

        f_bottom = ttk.LabelFrame(body, text="Nhật ký Gọi Man & Vong Linh", style="Card.TLabelframe")
        f_bottom.grid(row=1, column=0, sticky="nsew", pady=(4, 0))

        log_bar = tk.Frame(f_bottom, bg=CARD)
        log_bar.pack(side="top", fill="x", padx=4, pady=(2, 2))
        ttk.Button(log_bar, text="🗑️ Xóa", style="Action.TButton", command=self._gm_clear_log).pack(side="right")

        log_scroll = ttk.Scrollbar(f_bottom, orient="vertical")
        self.gm_log_text = tk.Text(f_bottom, bg=CARD, fg=FG, insertbackground=FG, font=("Consolas", 9), borderwidth=0, yscrollcommand=log_scroll.set)
        log_scroll.config(command=self.gm_log_text.yview)
        self.gm_log_text.pack(side="left", fill="both", expand=True, padx=(4, 0), pady=(0, 4))
        log_scroll.pack(side="right", fill="y", padx=(0, 4), pady=(0, 4))

    def _update_gm_gen_count_label(self):
        if not hasattr(self, "gm_gen_count_lbl") or not hasattr(self, "gm_gen_tree"):
            return
        selected_count = sum(1 for item in self.gm_gen_tree.get_children() if self.gm_gen_tree.item(item, "values")[0] == "☑")
        batches = (selected_count + 2) // 3 if selected_count > 0 else 0
        self.gm_gen_count_lbl.config(text=f"Đã chọn: {selected_count} tướng ({batches} đợt xuất kích)")

    def _select_all_gm_gens(self):
        for item in self.gm_gen_tree.get_children():
            vals = list(self.gm_gen_tree.item(item, "values"))
            vals[0] = "☑"
            self.gm_gen_tree.item(item, values=vals)
        self._update_gm_gen_count_label()
        self._schedule_auto_save()

    def _deselect_all_gm_gens(self):
        for item in self.gm_gen_tree.get_children():
            vals = list(self.gm_gen_tree.item(item, "values"))
            vals[0] = "☐"
            self.gm_gen_tree.item(item, values=vals)
        self._update_gm_gen_count_label()
        self._schedule_auto_save()

    def _on_gm_gen_toggle(self, event):
        item = self.gm_gen_tree.identify_row(event.y)
        if not item:
            return
        vals = list(self.gm_gen_tree.item(item, "values"))
        vals[0] = "☑" if vals[0] == "☐" else "☐"
        self.gm_gen_tree.item(item, values=vals)
        self._update_gm_gen_count_label()
        self._schedule_auto_save()

    def _on_gm_city_selected(self, _event=None):
        sel_idx = self.gm_city_combo.current()
        cities = self.roster.cities if (self.roster and self.roster.cities) else []
        if sel_idx < 0 or sel_idx >= len(cities):
            return
        city = cities[sel_idx]
        self.gm_gen_tree.delete(*self.gm_gen_tree.get_children())
        pending = self._pending_gm_generals
        count = 0
        for g in self.roster.generals_of(city.id):
            if g.role != "vo":
                continue
            inf, cav, arc, total = format_army_cells(self.roster, g.id, city.id)
            if pending is not None:
                checked = "☑" if g.id in pending else "☐"
            else:
                checked = "☑" if count < 3 else "☐"
            self.gm_gen_tree.insert(
                "",
                "end",
                iid=str(g.id),
                text=g.name,
                values=(checked, g.level, f"{g.stamina}/{g.stamina_max}", g.morale, inf, cav, arc, total),
            )
            count += 1
        self._pending_gm_generals = None
        self._update_gm_gen_count_label()

    def _append_gm_log(self, msg: str):
        self._append_text_buffer(self.gm_log_text, f"[{time.strftime('%H:%M:%S')}] {msg}\n")

    def _gm_clear_log(self):
        """Xóa trắng nội dung khung nhật ký Gọi Man."""
        if hasattr(self, "gm_log_text") and self.gm_log_text:
            self.gm_log_text.delete("1.0", "end")

    def _on_gm_action_mode_changed(self, _event=None):
        if hasattr(self, "gm_action_mode_combo") and hasattr(self, "gm_action_mode_var"):
            sync_action_mode_from_combo(self.gm_action_mode_var, self.gm_action_mode_combo)

    def _sync_gm_radius_state(self):
        if hasattr(self, "gm_radius_entry") and hasattr(self, "gm_scan_full_map_var"):
            self.gm_radius_entry.configure(state="disabled" if self.gm_scan_full_map_var.get() else "normal")

    def _on_gm_scan_full_map_toggled(self):
        self._sync_gm_radius_state()
        if hasattr(self, "_schedule_auto_save"):
            self._schedule_auto_save()

    def _resolve_gm_server_id(self) -> int:
        sid = int(getattr(self, "server_id", 0) or 0)
        if not sid and hasattr(self, "gateway"):
            sid = int(getattr(self.gateway, "server_id", 0) or 0)
        return sid

    @staticmethod
    def _format_gm_map_index_text(status: dict) -> str:
        sid = int(status.get("server_id", 0) or 0)
        if sid <= 0:
            return "Chỉ mục bản đồ: chưa kết nối"
        active = int(status.get("active_chunks", 0) or 0)
        total = int(status.get("total_chunks", 0) or 0)
        cursor = int(status.get("cursor", 0) or 0)
        if status.get("completed"):
            return f"Chỉ mục S{sid}: {active:,} ô mỏ/thành (Hoàn tất)".replace(",", ".")
        if cursor > 0:
            return f"Chỉ mục S{sid}: đang lập {cursor:,}/{total:,} ({active:,} ô)".replace(",", ".")
        return f"Chỉ mục S{sid}: chưa lập (tối đa {total:,} ô)".replace(",", ".")

    def _refresh_gm_map_index_label(self, status: Optional[dict] = None):
        if not hasattr(self, "gm_map_index_lbl"):
            return
        if status is None:
            sid = self._resolve_gm_server_id()
            status = (
                get_world_map_index(sid, data_dir=get_data_dir()).status_dict()
                if sid > 0
                else {"server_id": 0}
            )
        self.gm_map_index_lbl.config(text=self._format_gm_map_index_text(status))

    def _reset_gm_map_index(self):
        sid = self._resolve_gm_server_id()
        if sid <= 0:
            return
        info = reset_world_map_index(sid, data_dir=get_data_dir())
        self._refresh_gm_map_index_label(info)
        self._append_gm_log(
            f"🔄 Đã xóa Chỉ Mục Bản Đồ Máy Chủ S{sid}. Lượt Gọi Man tới sẽ lập lại chỉ mục."
        )

    def _get_gm_target_type(self) -> int:
        if hasattr(self, "gm_target_dropdown"):
            sel = self.gm_target_dropdown.get_selected()
            if sel:
                return sel[0]
        sel_idx = self.gm_mode_combo.current() if hasattr(self, "gm_mode_combo") else 0
        if 0 <= sel_idx < len(getattr(self, "gm_target_options", [])):
            return self.gm_target_options[sel_idx][0]
        return 301

    def _resolve_gm_vault(self) -> Optional[CredentialVault]:
        try:
            ddir = get_data_dir()
            return CredentialVault(data_dir=ddir, master_key=resolve_or_create_vault_key(ddir))
        except Exception:
            return None

    def _build_gm_caller_provider(
        self,
        target_types: list[int],
        *,
        require_enabled: bool = True,
    ) -> tuple[Optional[HelperCallerSession], str]:
        enabled = bool(self.gm_caller_enabled_var.get()) if hasattr(self, "gm_caller_enabled_var") else False
        if require_enabled and not enabled:
            return None, ""
        if require_enabled and any(int(t) == VONG_LINH for t in target_types):
            raise ValueError(
                "Chế độ Tài Khoản Gọi Hộ chỉ hỗ trợ Man Thường (Cấp 1–10), không hỗ trợ Vong Linh (301)."
            )
        usr = (self.gm_caller_user_var.get() or "").strip() if hasattr(self, "gm_caller_user_var") else ""
        if not usr:
            raise ValueError("Vui lòng nhập tên Tài Khoản Gọi Hộ.")

        sid = int(getattr(self, "server_id", 0) or 0)
        pwd = self.gm_caller_pass_var.get() if hasattr(self, "gm_caller_pass_var") else ""
        save_vault = bool(self.gm_caller_save_vault_var.get()) if hasattr(self, "gm_caller_save_vault_var") else False
        vault = self._resolve_gm_vault()
        key = canonical_account_key(usr, sid) if sid > 0 else ""

        if not pwd and vault and vault.is_unlocked() and key:
            try:
                pwd = vault.get_password(key)
            except VaultError:
                pwd = ""

        if save_vault and pwd and vault and vault.is_unlocked() and key:
            existing_entry = None
            try:
                existing_entry = vault.get_entry(key)
            except VaultError:
                existing_entry = None
            eff_resume = bool(existing_entry.get("auto_resume", False)) if existing_entry else False
            vault.set_entry(key, pwd, auto_resume=eff_resume)

        main_usr = str(getattr(self, "username", "") or "").strip()

        def _lookup_self_gw(lookup_sid: int, lookup_usr: str):
            if main_usr and int(lookup_sid) == sid and main_usr.lower() == lookup_usr.strip().lower():
                return getattr(self, "gateway", None)
            return None

        if _lookup_self_gw(sid, usr) is None and not pwd:
            raise ValueError(
                f"Chưa có mật khẩu cho Tài Khoản Gọi Hộ '{usr}'. Vui lòng nhập mật khẩu hoặc lưu Két."
            )

        provider = HelperCallerSession(
            server_id=sid,
            username=usr,
            password=pwd,
            proxy_raw=getattr(self, "_proxy_raw", "") or "",
            proxy_user=getattr(self, "_proxy_user", "") or "",
            proxy_pass=getattr(self, "_proxy_pass", "") or "",
            proxy_pool=getattr(self, "proxy_pool", None),
            session_lookup=_lookup_self_gw,
            notify=lambda m: self.after(0, self._append_gm_log, m),
        )
        return provider, usr

    def _test_gm_caller_login(self):
        mb = resolve_dashboard_symbol("messagebox", messagebox)
        try:
            provider, usr = self._build_gm_caller_provider([], require_enabled=False)
        except (ValueError, VaultError) as exc:
            mb.showwarning("Cảnh báo", str(exc))
            return

        if provider is None:
            return

        def _worker():
            try:
                info = provider.test_connection()
                msg = (
                    f"✅ Tài Khoản Gọi Hộ '{usr}' trùng phiên hiện tại — sẵn sàng dùng lại."
                    if info.get("reused_session")
                    else f"✅ Kiểm tra đăng nhập Tài Khoản Gọi Hộ '{usr}' thành công!"
                )
                self.after(0, self._append_gm_log, msg)
            except Exception as exc:
                self.after(0, self._append_gm_log, f"❌ Kiểm tra đăng nhập Tài Khoản Gọi Hộ '{usr}' thất bại: {exc}")

        threading.Thread(target=_worker, daemon=True).start()

    def _create_goiman_task(self) -> Optional[GoiMan]:
        mb = resolve_dashboard_symbol("messagebox", messagebox)
        sel_idx = self.gm_city_combo.current()
        cities = self.roster.cities if (self.roster and self.roster.cities) else []
        if sel_idx < 0 or sel_idx >= len(cities):
            mb.showwarning("Cảnh báo", "Vui lòng chọn thành trì!")
            return None
        city = cities[sel_idx]

        sel_gens = []
        if hasattr(self, "gm_gen_tree"):
            sel_gens = [int(iid) for iid in self.gm_gen_tree.get_children() if self.gm_gen_tree.item(iid, "values")[0] == "☑"]

        if not sel_gens:
            vos = [g.id for g in self.roster.generals_of(city.id) if g.role == "vo"]
            if not vos:
                mb.showwarning("Cảnh báo", "Thành này không có võ tướng khả dụng!")
                return None
            mb.showwarning("Cảnh báo", "Vui lòng chọn ít nhất 1 võ tướng xuất kích!")
            return None

        target_types = self.gm_target_dropdown.get_selected() if hasattr(self, "gm_target_dropdown") else []
        if not target_types:
            target_types = [self._get_gm_target_type()]
        target_type = target_types[0]
        mode = "vong_linh" if target_type == 301 else "man"
        try:
            caller_provider, caller_usr = self._build_gm_caller_provider(target_types, require_enabled=True)
        except (ValueError, VaultError) as exc:
            mb.showwarning("Cảnh báo", str(exc))
            return None
        radius = int(self.gm_radius_var.get() or "5")
        locks = getattr(self, "shared_target_locks", None) or TargetLocks()
        scanner = Scanner(
            self.gateway,
            locks,
            delay=0.0,
            sleep=lambda s: None,
            map_cache_ttl=4.0,
            capitals_cache_ttl=300.0,
        )
        ctx = TaskContext(self.gateway, scanner, locks, notify=lambda m: self.after(0, self._append_gm_log, m))

        try:
            target_inf = int(self.gm_target_inf_var.get() or "0")
        except ValueError:
            target_inf = 0
        try:
            target_cav = int(self.gm_target_cav_var.get() or "0")
        except ValueError:
            target_cav = 0
        try:
            target_arc = int(self.gm_target_arc_var.get() or "0")
        except ValueError:
            target_arc = 0
        try:
            min_morale = int(self.gm_min_morale_var.get() or "95")
        except ValueError:
            min_morale = 95

        target_army = TargetArmy(infantry=target_inf, cavalry=target_cav, archers=target_arc)
        auto_recruit = bool(self.gm_auto_recruit_var.get()) if hasattr(self, "gm_auto_recruit_var") else True
        even_troops = bool(self.gm_even_troops_var.get()) if hasattr(self, "gm_even_troops_var") else False
        auto_morale = bool(self.gm_auto_morale_var.get()) if hasattr(self, "gm_auto_morale_var") else True
        auto_swap_tac = bool(self.gm_auto_swap_tactician_var.get()) if hasattr(self, "gm_auto_swap_tactician_var") else False
        min_tac_stam = parse_stamina_threshold(
            self.gm_min_tactician_stamina_var.get() if hasattr(self, "gm_min_tactician_stamina_var") else "30"
        )
        gm_combo_val = self.gm_action_mode_combo.get() if hasattr(self, "gm_action_mode_combo") else None
        scan_full_map = bool(self.gm_scan_full_map_var.get()) if hasattr(self, "gm_scan_full_map_var") else True
        sid = self._resolve_gm_server_id()
        map_index = get_world_map_index(sid, data_dir=get_data_dir()) if (scan_full_map and sid > 0) else None
        extra_origins = [
            (b.pos_x, b.pos_y)
            for b in (self.roster.bases if self.roster else [])
            if b.id != city.id and (getattr(b, "pos_x", 0), getattr(b, "pos_y", 0)) != (0, 0)
        ]
        dest_rotator = getattr(self, "_goiman_dest_rotator", None)
        if dest_rotator is None:
            dest_rotator = DestTileRotator()
            self._goiman_dest_rotator = dest_rotator

        return GoiMan(
            ctx=ctx,
            generals=sel_gens,
            origin=(city.pos_x, city.pos_y) if hasattr(city, "pos_x") else (0, 0),
            radius=radius,
            mode=mode,
            target_type=target_type,
            target_types=target_types,
            city_id=city.id,
            auto_recover=self.gm_recover_var.get(),
            refill_amount=500,
            sleep_fn=time.sleep,
            combat_config=self._build_combat_config(action_combo_val=gm_combo_val),
            on_battle_found=lambda bid: self.after(
                0, lambda b=bid: self.bt_id_var.set(str(b)) if hasattr(self, "bt_id_var") else None
            ),
            on_battle_state=lambda st: self.after(
                0, lambda s=st: self._bt_render_state(s) if hasattr(self, "_bt_render_state") else None
            ),
            target_army=target_army,
            auto_recruit=auto_recruit,
            auto_morale=auto_morale,
            min_morale=min_morale,
            auto_swap_tactician=auto_swap_tac,
            min_tactician_stamina=min_tac_stam,
            caller_provider=caller_provider,
            caller_username=caller_usr,
            even_troops=even_troops,
            scan_full_map=scan_full_map,
            world_map_index=map_index,
            extra_origins=extra_origins,
            on_map_index_progress=lambda st: self.after(0, self._refresh_gm_map_index_label, st),
            dest_rotator=dest_rotator,
        )

    def _manual_adjust_gm_troops(self):
        mb = resolve_dashboard_symbol("messagebox", messagebox)
        fetch_roster_fn = resolve_dashboard_symbol("fetch_roster", _default_fetch_roster)
        morale_trainer_cls = resolve_dashboard_symbol("MoraleTrainer", _DefaultMoraleTrainer)
        from ..troops import ArmyProvisioner

        sel_idx = self.gm_city_combo.current()
        cities = self.roster.cities if (self.roster and self.roster.cities) else []
        if sel_idx < 0 or sel_idx >= len(cities):
            mb.showwarning("Cảnh báo", "Vui lòng chọn thành trì!")
            return
        city_id = cities[sel_idx].id
        sel_gens = [int(iid) for iid in self.gm_gen_tree.get_children() if self.gm_gen_tree.item(iid, "values")[0] == "☑"]
        if not sel_gens:
            mb.showwarning("Cảnh báo", "Vui lòng chọn ít nhất 1 võ tướng!")
            return

        try:
            target_inf = int(self.gm_target_inf_var.get() or "0")
        except ValueError:
            target_inf = 0
        try:
            target_cav = int(self.gm_target_cav_var.get() or "0")
        except ValueError:
            target_cav = 0
        try:
            target_arc = int(self.gm_target_arc_var.get() or "0")
        except ValueError:
            target_arc = 0
        try:
            min_morale = int(self.gm_min_morale_var.get() or "95")
        except ValueError:
            min_morale = 95

        target_army = TargetArmy(infantry=target_inf, cavalry=target_cav, archers=target_arc)
        auto_recruit = bool(self.gm_auto_recruit_var.get()) if hasattr(self, "gm_auto_recruit_var") else True
        even_troops = bool(self.gm_even_troops_var.get()) if hasattr(self, "gm_even_troops_var") else False
        auto_morale = bool(self.gm_auto_morale_var.get()) if hasattr(self, "gm_auto_morale_var") else True
        auto_swap_tac = bool(self.gm_auto_swap_tactician_var.get()) if hasattr(self, "gm_auto_swap_tactician_var") else False
        min_tac_stam = parse_stamina_threshold(
            self.gm_min_tactician_stamina_var.get() if hasattr(self, "gm_min_tactician_stamina_var") else "30"
        )

        def _worker():
            try:
                self.after(0, self._append_gm_log, "⚔️ Bắt đầu tiến trình biên chế Gọi Man & Luyện sĩ khí...")
                prov = ArmyProvisioner(self.gateway, sleep_fn=time.sleep)
                lock_fn = getattr(getattr(self, "shared_target_locks", None), "base_provision_lock", None)
                with (lock_fn(city_id) if callable(lock_fn) else nullcontext()):
                    for gid in sel_gens:
                        prov.heal_general(city_id, gid)

                    fresh_roster = None
                    city_gens = {}
                    current_armies = {}
                    troops_added = False
                    troops_balanced = False

                    if auto_swap_tac or even_troops or (target_army.total > 0 and auto_recruit):
                        if even_troops or (target_army.total > 0 and auto_recruit):
                            fresh_roster = fetch_roster_fn(self.gateway, only_base_ids=[city_id])
                        else:
                            fresh_roster = fetch_roster_fn(
                                self.gateway,
                                only_base_ids=[city_id],
                                include_civil=True,
                                include_cities=False,
                            )
                        if not getattr(fresh_roster, "has_reliable_armies", lambda _b: True)(city_id):
                            self.after(0, self._append_gm_log, "⚠️ Không đọc được quân số từ máy chủ (/api/city/pagemytroopslist), bỏ qua biên chế để tránh vượt định mức.")
                            return
                        city_gens = {g.id: g for g in fresh_roster.generals_of(city_id) if g.role == "vo"}
                        current_armies = {gid: fresh_roster.army_of(gid) for gid in sel_gens}

                    if auto_swap_tac and fresh_roster is not None:
                        auto_swap_low_stamina_tacticians(
                            gateway=self.gateway,
                            roster=fresh_roster,
                            base_id=city_id,
                            general_ids=sel_gens,
                            min_stamina_pct=min_tac_stam,
                            on_log=lambda m: self.after(0, self._append_gm_log, f"   {m}"),
                        )

                    if even_troops and fresh_roster is not None:
                        current_armies, troops_balanced = prov.balance_troops(
                            base_id=city_id,
                            general_ids=sel_gens,
                            current_armies=current_armies,
                            base_gens=city_gens,
                            on_log=lambda m: self.after(0, self._append_gm_log, f"   {m}"),
                        )

                    if target_army.total > 0 and auto_recruit and fresh_roster is not None:
                        recruitable_gens, blocked_gens = partition_morale_blocked_generals(sel_gens, city_gens)
                        if blocked_gens:
                            self.after(
                                0,
                                self._append_gm_log,
                                f"   ⏳ [Biên chế] Bỏ qua {format_morale_blocked_generals(blocked_gens)} vì đang Đếm Ngược Luyện Sĩ Khí.",
                            )
                        comfort_attempted: set[int] = set()
                        exhausted_cities: set[int] = set()
                        total_needed = 0
                        for gid in recruitable_gens:
                            army = current_armies.get(gid)
                            cur_inf = army.infantry if army else 0
                            cur_cav = army.cavalry if army else 0
                            cur_arc = army.archers if army else 0
                            total_needed += max(0, target_army.infantry - cur_inf)
                            total_needed += max(0, target_army.cavalry - cur_cav)
                            total_needed += max(0, target_army.archers - cur_arc)

                        if total_needed > 0:
                            avail = prov.check_recruits(city_id)
                            if avail is None:
                                self.after(0, self._append_gm_log, "⚠️ Không đọc được số tân binh từ máy chủ (/api/city/pagearmament), bỏ qua chiêu mộ/biên chế.")
                                return
                            if avail < total_needed:
                                missing = total_needed - avail
                                self.after(0, self._append_gm_log, f"📦 [Tân binh] Kho có {avail}/{total_needed}, tự động chiêu mộ thêm {missing} tân binh...")
                                b_succ, b_ret = prov.buy_recruits(
                                    city_id,
                                    missing,
                                    comfort_attempted=comfort_attempted,
                                    on_log=lambda m: self.after(0, self._append_gm_log, m),
                                )
                                if b_succ:
                                    self.after(0, self._append_gm_log, f"   [Chiêu mộ] ✅ Đã chiêu mộ thành công {missing} tân binh!")
                                else:
                                    err_desc = ERROR_MESSAGES.get(b_ret, f"Mã lỗi: {b_ret}")
                                    self.after(0, self._append_gm_log, f"   [Chiêu mộ] ⚠️ Chiêu mộ thất bại ({err_desc})")

                        for gid in recruitable_gens:
                            g = city_gens.get(gid)
                            gname = g.name if g else str(gid)
                            cur_army = current_armies.get(gid)
                            results = prov.adjust_troops(
                                base_id=city_id,
                                general_id=gid,
                                current_army=cur_army,
                                target_army=target_army,
                                auto_recruit=True,
                                on_log=lambda m: self.after(0, self._append_gm_log, m),
                                comfort_attempted=comfort_attempted,
                                exhausted_cities=exhausted_cities,
                                apply_min_batch_guard=False,
                            )
                            if results:
                                for stype, diff, succ, ret_code in results:
                                    tname = {1: "Bộ", 2: "Kỵ", 3: "Cung"}.get(stype, "Quân")
                                    if succ:
                                        if diff > 0:
                                            troops_added = True
                                        self.after(0, self._append_gm_log, f"   [Biên chế] Tướng {gname}: Bổ sung {tname} +{diff} ✅ Thành công")
                                    else:
                                        err_desc = ERROR_MESSAGES.get(ret_code, f"Mã lỗi: {ret_code}")
                                        self.after(0, self._append_gm_log, f"   [Biên chế] Tướng {gname}: Bổ sung {tname} +{diff} ❌ Thất bại ({err_desc})")
                            else:
                                self.after(0, self._append_gm_log, f"   [Biên chế] Tướng {gname}: Quân số đã đủ, không cần bổ sung.")

                    if auto_morale:
                        if fresh_roster is None:
                            fresh_roster = fetch_roster_fn(
                                self.gateway,
                                only_base_ids=[city_id],
                                include_civil=False,
                                include_cities=False,
                            )
                            if not getattr(fresh_roster, "has_reliable_armies", lambda _b: True)(city_id):
                                self.after(0, self._append_gm_log, "⚠️ Không đọc được quân số/sĩ khí từ máy chủ (/api/city/pagemytroopslist), bỏ qua luyện sĩ khí.")
                                return
                            city_gens = {g.id: g for g in fresh_roster.generals_of(city_id) if g.role == "vo"}
                        trainer = morale_trainer_cls(self.gateway)

                        def _on_notify_gm(msg):
                            self.after(0, self._append_gm_log, f"   {msg}")

                        trainer.adjust_squad_morale(
                            base_id=city_id,
                            general_ids=sel_gens,
                            target_morale=min_morale,
                            base_gens=city_gens,
                            on_notify=_on_notify_gm,
                            refresh_from_server=troops_added or troops_balanced,
                        )

                self.after(0, self._append_gm_log, "🏁 Hoàn tất tiến trình biên chế Gọi Man!")
                new_roster = fetch_roster_fn(self.gateway)
                self.roster = new_roster
                self.after(0, self._on_gm_city_selected)
            except Exception as e:
                self.after(0, self._append_gm_log, f"❌ Lỗi ngoại lệ khi biên chế: {e}")

        threading.Thread(target=_worker, daemon=True).start()

    def _run_goiman_once(self):
        task = self._create_goiman_task()
        if not task:
            return

        def _worker():
            try:
                res = task.run_once()
                self.after(0, self._append_gm_log, f"⚡ Kết quả chạy 1 lượt: {res}")
            except CaptchaRequired:
                self.after(0, self._append_gm_log, "⛔ Gọi Man gặp Captcha (mã 110).")
            except Exception as exc:
                self.after(0, self._append_gm_log, f"❌ Lỗi chạy 1 lượt Gọi Man: {exc}")
            finally:
                task.close()

        threading.Thread(target=_worker, daemon=True).start()

    def _toggle_goiman(self):
        if not self._gm_runner or not self._gm_runner.is_alive():
            task = self._create_goiman_task()
            if not task:
                return
            try:
                gm_interval = max(3.0, float(self.gm_interval_var.get() or "10"))
            except ValueError:
                gm_interval = 10.0
            self._gm_runner = GoiManAutoRunner(
                task,
                interval=gm_interval,
                log_cb=lambda m: self.after(0, self._append_gm_log, m),
                status_cb=lambda s: None,
            )
            self._gm_runner.start()
            self.gm_start_btn.configure(text="⏹️ Dừng Gọi Man", style="Danger.TButton")
        else:
            self._gm_runner.stop()
            self.gm_start_btn.configure(text="▶️ Bắt đầu Gọi Man", style="Success.TButton")
