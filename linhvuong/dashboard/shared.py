"""Thành phần giao diện dùng chung, bảng màu và helper điều phối cho Dashboard."""

import sys
import tkinter as tk
from tkinter import ttk
from typing import Any, Callable, Optional, Union

from ..battle import (
    attack_action_label_from_mode,
    attack_action_mode_from_label,
    normalize_attack_action_mode,
)

BG, CARD, FG, MUTED, ACCENT, SUCCESS, DANGER = (
    "#14161f",
    "#1e2130",
    "#e8eaf2",
    "#8a90b0",
    "#6c7bff",
    "#28a745",
    "#dc3545",
)
ROLE_TEXT = {"van": "Văn quan", "vo": "Võ tướng"}

# Cấu hình Cắt Tỉa Nhật Ký Giao Diện (ADR-0030)
DEFAULT_MAX_LOG_LINES = 500  # Ngưỡng dòng tối đa cho các tab tác vụ thông thường
BATCH_TRIM_LINES = 100  # Số dòng cắt tỉa theo khối khi chạm ngưỡng
COMBAT_MAX_LOG_LINES = 300  # Ngưỡng dòng tối đa cho tab Chiến Trường
COMBAT_TRIM_LINES = 60  # Số dòng cắt tỉa theo khối cho tab Chiến Trường


def resolve_dashboard_symbol(name: str, default: Any) -> Any:
    """Truy xuất phụ thuộc qua namespace `linhvuong.dashboard` để giữ tương thích mock/patch."""
    pkg = sys.modules.get("linhvuong.dashboard")
    if pkg is not None and hasattr(pkg, name):
        return getattr(pkg, name)
    return default


def format_army_cells(
    roster: Any, general_id: int, base_id: Optional[int] = None
) -> tuple[Any, Any, Any, Any]:
    """Định dạng 4 cột (Bộ, Kỵ, Cung, Tổng) cho bảng tướng UI; không hiển thị 0 khi lỗi đọc."""
    disp_fn = getattr(roster, "display_army_of", None)
    if callable(disp_fn):
        army, reliable = disp_fn(general_id, base_id)
    else:
        army = roster.army_of(general_id)
        reliable = (
            getattr(roster, "has_reliable_armies", lambda _b: True)(base_id)
            if base_id is not None
            else True
        )
    if army is None:
        return ("-", "-", "-", "-") if not reliable else (0, 0, 0, 0)
    if not reliable:
        return (
            f"{army.infantry}?",
            f"{army.cavalry}?",
            f"{army.archers}?",
            f"{army.total}?",
        )
    return (army.infantry, army.cavalry, army.archers, army.total)


def safe_int_var(var: Any, default: int = 0) -> int:
    """Đọc số nguyên từ Tk variable (bỏ dấu phẩy/khoảng trắng); lỗi hoặc rỗng trả về default."""
    if var is None:
        return default
    try:
        s = str(var.get() or "").replace(",", "").strip()
        return int(s) if s else default
    except (ValueError, TypeError, tk.TclError):
        return default


def sync_action_mode_from_combo(var: tk.StringVar, combo: ttk.Combobox) -> str:
    """Đồng bộ mã attack_action_mode chuẩn v2 từ giá trị đang chọn trên combobox."""
    mode_code = attack_action_mode_from_label(combo.get())
    var.set(mode_code)
    return mode_code


def apply_action_mode_widgets(
    var: Optional[tk.StringVar],
    combo: Optional[ttk.Combobox],
    action_mode: Optional[str] = None,
) -> None:
    """Khôi phục combobox và StringVar Chiêu tấn công theo mã chuẩn v2."""
    norm_mode = normalize_attack_action_mode(action_mode)
    if combo is not None:
        try:
            target_label = attack_action_label_from_mode(norm_mode)
            vals = list(combo["values"])
            if target_label in vals:
                combo.set(target_label)
            elif vals:
                combo.current(0)
        except (ValueError, TypeError, tk.TclError):
            pass
    if var is not None:
        var.set(norm_mode)


