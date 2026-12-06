"""Nhiệm vụ Luyện Văn: Tự động kiểm tra và xoay vòng Thái thú & Quân sư theo Cấp Mục Tiêu (ADR-0053)."""

from dataclasses import dataclass, field
import math
import threading
from typing import Any, Callable, Optional

from ..gateway import GatewayClient
from ..generals import (
    OFFICE_TYPE_ADVISOR,
    OFFICE_TYPE_MAYOR,
    OFFICE_TYPE_REMOVE,
    set_city_official,
)
from ..profile import CityCivilLevelingConfig, CivilLevelingProfile
from ..roster import General, Roster, fetch_roster
from .base import CaptchaRequired

ROLE_MAYOR = "mayor"
ROLE_ADVISOR = "advisor"

DEFAULT_TARGET_LEVEL = 100
DEFAULT_INTERVAL_MINUTES = 10
MIN_INTERVAL_MINUTES = 1

_NON_REUSABLE_OFFICIAL_ERRORS = frozenset({10020, 10022, 10023, 10033, 10037})

_ROLE_LABELS = {
    ROLE_MAYOR: "Thái thú",
    ROLE_ADVISOR: "Quân sư",
}

_ROLE_SHORT = {
    ROLE_MAYOR: "TT",
    ROLE_ADVISOR: "QS",
}

_ROLE_OFFICE_TYPE = {
    ROLE_MAYOR: OFFICE_TYPE_MAYOR,
    ROLE_ADVISOR: OFFICE_TYPE_ADVISOR,
}


def _emit(cb: Optional[Callable[[str], None]], msg: str) -> None:
    if cb:
        cb(msg)


def _raise_if_captcha(ret: int) -> None:
    if ret in (110, 73):
        raise CaptchaRequired()


def parse_target_level(raw: Any, default: int = DEFAULT_TARGET_LEVEL) -> int:
    """Chuyển đổi Cấp Mục Tiêu Luyện Văn thành số nguyên >= 1."""
    try:
        text = str(raw).strip() if raw is not None else ""
        val = int(float(text)) if text != "" else int(default)
    except (ValueError, TypeError):
        val = int(default)
    return max(1, val)


def parse_interval_minutes(raw: Any, default: float = float(DEFAULT_INTERVAL_MINUTES)) -> float:
    """Chuyển đổi Chu Kỳ Kiểm Tra Luyện Văn (phút) thành số thực >= 1.0."""
    try:
        text = str(raw).strip().replace(",", ".") if raw is not None else ""
        val = float(text) if text != "" else float(default)
    except (ValueError, TypeError):
        val = float(default)
    if not math.isfinite(val):
        val = float(default)
    return max(float(MIN_INTERVAL_MINUTES), val)


def find_city_officials(generals: list[General]) -> tuple[Optional[General], Optional[General]]:
    """Tìm Văn quan đang giữ chức Thái thú (special_status=1) và Quân sư (special_status=2)."""
    mayor: Optional[General] = None
    advisor: Optional[General] = None
    for gen in generals:
        if gen.role != "van":
            continue
        if gen.special_status == 1 and mayor is None:
            mayor = gen
        elif gen.special_status == 2 and advisor is None:
            advisor = gen
    return mayor, advisor


def _candidate_sort_key(gen: General, slot_role: str) -> tuple[int, int, int]:
    specialty = gen.stat3 if slot_role == ROLE_MAYOR else gen.stat2
    return (-int(gen.level), -int(specialty), int(gen.id))


def eligible_civil_candidates(
    generals: list[General],
    target_level: int,
    active_tactician_ids: set[int],
    exclude_ids: set[int],
    slot_role: str,
) -> list[General]:
    """Lọc và sắp xếp Văn quan nhàn rỗi cùng Thành đạt điều kiện (< target_level)."""
    tl = parse_target_level(target_level)
    candidates = [
        g
        for g in generals
        if g.role == "van"
        and g.status == 0
        and g.special_status == 0
        and g.id not in active_tactician_ids
        and g.id not in exclude_ids
        and g.level < tl
    ]
    candidates.sort(key=lambda g: _candidate_sort_key(g, slot_role))
    return candidates


