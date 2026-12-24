"""Tác vụ Cảnh Báo Sớm & Thủ Huyện Thành Liên Minh theo Watchlist (ADR-0062).

- Chỉ quét các Huyện thành nằm trong Watchlist (tuyệt đối không quét mù 164 huyện).
- Cảnh báo sớm theo lịch `Config.Time_type` (UTC+8; Công chiếm huyện `20:00–22:00` = `19:00–21:00` VN).
- Cảnh báo 3 nấc quân tình từ `Common.ashx?id=18` (`initial` kèm thời gian hành quân dự tính,
  `urgent` ≤ 5 phút hoặc chạm ngưỡng cơ hội cuối kịp chi viện, `battle` khi `battle_id > 0`).
- Hỗ trợ tự động chi viện (`Common.ashx?id=49` kiểm tra ≥ 10.000 binh, phí & kịp giờ →
  `OPT.ashx?id=53 lType=2`), điều khiển chiến trường phòng thủ (`BattleEngine`,
  `expected_side="defender"`), và tự triệu hồi (`OPT.ashx?id=40`) sau `recall_grace_minutes`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import logging
import threading
import time
from typing import Any, Callable, Optional

from ..alliance_cities import (
    COUNTY_MAP_ROB_WINDOWS_UTC8,
    COUNTY_OCCUPY_WINDOW_UTC8,
    COUNTY_SUPPLY_ROB_WINDOW_UTC8,
    MIN_REINFORCE_TROOPS,
    AllianceCityCache,
    CountyAlarmState,
    CountyMarch,
    dispatch_reinforce,
    fetch_county_alarm,
    fetch_stationed_out_troops,
    preview_reinforce,
    recall_general,
)
from ..battle import BattleEngine, CombatConfig
from ..notifications import NotificationConfig, dispatch_alliance_defense_alert, format_duration_hms
from ..profile import CountyDefenseConfig
from .base import CaptchaRequired

logger = logging.getLogger("linhvuong.tasks.county_defense")

_UTC8 = timezone(timedelta(hours=8))
_ARRIVAL_MATCH_TOLERANCE_SECONDS = 90.0
_URGENT_THRESHOLD_SECONDS = 300


@dataclass
class _TrackedMarch:
    signature: tuple[int, int, int, int]
    arrival_epoch: float
    stages: set[str] = field(default_factory=set)


def compute_window_status(
    now_epoch: float,
    windows_utc8: tuple[tuple[int, int], ...],
) -> tuple[bool, int, str]:
    """Tính trạng thái khung giờ theo giờ server UTC+8.

    Trả `(is_active, seconds_to_next_open, date_key_utc8)`.
    """
    dt = datetime.fromtimestamp(float(now_epoch), tz=_UTC8)
    sec_of_day = dt.hour * 3600 + dt.minute * 60 + dt.second
    date_key = dt.strftime("%Y-%m-%d")

    for start_s, end_s in windows_utc8:
        if start_s <= sec_of_day < end_s:
            return True, 0, date_key

    future = [start_s - sec_of_day for start_s, _ in windows_utc8 if start_s > sec_of_day]
    if future:
        return False, min(future), date_key
    next_day = min(start_s for start_s, _ in windows_utc8)
    return False, (86400 - sec_of_day) + next_day, date_key


def compute_county_window_status(now_epoch: float) -> dict[str, Any]:
    occ_active, occ_sec, day_key = compute_window_status(now_epoch, (COUNTY_OCCUPY_WINDOW_UTC8,))
    map_active, map_sec, _ = compute_window_status(now_epoch, COUNTY_MAP_ROB_WINDOWS_UTC8)
    sup_active, sup_sec, _ = compute_window_status(now_epoch, (COUNTY_SUPPLY_ROB_WINDOW_UTC8,))
    return {
        "date_utc8": day_key,
        "occupy_active": occ_active,
        "occupy_seconds_to_open": occ_sec,
        "map_rob_active": map_active,
        "map_rob_seconds_to_open": map_sec,
        "supply_rob_active": sup_active,
        "supply_rob_seconds_to_open": sup_sec,
    }


class CountyDefenseTask:
    """Giám sát Watchlist Huyện thành & điều phối chi viện / triệu hồi tự động."""

    def __init__(
        self,
        *,
        gateway: Any,
        account_key: str,
        get_config: Callable[[], CountyDefenseConfig],
        get_notification_config: Callable[[], NotificationConfig],
        get_combat_config: Callable[[], CombatConfig],
        get_county_coords: Callable[[int], tuple[int, int, int, str]],
        get_eligible_generals: Optional[Callable[[int, CountyDefenseConfig], list[int]]] = None,
        cache: Optional[AllianceCityCache] = None,
        log_cb: Optional[Callable[[str], None]] = None,
        web_event_cb: Optional[Callable[[dict], None]] = None,
        on_alarms_cb: Optional[Callable[[dict[int, CountyAlarmState]], None]] = None,
        on_status_cb: Optional[Callable[[str], None]] = None,
        on_captcha_cb: Optional[Callable[[str], None]] = None,
        now_fn: Callable[[], float] = time.time,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self.gateway = gateway
        self.account_key = account_key
        self._get_config = get_config
        self._get_notification_config = get_notification_config
        self._get_combat_config = get_combat_config
        self._get_county_coords = get_county_coords
        self._get_eligible_generals = get_eligible_generals
        self._cache = cache
        self._log_cb = log_cb
        self._web_event_cb = web_event_cb
        self._on_alarms_cb = on_alarms_cb
        self._on_status_cb = on_status_cb
        self._on_captcha_cb = on_captcha_cb
        self._now_fn = now_fn
        self._sleep_fn = sleep_fn

        self._seen_marches: dict[int, list[_TrackedMarch]] = {}
        self._reinforced_nids: dict[int, float] = {}
        self._calm_since: dict[int, float] = {}
        self._battled_bids: set[int] = set()
        self._empty_watchlist_logged = False

    def _log(self, msg: str) -> None:
        if self._log_cb:
            try:
                self._log_cb(msg)
            except Exception:
                pass

    def _set_status(self, text: str) -> None:
        if self._on_status_cb:
            try:
                self._on_status_cb(text)
            except Exception:
                pass

    def _alert(
        self,
        title: str,
        body: str,
        *,
        event_key: str,
        stage_or_kind: str,
        milestone: str,
        battle_url: str = "",
        kind: str = "county_defense",
    ) -> bool:
        return dispatch_alliance_defense_alert(
            account_key=self.account_key,
            title=title,
            message=body,
            kind=kind,
            event_key=event_key,
            stage_or_kind=stage_or_kind,
            milestone=milestone,
            battle_url=battle_url,
            config=self._get_notification_config(),
            on_log=self._log,
            on_web_event=self._web_event_cb,
        )

    def _match_march_record(
        self,
        nid: int,
        march: CountyMarch,
    ) -> _TrackedMarch:
        records = self._seen_marches.setdefault(nid, [])
        sig = march.signature
        for rec in records:
            if rec.signature == sig and abs(rec.arrival_epoch - march.arrival_epoch) <= _ARRIVAL_MATCH_TOLERANCE_SECONDS:
                return rec
        new_rec = _TrackedMarch(signature=sig, arrival_epoch=march.arrival_epoch)
        records.append(new_rec)
        return new_rec

    def _prune_seen_marches(self, nid: int, now: float) -> None:
        records = self._seen_marches.get(nid)
        if not records:
            return
        self._seen_marches[nid] = [r for r in records if (now - r.arrival_epoch) < 3600]

    def _has_troops_at_county(self, nid: int, x: int, y: int, cfg: CountyDefenseConfig) -> bool:
        if nid in self._reinforced_nids:
            return True
        origin_id = int(cfg.source_base_id or 0)
        if origin_id <= 0:
            return False
        stationed = fetch_stationed_out_troops(self.gateway, origin_id)
        if not stationed:
            return False
        return any(
            st.target_id == nid or (x != 0 and y != 0 and st.target_x == x and st.target_y == y)
            for st in stationed
        )

    def _check_window_early_alerts(self, cfg: CountyDefenseConfig, win: dict[str, Any]) -> None:
        day_key = win["date_utc8"]
        if not win["occupy_active"]:
            sec = win["occupy_seconds_to_open"]
            for m in sorted(cfg.window_early_alert_minutes):
                if m > 0 and 0 < sec <= m * 60:
                    self._alert(
                        f"Sắp mở khung giờ Công Chiếm Huyện Thành (~{m} phút)",
                        f"Khung giờ 19:00–21:00 VN (20:00–22:00 server) bắt đầu sau "
                        f"{format_duration_hms(sec)}. Watchlist: {len(cfg.watchlist_nids)} huyện.",
                        event_key=f"county_window:{day_key}",
                        stage_or_kind="occupy",
                        milestone=f"{m}m",
                        kind="county_window",
                    )
                    break

        if cfg.alert_map_rob_window and not win["map_rob_active"]:
            sec = win["map_rob_seconds_to_open"]
            if 0 < sec <= 15 * 60:
                self._alert(
                    "Sắp mở khung giờ Cướp Địa Đồ Huyện Thành",
                    f"Còn {format_duration_hms(sec)} đến giờ mở (12:00–13:00 / 20:00–21:00 VN).",
                    event_key=f"county_window:{day_key}",
                    stage_or_kind="map_rob",
                    milestone="15m",
                    kind="county_window",
                )

        if cfg.alert_supply_rob_window and not win["supply_rob_active"]:
            sec = win["supply_rob_seconds_to_open"]
            if 0 < sec <= 15 * 60:
                self._alert(
                    "Sắp mở khung giờ Cướp Lương Đạo Huyện Thành",
                    f"Còn {format_duration_hms(sec)} đến giờ mở (14:00–17:00 VN).",
                    event_key=f"county_window:{day_key}",
                    stage_or_kind="supply_rob",
                    milestone="15m",
                    kind="county_window",
                )

    def _resolve_reinforce_generals(self, cfg: CountyDefenseConfig) -> list[int]:
        if cfg.general_ids:
            return list(cfg.general_ids)
        if cfg.source_base_id and self._get_eligible_generals:
            return list(self._get_eligible_generals(int(cfg.source_base_id), cfg))
        return []

    def _try_auto_reinforce(
        self,
        nid: int,
        county_name: str,
        mid: int,
        x: int,
        y: int,
        alarm: CountyAlarmState,
        cfg: CountyDefenseConfig,
        now: float,
    ) -> None:
        if cfg.alert_only or not cfg.auto_reinforce:
            return
        if nid in self._reinforced_nids and (now - self._reinforced_nids[nid]) < 600:
            return
        origin_id = int(cfg.source_base_id or 0)
        if origin_id <= 0 or mid <= 0:
            return
        gen_ids = self._resolve_reinforce_generals(cfg)
        if not gen_ids:
            return

        preview, ret, err = preview_reinforce(self.gateway, origin_id, x, y, gen_ids[:3])
        if preview is None:
            self._log(f"⚠️ [{county_name} #{nid}] Không thể xem trước chi viện: {err} (ret={ret})")
            return
        min_req = max(MIN_REINFORCE_TROOPS, cfg.min_troops)
        valid_gens = [
            g["hero_id"]
            for g in preview.generals
            if (g["infantry"] + g["cavalry"] + g["bowman"] + g["mangonel"]) >= min_req
            and g["morale"] >= cfg.min_morale
        ]
        if not valid_gens:
            self._log(
                f"⚠️ [{county_name} #{nid}] Tướng chi viện chưa đủ điều kiện "
                f"(≥{min_req} binh, sĩ khí ≥{cfg.min_morale})."
            )
            return
        if preview.duration_seconds > cfg.max_travel_minutes * 60:
            self._log(
                f"⏭️ [{county_name} #{nid}] Bỏ qua chi viện: hành quân "
                f"{format_duration_hms(preview.duration_seconds)} vượt giới hạn {cfg.max_travel_minutes} phút."
            )
            return
        if cfg.max_money_fee > 0 and preview.money_fee > cfg.max_money_fee:
            self._log(
                f"⏭️ [{county_name} #{nid}] Bỏ qua chi viện: chi phí {preview.money_fee:,} "
                f"vượt hạn mức {cfg.max_money_fee:,}."
            )
            return
        earliest = alarm.earliest_attack_seconds
        if cfg.only_if_arrives_in_time and alarm.battle_id == 0 and earliest is not None:
            if preview.duration_seconds >= earliest:
                self._log(
                    f"⏭️ [{county_name} #{nid}] Bỏ qua chi viện: hành quân "
                    f"{format_duration_hms(preview.duration_seconds)} không kịp trước khi địch chạm thành "
                    f"({format_duration_hms(earliest)})."
                )
                return

        ok, dret, derr = dispatch_reinforce(
            self.gateway,
            origin_id,
            mid,
            valid_gens,
            sleep_fn=self._sleep_fn,
        )
        if ok:
            self._reinforced_nids[nid] = now
            self._calm_since.pop(nid, None)
            self._log(
                f"🛡️ [{county_name} #{nid}] Đã gửi chi viện {len(valid_gens)} tướng "
                f"(hành quân {format_duration_hms(preview.duration_seconds)}, phí {preview.money_fee:,})."
            )
        else:
            self._log(f"❌ [{county_name} #{nid}] Gửi chi viện thất bại: {derr} (ret={dret})")

    def _try_auto_recall(
        self,
        nid: int,
        county_name: str,
        x: int,
        y: int,
        cfg: CountyDefenseConfig,
        now: float,
    ) -> None:
        if cfg.alert_only or not cfg.auto_recall:
            return
        origin_id = int(cfg.source_base_id or 0)
        if origin_id <= 0:
            return
        calm_start = self._calm_since.setdefault(nid, now)
        if (now - calm_start) < cfg.recall_grace_minutes * 60:
            return
        stationed = fetch_stationed_out_troops(self.gateway, origin_id)
        if not stationed:
            return
        recalled = 0
        for st in stationed:
            if st.state != 0:
                continue
            if st.target_id == nid or (x != 0 and y != 0 and st.target_x == x and st.target_y == y):
                ok, ret, err = recall_general(self.gateway, st.general_id, origin_id)
                if ok:
                    recalled += 1
                    self._log(
                        f"↩️ [{county_name} #{nid}] Đã tự triệu hồi tướng [{st.general_name}] "
                        f"về căn cứ #{origin_id}."
                    )
                else:
                    self._log(f"⚠️ [{county_name} #{nid}] Triệu hồi [{st.general_name}] lỗi: {err} (ret={ret})")
        if recalled > 0:
            self._reinforced_nids.pop(nid, None)

    def run_once(self, stop_event: Optional[threading.Event] = None) -> float:
        cfg = self._get_config()
        now = self._now_fn()
        win = compute_county_window_status(now)

        if not cfg.watchlist_nids:
            if not self._empty_watchlist_logged:
                self._empty_watchlist_logged = True
                self._log("ℹ️ Watchlist Huyện thành đang trống — vui lòng chọn huyện cần theo dõi.")
            self._set_status("Chưa có Huyện thành trong Watchlist")
            return float(cfg.poll_interval_normal_sec)

        self._empty_watchlist_logged = False
        self._check_window_early_alerts(cfg, win)

        alarms: dict[int, CountyAlarmState] = {}
        earliest_wakeup: Optional[float] = None
        srv_id = int(getattr(self.gateway, "server_id", 0) or 0)
        under_attack_count = 0

        for idx, nid in enumerate(cfg.watchlist_nids):
            if stop_event and stop_event.is_set():
                break
            if idx > 0:
                self._sleep_fn(0.15)
            alarm = fetch_county_alarm(self.gateway, nid, cache=self._cache, force=False)
            if alarm is None:
                continue
            alarms[nid] = alarm
            self._prune_seen_marches(nid, now)

            mid, x, y, county_name = self._get_county_coords(nid)
            label = county_name or f"Huyện #{nid}"
            coord_str = f"({x},{y})" if (x or y) else f"nid={nid}"

            if not alarm.under_attack:
                self._try_auto_recall(nid, label, x, y, cfg, now)
                continue

            under_attack_count += 1
            self._calm_since.pop(nid, None)

            travel_sec = 0
            preview_gens = self._resolve_reinforce_generals(cfg)
            if cfg.source_base_id and preview_gens and (x or y):
                pv, _, _ = preview_reinforce(
                    self.gateway, int(cfg.source_base_id), x, y, preview_gens[:3]
                )
                if pv is not None:
                    travel_sec = pv.duration_seconds

            # Kiểm tra cờ bật/tắt cảnh báo trước khi phát
            notif_cfg = self._get_notification_config()
            for m in alarm.attack_marches:
                stages = self._match_march_record(nid, m).stages
                timely_txt = ""
                if travel_sec > 0:
                    if m.remaining_seconds > travel_sec:
                        timely_txt = f" | Chi viện: ~{format_duration_hms(travel_sec)} (KỊP)"
                    else:
                        timely_txt = f" | Chi viện: ~{format_duration_hms(travel_sec)} (KHÔNG KỊP)"

                if "initial" not in stages:
                    stages.add("initial")
                    if notif_cfg.alliance_defense_alert_enabled:
                        self._alert(
                            f"Huyện thành [{label}] bị tấn công!",
                            f"{coord_str} | Địch: {m.attacker_name or 'Không rõ'} từ {m.source_name} "
                            f"({m.source_x},{m.source_y}) | Tới sau {format_duration_hms(m.remaining_seconds)}{timely_txt}",
                            event_key=f"county:{nid}:{m.attacker_uid}:{int(m.arrival_epoch // 120)}",
                            stage_or_kind="initial",
                            milestone="initial",
                        )

                urgent_trigger = m.remaining_seconds <= _URGENT_THRESHOLD_SECONDS or (
                    travel_sec > 0 and m.remaining_seconds <= travel_sec + 120
                )
                if urgent_trigger and "urgent" not in stages:
                    stages.add("urgent")
                    if notif_cfg.alliance_defense_alert_enabled:
                        self._alert(
                            f"KHẨN: Huyện thành [{label}] sắp bị đánh!",
                            f"{coord_str} | Địch: {m.attacker_name} | Còn {format_duration_hms(m.remaining_seconds)}{timely_txt}",
                            event_key=f"county:{nid}:{m.attacker_uid}:{int(m.arrival_epoch // 120)}",
                            stage_or_kind="urgent",
                            milestone="urgent",
                        )

                if m.remaining_seconds > _URGENT_THRESHOLD_SECONDS:
                    wake = float(m.remaining_seconds - _URGENT_THRESHOLD_SECONDS)
                    earliest_wakeup = wake if earliest_wakeup is None else min(earliest_wakeup, wake)

            if alarm.battle_id > 0:
                battle_url = f"http://sg{srv_id}.dipan.com/battle/{alarm.battle_id}" if srv_id > 0 else ""
                self._alert(
                    f"Đang giao chiến tại Huyện thành [{label}]!",
                    f"{coord_str} | Chiến trường #{alarm.battle_id} (hiệp kế sau {alarm.next_bout_left}s)",
                    event_key=f"county_battle:{nid}:{alarm.battle_id}",
                    stage_or_kind="battle",
                    milestone=str(alarm.battle_id),
                    battle_url=battle_url,
                )

            self._try_auto_reinforce(nid, label, mid, x, y, alarm, cfg, now)

            if (
                not cfg.alert_only
                and cfg.auto_battle
                and alarm.battle_id > 0
                and alarm.battle_id not in self._battled_bids
                and self._has_troops_at_county(nid, x, y, cfg)
            ):
                self._battled_bids.add(alarm.battle_id)
                engine = BattleEngine(self.gateway, config=self._get_combat_config())
                self._log(f"⚔️ [{label}] Gắn BattleEngine vào chiến trường #{alarm.battle_id} (phe thủ).")
                engine.track_battle(
                    battle_id=alarm.battle_id,
                    expected_side="defender",
                    max_bouts=120,
                    stop_event=stop_event,
                    sleep_fn=self._sleep_fn,
                    on_log=self._log,
                )

        if self._on_alarms_cb:
            try:
                self._on_alarms_cb(alarms)
            except Exception:
                pass

        win_txt = "Trong giờ công chiếm" if win["occupy_active"] else f"Mở sau {format_duration_hms(win['occupy_seconds_to_open'])}"
        self._set_status(
            f"Watchlist: {len(cfg.watchlist_nids)} huyện | Bị đánh: {under_attack_count} | {win_txt}"
        )

        base_delay = float(cfg.poll_interval_window_sec if win["occupy_active"] else cfg.poll_interval_normal_sec)
        candidates = [base_delay]
        if earliest_wakeup is not None and earliest_wakeup > 0:
            candidates.append(earliest_wakeup)
        if not win["occupy_active"]:
            for m in cfg.window_early_alert_minutes:
                if win["occupy_seconds_to_open"] > m * 60:
                    candidates.append(float(win["occupy_seconds_to_open"] - m * 60 + 2))
        return max(15.0, min(candidates))

    def run_loop(self, stop_event: threading.Event) -> None:
        self._log("🏯 Đã khởi động tác vụ Cảnh Báo & Thủ Huyện Thành Liên Minh.")
        while not stop_event.is_set():
            try:
                delay = self.run_once(stop_event=stop_event)
            except CaptchaRequired as exc:
                self._log(f"⏸️ Thủ Huyện Thành tạm dừng do Captcha: {exc}")
                self._set_status("Tạm dừng do Captcha")
                if self._on_captcha_cb:
                    self._on_captcha_cb(str(exc))
                break
            except Exception as exc:
                self._log(f"❌ Lỗi vòng lặp Thủ Huyện Thành: {exc}")
                delay = 60.0
            stop_event.wait(delay)
        self._set_status("Đã dừng")
        self._log("⏹️ Đã dừng tác vụ Thủ Huyện Thành Liên Minh.")
