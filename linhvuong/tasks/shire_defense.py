"""Tác vụ Cảnh Báo Sớm & Thủ Quận Thành Liên Minh (EventShire — ADR-0062).

Phạm vi cấp Thành viên (Member-only):
- Giám sát vòng đời 5 giai đoạn từ `Common.ashx?id=144`.
- Cảnh báo sớm qua Thông Báo Đa Kênh (`detected`, `early_alert_minutes`,
  `closing_alert_minutes`, `battle_alert_minutes`, mở trận & Siêu BOSS `type=3`).
- Tự động tạm dừng Bình Man / Thảo Phạt / Gọi Man trước `stage=2` (theo `pause_pve_lead_minutes`)
  và tự động khôi phục khi sự kiện kết thúc qua callback của `AccountSession`.
- Tự động báo danh tướng (`OPT.ashx?id=182`) ở `stage=2` và điều khiển chiến trường
  phòng thủ (`BattleEngine`, `expected_side="defender"`, hiệp 90s) ở `stage=3`.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any, Callable, Optional

from ..alliance_cities import (
    SHIRE_STAGE_NAMES,
    SHIRE_TYPE_NAMES,
    AllianceCityCache,
    ShireEligibleGeneral,
    ShireEntry,
    ShireEventState,
    ShireTroopEntry,
    enroll_shire_general,
    fetch_shire_eligible_generals,
    fetch_shire_enrolled_troops,
    fetch_shire_event,
)
from ..battle import BattleEngine, CombatConfig
from ..notifications import NotificationConfig, dispatch_alliance_defense_alert, format_duration_hms
from ..profile import ShireDefenseConfig
from .base import CaptchaRequired

logger = logging.getLogger("linhvuong.tasks.shire_defense")

_STOP_ENROLL_RETS = frozenset({218, 219, 251, 253})


def _format_shire_names(shires: list[ShireEntry]) -> str:
    if not shires:
        return "Không có"
    return ", ".join(f"{s.name} (#{s.npccity_id})" for s in shires)


def _pick_crossed_milestone(left_seconds: int, minutes_list: list[int]) -> Optional[int]:
    """Trả về mốc phút sát nhất đã đi qua (duyệt tăng dần để không bỏ sót mốc nhỏ)."""
    if left_seconds <= 0:
        return None
    for m in sorted(minutes_list):
        if m > 0 and left_seconds <= m * 60:
            return m
    return None


class ShireDefenseTask:
    """Bộ điều phối phòng thủ Quận thành chạy trên daemon thread với nhịp ngủ động."""

    def __init__(
        self,
        *,
        gateway: Any,
        account_key: str,
        get_config: Callable[[], ShireDefenseConfig],
        get_notification_config: Callable[[], NotificationConfig],
        get_combat_config: Callable[[], CombatConfig],
        get_base_ids: Callable[[], list[int]],
        suspend_pve_cb: Optional[Callable[[str, ShireDefenseConfig], list[str]]] = None,
        restore_pve_cb: Optional[Callable[[], list[str]]] = None,
        provision_cb: Optional[Callable[[ShireDefenseConfig], None]] = None,
        cache: Optional[AllianceCityCache] = None,
        log_cb: Optional[Callable[[str], None]] = None,
        web_event_cb: Optional[Callable[[dict], None]] = None,
        on_state_cb: Optional[Callable[[ShireEventState, dict[int, list[ShireTroopEntry]]], None]] = None,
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
        self._get_base_ids = get_base_ids
        self._suspend_pve_cb = suspend_pve_cb
        self._restore_pve_cb = restore_pve_cb
        self._provision_cb = provision_cb
        self._cache = cache
        self._log_cb = log_cb
        self._web_event_cb = web_event_cb
        self._on_state_cb = on_state_cb
        self._on_status_cb = on_status_cb
        self._on_captcha_cb = on_captcha_cb
        self._now_fn = now_fn
        self._sleep_fn = sleep_fn
        self._provisioned_event_key = ""
        self._last_ally_id: int = 0
        self._battled_shires: set[tuple[str, int]] = set()
        self._stop_event: Optional[threading.Event] = None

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
        kind: str = "shire_defense",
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

    def _compute_next_sleep(self, state: ShireEventState, cfg: ShireDefenseConfig) -> float:
        left = max(0, int(state.left_seconds))
        candidates: list[float] = []
        if left > 0:
            candidates.append(float(left + 5))

        if state.stage == 1:
            for m in cfg.early_alert_minutes:
                if left > m * 60:
                    candidates.append(float(left - m * 60 + 2))
            if cfg.pause_pve_for_shire_defense and left > cfg.pause_pve_lead_minutes * 60:
                candidates.append(float(left - cfg.pause_pve_lead_minutes * 60 + 2))
            cap = 600.0
        elif state.stage == 2:
            for m in cfg.closing_alert_minutes:
                if left > m * 60:
                    candidates.append(float(left - m * 60 + 2))
            cap = 60.0
        elif state.stage == 4:
            for m in cfg.battle_alert_minutes:
                if left > m * 60:
                    candidates.append(float(left - m * 60 + 2))
            cap = 300.0
        elif state.stage == 3:
            cap = 30.0
        else:
            cap = 600.0

        candidates.append(cap)
        return max(15.0, min(cap, min(candidates)))

    def _select_candidates(
        self,
        cfg: ShireDefenseConfig,
        enrolled_hero_ids: set[int],
    ) -> list[ShireEligibleGeneral]:
        base_ids = list(cfg.selected_base_ids) if cfg.selected_base_ids else list(self._get_base_ids())
        by_hero_id: dict[int, ShireEligibleGeneral] = {}
        for bid in base_ids:
            gens = fetch_shire_eligible_generals(self.gateway, bid)
            if not gens:
                continue
            for g in gens:
                if not g.can_enroll or g.hero_id in enrolled_hero_ids:
                    continue
                if g.total_troops < cfg.min_troops or g.morale < cfg.min_morale:
                    continue
                by_hero_id[g.hero_id] = g

        if cfg.general_ids:
            return [by_hero_id[gid] for gid in cfg.general_ids if gid in by_hero_id]
        return sorted(
            by_hero_id.values(),
            key=lambda g: (g.total_troops, g.morale, g.level),
            reverse=True,
        )

    def _maybe_alert_closing(
        self,
        state: ShireEventState,
        cfg: ShireDefenseConfig,
        join_targets: list[ShireEntry],
        enrolled_map: dict[int, list[ShireTroopEntry]],
        event_key: str,
        max_allowed: int,
        *,
        after_auto_enroll: bool = False,
    ) -> None:
        m = _pick_crossed_milestone(state.left_seconds, cfg.closing_alert_minutes)
        if m is None:
            return
        missing = [
            s for s in join_targets if len(enrolled_map.get(s.npccity_id, [])) < max_allowed
        ]
        if not missing:
            return
        if after_auto_enroll:
            title = f"Chưa báo danh đủ tướng Quận thành ({m} phút cuối)"
            body = f"Còn {format_duration_hms(state.left_seconds)} | {_format_shire_names(missing)}"
        else:
            title = f"Sắp đóng báo danh Quận thành ({m} phút cuối)"
            body = f"Còn {format_duration_hms(state.left_seconds)} | Thiếu tướng ở: {_format_shire_names(missing)}"
        self._alert(
            title,
            body,
            event_key=event_key,
            stage_or_kind="stage2_closing",
            milestone=f"{m}m",
        )

    def _handle_stage2_enroll(
        self,
        state: ShireEventState,
        cfg: ShireDefenseConfig,
        join_targets: list[ShireEntry],
        enrolled_map: dict[int, list[ShireTroopEntry]],
        event_key: str,
    ) -> None:
        max_allowed = min(cfg.max_generals_per_shire, state.max_per_member)
        if cfg.alert_only or not cfg.auto_enroll:
            self._maybe_alert_closing(
                state, cfg, join_targets, enrolled_map, event_key, max_allowed, after_auto_enroll=False
            )
            return

        if cfg.auto_provision and self._provision_cb and self._provisioned_event_key != event_key:
            self._provisioned_event_key = event_key
            try:
                self._provision_cb(cfg)
            except CaptchaRequired:
                raise
            except Exception as exc:
                self._log(f"⚠️ Lỗi chuẩn bị quân trước khi báo danh Quận thành: {exc}")

        for shire in join_targets:
            enrolled = enrolled_map.get(shire.npccity_id, [])
            enrolled_ids = {t.hero_id for t in enrolled}
            need = max_allowed - len(enrolled)
            if need <= 0:
                continue
            candidates = self._select_candidates(cfg, enrolled_ids)
            if not candidates:
                self._log(
                    f"⚠️ [{shire.name}] Không còn võ tướng rảnh đạt ngưỡng "
                    f"(≥{cfg.min_troops} binh, sĩ khí ≥{cfg.min_morale}) để báo danh."
                )
                continue
            enrolled_now = 0
            for gen in candidates[:need]:
                if self._stop_event and self._stop_event.is_set():
                    break
                if enrolled_now > 0:
                    self._sleep_fn(0.25)
                ok, ret, err = enroll_shire_general(self.gateway, shire.npccity_id, gen.hero_id)
                if ok:
                    enrolled_now += 1
                    enrolled_ids.add(gen.hero_id)
                    self._log(
                        f"✅ [{shire.name}] Đã báo danh tướng [{gen.name}] "
                        f"({gen.total_troops} binh, sĩ khí {gen.morale})."
                    )
                else:
                    self._log(f"⚠️ [{shire.name}] Báo danh [{gen.name}] thất bại: {err}")
                    if ret in _STOP_ENROLL_RETS:
                        break
            if enrolled_now > 0:
                refreshed = fetch_shire_enrolled_troops(self.gateway, shire.npccity_id)
                if refreshed is not None:
                    enrolled_map[shire.npccity_id] = refreshed

        self._maybe_alert_closing(
            state, cfg, join_targets, enrolled_map, event_key, max_allowed, after_auto_enroll=True
        )

    def _handle_stage3_battles(
        self,
        state: ShireEventState,
        cfg: ShireDefenseConfig,
        join_targets: list[ShireEntry],
        enrolled_map: dict[int, list[ShireTroopEntry]],
        event_key: str,
        stop_event: Optional[threading.Event],
    ) -> None:
        srv_id = int(getattr(self.gateway, "server_id", 0) or 0)
        for shire in join_targets:
            if shire.next_round_left <= 0:
                continue
            battle_url = f"http://sg{srv_id}.dipan.com/battle/{shire.npccity_id}" if srv_id > 0 else ""
            boss_note = " (Lưu ý: Kỳ này có 1 quận xuất hiện Siêu BOSS!)" if state.event_type == 3 else ""
            self._alert(
                f"Mở chiến trường Quận thành [{shire.name}]",
                f"{SHIRE_TYPE_NAMES.get(state.event_type, '')} | Hiệp {state.bout_seconds}s{boss_note}",
                event_key=event_key,
                stage_or_kind="stage3_open",
                milestone=str(shire.npccity_id),
                battle_url=battle_url,
            )
            if cfg.alert_only or not cfg.auto_battle:
                continue
            bkey = (event_key, shire.npccity_id)
            if bkey in self._battled_shires:
                continue
            enrolled = enrolled_map.get(shire.npccity_id, [])
            if not any(t.selected for t in enrolled):
                continue

            self._battled_shires.add(bkey)
            expected_side = "defender" if shire.is_defending(state.ally_id, state.event_type) else "attacker"
            cb_cfg = self._get_combat_config()
            engine = BattleEngine(self.gateway, config=cb_cfg)
            self._log(
                f"⚔️ [{shire.name}] Bắt đầu điều khiển chiến trường #{shire.npccity_id} "
                f"(phe={expected_side}, hiệp {state.bout_seconds}s)."
            )
            engine.track_battle(
                battle_id=shire.npccity_id,
                expected_side=expected_side,
                max_bouts=120,
                stop_event=stop_event,
                sleep_fn=self._sleep_fn,
                on_log=self._log,
                on_boss_alert=lambda msg, _name=shire.name, _url=battle_url, _bid=shire.npccity_id: self._alert(
                    f"Siêu BOSS tại Quận thành [{_name}]!",
                    msg,
                    event_key=event_key,
                    stage_or_kind="stage3_boss",
                    milestone=str(_bid),
                    battle_url=_url,
                ),
            )

    def run_once(self, stop_event: Optional[threading.Event] = None) -> float:
        self._stop_event = stop_event
        cfg = self._get_config()
        state = fetch_shire_event(
            self.gateway,
            cache=self._cache,
            ally_id=self._last_ally_id,
            force=False,
        )
        if state is None:
            self._set_status("Không đọc được trạng thái Quận thành")
            return 60.0
        if state.ally_id > 0:
            self._last_ally_id = state.ally_id

        defense_targets = state.defense_shires(target_ids=cfg.target_shire_ids)
        join_targets = state.joinable_shires(
            include_attack=cfg.join_attack_events,
            target_ids=cfg.target_shire_ids,
        )
        event_key = state.event_key(target_ids=cfg.target_shire_ids)

        enrolled_map: dict[int, list[ShireTroopEntry]] = {}
        if state.stage in (2, 3, 4) and join_targets:
            for s in join_targets:
                troops = fetch_shire_enrolled_troops(self.gateway, s.npccity_id)
                if troops is not None:
                    enrolled_map[s.npccity_id] = troops

        if self._on_state_cb:
            try:
                self._on_state_cb(state, enrolled_map)
            except Exception:
                pass

        stage_label = SHIRE_STAGE_NAMES.get(state.stage, f"Pha {state.stage}")
        type_label = SHIRE_TYPE_NAMES.get(state.event_type, f"Loại {state.event_type}")
        self._set_status(
            f"{type_label} — {stage_label} (còn {format_duration_hms(state.left_seconds)}) | "
            f"Thủ: {len(defense_targets)}"
        )

        # 1. Cảnh báo sớm khi phát hiện kỳ thủ quận
        if defense_targets:
            boss_note = " | Có 1 quận xuất hiện Siêu BOSS" if state.event_type == 3 else ""
            self._alert(
                f"Phát hiện kỳ Thủ Quận Thành ({type_label})",
                f"Quận phải thủ: {_format_shire_names(defense_targets)} | "
                f"Pha: {stage_label} (còn {format_duration_hms(state.left_seconds)}){boss_note}",
                event_key=event_key,
                stage_or_kind="detected",
                milestone="initial",
            )

        # 2. Tạm dừng / Khôi phục PvE (Bình Man / Thảo Phạt / Gọi Man)
        should_suspend = False
        if cfg.pause_pve_for_shire_defense and defense_targets:
            if state.stage == 1 and 0 < state.left_seconds <= cfg.pause_pve_lead_minutes * 60:
                should_suspend = True
            elif state.stage in (2, 4):
                should_suspend = True
            elif state.stage == 3 and any(s.next_round_left > 0 for s in defense_targets):
                should_suspend = True

        if should_suspend:
            if self._suspend_pve_cb:
                self._suspend_pve_cb(event_key, cfg)
        else:
            event_ended = (
                state.stage == 0
                or not defense_targets
                or (state.stage == 3 and all(s.next_round_left <= 0 for s in defense_targets))
            )
            if event_ended and self._restore_pve_cb:
                self._restore_pve_cb()

        # 3. Cảnh báo sớm theo từng pha
        if state.stage == 1 and defense_targets:
            m = _pick_crossed_milestone(state.left_seconds, cfg.early_alert_minutes)
            if m is not None:
                self._alert(
                    f"Sắp mở báo danh Thủ Quận Thành (~{m} phút nữa)",
                    f"Quận thủ: {_format_shire_names(defense_targets)} | "
                    f"Còn {format_duration_hms(state.left_seconds)} đến pha báo danh.",
                    event_key=event_key,
                    stage_or_kind="stage1_pre_enroll",
                    milestone=f"{m}m",
                )

        elif state.stage == 2 and join_targets:
            self._handle_stage2_enroll(state, cfg, join_targets, enrolled_map, event_key)

        elif state.stage == 4 and join_targets:
            m = _pick_crossed_milestone(state.left_seconds, cfg.battle_alert_minutes)
            if m is not None:
                summary_parts: list[str] = []
                for s in join_targets:
                    tr = enrolled_map.get(s.npccity_id, [])
                    sel = sum(1 for t in tr if t.selected)
                    summary_parts.append(f"{s.name}: {sel}/{len(tr)} lên trận")
                self._alert(
                    f"Sắp khai chiến Quận thành (~{m} phút nữa)",
                    f"Còn {format_duration_hms(state.left_seconds)} | " + "; ".join(summary_parts),
                    event_key=event_key,
                    stage_or_kind="stage4_pre_battle",
                    milestone=f"{m}m",
                )

        elif state.stage == 3 and join_targets:
            self._handle_stage3_battles(state, cfg, join_targets, enrolled_map, event_key, stop_event)

        return self._compute_next_sleep(state, cfg)

    def run_loop(self, stop_event: threading.Event) -> None:
        self._log("🏰 Đã khởi động tác vụ Cảnh Báo & Thủ Quận Thành Liên Minh.")
        while not stop_event.is_set():
            try:
                delay = self.run_once(stop_event=stop_event)
            except CaptchaRequired as exc:
                self._log(f"⏸️ Thủ Quận Thành tạm dừng do Captcha: {exc}")
                self._set_status("Tạm dừng do Captcha")
                if self._on_captcha_cb:
                    self._on_captcha_cb(str(exc))
                break
            except Exception as exc:
                self._log(f"❌ Lỗi vòng lặp Thủ Quận Thành: {exc}")
                delay = 60.0
            stop_event.wait(delay)
        self._set_status("Đã dừng")
        self._log("⏹️ Đã dừng tác vụ Thủ Quận Thành Liên Minh.")