def count_eligible_candidates(
    generals: list[General],
    target_level: int,
    active_tactician_ids: set[int],
) -> int:
    """Đếm số Văn quan dự bị cùng Thành đang rảnh và chưa đạt Cấp Mục Tiêu."""
    tl = parse_target_level(target_level)
    return sum(
        1
        for g in generals
        if g.role == "van"
        and g.status == 0
        and g.special_status == 0
        and g.id not in active_tactician_ids
        and g.level < tl
    )


@dataclass
class CityCivilSlotResult:
    role: str
    action: str  # kept_training | swapped | appointed | kept_no_candidate | empty_no_candidate | skipped_busy | failed
    old_general_id: int = 0
    old_general_name: str = ""
    old_level: int = 0
    new_general_id: int = 0
    new_general_name: str = ""
    new_level: int = 0
    note: str = ""


@dataclass
class CityCivilLevelingResult:
    city_id: int
    city_name: str
    slots: list[CityCivilSlotResult] = field(default_factory=list)
    city_status: str = ""


@dataclass
class CivilLevelingSummary:
    target_level: int = DEFAULT_TARGET_LEVEL
    checked_cities: int = 0
    checked_slots: int = 0
    swapped: int = 0
    appointed: int = 0
    kept_training: int = 0
    kept_no_candidate: int = 0
    empty_no_candidate: int = 0
    skipped_busy: int = 0
    failed: int = 0
    rolled_back: int = 0
    stopped: bool = False
    city_results: list[CityCivilLevelingResult] = field(default_factory=list)
    city_statuses: dict[int, str] = field(default_factory=dict)


def _format_slot_summary(slot: CityCivilSlotResult, target_level: int) -> str:
    short = _ROLE_SHORT.get(slot.role, slot.role)
    if slot.action == "swapped":
        return f"Đã đổi {short} → {slot.new_general_name} (Lv.{slot.new_level})"
    if slot.action == "appointed":
        return f"Đã bổ nhiệm {short} → {slot.new_general_name} (Lv.{slot.new_level})"
    if slot.action == "kept_training":
        return f"{short} Lv.{slot.old_level}/{target_level}"
    if slot.action == "kept_no_candidate":
        return f"{short} đạt Lv.{slot.old_level} (hết dự bị)"
    if slot.action == "empty_no_candidate":
        return f"{short} trống (chưa có dự bị)"
    if slot.action == "skipped_busy":
        return f"{short} đang bận"
    return f"{short} lỗi"


