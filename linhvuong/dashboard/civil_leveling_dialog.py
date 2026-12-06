"""Cửa sổ Luyện Văn (xoay vòng Thái thú & Quân sư theo Cấp Mục Tiêu) trên Dashboard (ADR-0053)."""

import logging
import threading
import time
import tkinter as tk
from tkinter import messagebox as _default_messagebox, ttk
from typing import Optional

from ..gui import set_app_icon
from ..profile import CityCivilLevelingConfig, CivilLevelingProfile
from ..roster import Roster, fetch_roster as _default_fetch_roster
from ..tasks.base import CaptchaRequired
from ..tasks.civil_leveling import (
    CivilLevelingSummary,
    CivilLevelingTask,
    count_eligible_candidates,
    find_city_officials,
    parse_interval_minutes,
    parse_target_level,
    run_civil_leveling_cycle,
)
from .shared import ACCENT, BG, CARD, FG, MUTED, resolve_dashboard_symbol

logger = logging.getLogger("linhvuong.dashboard")


class CivilLevelingDialogMixin:
    """Quản lý hộp thoại & vòng lặp Luyện Văn (Thái thú & Quân sư) trên Dashboard."""

    def _collect_civil_leveling_profile_dict(self) -> dict:
        cities_out: dict[str, dict] = {}
        for cid, cfg in getattr(self, "civil_leveling_configs", {}).items():
            try:
                cid_int = int(cid)
            except (TypeError, ValueError):
                continue
            if cid_int <= 0:
                continue
            cities_out[str(cid_int)] = {
                "city_id": cid_int,
                "name": str(getattr(cfg, "name", "") or ""),
                "mayor_enabled": bool(getattr(cfg, "mayor_enabled", False)),
                "advisor_enabled": bool(getattr(cfg, "advisor_enabled", False)),
            }
        return {
            "target_level": self.cl_target_level_var.get() if hasattr(self, "cl_target_level_var") else "100",
            "interval": self.cl_interval_var.get() if hasattr(self, "cl_interval_var") else "10",
            "cities": cities_out,
        }

    def _apply_civil_leveling_profile_dict(self, cl_data: dict) -> None:
        if not isinstance(cl_data, dict):
            return
        prof = CivilLevelingProfile.from_dict(cl_data)
        if hasattr(self, "cl_target_level_var"):
            self.cl_target_level_var.set(str(prof.target_level))
        if hasattr(self, "cl_interval_var"):
            self.cl_interval_var.set(str(prof.interval))
        configs: dict[int, CityCivilLevelingConfig] = {}
        for cid_str, cfg in prof.cities.items():
            try:
                cid = int(cfg.city_id or cid_str)
            except (TypeError, ValueError):
                continue
            if cid > 0:
                configs[cid] = cfg
        self.civil_leveling_configs = configs
        self._refresh_cl_tree()

    def _get_civil_leveling_profile_snapshot(self) -> CivilLevelingProfile:
        cities_map: dict[str, CityCivilLevelingConfig] = {}
        for cid, cfg in list(getattr(self, "civil_leveling_configs", {}).items()):
            cities_map[str(cid)] = CityCivilLevelingConfig(
                city_id=int(cid),
                name=str(getattr(cfg, "name", "") or ""),
                mayor_enabled=bool(getattr(cfg, "mayor_enabled", False)),
                advisor_enabled=bool(getattr(cfg, "advisor_enabled", False)),
            )
        tl = self.cl_target_level_var.get() if hasattr(self, "cl_target_level_var") else "100"
        iv = self.cl_interval_var.get() if hasattr(self, "cl_interval_var") else "10"
        return CivilLevelingProfile(target_level=str(tl), interval=str(iv), cities=cities_map)

    def _ensure_cl_city_config(self, city_id: int, city_name: str = "") -> CityCivilLevelingConfig:
        configs = getattr(self, "civil_leveling_configs", None)
        if configs is None:
            configs = {}
            self.civil_leveling_configs = configs
        cfg = configs.get(city_id)
        if cfg is None:
            cfg = CityCivilLevelingConfig(city_id=int(city_id), name=city_name)
            configs[city_id] = cfg
        elif city_name and cfg.name != city_name:
            cfg.name = city_name
        return cfg

    def _has_cl_enabled_city(self) -> bool:
        roster = getattr(self, "roster", None)
        valid_ids = {c.id for c in roster.cities} if roster and roster.cities else None
        for cid, cfg in getattr(self, "civil_leveling_configs", {}).items():
            if not (cfg.mayor_enabled or cfg.advisor_enabled):
                continue
            if cid > 0 and (valid_ids is None or cid in valid_ids):
                return True
        return False

    def _append_cl_log(self, msg: str) -> None:
        line = f"[{time.strftime('%H:%M:%S')}] {msg}\n"
        hist = getattr(self, "_cl_log_history", None)
        if hist is None:
            hist = []
            self._cl_log_history = hist
        hist.append(line)
        if len(hist) > 150:
            del hist[:-120]
        widget = getattr(self, "cl_log_text", None)
        if widget is not None and hasattr(widget, "winfo_exists"):
            try:
                if widget.winfo_exists():
                    self._append_text_buffer(widget, line)
            except Exception:
                pass

    def _is_cl_loop_running(self) -> bool:
        engine = getattr(self, "engine", None)
        return bool(engine is not None and engine.is_running("civil_leveling"))

    def _update_cl_controls(self) -> None:
        running = self._is_cl_loop_running()
        btn = getattr(self, "civil_leveling_btn", None)
        if btn is not None:
            try:
                if btn.winfo_exists():
                    btn.configure(
                        text="📜 Luyện Văn (Đang chạy)" if running else "📜 Luyện Văn",
                        style="Success.TButton" if running else "Action.TButton",
                    )
            except Exception:
                pass
        tbtn = getattr(self, "cl_toggle_btn", None)
        if tbtn is not None:
            try:
                if tbtn.winfo_exists():
                    tbtn.configure(
                        text="⏹️ Dừng Luyện Văn" if running else "▶️ Chạy Luyện Văn",
                        style="Danger.TButton" if running else "Success.TButton",
                    )
            except Exception:
                pass

    def _open_civil_leveling_dialog(self) -> None:
        existing = getattr(self, "_cl_dialog", None)
        if existing is not None and existing.winfo_exists():
            existing.lift()
            existing.focus_force()
            self._refresh_cl_tree()
            self._update_cl_controls()
            return

        win = tk.Toplevel(self)
        win.title("📜 Luyện Văn — Xoay Vòng Thái Thú & Quân Sư")
        win.geometry("980x640")
        win.minsize(820, 520)
        win.configure(bg=BG)
        win.transient(self)
        set_app_icon(win)
        self._cl_dialog = win

        win.protocol("WM_DELETE_WINDOW", win.destroy)

        # Thanh cấu hình chung
        top_bar = tk.Frame(win, bg=BG)
        top_bar.pack(fill="x", padx=12, pady=(10, 4))

        tk.Label(top_bar, text="Cấp Mục Tiêu:", bg=BG, fg=FG, font=("Segoe UI", 10, "bold")).pack(side="left", padx=(0, 4))
        tl_entry = ttk.Entry(top_bar, textvariable=self.cl_target_level_var, width=6)
        tl_entry.pack(side="left", padx=(0, 12))
        tl_entry.bind("<KeyRelease>", lambda _e: self._refresh_cl_tree())
        tl_entry.bind("<FocusOut>", lambda _e: self._refresh_cl_tree())

        tk.Label(top_bar, text="Chu kỳ (phút):", bg=BG, fg=FG, font=("Segoe UI", 10, "bold")).pack(side="left", padx=(0, 4))
        ttk.Entry(top_bar, textvariable=self.cl_interval_var, width=6).pack(side="left", padx=(0, 12))

        ttk.Button(top_bar, text="☑ Tất cả TT", style="Action.TButton", command=lambda: self._cl_bulk_toggle("mayor", True)).pack(
            side="left", padx=2
        )
        ttk.Button(top_bar, text="☐ Bỏ TT", style="Action.TButton", command=lambda: self._cl_bulk_toggle("mayor", False)).pack(
            side="left", padx=2
        )
        ttk.Button(top_bar, text="☑ Tất cả QS", style="Action.TButton", command=lambda: self._cl_bulk_toggle("advisor", True)).pack(
            side="left", padx=2
        )
        ttk.Button(top_bar, text="☐ Bỏ QS", style="Action.TButton", command=lambda: self._cl_bulk_toggle("advisor", False)).pack(
            side="left", padx=2
        )
        self.cl_refresh_btn = ttk.Button(top_bar, text="🔄 Làm mới", style="Action.TButton", command=self._cl_refresh_roster)
        self.cl_refresh_btn.pack(side="right", padx=2)

        # Thanh nút thực thi
        ctrl_bar = tk.Frame(win, bg=BG)
        ctrl_bar.pack(fill="x", padx=12, pady=(2, 6))

        ttk.Button(ctrl_bar, text="⚡ Kiểm tra & đổi ngay", style="Action.TButton", command=self._run_civil_leveling_once).pack(
            side="left", padx=(0, 6)
        )
        self.cl_toggle_btn = ttk.Button(
            ctrl_bar, text="▶️ Chạy Luyện Văn", style="Success.TButton", command=self._toggle_civil_leveling_loop
        )
        self.cl_toggle_btn.pack(side="left", padx=(0, 10))

        if not hasattr(self, "cl_status_var"):
            self.cl_status_var = tk.StringVar(value="Sẵn sàng")
        tk.Label(ctrl_bar, textvariable=self.cl_status_var, bg=BG, fg=ACCENT, font=("Segoe UI", 9, "bold")).pack(side="left")

        tk.Label(
            win,
            text="💡 Bấm vào cột 'Luyện TT' hoặc 'Luyện QS' để bật/tắt theo từng Thành (không áp dụng cho Doanh trại). Hết Văn quan < Cấp Mục Tiêu hệ thống sẽ giữ nguyên đương nhiệm.",
            bg=BG,
            fg=MUTED,
            font=("Segoe UI", 9),
        ).pack(anchor="w", padx=12, pady=(0, 4))

        # Bảng Thành
        tree_frame = ttk.LabelFrame(win, text="Danh sách Thành & Chức vụ hiện tại", style="Card.TLabelframe")
        tree_frame.pack(fill="both", expand=True, padx=12, pady=4)

        self.cl_tree = ttk.Treeview(
            tree_frame,
            columns=("mayor_sel", "mayor", "advisor_sel", "advisor", "reserve", "status"),
            show="tree headings",
            selectmode="browse",
        )
        for col, text, w, anchor in (
            ("#0", "Thành", 125, "w"),
            ("mayor_sel", "Luyện TT", 72, "center"),
            ("mayor", "Thái thú hiện tại", 170, "w"),
            ("advisor_sel", "Luyện QS", 72, "center"),
            ("advisor", "Quân sư hiện tại", 170, "w"),
            ("reserve", "Dự bị (<MT)", 88, "center"),
            ("status", "Trạng thái", 215, "w"),
        ):
            self.cl_tree.heading(col, text=text)
            self.cl_tree.column(col, width=w, anchor=anchor)

        cl_scroll = ttk.Scrollbar(tree_frame, orient="vertical", command=self.cl_tree.yview)
        self.cl_tree.configure(yscrollcommand=cl_scroll.set)
        self.cl_tree.pack(side="left", fill="both", expand=True, padx=(6, 0), pady=6)
        cl_scroll.pack(side="right", fill="y", padx=(0, 6), pady=6)

        self.cl_tree.bind("<Button-1>", self._on_cl_tree_click)
        self.cl_tree.bind("<space>", self._on_cl_tree_space)

        # Nhật ký Luyện Văn
        log_frame = ttk.LabelFrame(win, text="Nhật ký Luyện Văn", style="Card.TLabelframe")
        log_frame.pack(fill="x", padx=12, pady=(4, 10))
        self.cl_log_text = tk.Text(
            log_frame, height=6, bg=CARD, fg=FG, insertbackground=FG, relief="flat", font=("Consolas", 9)
        )
        self.cl_log_text.pack(fill="x", padx=6, pady=6)
        for old_line in getattr(self, "_cl_log_history", []):
            self.cl_log_text.insert("end", old_line)
        self.cl_log_text.see("end")

        self._refresh_cl_tree()
        self._update_cl_controls()

    def _cl_bulk_toggle(self, field_name: str, value: bool) -> None:
        roster = getattr(self, "roster", None)
        if not roster:
            return
        for city in roster.cities:
            if city.id <= 0 or city.is_camp:
                continue
            cfg = self._ensure_cl_city_config(city.id, city.name)
            if field_name == "mayor":
                cfg.mayor_enabled = bool(value)
            else:
                cfg.advisor_enabled = bool(value)
        if hasattr(self, "_schedule_auto_save"):
            self._schedule_auto_save()
        self._refresh_cl_tree()

    def _on_cl_tree_click(self, event) -> str | None:
        region = self.cl_tree.identify("region", event.x, event.y)
        if region not in ("cell", "tree"):
            return None
        iid = self.cl_tree.identify_row(event.y)
        col = self.cl_tree.identify_column(event.x)
        if not iid:
            return None
        try:
            cid = int(iid)
        except ValueError:
            return None
        city = self.roster.base_by_id(cid) if getattr(self, "roster", None) else None
        cfg = self._ensure_cl_city_config(cid, city.name if city else "")
        if col == "#1":
            cfg.mayor_enabled = not cfg.mayor_enabled
        elif col == "#3":
            cfg.advisor_enabled = not cfg.advisor_enabled
        else:
            return None
        if hasattr(self, "_schedule_auto_save"):
            self._schedule_auto_save()
        self._refresh_cl_tree()
        return "break"

    def _on_cl_tree_space(self, _event=None) -> str | None:
        sel = self.cl_tree.selection()
        if not sel:
            return None
        try:
            cid = int(sel[0])
        except ValueError:
            return None
        city = self.roster.base_by_id(cid) if getattr(self, "roster", None) else None
        cfg = self._ensure_cl_city_config(cid, city.name if city else "")
        new_val = not (cfg.mayor_enabled and cfg.advisor_enabled)
        cfg.mayor_enabled = new_val
        cfg.advisor_enabled = new_val
        if hasattr(self, "_schedule_auto_save"):
            self._schedule_auto_save()
        self._refresh_cl_tree()
        return "break"

    def _refresh_cl_tree(self) -> None:
        if not hasattr(self, "cl_tree") or not self.cl_tree.winfo_exists():
            return
        self.cl_tree.delete(*self.cl_tree.get_children())
        roster = getattr(self, "roster", None)
        if not roster or not getattr(roster, "cities", None):
            return

        tl = parse_target_level(self.cl_target_level_var.get() if hasattr(self, "cl_target_level_var") else "100")
        active_tac_ids = roster.active_tactician_ids()
        city_statuses = getattr(self, "_cl_city_statuses", {})

        for city in roster.cities:
            if city.id <= 0 or city.is_camp:
                continue
            cfg = self._ensure_cl_city_config(city.id, city.name)
            gens = roster.generals_of(city.id)
            mayor, advisor = find_city_officials(gens)
            reserve_cnt = count_eligible_candidates(gens, tl, active_tac_ids)

            def _fmt_official(gen) -> str:
                if gen is None:
                    return "(Trống)"
                mark = " ✅" if gen.level >= tl else ""
                busy = f" [{gen.status_text}]" if gen.status != 0 else ""
                return f"{gen.name} (Lv.{gen.level}){mark}{busy}"

            st_txt = city_statuses.get(city.id)
            if not st_txt:
                st_txt = "Sẵn sàng" if (cfg.mayor_enabled or cfg.advisor_enabled) else "Tắt"

            self.cl_tree.insert(
                "",
                "end",
                iid=str(city.id),
                text=city.name,
                values=(
                    "☑" if cfg.mayor_enabled else "☐",
                    _fmt_official(mayor),
                    "☑" if cfg.advisor_enabled else "☐",
                    _fmt_official(advisor),
                    str(reserve_cnt),
                    st_txt,
                ),
            )

    def _on_cl_roster_updated(self) -> None:
        self._refresh_cl_tree()
        self._update_cl_controls()

    def _cl_refresh_roster(self) -> None:
        btn = getattr(self, "cl_refresh_btn", None)
        if btn is not None:
            try:
                btn.state(["disabled"])
            except Exception:
                pass
        if hasattr(self, "cl_status_var"):
            self.cl_status_var.set("Đang làm mới dữ liệu Thành & Tướng...")

        def _worker():
            fetch_fn = resolve_dashboard_symbol("fetch_roster", _default_fetch_roster)
            try:
                roster = fetch_fn(self.gateway)
            except Exception as exc:
                self._append_cl_log(f"❌ Làm mới thất bại: {exc}")
                roster = None

            def _finish():
                if getattr(self, "_destroyed", False):
                    return
                if btn is not None:
                    try:
                        if btn.winfo_exists():
                            btn.state(["!disabled"])
                    except Exception:
                        pass
                if roster is not None:
                    self._apply_loaded_roster(roster)
                    if hasattr(self, "cl_status_var"):
                        self.cl_status_var.set("Đã làm mới dữ liệu")

            if not getattr(self, "_destroyed", False):
                self.after(0, _finish)

        threading.Thread(target=_worker, daemon=True).start()

    def _handle_cl_cycle_result(self, summary: CivilLevelingSummary, latest_roster: Roster) -> None:
        if getattr(self, "_destroyed", False):
            return
        if not hasattr(self, "_cl_city_statuses"):
            self._cl_city_statuses = {}
        self._cl_city_statuses.update(summary.city_statuses)
        if hasattr(self, "cl_status_var"):
            self.cl_status_var.set(
                f"Kiểm tra {summary.checked_cities} thành: đổi {summary.swapped}, "
                f"bổ nhiệm {summary.appointed} ({time.strftime('%H:%M:%S')})"
            )
        if latest_roster and getattr(latest_roster, "bases", None):
            if summary.swapped > 0 or summary.appointed > 0:
                self._apply_loaded_roster(latest_roster)
            else:
                self.roster = latest_roster
                self._refresh_cl_tree()
        else:
            self._refresh_cl_tree()

    def _run_civil_leveling_once(self) -> None:
        msgbox = resolve_dashboard_symbol("messagebox", _default_messagebox)
        if getattr(self, "_cl_once_running", False):
            return
        if not self._has_cl_enabled_city():
            msgbox.showinfo(
                "Chưa chọn Thành",
                "Vui lòng tích bật Luyện TT hoặc Luyện QS cho ít nhất 1 Thành trước khi chạy.",
                parent=getattr(self, "_cl_dialog", None) or self,
            )
            return

        self._cl_once_running = True
        if hasattr(self, "cl_status_var"):
            self.cl_status_var.set("Đang kiểm tra & đổi Văn quan...")

        def _worker():
            try:
                prof = self._get_civil_leveling_profile_snapshot()
                tl = parse_target_level(prof.target_level)
                lock = getattr(self, "_cl_lock", None)
                if lock is not None:
                    with lock:
                        summary, latest_roster = run_civil_leveling_cycle(
                            self.gateway,
                            city_configs=prof.cities,
                            target_level=tl,
                            roster=None,
                            on_log=self._append_cl_log,
                        )
                else:
                    summary, latest_roster = run_civil_leveling_cycle(
                        self.gateway,
                        city_configs=prof.cities,
                        target_level=tl,
                        roster=None,
                        on_log=self._append_cl_log,
                    )
                if not getattr(self, "_destroyed", False):
                    self.after(0, self._handle_cl_cycle_result, summary, latest_roster)
            except CaptchaRequired:
                self._append_cl_log("⚠️ Gặp Captcha (mã 110) khi Luyện Văn!")
                if not getattr(self, "_destroyed", False):
                    self.after(0, lambda: self.cl_status_var.set("Tạm dừng (Captcha)") if hasattr(self, "cl_status_var") else None)
            except Exception as exc:
                self._append_cl_log(f"❌ Lỗi Luyện Văn: {exc}")
                if not getattr(self, "_destroyed", False):
                    self.after(0, lambda m=str(exc): self.cl_status_var.set(f"Lỗi: {m}") if hasattr(self, "cl_status_var") else None)
            finally:
                self._cl_once_running = False

        threading.Thread(target=_worker, daemon=True).start()

    def _toggle_civil_leveling_loop(self) -> None:
        msgbox = resolve_dashboard_symbol("messagebox", _default_messagebox)
        if self._is_cl_loop_running():
            self.engine.stop("civil_leveling")
            if hasattr(self, "cl_status_var"):
                self.cl_status_var.set("Đang dừng...")
            self._update_cl_controls()
            return

        if not self._has_cl_enabled_city():
            msgbox.showinfo(
                "Chưa chọn Thành",
                "Vui lòng tích bật Luyện TT hoặc Luyện QS cho ít nhất 1 Thành trước khi chạy.",
                parent=getattr(self, "_cl_dialog", None) or self,
            )
            return

        iv_min = parse_interval_minutes(self.cl_interval_var.get() if hasattr(self, "cl_interval_var") else "10")
        interval_sec = max(60.0, iv_min * 60.0)
        task = CivilLevelingTask(
            gateway=self.gateway,
            get_profile=self._get_civil_leveling_profile_snapshot,
            on_log=self._append_cl_log,
            on_cycle_done=lambda s, r: (
                self.after(0, self._handle_cl_cycle_result, s, r)
                if not getattr(self, "_destroyed", False)
                else None
            ),
            lock=getattr(self, "_cl_lock", None),
        )
        if hasattr(self, "cl_status_var"):
            self.cl_status_var.set(f"Đang chạy định kỳ (mỗi {iv_min:g} phút)...")
        self.engine.start("civil_leveling", task, interval=interval_sec, jitter=2.0)
        self._update_cl_controls()