class MultiSelectDropdown(ttk.Menubutton):
    """Dropdown chọn nhiều lựa chọn với checkboxes trong tk.Menu."""

    def __init__(
        self,
        parent,
        options: list[tuple[int, str]],
        default_selected: Optional[list[int]] = None,
        width: int = 22,
        command: Optional[Callable[[list[int]], None]] = None,
        categories: Optional[dict[str, list[int]]] = None,
        **kwargs,
    ):
        super().__init__(parent, width=width, **kwargs)
        self.options = list(options)
        self.command = command
        self.categories = categories
        default_set = set(default_selected if default_selected is not None else [opt[0] for opt in self.options])
        self.vars: dict[int, tk.BooleanVar] = {
            val: tk.BooleanVar(value=(val in default_set)) for val, _ in self.options
        }

        self.menu = tk.Menu(self, tearoff=False)
        self["menu"] = self.menu

        self.menu.add_command(label="✅ Chọn tất cả", command=self.select_all)
        self.menu.add_command(label="❌ Bỏ chọn tất cả", command=self.deselect_all)
        self.menu.add_separator()

        if categories:
            opt_map = dict(self.options)
            for cat_name, item_ids in categories.items():
                sub = tk.Menu(self.menu, tearoff=False)

                def _make_cat_toggle(ids, select: bool):
                    def _fn():
                        for iid in ids:
                            if iid in self.vars:
                                self.vars[iid].set(select)
                        self._on_toggle()
                    return _fn

                sub.add_command(label=f"✅ Chọn tất cả ({len(item_ids)})", command=_make_cat_toggle(item_ids, True))
                sub.add_command(label="❌ Bỏ chọn nhóm", command=_make_cat_toggle(item_ids, False))
                sub.add_separator()

                for val in item_ids:
                    if val in opt_map:
                        sub.add_checkbutton(
                            label=opt_map[val],
                            variable=self.vars[val],
                            onvalue=True,
                            offvalue=False,
                            command=self._on_toggle,
                        )
                self.menu.add_cascade(label=f"{cat_name} ({len(item_ids)}) ‣", menu=sub)
        else:
            for val, label in self.options:
                self.menu.add_checkbutton(
                    label=label,
                    variable=self.vars[val],
                    onvalue=True,
                    offvalue=False,
                    command=self._on_toggle,
                )

        self._update_label()

    def _update_label(self) -> None:
        selected = self.get_selected()
        total = len(self.options)
        if len(selected) == total:
            self.config(text=f"Tất cả ({total}) ▾")
        elif not selected:
            self.config(text="Chưa chọn ▾")
        elif len(selected) <= 2:
            labels = []
            opt_map = dict(self.options)
            for val in selected:
                raw_lbl = opt_map.get(val, str(val))
                if " - " in raw_lbl:
                    labels.append(raw_lbl.split(" - ")[0])
                elif " (" in raw_lbl:
                    cleaned = raw_lbl.split(" (")[0]
                    if ". " in cleaned:
                        cleaned = cleaned.split(". ", 1)[-1]
                    labels.append(cleaned)
                else:
                    labels.append(raw_lbl)
            self.config(text=f"{', '.join(labels)} ▾")
        else:
            self.config(text=f"Đã chọn {len(selected)} loại ▾")

    def _on_toggle(self) -> None:
        self._update_label()
        if self.command:
            self.command(self.get_selected())

    def get_selected(self) -> list[int]:
        return [val for val, _ in self.options if self.vars[val].get()]

    def get_selected_str(self) -> str:
        return ",".join(str(x) for x in self.get_selected())

    def set_selected(self, values: Union[list[int], set[int], tuple[int, ...]]) -> None:
        val_set = {int(x) for x in values if str(x).isdigit()}
        for val, var in self.vars.items():
            var.set(val in val_set)
        self._update_label()
        if self.command:
            self.command(self.get_selected())

    def set_selected_str(self, s: str) -> None:
        if not s:
            self.deselect_all()
            return
        vals = []
        for x in str(s).split(","):
            try:
                vals.append(int(x.strip()))
            except ValueError:
                pass
        self.set_selected(vals)

    def select_all(self) -> None:
        for var in self.vars.values():
            var.set(True)
        self._update_label()
        if self.command:
            self.command(self.get_selected())

    def deselect_all(self) -> None:
        for var in self.vars.values():
            var.set(False)
        self._update_label()
        if self.command:
            self.command(self.get_selected())