def _process_city_slot(
    gateway: GatewayClient,
    city_id: int,
    city_name: str,
    slot_role: str,
    current: Optional[General],
    gens_in_city: list[General],
    target_level: int,
    active_tactician_ids: set[int],
    used_ids: set[int],
    bad_candidate_ids: set[int],
    summary: CivilLevelingSummary,
    on_log: Optional[Callable[[str], None]],
) -> CityCivilSlotResult:
    summary.checked_slots += 1
    role_label = _ROLE_LABELS[slot_role]
    office_type = _ROLE_OFFICE_TYPE[slot_role]

    # 1. Đương nhiệm chưa đạt cấp mục tiêu -> tiếp tục luyện
    if current is not None and current.level < target_level:
        summary.kept_training += 1
        _emit(
            on_log,
            f"   ⏳ [{city_name}] {role_label} {current.name} (Lv.{current.level}/{target_level}) chưa đạt mục tiêu, tiếp tục luyện.",
        )
        return CityCivilSlotResult(
            role=slot_role,
            action="kept_training",
            old_general_id=current.id,
            old_general_name=current.name,
            old_level=current.level,
        )

    # 2. Đương nhiệm đã đạt mục tiêu nhưng đang bận -> chờ chu kỳ sau
    if current is not None and current.status != 0:
        summary.skipped_busy += 1
        _emit(
            on_log,
            f"   ⚠️ [{city_name}] {role_label} {current.name} (Lv.{current.level}) đang bận ({current.status_text}), chờ lượt sau.",
        )
        return CityCivilSlotResult(
            role=slot_role,
            action="skipped_busy",
            old_general_id=current.id,
            old_general_name=current.name,
            old_level=current.level,
            note=current.status_text,
        )

    exclude_ids = used_ids | bad_candidate_ids
    if current is not None:
        exclude_ids = exclude_ids | {current.id}

    candidates = eligible_civil_candidates(
        gens_in_city,
        target_level=target_level,
        active_tactician_ids=active_tactician_ids,
        exclude_ids=exclude_ids,
        slot_role=slot_role,
    )

    # 3. Ô trống (chưa có Thái thú / Quân sư)
    if current is None:
        if not candidates:
            summary.empty_no_candidate += 1
            _emit(
                on_log,
                f"   ℹ️ [{city_name}] Ghế {role_label} đang trống nhưng không có Văn quan < Lv.{target_level} khả dụng.",
            )
            return CityCivilSlotResult(role=slot_role, action="empty_no_candidate")

        for cand in candidates:
            ok_set, ret_set, msg_set = set_city_official(gateway, city_id, cand.id, office_type)
            _raise_if_captcha(ret_set)
            if ok_set:
                used_ids.add(cand.id)
                summary.appointed += 1
                _emit(
                    on_log,
                    f"   ✅ [{city_name}] Bổ nhiệm {role_label}: {cand.name} (Lv.{cand.level}) vào ghế trống.",
                )
                return CityCivilSlotResult(
                    role=slot_role,
                    action="appointed",
                    new_general_id=cand.id,
                    new_general_name=cand.name,
                    new_level=cand.level,
                )
            _emit(
                on_log,
                f"   ⚠️ [{city_name}] Bổ nhiệm {role_label} {cand.name} (Lv.{cand.level}) thất bại ({msg_set}).",
            )
            if ret_set in _NON_REUSABLE_OFFICIAL_ERRORS:
                bad_candidate_ids.add(cand.id)

        summary.failed += 1
        return CityCivilSlotResult(role=slot_role, action="failed", note="Không bổ nhiệm được ứng viên nào")

    # 4. Đương nhiệm đã đạt cấp mục tiêu (>= target_level) và đang rảnh (status == 0)
    if not candidates:
        summary.kept_no_candidate += 1
        _emit(
            on_log,
            f"   ℹ️ [{city_name}] {role_label} {current.name} đã đạt Lv.{current.level}/{target_level} nhưng hết Văn quan < Lv.{target_level}; giữ nguyên.",
        )
        return CityCivilSlotResult(
            role=slot_role,
            action="kept_no_candidate",
            old_general_id=current.id,
            old_general_name=current.name,
            old_level=current.level,
        )

    # Giao dịch 2 bước có hoàn tác: chỉ bãi nhiệm khi đã có ít nhất 1 ứng viên hợp lệ
    ok_rm, ret_rm, msg_rm = set_city_official(gateway, city_id, current.id, OFFICE_TYPE_REMOVE)
    _raise_if_captcha(ret_rm)
    if not ok_rm:
        summary.failed += 1
        _emit(
            on_log,
            f"   ❌ [{city_name}] Bãi nhiệm {role_label} cũ {current.name} thất bại: {msg_rm}",
        )
        return CityCivilSlotResult(
            role=slot_role,
            action="failed",
            old_general_id=current.id,
            old_general_name=current.name,
            old_level=current.level,
            note=msg_rm,
        )

    for cand in candidates:
        ok_set, ret_set, msg_set = set_city_official(gateway, city_id, cand.id, office_type)
        _raise_if_captcha(ret_set)
        if ok_set:
            used_ids.add(cand.id)
            summary.swapped += 1
            _emit(
                on_log,
                f"   🔄 [{city_name}] Đổi {role_label}: {current.name} (Lv.{current.level} ≥ {target_level}) → {cand.name} (Lv.{cand.level}).",
            )
            return CityCivilSlotResult(
                role=slot_role,
                action="swapped",
                old_general_id=current.id,
                old_general_name=current.name,
                old_level=current.level,
                new_general_id=cand.id,
                new_general_name=cand.name,
                new_level=cand.level,
            )
        _emit(
            on_log,
            f"   ⚠️ [{city_name}] Bổ nhiệm {role_label} mới {cand.name} (Lv.{cand.level}) thất bại ({msg_set}).",
        )
        if ret_set in _NON_REUSABLE_OFFICIAL_ERRORS:
            bad_candidate_ids.add(cand.id)

    # Mọi ứng viên mới đều thất bại -> hoàn tác bổ nhiệm lại đương nhiệm cũ
    ok_rb, ret_rb, msg_rb = set_city_official(gateway, city_id, current.id, office_type)
    _raise_if_captcha(ret_rb)
    if ok_rb:
        summary.rolled_back += 1
        _emit(
            on_log,
            f"   ↩️ [{city_name}] Đã hoàn tác bổ nhiệm lại {role_label} {current.name} sau khi bổ nhiệm mới thất bại.",
        )
    else:
        _emit(
            on_log,
            f"   ❌ [{city_name}] Hoàn tác {role_label} {current.name} thất bại: {msg_rb}",
        )

    summary.failed += 1
    return CityCivilSlotResult(
        role=slot_role,
        action="failed",
        old_general_id=current.id,
        old_general_name=current.name,
        old_level=current.level,
        note="Bổ nhiệm mới thất bại",
    )


