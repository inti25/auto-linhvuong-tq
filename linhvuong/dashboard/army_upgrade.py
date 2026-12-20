"""Phân hệ Nâng Cấp Quân Giới tại Quân Giới Khố (ADR-0055) trên Desktop Dashboard."""

import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk
from typing import Optional

from ..notifications import dispatch_system_alert, format_duration_hms
from ..profile import ArmyUpgradeItemConfig
from ..tasks.army_upgrade import (
    ARMY_UPGRADE_ORDER,
    ARMY_UPGRADE_PAIRS,
    UPGRADE_BATCH_MODE_FIXED,
    UPGRADE_BATCH_MODE_MAX_8H,
    UPGRADE_WAIT_BUFFER_SECONDS,
    ArmoryState,
    ArmyEquipmentUpgrader as _DefaultArmyEquipmentUpgrader,
    calculate_upgrade_batch,
    get_upgrade_dst_name,
    get_upgrade_pair,
    get_upgrade_weapon_name,
    preview_upgrade_amount,
)
from ..tasks.base import CaptchaRequired
from .shared import CARD, FG, MUTED, resolve_dashboard_symbol

_BATCH_MODE_LABELS = ("Tối đa 8h", "Cố định")


class ArmyUpgradeMixin:
    """Quản lý sub-tab Nâng Cấp Quân Giới (hàng đợi đa Thành, đếm ngược và chạy nền)."""

    def _collect_army_upgrade_profile_dict(self) -> dict:
        items = []
        for it in getattr(self, "au_items", []):
            items.append({
                "city_id": int(it.city_id),
                "weapon_id": int(it.weapon_id),
                "batch_mode": it.batch_mode,
                "amount": str(it.amount),
                "reserve": str(it.reserve),
                "enabled": bool(it.enabled),
            })
        return {"items": items}

    def _apply_army_upgrade_profile_dict(self, au_raw: dict) -> bool:
        if not isinstance(au_raw, dict):
            return False
        raw_items = au_raw.get("items")
        if not isinstance(raw_items, list):
            return False
        loaded: list[ArmyUpgradeItemConfig] = []
        for entry in raw_items:
            if isinstance(entry, dict):
                cfg = ArmyUpgradeItemConfig.from_dict(entry)
                if cfg.city_id > 0:
                    loaded.append(cfg)
        self.au_items = loaded
        if hasattr(self, "_refresh_au_tree"):
            self._refresh_au_tree()
        return True

    def _build_army_upgrade_subpanel(self, parent: tk.Widget) -> None:
        self._au_container = tk.Frame(parent, bg=CARD)

        # 1. Banner trạng thái Quân Giới Khố & đếm ngược
        info_row = tk.Frame(self._au_container, bg=CARD)
        info_row.pack(fill="x", pady=(0, 3))

        self.au_armory_info_var = tk.StringVar(value="Quân Giới Khố: chưa tải (bấm 🔄 Làm mới)")
        tk.Label(
            info_row, textvariable=self.au_armory_info_var, bg=CARD, fg="#38bdf8", font=("Segoe UI", 9, "bold")
        ).pack(side="left", padx=(2, 6))

        self.au_refresh_btn = ttk.Button(
            info_row, text="🔄 Làm mới", style="Action.TButton", command=self._refresh_au_armory_state
        )
        self.au_refresh_btn.pack(side="right", padx=(4, 0))

        self.au_countdown_var = tk.StringVar(value="Trạng thái: Rảnh")
        tk.Label(
            self._au_container, textvariable=self.au_countdown_var, bg=CARD, fg=FG, font=("Segoe UI", 9)
        ).pack(anchor="w", padx=2, pady=(0, 4))

        # 2. Form thiết lập mục nâng cấp
        form_r1 = tk.Frame(self._au_container, bg=CARD)
        form_r1.pack(fill="x", pady=(0, 2))

        tk.Label(form_r1, text="Thành:", bg=CARD, fg=FG, font=("Segoe UI", 9)).pack(side="left", padx=(2, 4))
        self.au_city_combo = ttk.Combobox(form_r1, state="readonly", width=15)
        self.au_city_combo.pack(side="left", padx=(0, 6))
        self.au_city_combo.bind("<<ComboboxSelected>>", lambda _e: self._on_au_city_selected())

        tk.Label(form_r1, text="Quân giới:", bg=CARD, fg=FG, font=("Segoe UI", 9)).pack(side="left", padx=(2, 4))
        weapon_vals = [
            f"{wid}. {ARMY_UPGRADE_PAIRS[wid]['src_name']} → {ARMY_UPGRADE_PAIRS[wid]['dst_name']}"
            for wid in ARMY_UPGRADE_ORDER
        ]
        self.au_weapon_combo = ttk.Combobox(form_r1, state="readonly", width=30, values=weapon_vals)
        default_idx = ARMY_UPGRADE_ORDER.index(450) if 450 in ARMY_UPGRADE_ORDER else 0
        self.au_weapon_combo.current(default_idx)
        self.au_weapon_combo.pack(side="left", padx=(0, 6))
        self.au_weapon_combo.bind("<<ComboboxSelected>>", lambda _e: self._update_au_preview())

        ttk.Button(
            form_r1, text="📦 Tải kho", style="Action.TButton", command=self._fetch_au_city_stocks_async
        ).pack(side="left", padx=(2, 0))

        form_r2 = tk.Frame(self._au_container, bg=CARD)
        form_r2.pack(fill="x", pady=(2, 2))

        tk.Label(form_r2, text="Chế độ SL:", bg=CARD, fg=FG, font=("Segoe UI", 9)).pack(side="left", padx=(2, 4))
        self.au_batch_mode_combo = ttk.Combobox(form_r2, state="readonly", width=10, values=_BATCH_MODE_LABELS)
        self.au_batch_mode_combo.current(0)
        self.au_batch_mode_combo.pack(side="left", padx=(0, 6))
        self.au_batch_mode_combo.bind("<<ComboboxSelected>>", lambda _e: self._on_au_batch_mode_changed())

        tk.Label(form_r2, text="SL/lượt:", bg=CARD, fg=FG, font=("Segoe UI", 9)).pack(side="left", padx=(2, 2))
        self.au_amount_var = tk.StringVar(value="1000")
        self.au_amount_entry = ttk.Entry(form_r2, textvariable=self.au_amount_var, width=8, state="disabled")
        self.au_amount_entry.pack(side="left", padx=(0, 6))
        self.au_amount_entry.bind("<KeyRelease>", lambda _e: self._update_au_preview())

        tk.Label(form_r2, text="Giữ lại:", bg=CARD, fg=FG, font=("Segoe UI", 9)).pack(side="left", padx=(2, 2))
        self.au_reserve_var = tk.StringVar(value="0")
        au_res_entry = ttk.Entry(form_r2, textvariable=self.au_reserve_var, width=8)
        au_res_entry.pack(side="left", padx=(0, 6))
        au_res_entry.bind("<KeyRelease>", lambda _e: self._update_au_preview())

        self.au_preview_var = tk.StringVar(value="Dự kiến: -")
        tk.Label(
            self._au_container, textvariable=self.au_preview_var, bg=CARD, fg=MUTED, font=("Segoe UI", 8)
        ).pack(anchor="w", padx=2, pady=(0, 3))

        # 3. Thanh nút thao tác hàng đợi & thực thi
        btn_row = tk.Frame(self._au_container, bg=CARD)
        btn_row.pack(fill="x", pady=(0, 4))

        ttk.Button(btn_row, text="➕ Thêm/Cập nhật", style="Action.TButton", command=self._au_add_or_update).pack(
            side="left", padx=(2, 2)
        )
        ttk.Button(btn_row, text="📦 Thêm có kho", style="Action.TButton", command=self._au_add_all_in_stock).pack(
            side="left", padx=2
        )
        ttk.Button(btn_row, text="▲", style="Action.TButton", width=3, command=lambda: self._au_move_selected(-1)).pack(
            side="left", padx=1
        )
        ttk.Button(btn_row, text="▼", style="Action.TButton", width=3, command=lambda: self._au_move_selected(1)).pack(
            side="left", padx=1
        )
        ttk.Button(btn_row, text="🗑️ Xóa", style="Danger.TButton", command=self._au_remove_selected).pack(
            side="left", padx=2
        )
        ttk.Button(btn_row, text="⚡ Nâng cấp ngay", style="Action.TButton", command=self._do_army_upgrade_now).pack(
            side="left", padx=(6, 2)
        )
        self.au_start_btn = ttk.Button(
            btn_row, text="▶️ Bắt đầu", style="Success.TButton", command=self._toggle_army_upgrade_running
        )
        self.au_start_btn.pack(side="left", padx=2)

        self.au_status_lbl = tk.Label(self._au_container, text="", bg=CARD, fg=MUTED, font=("Segoe UI", 9))
        self.au_status_lbl.pack(anchor="w", padx=2, pady=(0, 3))

        # 4. Bảng hàng đợi nâng cấp đa Thành / đa loại
        table_frame = tk.Frame(self._au_container, bg=CARD)
        table_frame.pack(fill="both", expand=True)

        cols = ("sel", "city", "weapon", "batch", "reserve", "stock", "status")
        self.au_tree = ttk.Treeview(table_frame, columns=cols, show="headings", selectmode="browse")
        self.au_tree.heading("sel", text="Bật")
        self.au_tree.heading("city", text="Thành")
        self.au_tree.heading("weapon", text="Quân Giới")
        self.au_tree.heading("batch", text="SL/lượt")
        self.au_tree.heading("reserve", text="Giữ lại")
        self.au_tree.heading("stock", text="Tồn kho")
        self.au_tree.heading("status", text="Trạng thái")

        self.au_tree.column("sel", width=38, anchor="center")
        self.au_tree.column("city", width=95, anchor="w")
        self.au_tree.column("weapon", width=155, anchor="w")
        self.au_tree.column("batch", width=80, anchor="center")
        self.au_tree.column("reserve", width=65, anchor="e")
        self.au_tree.column("stock", width=80, anchor="e")
        self.au_tree.column("status", width=110, anchor="w")

        au_scroll = ttk.Scrollbar(table_frame, orient="vertical", command=self.au_tree.yview)
        self.au_tree.configure(yscrollcommand=au_scroll.set)
        au_scroll.pack(side="right", fill="y")
        self.au_tree.pack(side="left", fill="both", expand=True)

        self.au_tree.bind("<ButtonRelease-1>", self._on_au_tree_click)
        self.au_tree.bind("<<TreeviewSelect>>", self._on_au_tree_select)

    def _get_au_cities(self) -> list:
        if not getattr(self, "roster", None):
            return []
        return list(self.roster.cities) if self.roster.cities else [b for b in self.roster.bases if not b.is_camp]

    def _get_current_au_city_id(self) -> Optional[int]:
        if not hasattr(self, "au_city_combo"):
            return None
        idx = self.au_city_combo.current()
        cities = self._get_au_cities()
        if 0 <= idx < len(cities):
            return int(cities[idx].id)
        return None

    def _get_current_au_weapon_id(self) -> int:
        if not hasattr(self, "au_weapon_combo"):
            return 450
        idx = self.au_weapon_combo.current()
        if 0 <= idx < len(ARMY_UPGRADE_ORDER):
            return ARMY_UPGRADE_ORDER[idx]
        return 450

    def _get_current_au_batch_mode(self) -> str:
        if hasattr(self, "au_batch_mode_combo") and self.au_batch_mode_combo.current() == 1:
            return UPGRADE_BATCH_MODE_FIXED
        return UPGRADE_BATCH_MODE_MAX_8H

    def _au_city_name(self, city_id: int) -> str:
        for c in self._get_au_cities():
            if int(c.id) == int(city_id):
                return str(c.name)
        return f"Thành {city_id}"

    def _sync_au_cities(self) -> None:
        if not hasattr(self, "au_city_combo"):
            return
        cities = self._get_au_cities()
        items = [f"{c.name} ({c.id})" for c in cities]
        self.au_city_combo["values"] = items
        if items and (not self.au_city_combo.get() or self.au_city_combo.get() not in items):
            self.au_city_combo.current(0)
        self._refresh_au_tree()
        self._update_au_preview()

    def _on_au_city_selected(self) -> None:
        self._update_au_preview()

    def _on_au_batch_mode_changed(self) -> None:
        mode = self._get_current_au_batch_mode()
        if hasattr(self, "au_amount_entry"):
            self.au_amount_entry.configure(state="normal" if mode == UPGRADE_BATCH_MODE_FIXED else "disabled")
        self._update_au_preview()

    def _update_au_preview(self) -> None:
        if not hasattr(self, "au_preview_var"):
            return
        state: Optional[ArmoryState] = getattr(self, "_au_state", None)
        wid = self._get_current_au_weapon_id()
        dst_name = get_upgrade_dst_name(wid)
        cid = self._get_current_au_city_id()
        stock_txt = ""
        if cid is not None and cid in getattr(self, "_au_stocks", {}):
            cnt = int(self._au_stocks[cid].get(wid, 0))
            stock_txt = f" | Tồn kho: {cnt:,}"

        if state is None or not state.is_unlocked:
            self.au_preview_var.set(f"Đích: {dst_name}{stock_txt}")
            return
        mode = self._get_current_au_batch_mode()
        amt_raw = self.au_amount_var.get() if hasattr(self, "au_amount_var") else "1000"
        amt = int(amt_raw) if str(amt_raw).strip().isdigit() else 0
        send_amt, out_amt, dur = preview_upgrade_amount(mode, amt, state.rate_per_1000, state.batch_per_10min)
        if send_amt <= 0:
            self.au_preview_var.set(f"Đích: {dst_name} | Dự kiến: 0{stock_txt}")
            return
        self.au_preview_var.set(
            f"Đích: {dst_name} | Gửi {send_amt:,} → Nhận {out_amt:,} ({format_duration_hms(dur)}){stock_txt}"
        )

    def _update_au_armory_labels(self) -> None:
        if not hasattr(self, "au_armory_info_var"):
            return
        state: Optional[ArmoryState] = getattr(self, "_au_state", None)
        if state is None:
            self.au_armory_info_var.set("Quân Giới Khố: chưa tải (bấm 🔄 Làm mới)")
            self.au_countdown_var.set("Trạng thái: Chưa kiểm tra")
            return
        if not state.is_unlocked:
            self.au_armory_info_var.set("Quân Giới Khố: Chưa đủ cấp / Chưa chiếm quận thành")
            self.au_countdown_var.set("Trạng thái: Không khả dụng")
            return
        pct = state.rate_per_1000 / 10.0
        self.au_armory_info_var.set(
            f"Quân Giới Khố: Tỷ lệ {pct:.1f}% ({state.rate_per_1000}/1000) | "
            f"{state.batch_per_10min:,}/10p | Tối đa 8h: {state.max_batch_amount:,}"
        )
        rem = state.live_remaining_seconds()
        if rem > 0:
            src_name = get_upgrade_weapon_name(state.active_src_gid)
            dst_name = get_upgrade_dst_name(state.active_src_gid)
            self.au_countdown_var.set(
                f"⏳ Đang nâng: {state.active_src_amount:,} {src_name} → "
                f"{state.active_dst_amount:,} {dst_name} | Còn {format_duration_hms(rem)}"
            )
        else:
            self.au_countdown_var.set("✅ Quân Giới Khố: Đang rảnh")
        self._update_au_preview()

    def _ensure_au_countdown_timer(self) -> None:
        if getattr(self, "_destroyed", False):
            return
        if getattr(self, "_au_countdown_after_id", None) is not None:
            return
        self._tick_au_countdown()

    def _tick_au_countdown(self) -> None:
        self._au_countdown_after_id = None
        if getattr(self, "_destroyed", False):
            return
        if getattr(self, "_au_state", None) is not None:
            self._update_au_armory_labels()
        try:
            self._au_countdown_after_id = self.after(1000, self._tick_au_countdown)
        except Exception:
            self._au_countdown_after_id = None

    def _refresh_au_tree(self) -> None:
        if not hasattr(self, "au_tree"):
            return
        sel = self.au_tree.selection()
        selected_idx = int(sel[0]) if sel and sel[0].isdigit() else None
        self.au_tree.delete(*self.au_tree.get_children())
        stocks_by_city = getattr(self, "_au_stocks", {})
        statuses = getattr(self, "_au_item_statuses", {})
        for idx, it in enumerate(getattr(self, "au_items", [])):
            chk = "☑" if it.enabled else "☐"
            cname = f"{self._au_city_name(it.city_id)} ({it.city_id})"
            wname = f"{it.weapon_id}. {get_upgrade_weapon_name(it.weapon_id)}"
            batch_txt = "Tối đa 8h" if it.batch_mode != UPGRADE_BATCH_MODE_FIXED else str(it.amount)
            city_stocks = stocks_by_city.get(int(it.city_id))
            stock_txt = f"{city_stocks.get(int(it.weapon_id), 0):,}" if isinstance(city_stocks, dict) else "?"
            st_txt = statuses.get(f"{it.city_id}:{it.weapon_id}", "Sẵn sàng" if it.enabled else "Tắt")
            self.au_tree.insert(
                "",
                "end",
                iid=str(idx),
                values=(chk, cname, wname, batch_txt, str(it.reserve), stock_txt, st_txt),
            )
        if selected_idx is not None and 0 <= selected_idx < len(getattr(self, "au_items", [])):
            self.au_tree.selection_set(str(selected_idx))

    def _on_au_tree_click(self, event) -> None:
        if self.au_tree.identify_region(event.x, event.y) != "cell":
            return
        col = self.au_tree.identify_column(event.x)
        row_id = self.au_tree.identify_row(event.y)
        if not row_id or not row_id.isdigit():
            return
        idx = int(row_id)
        if not (0 <= idx < len(self.au_items)):
            return
        if col == "#1":
            self.au_items[idx].enabled = not self.au_items[idx].enabled
            self._refresh_au_tree()
            self.au_tree.selection_set(str(idx))
            self._schedule_auto_save()

    def _on_au_tree_select(self, _event=None) -> None:
        sel = self.au_tree.selection()
        if not sel or not sel[0].isdigit():
            return
        idx = int(sel[0])
        if not (0 <= idx < len(self.au_items)):
            return
        it = self.au_items[idx]
        for c_idx, c in enumerate(self._get_au_cities()):
            if int(c.id) == int(it.city_id):
                self.au_city_combo.current(c_idx)
                break
        if it.weapon_id in ARMY_UPGRADE_ORDER:
            self.au_weapon_combo.current(ARMY_UPGRADE_ORDER.index(it.weapon_id))
        self.au_batch_mode_combo.current(1 if it.batch_mode == UPGRADE_BATCH_MODE_FIXED else 0)
        self.au_amount_var.set(str(it.amount))
        self.au_reserve_var.set(str(it.reserve))
        self._on_au_batch_mode_changed()

    def _au_add_or_update(self) -> None:
        mb = resolve_dashboard_symbol("messagebox", messagebox)
        cid = self._get_current_au_city_id()
        if not cid:
            mb.showwarning("Cảnh báo", "Vui lòng chọn một Thành hợp lệ!")
            return
        wid = self._get_current_au_weapon_id()
        mode = self._get_current_au_batch_mode()
        amt = self.au_amount_var.get().strip() or "1000"
        res = self.au_reserve_var.get().strip() or "0"
        if not amt.isdigit() or int(amt) <= 0:
            amt = "1000"
        if not res.isdigit():
            res = "0"

        for idx, existing in enumerate(self.au_items):
            if int(existing.city_id) == cid and int(existing.weapon_id) == wid:
                existing.batch_mode = mode
                existing.amount = amt
                existing.reserve = res
                existing.enabled = True
                self._refresh_au_tree()
                self.au_tree.selection_set(str(idx))
                self._schedule_auto_save()
                return

        self.au_items.append(
            ArmyUpgradeItemConfig(
                city_id=cid,
                weapon_id=wid,
                batch_mode=mode,
                amount=amt,
                reserve=res,
                enabled=True,
            )
        )
        self._refresh_au_tree()
        self.au_tree.selection_set(str(len(self.au_items) - 1))
        self._schedule_auto_save()

    def _au_safe_after(self, fn) -> None:
        if getattr(self, "_destroyed", False):
            return
        try:
            self.after(0, fn)
        except (RuntimeError, tk.TclError):
            pass

    def _au_add_all_in_stock(self) -> None:
        mb = resolve_dashboard_symbol("messagebox", messagebox)
        cid = self._get_current_au_city_id()
        if not cid:
            mb.showwarning("Cảnh báo", "Vui lòng chọn một Thành hợp lệ!")
            return
        upgrader_cls = resolve_dashboard_symbol("ArmyEquipmentUpgrader", _DefaultArmyEquipmentUpgrader)

        def _worker():
            try:
                upgrader = upgrader_cls(self.gateway)
                stocks = self._au_stocks.get(cid)
                if stocks is None:
                    stocks = upgrader.fetch_city_stocks(cid)
                    self._au_stocks[cid] = dict(stocks)
                added = 0
                for wid in ARMY_UPGRADE_ORDER:
                    if int(stocks.get(wid, 0)) > 0:
                        if not any(int(x.city_id) == cid and int(x.weapon_id) == wid for x in self.au_items):
                            self.au_items.append(
                                ArmyUpgradeItemConfig(
                                    city_id=cid,
                                    weapon_id=wid,
                                    batch_mode=UPGRADE_BATCH_MODE_MAX_8H,
                                    amount="1000",
                                    reserve="0",
                                    enabled=True,
                                )
                            )
                            added += 1

                def _ui():
                    self._refresh_au_tree()
                    self._update_au_preview()
                    self.au_status_lbl.config(
                        text=f"Đã thêm {added} loại quân giới có trong kho Thành {self._au_city_name(cid)}."
                    )
                    if added > 0:
                        self._schedule_auto_save()

                self._au_safe_after(_ui)
            except CaptchaRequired:
                self._au_notify_captcha("Tải kho Quân Giới gặp Captcha (mã 110).")
            except Exception as exc:
                self._au_safe_after(lambda e=exc: self.au_status_lbl.config(text=f"❌ Lỗi tải kho: {e}"))

        threading.Thread(target=_worker, daemon=True).start()

    def _au_move_selected(self, delta: int) -> None:
        sel = self.au_tree.selection()
        if not sel or not sel[0].isdigit():
            return
        idx = int(sel[0])
        new_idx = idx + delta
        if not (0 <= idx < len(self.au_items)) or not (0 <= new_idx < len(self.au_items)):
            return
        self.au_items[idx], self.au_items[new_idx] = self.au_items[new_idx], self.au_items[idx]
        self._refresh_au_tree()
        self.au_tree.selection_set(str(new_idx))
        self._schedule_auto_save()

    def _au_remove_selected(self) -> None:
        sel = self.au_tree.selection()
        if not sel or not sel[0].isdigit():
            return
        idx = int(sel[0])
        if 0 <= idx < len(self.au_items):
            self.au_items.pop(idx)
            self._refresh_au_tree()
            self._schedule_auto_save()

    def _au_notify_captcha(self, reason: str) -> None:
        dispatch_alert = resolve_dashboard_symbol("dispatch_system_alert", dispatch_system_alert)
        acct_key = f"{self.username} @ S{self.server_id}" if getattr(self, "username", "") else f"S{self.server_id}"
        cfg = getattr(self, "notification_config", None)
        dispatch_alert(
            event_type="captcha",
            account_key=acct_key,
            title="Cần giải Captcha",
            message=reason,
            config=cfg,
            on_log=lambda m: self._log_global(m),
        )

    def _refresh_au_armory_state(self) -> None:
        upgrader_cls = resolve_dashboard_symbol("ArmyEquipmentUpgrader", _DefaultArmyEquipmentUpgrader)
        cid = self._get_current_au_city_id()
        self.au_status_lbl.config(text="Đang tải trạng thái Quân Giới Khố...")

        def _worker():
            try:
                upgrader = upgrader_cls(self.gateway)
                state = upgrader.fetch_status()
                if cid:
                    try:
                        self._au_stocks[cid] = dict(upgrader.fetch_city_stocks(cid))
                    except CaptchaRequired:
                        raise
                    except Exception:
                        pass

                def _ui():
                    if state is not None:
                        self._au_state = state
                        self._ensure_au_countdown_timer()
                        self._update_au_armory_labels()
                        self._refresh_au_tree()
                        self.au_status_lbl.config(text=f"Đã cập nhật lúc {time.strftime('%H:%M:%S')}")
                    else:
                        self.au_status_lbl.config(text="❌ Không đọc được Quân Giới Khố (Common.ashx?id=149)")

                self._au_safe_after(_ui)
            except CaptchaRequired:
                self._au_notify_captcha("Đọc trạng thái Quân Giới Khố gặp Captcha (mã 110).")
                self._au_safe_after(lambda: self.au_status_lbl.config(text="⚠️ Gặp Captcha (mã 110)"))
            except Exception as exc:
                self._au_safe_after(lambda e=exc: self.au_status_lbl.config(text=f"❌ Lỗi: {e}"))

        threading.Thread(target=_worker, daemon=True).start()

    def _fetch_au_city_stocks_async(self) -> None:
        mb = resolve_dashboard_symbol("messagebox", messagebox)
        cid = self._get_current_au_city_id()
        if not cid:
            mb.showwarning("Cảnh báo", "Vui lòng chọn một Thành hợp lệ!")
            return
        upgrader_cls = resolve_dashboard_symbol("ArmyEquipmentUpgrader", _DefaultArmyEquipmentUpgrader)
        self.au_status_lbl.config(text=f"Đang tải kho Thành {self._au_city_name(cid)}...")

        def _worker():
            try:
                upgrader = upgrader_cls(self.gateway)
                stocks = upgrader.fetch_city_stocks(cid)
                self._au_stocks[cid] = dict(stocks)
                state = self._au_state or upgrader.fetch_status()
                if state is not None:
                    self._au_state = state

                def _ui():
                    self._ensure_au_countdown_timer()
                    self._update_au_armory_labels()
                    self._refresh_au_tree()
                    self._update_au_preview()
                    self.au_status_lbl.config(text=f"Đã tải kho Thành {self._au_city_name(cid)} ({time.strftime('%H:%M:%S')})")

                self._au_safe_after(_ui)
            except CaptchaRequired:
                self._au_notify_captcha("Tải tồn kho Quân Giới gặp Captcha (mã 110).")
                self._au_safe_after(lambda: self.au_status_lbl.config(text="⚠️ Gặp Captcha (mã 110)"))
            except Exception as exc:
                self._au_safe_after(lambda e=exc: self.au_status_lbl.config(text=f"❌ Lỗi tải kho: {e}"))

        threading.Thread(target=_worker, daemon=True).start()

    def _do_army_upgrade_now(self) -> None:
        mb = resolve_dashboard_symbol("messagebox", messagebox)
        cid = self._get_current_au_city_id()
        if not cid:
            mb.showwarning("Cảnh báo", "Vui lòng chọn một Thành hợp lệ!")
            return
        wid = self._get_current_au_weapon_id()
        mode = self._get_current_au_batch_mode()
        amt_raw = self.au_amount_var.get().strip()
        res_raw = self.au_reserve_var.get().strip()
        amt = int(amt_raw) if amt_raw.isdigit() and int(amt_raw) > 0 else 1000
        res = int(res_raw) if res_raw.isdigit() else 0
        upgrader_cls = resolve_dashboard_symbol("ArmyEquipmentUpgrader", _DefaultArmyEquipmentUpgrader)
        self.au_status_lbl.config(text=f"Đang gửi lệnh nâng cấp {get_upgrade_weapon_name(wid)}...")

        def _worker():
            try:
                upgrader = upgrader_cls(self.gateway)
                ok, _ret, msg, new_state = upgrader.upgrade_once(
                    cid,
                    wid,
                    batch_mode=mode,
                    amount=amt,
                    reserve=res,
                    notify=lambda m: self._log_global(m),
                )
                if new_state is not None:
                    self._au_state = new_state
                if ok:
                    try:
                        self._au_stocks[cid] = dict(upgrader.fetch_city_stocks(cid))
                    except CaptchaRequired:
                        raise
                    except Exception:
                        pass
                self._au_item_statuses[f"{cid}:{wid}"] = (
                    f"Đang nâng ({time.strftime('%H:%M:%S')})" if ok else msg
                )

                def _ui():
                    self._ensure_au_countdown_timer()
                    self._update_au_armory_labels()
                    self._refresh_au_tree()
                    self.au_status_lbl.config(text=msg)

                self._au_safe_after(_ui)
            except CaptchaRequired:
                self._au_notify_captcha("Nâng Cấp Quân Giới gặp Captcha (mã 110).")
                self._au_safe_after(lambda: self.au_status_lbl.config(text="⚠️ Gặp Captcha (mã 110)"))
            except Exception as exc:
                self._au_safe_after(lambda e=exc: self.au_status_lbl.config(text=f"❌ Lỗi: {e}"))

        threading.Thread(target=_worker, daemon=True).start()

    def _toggle_army_upgrade_running(self) -> None:
        mb = resolve_dashboard_symbol("messagebox", messagebox)
        if not self._au_running:
            enabled = [it for it in self.au_items if it.enabled and it.city_id > 0 and get_upgrade_pair(it.weapon_id)]
            if not enabled:
                mb.showwarning("Cảnh báo", "Vui lòng thêm và bật ít nhất 1 mục trong hàng đợi Nâng Cấp Quân Giới!")
                return
            self._au_running = True
            self._au_stop_event.clear()
            self.au_start_btn.configure(text="⏹️ Dừng", style="Danger.TButton")
            self.au_status_lbl.config(text=f"Đang chạy tự động ({len(enabled)} mục bật)...")
            self._ensure_au_countdown_timer()
            self._au_thread = threading.Thread(target=self._au_worker_loop, daemon=True)
            self._au_thread.start()
        else:
            self._au_running = False
            self._au_stop_event.set()
            self.au_start_btn.configure(text="▶️ Bắt đầu", style="Success.TButton")
            self.au_status_lbl.config(text="Đã dừng nâng cấp tự động.")

    def _au_set_ui_stopped(self, status_text: str) -> None:
        def _ui():
            self._au_running = False
            if hasattr(self, "au_start_btn"):
                self.au_start_btn.configure(text="▶️ Bắt đầu", style="Success.TButton")
            if hasattr(self, "au_status_lbl"):
                self.au_status_lbl.config(text=status_text)
            self._update_au_armory_labels()
            self._refresh_au_tree()

        try:
            self.after(0, _ui)
        except (RuntimeError, tk.TclError):
            pass

    def _au_worker_loop(self) -> None:
        upgrader_cls = resolve_dashboard_symbol("ArmyEquipmentUpgrader", _DefaultArmyEquipmentUpgrader)
        upgrader = upgrader_cls(self.gateway)
        try:
            while self._au_running and not self._au_stop_event.is_set():
                state = upgrader.fetch_status()
                if state is None:
                    self._au_safe_after(lambda: self.au_status_lbl.config(text="⚠️ Lỗi đọc Quân Giới Khố, thử lại sau 30s..."))
                    if self._au_stop_event.wait(30.0):
                        break
                    continue

                self._au_state = state
                self._au_safe_after(self._update_au_armory_labels)

                if not state.is_unlocked:
                    self._log_global("⏹️ Dừng Nâng Cấp Quân Giới: Chưa đủ cấp Quân Giới Khố (ret=323).")
                    self._au_set_ui_stopped("Chưa đủ cấp Quân Giới Khố (ret=323)")
                    return

                if state.is_busy:
                    rem = state.live_remaining_seconds()
                    self._au_safe_after(
                        lambda r=rem: self.au_status_lbl.config(text=f"⏳ Đang chờ lượt hiện tại ({format_duration_hms(r)})..."),
                    )
                    if self._au_stop_event.wait(max(1.0, float(rem) + UPGRADE_WAIT_BUFFER_SECONDS)):
                        break
                    continue

                items = [
                    it for it in list(self.au_items)
                    if it.enabled and it.city_id > 0 and get_upgrade_pair(it.weapon_id) is not None
                ]
                if not items:
                    self._au_set_ui_stopped("Hàng đợi trống")
                    return

                city_stocks_cache: dict[int, Optional[dict[int, int]]] = {}
                had_stock_read_ok = False
                dispatched = False
                stop_now = False
                need_wait_busy = False

                for it in items:
                    if not self._au_running or self._au_stop_event.is_set():
                        stop_now = True
                        break
                    cid = int(it.city_id)
                    wid = int(it.weapon_id)
                    item_key = f"{cid}:{wid}"
                    if cid not in city_stocks_cache:
                        try:
                            fetched = upgrader.fetch_city_stocks(cid)
                            city_stocks_cache[cid] = fetched
                            self._au_stocks[cid] = dict(fetched)
                            had_stock_read_ok = True
                        except CaptchaRequired:
                            raise
                        except Exception as exc:
                            city_stocks_cache[cid] = None
                            self._au_item_statuses[item_key] = f"Lỗi đọc kho ({exc})"
                            continue
                    elif city_stocks_cache[cid] is not None:
                        had_stock_read_ok = True

                    stocks_map = city_stocks_cache[cid]
                    if stocks_map is None:
                        continue
                    stock = int(stocks_map.get(wid, 0))
                    reserve_val = max(0, int(it.reserve)) if str(it.reserve).isdigit() else 0
                    amt_val = max(1, int(it.amount)) if str(it.amount).isdigit() and int(it.amount) > 0 else 1000
                    calc = calculate_upgrade_batch(
                        stock=stock,
                        reserve=reserve_val,
                        rate_per_1000=state.rate_per_1000,
                        batch_per_10min=state.batch_per_10min,
                        batch_mode=it.batch_mode,
                        fixed_amount=amt_val,
                    )
                    if calc.expected_output <= 0:
                        self._au_item_statuses[item_key] = "Hết kho khả dụng"
                        continue

                    ok, ret, msg, new_state = upgrader.upgrade_once(
                        cid,
                        wid,
                        batch_mode=it.batch_mode,
                        amount=amt_val,
                        reserve=reserve_val,
                        notify=lambda m: self._log_global(m),
                        state=state,
                        known_stock=stock,
                    )
                    if new_state is not None:
                        self._au_state = new_state
                        state = new_state
                    if ok:
                        dispatched = True
                        stocks_map[wid] = max(0, stock - calc.send_amount)
                        self._au_stocks[cid] = dict(stocks_map)
                        self._au_item_statuses[item_key] = f"Đang nâng ({time.strftime('%H:%M:%S')})"
                        self._au_safe_after(lambda m=msg: (self.au_status_lbl.config(text=m), self._update_au_armory_labels(), self._refresh_au_tree()))
                        break
                    if ret == 323:
                        self._au_item_statuses[item_key] = "Thiếu cấp Quân Giới Khố"
                        self._au_set_ui_stopped("Chưa đủ cấp Quân Giới Khố (ret=323)")
                        return
                    if ret == 48:
                        need_wait_busy = True
                        break
                    if ret in (42, 321):
                        self._au_item_statuses[item_key] = "Hết kho / Dưới mức tối thiểu"
                        continue
                    self._au_item_statuses[item_key] = msg

                if stop_now:
                    break
                if dispatched or need_wait_busy:
                    continue
                if had_stock_read_ok:
                    self._log_global("✅ Nâng Cấp Quân Giới: Hoàn tất / Hết kho khả dụng trên toàn bộ hàng đợi.")
                    self._au_set_ui_stopped("Hoàn tất / Hết kho")
                    return
                self._au_safe_after(lambda: self.au_status_lbl.config(text="⚠️ Lỗi đọc kho Thành, thử lại sau 30s..."))
                if self._au_stop_event.wait(30.0):
                    break
        except CaptchaRequired:
            self._au_notify_captcha("Nâng Cấp Quân Giới gặp Captcha (mã 110).")
            self._au_set_ui_stopped("Tạm dừng (Captcha)")
            return
        except Exception as exc:
            self._log_global(f"❌ Lỗi vòng lặp Nâng Cấp Quân Giới: {exc}")
            self._au_set_ui_stopped(f"❌ Lỗi: {exc}")
            return
        self._au_set_ui_stopped("Đã dừng nâng cấp tự động.")