def run_civil_leveling_cycle(
    gateway: GatewayClient,
    city_configs: dict[Any, CityCivilLevelingConfig],
    target_level: int,
    roster: Optional[Roster] = None,
    stop_event: Optional[threading.Event] = None,
    on_log: Optional[Callable[[str], None]] = None,
) -> tuple[CivilLevelingSummary, Roster]:
    """Thực thi 1 chu kỳ Luyện Văn cho các Thành đang bật Thái thú hoặc Quân sư."""
    tl = parse_target_level(target_level)
    if roster is None:
        _emit(on_log, "📡 Đang tải danh sách Thành & Văn quan...")
        roster = fetch_roster(gateway, include_civil=True, include_cities=True)

    normalized_cfgs: dict[int, CityCivilLevelingConfig] = {}
    for raw_cid, cfg in (city_configs or {}).items():
        try:
            cid_int = int(cfg.city_id) if getattr(cfg, "city_id", 0) else int(raw_cid)
        except (TypeError, ValueError):
            continue
        if cid_int > 0:
            normalized_cfgs[cid_int] = cfg

    summary = CivilLevelingSummary(target_level=tl)
    active_tac_ids = roster.active_tactician_ids()

    enabled_cities = [
        city
        for city in roster.cities
        if city.id > 0
        and not city.is_camp
        and city.id in normalized_cfgs
        and (normalized_cfgs[city.id].mayor_enabled or normalized_cfgs[city.id].advisor_enabled)
    ]

    if not enabled_cities:
        _emit(on_log, "ℹ️ Chưa bật Thành nào (Thái thú / Quân sư) cho Luyện Văn.")
        return summary, roster

    _emit(on_log, f"📜 Bắt đầu kiểm tra Luyện Văn cho {len(enabled_cities)} Thành (Cấp Mục Tiêu: {tl})...")

    for city in enabled_cities:
        if stop_event and stop_event.is_set():
            summary.stopped = True
            _emit(on_log, "🛑 Đã dừng Luyện Văn theo yêu cầu.")
            break

        cfg = normalized_cfgs[city.id]
        summary.checked_cities += 1
        gens_in_city = roster.generals_of(city.id)
        mayor, advisor = find_city_officials(gens_in_city)
        used_ids: set[int] = set()
        bad_candidate_ids: set[int] = set()
        slot_results: list[CityCivilSlotResult] = []

        # Xử lý Thái thú trước, Quân sư sau
        if cfg.mayor_enabled:
            slot_results.append(
                _process_city_slot(
                    gateway=gateway,
                    city_id=city.id,
                    city_name=city.name,
                    slot_role=ROLE_MAYOR,
                    current=mayor,
                    gens_in_city=gens_in_city,
                    target_level=tl,
                    active_tactician_ids=active_tac_ids,
                    used_ids=used_ids,
                    bad_candidate_ids=bad_candidate_ids,
                    summary=summary,
                    on_log=on_log,
                )
            )
        if cfg.advisor_enabled:
            if stop_event and stop_event.is_set():
                summary.stopped = True
                _emit(on_log, "🛑 Đã dừng Luyện Văn theo yêu cầu.")
                break
            slot_results.append(
                _process_city_slot(
                    gateway=gateway,
                    city_id=city.id,
                    city_name=city.name,
                    slot_role=ROLE_ADVISOR,
                    current=advisor,
                    gens_in_city=gens_in_city,
                    target_level=tl,
                    active_tactician_ids=active_tac_ids,
                    used_ids=used_ids,
                    bad_candidate_ids=bad_candidate_ids,
                    summary=summary,
                    on_log=on_log,
                )
            )

        city_status = " · ".join(_format_slot_summary(sr, tl) for sr in slot_results) if slot_results else "Chờ"
        summary.city_statuses[city.id] = city_status
        summary.city_results.append(
            CityCivilLevelingResult(
                city_id=city.id,
                city_name=city.name,
                slots=slot_results,
                city_status=city_status,
            )
        )

    if (summary.swapped > 0 or summary.appointed > 0) and not summary.stopped:
        try:
            roster = fetch_roster(gateway, include_civil=True, include_cities=True)
        except CaptchaRequired:
            raise
        except Exception:
            pass

    _emit(
        on_log,
        f"📊 Hoàn tất Luyện Văn: đổi {summary.swapped}, bổ nhiệm trống {summary.appointed}, "
        f"đang luyện {summary.kept_training}, hết dự bị {summary.kept_no_candidate + summary.empty_no_candidate}, "
        f"bận {summary.skipped_busy}, lỗi {summary.failed}.",
    )
    return summary, roster


class CivilLevelingTask:
    """Tác vụ Luyện Văn chạy định kỳ qua AutomationEngine (luôn duy trì vòng lặp)."""

    def __init__(
        self,
        gateway: GatewayClient,
        get_profile: Callable[[], CivilLevelingProfile],
        on_log: Optional[Callable[[str], None]] = None,
        on_cycle_done: Optional[Callable[[CivilLevelingSummary, Roster], None]] = None,
        stop_event: Optional[threading.Event] = None,
        lock: Optional[threading.Lock] = None,
    ):
        self.gateway = gateway
        self.get_profile = get_profile
        self.on_log = on_log
        self.on_cycle_done = on_cycle_done
        self.stop_event = stop_event
        self._lock = lock

    def run_step(self) -> str:
        prof = self.get_profile()
        tl = parse_target_level(getattr(prof, "target_level", DEFAULT_TARGET_LEVEL))
        cities = getattr(prof, "cities", {}) or {}
        if self._lock is not None:
            with self._lock:
                summary, latest_roster = run_civil_leveling_cycle(
                    self.gateway,
                    city_configs=cities,
                    target_level=tl,
                    roster=None,
                    stop_event=self.stop_event,
                    on_log=self.on_log,
                )
        else:
            summary, latest_roster = run_civil_leveling_cycle(
                self.gateway,
                city_configs=cities,
                target_level=tl,
                roster=None,
                stop_event=self.stop_event,
                on_log=self.on_log,
            )
        if self.on_cycle_done is not None:
            self.on_cycle_done(summary, latest_roster)
        return "ok"

    def reset(self) -> None:
        return None
