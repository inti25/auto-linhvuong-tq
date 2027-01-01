"""Lõi Điều Phối Headless Dùng Chung (WorkspaceManager & AccountSession - ADR-0038).

Cung cấp toàn bộ vòng đời phiên tài khoản, đồng bộ ProfileStore, điều phối
7 phân hệ tự động hóa qua AutomationEngine, bộ đệm nhật ký vòng và phát sự kiện
thời gian thực mà hoàn toàn không phụ thuộc Tkinter.
"""

from collections import deque
from contextlib import nullcontext
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import json
import logging
import re
import threading
import time
from pathlib import Path
from typing import Any, Callable, Optional, Union

_GAME_TZ = timezone(timedelta(hours=7))


def _game_today_str(now: Optional[datetime] = None) -> str:
    """Trả về chuỗi YYYY-MM-DD theo múi giờ game (UTC+7 / Việt Nam)."""
    dt = now.astimezone(_GAME_TZ) if now is not None else datetime.now(_GAME_TZ)
    return dt.strftime("%Y-%m-%d")

import requests

from .attack_monitor import IncomingAttackMonitor
from .auth import LoginError, login, normalize_proxy_url, parse_server_id
from .armament import (
    ALL_SCOPES as ARM_ALL_SCOPES,
    SCOPE_NAMES as ARM_SCOPE_NAMES,
    armament_matches,
    describe_armament,
    fetch_armament,
    find_general_base,
    sync_armament,
)
from .accounts import (
    RESUMABLE_TASKS,
    AccountEntry,
    AccountRegistry,
    AccountRegistryStore,
    normalize_auto_start_tasks as _normalize_auto_start_tasks,
)
from .battle import (
    ATTACK_ACTION_COMBO_OPTIONS,
    ATTACK_ACTION_MODE_OPTIONS,
    ATTACK_ACTIONS,
    FORMATION_NAMES,
    STRATAGEMS,
    BattleController,
    BattleState,
    CombatConfig,
    resolve_combat_action_mode,
)
from .engine import AutomationEngine, TaskStatus
from .enhance import (
    DESTROY_WARN_LEVEL,
    EnhanceConfig,
    EnhanceProgress,
    EnhanceResources,
    fetch_enhance_materials,
    fetch_enhance_resources,
    fetch_warehouse_equipment,
    run_destroy_batch,
    run_enhance_batch,
)
from .gateway import GatewayClient, call_read_fn, gateway_city_context
from .generals import (
    ADD_POINT_MODE_PAIR_1_3,
    ADD_POINT_MODES,
    EQUIP_MODE_ASSIGN,
    EQUIP_MODE_UNEQUIP,
    EQUIP_TYPES,
    RENAME_MAX_WIDTH,
    add_points_generals,
    auto_swap_low_stamina_tacticians,
    build_rename_plan,
    collect_reward_targets,
    configure_equipment,
    configure_tacticians,
    fetch_equipment_inventory,
    general_name_width,
    is_max_add_mode,
    normalize_equip_priority,
    parse_stamina_threshold,
    rename_generals,
    reward_all_generals,
    validate_general_name,
)
from .locks import TargetLocks
from .logger import setup_logger
from .market import (
    BOX_OPTION_IDS,
    CityMarketCache,
    ResourceMonitorSettings,
    parse_sell_threshold_pct,
    process_city_resource_cycle,
)
from .notifications import (
    NotificationConfig,
    clear_alliance_defense_alerts,
    clear_general_visit_alerts,
    dispatch_attack_alert,
    dispatch_boss_alert,
    dispatch_equipment_shortage_alert,
    dispatch_system_alert,
    reset_equipment_shortage_alerts,
    reset_system_alert,
    sync_general_visit_alerts,
)
from .alliance_cities import (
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
    fetch_occupied_shires,
    fetch_shire_eligible_generals,
    fetch_shire_enrolled_troops,
    fetch_shire_event,
    fetch_stationed_out_troops,
    preview_reinforce,
    recall_general,
    resolve_county_mid_to_nid,
)
from .paths import (
    DataDirLock,
    atomic_write_text,
    ensure_data_dir,
    get_data_dir,
    logs_dir,
    runtime_state_path,
    settings_path,
)
from .profile import BaseBinhManConfig, CityCraftConfig, Profile, ProfileStore, ShireDefenseConfig
from .proxy import DEFAULT_FREE_PROXY_URL, ProxyPool
from .roster import Roster, fetch_roster, preserve_stale_armies
from .scan import BasePeer, Scanner
from .security import CredentialVault, VaultError, resolve_or_create_vault_key
from .tasks.army_upgrade import (
    ARMY_UPGRADE_ORDER,
    ARMY_UPGRADE_PAIRS,
    UPGRADE_WAIT_BUFFER_SECONDS,
    ArmoryState,
    ArmyEquipmentUpgrader,
    calculate_upgrade_batch,
    get_upgrade_pair,
    get_upgrade_weapon_name,
)
from .tasks.base import CaptchaRequired, TaskContext
from .tasks.binh_man import MAN_TARGET_OPTIONS, BinhMan
from .tasks.building import (
    BUILDING_NAMES,
    CHEST_MAPPING,
    BuildingPlan,
    BuildingTask,
    check_general_visits,
    chest_needs_city_switch,
    parse_boost_remaining_time,
    run_batch_open_chest,
    select_general_visit_city,
)
from .tasks.crafting import WEAPONS_DATA, WeaponCrafter, get_weapon_name
from .tasks.county_defense import CountyDefenseTask, compute_county_window_status
from .tasks.di_trai import DiTrai
from .tasks.shire_defense import ShireDefenseTask
from .tasks.goi_man import VONG_LINH, DestTileRotator, GoiMan
from .helper_caller import HelperCallerLoginError, HelperCallerSession, canonical_account_key
from .i18n import translate_game_term
from .tasks.logistics import (
    TRANSFER_WEAPONS_DATA,
    ArmyTransferOrder,
    ArmyWeaponTransferTask,
    LogisticsTask,
    ResourceTransferOrder,
    get_transfer_weapon_name,
)
from .tasks.morale import MoraleTrainer
from .tasks.nien_thu import NienThuTask
from .tasks.research import TECH_NAMES, ResearchTask, TechPlan
from .tasks.thao_phat import (
    ERROR_MESSAGES,
    THAOPHAT_MISSIONS,
    TargetArmy,
    ThaoPhatAutoRunner,
    ThaoPhatExecutor,
)
from .tasks.training import (
    ALL_TRAIN_TYPES,
    TRAIN_TYPE_VAN,
    TRAIN_TYPE_VO,
    TrainingHallState,
    fetch_training_state,
    resolve_training_city_id,
    run_training_cycle,
)
from .tasks.civil_leveling import (
    CivilLevelingSummary,
    CivilLevelingTask,
    parse_interval_minutes,
    parse_target_level,
    run_civil_leveling_cycle,
)
from .troops import (
    ArmyProvisioner,
    format_morale_blocked_generals,
    partition_morale_blocked_generals,
)
from .world_chat import STATE_VI_NAMES
from .world_map_index import get_world_map_index, reset_world_map_index

logger = logging.getLogger("linhvuong.runtime")

AUTO_START_TASK_LABELS = (
    ("building", "🏛️ Xây dựng"),
    ("research", "🔬 Nghiên cứu"),
    ("thaophat", "⚔️ Thảo phạt"),
    ("binhman", "🏕️ Bình man"),
    ("goiman", "🧛 Gọi man"),
    ("nienthu", "🧧 Niên thú"),
    ("crafting", "🛡️ Chế tạo quân giới"),
    ("army_upgrade", "⬆️ Nâng cấp quân giới"),
    ("transfer_loop", "🚚 Chuyển quân giới lặp"),
    ("resource_transfer_loop", "🚚 Chuyển tài nguyên lặp"),
    ("resource_monitor", "📦 Tài Nguyên"),
    ("civil_leveling", "📜 Luyện văn"),
    ("shire_defense", "🏰 Thủ quận thành"),
    ("county_defense", "🏯 Thủ huyện thành"),
)

LOG_CHANNELS = (
    "global",
    "building",
    "logistics",
    "thaophat",
    "binhman",
    "goiman",
    "battle",
    "nienthu",
    "crafting",
    "army_upgrade",
    "tactician",
    "equip",
    "chest",
    "armament",
    "rename",
    "add_points",
    "enhance",
    "training",
    "civil_leveling",
    "alliance_defense",
)


def _safe_int(val: Any, default: int = 0) -> int:
    try:
        if val is None or str(val).strip() == "":
            return default
        return int(str(val).replace(",", "").replace(".", "").strip())
    except (ValueError, TypeError):
        return default


def _safe_float(val: Any, default: float = 0.0) -> float:
    try:
        if val is None or str(val).strip() == "":
            return default
        cleaned = str(val).lower().replace(",", ".").replace("giờ", "").replace("gio", "").replace("h", "").strip()
        return float(cleaned)
    except (ValueError, TypeError):
        return default


def serialize_roster(roster: Optional[Roster]) -> dict:
    if not roster:
        return {"cities": [], "camps": [], "bases": [], "generals": [], "armies": {}}
    bases_list = []
    for b in roster.bases:
        bases_list.append({
            "id": b.id,
            "name": b.name,
            "display_name": b.display_name,
            "type": b.type,
            "is_camp": b.is_camp,
            "pos_x": b.pos_x,
            "pos_y": b.pos_y,
        })
    gens_list = []
    for b in roster.bases:
        for g in roster.generals_of(b.id):
            disp_fn = getattr(roster, "display_army_of", None)
            if callable(disp_fn):
                army, army_reliable = disp_fn(g.id, b.id)
            else:
                army = roster.army_of(g.id)
                army_reliable = getattr(roster, "has_reliable_armies", lambda _b: True)(b.id)
            gens_list.append({
                "id": g.id,
                "name": g.name,
                "role": g.role,
                "city_id": b.id,
                "level": g.level,
                "stamina": g.stamina,
                "stamina_max": g.stamina_max,
                "morale": g.morale,
                "morale_reliable": bool(getattr(g, "morale_reliable", True)),
                "loyalty": g.loyalty,
                "status": g.status,
                "status_text": g.status_text,
                "tactician_id": getattr(g, "tactician_id", 0),
                "tactician_name": g.tactician_name,
                "special_status": int(getattr(g, "special_status", 0)),
                "is_mayor": bool(getattr(g, "is_mayor", False)),
                "is_advisor": bool(getattr(g, "is_advisor", False)),
                "is_tactician": bool(getattr(g, "is_tactician", False)),
                "is_available_tactician": bool(getattr(g, "is_available_tactician", False)),
                "upgrading_time": getattr(g, "upgrading_time", 0),
                "stat1": getattr(g, "stat1", 0),
                "stat2": getattr(g, "stat2", 0),
                "stat3": getattr(g, "stat3", 0),
                "skill_point": getattr(g, "skill_point", 0),
                "army_reliable": bool(army_reliable),
                "army": (
                    {
                        "infantry": army.infantry,
                        "cavalry": army.cavalry,
                        "archers": army.archers,
                        "total": army.total,
                    }
                    if army is not None
                    else None
                ),
            })
    return {
        "cities": [b for b in bases_list if not b["is_camp"]],
        "camps": [b for b in bases_list if b["is_camp"]],
        "bases": bases_list,
        "generals": gens_list,
    }


def serialize_battle_state(state: Optional[BattleState]) -> Optional[dict]:
    if not state:
        return None

    def _troop(t):
        return {
            "position": t.position,
            "general_name": t.general_name,
            "soldiers": t.soldiers,
            "initial_soldiers": t.initial_soldiers,
            "morale": t.morale,
            "formation_id": t.formation_id,
            "formation_name": FORMATION_NAMES.get(t.formation_id, f"Trận {t.formation_id}"),
            "status": t.status,
            "status_text": "Hỗn loạn" if t.status == 1 else ("BOSS" if t.is_boss else "Bình thường"),
            "attack_action": t.attack_action,
            "attack_action_name": ATTACK_ACTIONS.get(t.attack_action, str(t.attack_action)),
            "target_id": t.target_id,
            "is_boss": t.is_boss,
        }

    return {
        "ret": state.ret,
        "site": state.site,
        "bout": state.bout,
        "bout_left": state.bout_left,
        "our_troops": [_troop(t) for t in state.our_troops],
        "enemy_troops": [_troop(t) for t in state.enemy_troops],
        "has_boss": bool(state.boss_troops),
    }


class _BinhManRunnable:
    """Adapter điều phối Bình Man đa căn cứ tương thích AutomationEngine + CaptchaRequired."""

    def __init__(self, tasks: list[BinhMan], interval: float, log_cb: Callable[[str], None]):
        self.tasks = tasks
        self.interval = max(3.0, float(interval))
        self.log_cb = log_cb
        self.stop_event = threading.Event()

    def _run_base(self, task: BinhMan):
        base_label = getattr(task, "base_name", "") or f"Căn cứ {task.origin_id}"
        cycle = 0
        while not self.stop_event.is_set():
            cycle += 1
            try:
                res = task.run_once()
                if not (isinstance(res, str) and res.startswith("no_target")):
                    self.log_cb(f"[{base_label}] Lượt {cycle}: {res}")
            except CaptchaRequired:
                self.log_cb(f"⚠️ [{base_label}] Server yêu cầu Captcha! Tạm dừng Bình Man.")
                raise
            except Exception as exc:
                self.log_cb(f"❌ [{base_label}] Lỗi Bình Man: {exc}")
            if self.stop_event.wait(self.interval):
                break

    def _bind_stop_event(self) -> None:
        for t in self.tasks:
            t.stop_event = self.stop_event
            if getattr(t, "ctx", None) is not None:
                t.ctx.stop_event = self.stop_event
            if getattr(t, "sleep_fn", None) is time.sleep:
                t.sleep_fn = lambda s, ev=self.stop_event: ev.wait(max(0.0, float(s)))

    def run(self):
        self._bind_stop_event()
        if len(self.tasks) == 1:
            self._run_base(self.tasks[0])
            return
        captcha_hit = threading.Event()
        threads = []

        def _worker(t: BinhMan):
            try:
                self._run_base(t)
            except CaptchaRequired:
                captcha_hit.set()
                self.stop_event.set()

        for t in self.tasks:
            th = threading.Thread(target=_worker, args=(t,), daemon=True)
            threads.append(th)
            th.start()
        for th in threads:
            th.join()
        if captcha_hit.is_set():
            raise CaptchaRequired()


class AccountSession:
    """Phiên điều hành độc lập cho 1 tài khoản Linh Vương (không phụ thuộc Tkinter)."""

    def __init__(
        self,
        account_key: str,
        session: requests.Session,
        server_id: int,
        username: str,
        password: str = "",
        proxy_raw: str = "",
        proxy_user: str = "",
        proxy_pass: str = "",
        proxy_url: str = "",
        proxy_pool: Optional[ProxyPool] = None,
        data_dir: Optional[Union[str, Path]] = None,
        event_cb: Optional[Callable[[str, str, dict], None]] = None,
        workspace: Optional["WorkspaceManager"] = None,
        alliance_city_cache: Optional[AllianceCityCache] = None,
    ):
        self.account_key = account_key
        self.session = session
        self.server_id = int(server_id)
        self.username = username
        self._password = password
        self.proxy_raw = proxy_raw
        self.proxy_user = proxy_user
        self.proxy_pass = proxy_pass
        self.proxy_url = proxy_url
        self.proxy_pool = proxy_pool
        self.data_dir = get_data_dir(data_dir)
        self._event_cb = event_cb
        self._workspace = workspace
        self._alliance_city_cache = alliance_city_cache or (
            getattr(workspace, "alliance_city_cache", None) if workspace is not None else None
        ) or AllianceCityCache()
        self._goiman_caller_passwords: dict[str, str] = {}
        self._goiman_dest_rotator = DestTileRotator()
        self._lock = threading.RLock()

        try:
            setup_logger(username=username or "guest", server_id=self.server_id, log_dir=logs_dir(self.data_dir))
        except Exception:
            pass

        self.profile_path = ProfileStore.resolve_profile_path(
            username=username, server_id=self.server_id, data_dir=self.data_dir
        )
        if self.profile_path.exists():
            try:
                self.profile = ProfileStore.load(self.profile_path)
            except Exception as exc:
                logger.warning(f"Lỗi nạp hồ sơ {self.profile_path}: {exc}")
                self.profile = Profile()
        else:
            self.profile = Profile()

        if self.proxy_pool:
            def _on_failover(old_ep, new_ep):
                old_n = old_ep.display_name if old_ep else "không rõ"
                new_n = new_ep.display_name if new_ep else "hết proxy"
                self.append_log("global", f"⚠️ Proxy lỗi ({old_n}). Đã tự động đổi sang: {new_n}")
                self._emit("proxy_updated", self.get_proxy_status())
                if not new_ep:
                    dispatch_system_alert(
                        "disconnect",
                        self.account_key,
                        "Hết Proxy Khả Dụng",
                        f"Tất cả proxy trong pool của [{self.account_key}] đã chết.",
                        config=self._notification_config(),
                        on_log=lambda m: self.append_log("global", m),
                        on_web_event=lambda ev: self._emit("notification", ev),
                    )
            self.proxy_pool.on_failover = _on_failover

        relogin_cb = self._build_relogin_callback()
        self.gateway = GatewayClient(
            self.server_id, self.session, relogin_callback=relogin_cb, proxy_pool=self.proxy_pool
        )
        self.gateway.on_equipment_shortage = self._handle_equipment_shortage
        self.gateway.on_equipment_recovered = self._handle_equipment_recovered
        self.tp_executor = ThaoPhatExecutor(self.gateway)
        self.roster = Roster()
        self.shared_target_locks = TargetLocks()

        self.engine = AutomationEngine()
        self.engine.subscribe(on_log=self._on_engine_log, on_status=self._on_engine_status)

        self.status = "connected"
        self.status_text = "Đã kết nối"
        self.captcha_required = False
        self.captcha_reason = ""
        self._destroyed = False

        self.logs: dict[str, deque[str]] = {
            ch: deque(maxlen=300 if ch == "battle" else 500) for ch in LOG_CHANNELS
        }

        # State phụ trợ & worker Threads ngoài AutomationEngine
        self._tech_levels: dict[int, int] = {}
        self._tech_current: Optional[dict] = None
        self._last_daily_claim_date: Optional[str] = None
        self._last_boost_act_time: float = 0.0
        self._boost_left_seconds: int = 0
        self._boost_checked_at: Optional[float] = None
        self._explore_left_seconds: int = 0
        self._explore_checked_at: Optional[float] = None

        self._res_monitor_running = False
        self._res_monitor_stop = threading.Event()
        self._res_monitor_thread: Optional[threading.Thread] = None

        self._craft_running = False
        self._craft_stop = threading.Event()
        self._craft_thread: Optional[threading.Thread] = None
        self._craft_last_run: dict[int, float] = {}
        self._craft_statuses: dict[int, str] = {}

        self._army_upgrade_running = False
        self._army_upgrade_once_running = False
        self._army_upgrade_stop = threading.Event()
        self._army_upgrade_thread: Optional[threading.Thread] = None
        self._army_upgrade_status = "Sẵn sàng"
        self._army_upgrade_item_statuses: dict[str, str] = {}
        self._army_upgrade_state: Optional[ArmoryState] = None
        self._army_upgrade_stocks: dict[int, dict[int, int]] = {}

        self._morale_running = False
        self._morale_stop = threading.Event()
        self._morale_thread: Optional[threading.Thread] = None
        self._morale_status = "Chờ lệnh"
        self._morale_gen_status: dict[int, str] = {}

        self._ditrai_running = False
        self._ditrai_stop = threading.Event()
        self._ditrai_thread: Optional[threading.Thread] = None
        self._ditrai_status = "Sẵn sàng"

        self._battle_running = False
        self._battle_stop = threading.Event()
        self._battle_thread: Optional[threading.Thread] = None
        self._battle_id = 0
        self._battle_state: Optional[dict] = None
        self._roster_resync_lock = threading.Lock()
        self._roster_resync_inflight = False

        # Thủ Quận Thành & Thủ Huyện Thành Liên Minh (ADR-0062)
        self._shire_defense_running = False
        self._shire_defense_stop = threading.Event()
        self._shire_defense_thread: Optional[threading.Thread] = None
        self._shire_defense_status = "Đã dừng"
        self._shire_state: Optional[ShireEventState] = None
        self._shire_enrolled: dict[int, list[ShireTroopEntry]] = {}
        self._shire_occupied_counts: dict[str, int] = {}
        self._shire_suspended_pve: Optional[dict[str, Any]] = None

        self._county_defense_running = False
        self._county_defense_stop = threading.Event()
        self._county_defense_thread: Optional[threading.Thread] = None
        self._county_defense_status = "Đã dừng"
        self._county_cities: list[CountyCitySummary] = []
        self._county_alarms: dict[int, CountyAlarmState] = {}
        self._county_defends: dict[int, dict[str, Any]] = {}

        self._chest_running = False
        self._chest_stop = threading.Event()
        self._chest_thread: Optional[threading.Thread] = None
        self._chest_progress = {"done": 0, "total": 0, "pct": 0.0, "status": "Sẵn sàng"}

        self._tac_running = False
        self._tac_stop = threading.Event()
        self._tac_status = "Sẵn sàng"

        self._equip_running = False
        self._equip_stop = threading.Event()
        self._equip_status = "Sẵn sàng"
        self._equip_inventory: Optional[dict] = None

        self._enhance_running = False
        self._enhance_stop = threading.Event()
        self._enhance_thread: Optional[threading.Thread] = None
        self._enhance_resources = EnhanceResources().to_dict()
        self._enhance_progress = EnhanceProgress().to_dict()

        self._transfer_running = False
        self._transfer_stop = threading.Event()
        self._transfer_thread: Optional[threading.Thread] = None
        self._transfer_status = "Sẵn sàng"
        self._res_transfer_running = False
        self._res_transfer_stop = threading.Event()
        self._res_transfer_thread: Optional[threading.Thread] = None
        self._res_transfer_status = "Sẵn sàng"
        self._market_cache = CityMarketCache()
        self._army_xfer_running = False
        self._army_xfer_stop = threading.Event()
        self._army_xfer_thread: Optional[threading.Thread] = None
        self._army_xfer_status = "Sẵn sàng"
        self._tribute_last_date: Optional[str] = None

        self._arm_running = False
        self._arm_stop = threading.Event()
        self._arm_status = "Sẵn sàng"

        self._ren_running = False
        self._ren_stop = threading.Event()
        self._ren_status = "Sẵn sàng"
        self._ren_progress = {"done": 0, "total": 0}

        self._add_pts_running = False
        self._add_pts_stop = threading.Event()
        self._add_pts_status = "Sẵn sàng"
        self._add_pts_progress = {"done": 0, "total": 0}

        self._training_running = False
        self._training_status = "Sẵn sàng"
        self._training_states: dict[int, TrainingHallState] = {}
        self._training_next_check_at: float = 0.0
        self._training_lock = threading.Lock()

        self._civil_leveling_once_running = False
        self._civil_leveling_status = "Sẵn sàng"
        self._civil_leveling_city_statuses: dict[int, str] = {}
        self._civil_leveling_lock = threading.Lock()

        self._nien_thu_ann: Optional[dict] = None
        self._last_roster_err: Optional[str] = None
        self._general_visits: list[dict] = []
        self._general_visit_city_id: Optional[int] = None
        self._general_visit_last_check: float = 0.0

        self._attack_monitor = IncomingAttackMonitor()
        self._attack_next_check_at: float = 0.0
        self._attack_lock = threading.Lock()

        # Auxiliary periodic timer (boost/explore/daily)
        self._aux_stop = threading.Event()
        self._aux_wakeup = threading.Event()
        self._aux_thread: Optional[threading.Thread] = None

    def _emit(self, event_type: str, payload: dict) -> None:
        if self._event_cb and not self._destroyed:
            try:
                self._event_cb(self.account_key, event_type, payload)
            except Exception:
                pass

    def _notification_config(self) -> NotificationConfig:
        return replace(self.profile.notifications)

    def _enrich_equipment_shortage_event(self, event: Any) -> Any:
        if event is None:
            return None
        city_name = str(getattr(event, "city_name", "") or "").strip()
        general_name = str(getattr(event, "general_name", "") or "").strip()
        roster = getattr(self, "roster", None)
        if roster is not None:
            if not city_name:
                base = roster.base_by_id(int(getattr(event, "city_id", 0) or 0))
                if base and base.name:
                    city_name = base.name
            if not general_name:
                gid = int(getattr(event, "general_id", 0) or 0)
                for b in roster.bases:
                    gen = next((g for g in roster.generals_of(b.id) if g.id == gid), None)
                    if gen and gen.name:
                        general_name = gen.name
                        break
        if (
            city_name != getattr(event, "city_name", "")
            or general_name != getattr(event, "general_name", "")
        ):
            try:
                return replace(event, city_name=city_name, general_name=general_name)
            except TypeError:
                pass
        return event

    def _handle_equipment_shortage(self, event: Any) -> None:
        if getattr(self, "_destroyed", False):
            return
        enriched = self._enrich_equipment_shortage_event(event)
        dispatch_equipment_shortage_alert(
            account_key=self.account_key,
            event=enriched,
            config=self._notification_config(),
            on_log=lambda m: self.append_log("global", m),
            on_web_event=lambda ev: self._emit("notification", ev),
        )

    def _handle_equipment_recovered(self, city_id: int, soldier_type: int) -> None:
        reset_equipment_shortage_alerts(
            account_key=self.account_key,
            city_id=city_id,
            soldier_type=soldier_type,
        )

    def _build_relogin_callback(self) -> Optional[Callable[[], bool]]:
        if not self.username or not self._password:
            return None

        def auto_relogin() -> bool:
            try:
                self.append_log("global", "🔑 Phiên hết hạn (198599). Đang tự động đăng nhập lại...")
                active_p = self.proxy_pool.get_active() if self.proxy_pool else None
                proxy_to_use = active_p.url if active_p else (self.proxy_raw or None)
                login(
                    self.session,
                    self.server_id,
                    self.username,
                    self._password,
                    proxy=proxy_to_use,
                    proxy_user=self.proxy_user or None,
                    proxy_pass=self.proxy_pass or None,
                )
                self.append_log("global", "✅ Tự động đăng nhập lại thành công!")
                if self.status == "error":
                    self.status = "connected"
                    self.status_text = "Đã kết nối"
                    self._emit("status_changed", self.get_status_snapshot())
                reset_system_alert(self.account_key, "disconnect")
                return True
            except Exception as ex:
                self.append_log("global", f"❌ Tự động đăng nhập lại thất bại: {ex}")
                self.status = "error"
                self.status_text = f"Lỗi phiên: {ex}"
                self._emit("status_changed", self.get_status_snapshot())
                dispatch_system_alert(
                    "disconnect",
                    self.account_key,
                    "Mất Kết Nối Phiên Game",
                    f"Tự động đăng nhập lại thất bại: {ex}",
                    config=self._notification_config(),
                    on_log=lambda m: self.append_log("global", m),
                    on_web_event=lambda ev: self._emit("notification", ev),
                )
                return False

        return auto_relogin

    def append_log(self, channel: str, msg: str) -> None:
        ch = channel if channel in self.logs else "global"
        ts = time.strftime("%H:%M:%S")
        line = msg if msg.startswith("[") else f"[{ts}] {msg}"
        line = line.rstrip("\n")
        with self._lock:
            self.logs[ch].append(line)
            if ch != "global":
                self.logs["global"].append(f"[{ch}] {line}")
        self._emit("log", {"channel": ch, "line": line})

    def get_logs(self, channel: str = "global") -> list[str]:
        ch = channel if channel in self.logs else "global"
        with self._lock:
            return list(self.logs[ch])

    def clear_logs(self, channel: str = "global") -> None:
        ch = channel if channel in self.logs else "global"
        with self._lock:
            self.logs[ch].clear()
        self._emit("logs_cleared", {"channel": ch})

    def _handle_captcha(self, reason: str = "Server yêu cầu xác nhận Captcha (mã 110)") -> None:
        self.captcha_required = True
        self.captcha_reason = reason
        self.status = "captcha"
        self.status_text = "Cần giải Captcha"
        self._emit("captcha_alert", {"reason": reason})
        self._emit("status_changed", self.get_status_snapshot())
        dispatch_system_alert(
            "captcha",
            self.account_key,
            "Cần Giải Captcha",
            f"{reason}. Các tác vụ tự động đã tạm dừng chờ bạn xác nhận tiếp tục trên Web Dashboard.",
            config=self._notification_config(),
            on_log=lambda m: self.append_log("global", m),
            on_web_event=lambda ev: self._emit("notification", ev),
        )

    def _on_engine_log(self, task_id: str, msg: str) -> None:
        ch_map = {
            "building": "building",
            "research": "logistics",
            "thaophat": "thaophat",
            "binhman": "binhman",
            "goiman": "goiman",
            "nienthu": "nienthu",
            "civil_leveling": "civil_leveling",
        }
        self.append_log(ch_map.get(task_id, "global"), msg)

    def _on_engine_status(self, task_id: str, status: str) -> None:
        if status == TaskStatus.PAUSED_CAPTCHA:
            self._handle_captcha(f"Nhiệm vụ '{task_id}' tạm dừng do server yêu cầu Captcha.")
        elif task_id in ("thaophat", "binhman") and "Captcha" in status:
            self._handle_captcha(status)
        if task_id == "civil_leveling":
            if status == TaskStatus.PAUSED_CAPTCHA:
                self._civil_leveling_status = "Tạm dừng (Captcha)"
            elif status == TaskStatus.STOPPED:
                self._civil_leveling_status = "Đã dừng"
            elif status == TaskStatus.RUNNING:
                self._civil_leveling_status = "Đang chạy định kỳ..."
            self._emit("aux_updated", self.get_aux_status())
        self._emit("status_changed", self.get_status_snapshot())

    def _set_boost_left(self, seconds: int) -> None:
        self._boost_left_seconds = max(0, int(seconds))
        self._boost_checked_at = time.monotonic()

    def _set_explore_left(self, seconds: int) -> None:
        self._explore_left_seconds = max(0, int(seconds))
        self._explore_checked_at = time.monotonic()

    @staticmethod
    def _remaining_countdown(base_seconds: int, checked_at: Optional[float]) -> int:
        if base_seconds <= 0:
            return 0
        if checked_at is None:
            return base_seconds
        elapsed = max(0, int(time.monotonic() - checked_at))
        return max(0, base_seconds - elapsed)

    def start_aux_loop(self) -> None:
        if self._aux_thread and self._aux_thread.is_alive():
            return
        self._aux_stop.clear()
        self._aux_wakeup.clear()

        checks = (
            ("boost", self._check_boost_once),
            ("explore", self._check_explore_once),
            ("daily_reward", self._check_daily_reward_once),
            ("tribute", self._check_tribute_once),
            ("general_visit", self._check_general_visit_once),
            ("training", self._check_training_once),
            ("incoming_attack", self._check_incoming_attack_once),
        )

        def _loop():
            while not self._aux_stop.is_set() and not self._destroyed:
                if not self.captcha_required:
                    for check_name, check_fn in checks:
                        if self._aux_stop.is_set() or self._destroyed or self.captcha_required:
                            break
                        try:
                            check_fn()
                        except CaptchaRequired:
                            self._handle_captcha(f"Tác vụ nền ({check_name}) gặp Captcha (mã 110).")
                            break
                        except Exception as exc:
                            logger.warning("[%s] Aux check '%s' error: %s", self.account_key, check_name, exc)
                wait_sec = 60.0
                aux = self.get_aux_status()
                if self.profile.building.auto_boost and aux["boost_left_seconds"] > 0:
                    wait_sec = min(wait_sec, max(1.0, float(aux["boost_left_seconds"])))
                if self.profile.logistics.auto_explore and aux["explore_left_seconds"] > 0:
                    wait_sec = min(wait_sec, max(1.0, float(aux["explore_left_seconds"])))
                if self.profile.training.enabled and self._training_next_check_at > 0:
                    wait_sec = min(wait_sec, max(1.0, self._training_next_check_at - time.monotonic()))
                if self.profile.notifications.attack_alert_enabled and self._attack_next_check_at > 0:
                    wait_sec = min(wait_sec, max(1.0, self._attack_next_check_at - time.monotonic()))
                self._aux_wakeup.wait(wait_sec)
                self._aux_wakeup.clear()

        self._aux_thread = threading.Thread(target=_loop, name=f"AuxLoop-{self.account_key}", daemon=True)
        self._aux_thread.start()

    def _check_boost_once(self) -> None:
        cid = self._default_city_id() or 0
        resp = call_read_fn(
            lambda: self.gateway.page_building(cid),
            max_attempts=3,
            retry_delay=0.3,
            gateway=self.gateway,
            log_label="/api/city/pagebuilding",
        )
        if not isinstance(resp, dict):
            return
        rem = parse_boost_remaining_time(resp, cid)
        self._set_boost_left(rem)
        if rem <= 0 and self.profile.building.auto_boost:
            now_ts = time.time()
            if now_ts - self._last_boost_act_time > 60:
                self._last_boost_act_time = now_ts
                self.append_log("building", "⚡ DS kiến trúc đã hết hạn. Đang tự kích hoạt lại (3 vị trí)...")
                act = self.gateway.call("OPT.ashx", 69, {"type": "3", "param1": "0", "param2": "0", "paytype": "2", "_": ""}) or {}
                if act.get("ret", 0) == 0:
                    self.append_log("building", "✅ Kích hoạt thành công DS kiến trúc!")
                    resp2 = call_read_fn(
                        lambda: self.gateway.page_building(cid),
                        max_attempts=3,
                        retry_delay=0.3,
                        gateway=self.gateway,
                        log_label="/api/city/pagebuilding",
                    )
                    if isinstance(resp2, dict):
                        self._set_boost_left(parse_boost_remaining_time(resp2, cid))
        self._emit("aux_updated", self.get_aux_status())

    def _check_explore_once(self) -> None:
        resp = self.gateway.call("Common.ashx", 140, {"lAction": "0", "lParam": "0", "_": ""})
        if not isinstance(resp, dict) or resp.get("ret", -1) != 0:
            return
        left = max(0, _safe_int(resp.get("left", 0), 0))
        self._set_explore_left(left)
        if left == 0 and self.profile.logistics.auto_explore:
            r_perf = self.gateway.call("Common.ashx", 140, {"lAction": "1", "lParam": "0", "_": ""})
            if isinstance(r_perf, dict) and r_perf.get("ret", -1) == 0:
                bonus = str(r_perf.get("bonus", "") or "")
                m = re.search(r"获得：([^×<\n]+)", bonus)
                raw_item = m.group(1).strip() if m else bonus.strip()
                item_name = translate_game_term(raw_item) if raw_item else "Vật phẩm"
                self.append_log("building", f"🧭 Thám bảo tự động: Nhận được {item_name}")
                resp2 = self.gateway.call("Common.ashx", 140, {"lAction": "0", "lParam": "0", "_": ""})
                if isinstance(resp2, dict) and resp2.get("ret", -1) == 0:
                    self._set_explore_left(_safe_int(resp2.get("left", 0), 0))
        self._emit("aux_updated", self.get_aux_status())

    def _check_daily_reward_once(self) -> None:
        if self.captcha_required or not self.profile.logistics.auto_daily_reward:
            return
        today = _game_today_str()
        if self._last_daily_claim_date == today:
            return
        task = LogisticsTask(self.gateway, notify=lambda m: self.append_log("logistics", m))
        try:
            claimed = task.claim_daily_reward()
        except CaptchaRequired:
            self._handle_captcha("Tự nhận thưởng hàng ngày gặp Captcha (mã 110).")
            return
        if claimed:
            self._last_daily_claim_date = today

    def _check_incoming_attack_once(self) -> None:
        self.check_incoming_attacks_once(force=False)

    def check_incoming_attacks_once(self, *, force: bool = False) -> dict:
        if self.captcha_required:
            return self._attack_monitor.serialize_snapshot()
        np = self.profile.notifications
        if not np.attack_alert_enabled and not force:
            had_active = self._attack_monitor.active_count > 0
            if had_active:
                self._attack_monitor.clear()
                self._emit("aux_updated", self.get_aux_status())
                self._emit("status_changed", self.get_status_snapshot())
            self._attack_next_check_at = time.monotonic() + 60.0
            return self._attack_monitor.serialize_snapshot()

        now_mono = time.monotonic()
        if not force and now_mono < self._attack_next_check_at:
            return self._attack_monitor.serialize_snapshot()

        if not self._attack_lock.acquire(blocking=False):
            return self._attack_monitor.serialize_snapshot()
        try:
            prev_count = self._attack_monitor.active_count
            snapshot, events = self._attack_monitor.check_once(
                self.gateway,
                roster=self.roster,
                server_id=self.server_id,
                pvp_only=bool(np.attack_alert_pvp_only),
                now_monotonic=time.monotonic(),
            )
            self._attack_next_check_at = time.monotonic() + self._attack_monitor.next_check_delay(
                np.attack_check_interval_minutes
            )
            cfg = self._notification_config()
            for ev in events:
                def _on_log(msg: str, stage: str = ev.stage) -> None:
                    self.append_log("global", msg)
                    if stage == "battle":
                        self.append_log("battle", msg)

                dispatch_attack_alert(
                    account_key=self.account_key,
                    server_id=self.server_id,
                    stage=ev.stage,
                    attack=ev.attack,
                    battle=ev.battle,
                    config=cfg,
                    on_log=_on_log,
                    on_web_event=lambda payload: self._emit("notification", payload),
                )

            snap_dict = snapshot.to_dict()
            self._emit("aux_updated", self.get_aux_status())
            if snapshot.count != prev_count or (snapshot.count > 0) != (prev_count > 0):
                self._emit("status_changed", self.get_status_snapshot())
            return snap_dict
        finally:
            self._attack_lock.release()

    # -------------------------------------------------------------------------
    # HỒ SƠ & TRẠNG THÁI TỔNG HỢP
    # -------------------------------------------------------------------------
    def save_profile(self) -> Path:
        with self._lock:
            saved = ProfileStore.save(self.profile, self.profile_path)
            return saved

    def update_profile(self, patch: dict) -> dict:
        with self._lock:
            current = self.profile.to_dict()
            for key, val in patch.items():
                if key in current and isinstance(current[key], dict) and isinstance(val, dict):
                    merged = dict(current[key])
                    for sub_k, sub_v in val.items():
                        if sub_k in merged and isinstance(merged[sub_k], dict) and isinstance(sub_v, dict):
                            sub_merged = dict(merged[sub_k])
                            sub_merged.update(sub_v)
                            merged[sub_k] = sub_merged
                        else:
                            merged[sub_k] = sub_v
                    current[key] = merged
                else:
                    current[key] = val
            self.profile = Profile.from_dict(current)
            if self.roster and self.roster.bases:
                self.profile.sync_with_bases(self.roster.bases)
            self.save_profile()
            data = self.profile.to_dict()
        self._emit("profile_updated", data)
        if "logistics" in patch:
            self._general_visit_last_check = 0.0
            if not self.profile.logistics.notify_general_visit:
                clear_general_visit_alerts(self.account_key)
                if self._general_visits:
                    self._general_visits = []
                    self._emit("aux_updated", self.get_aux_status())
        if "training" in patch:
            self._training_next_check_at = 0.0
        if "notifications" in patch:
            self._attack_next_check_at = 0.0
        if "building" in patch or "logistics" in patch or "training" in patch or "notifications" in patch:
            self._aux_wakeup.set()
        if "goi_man" in patch:
            self._emit("aux_updated", self.get_aux_status())
        return data

    def import_profile(self, data: dict) -> dict:
        with self._lock:
            self.profile = Profile.from_dict(data)
            if self.roster and self.roster.bases:
                self.profile.sync_with_bases(self.roster.bases)
            self.save_profile()
            out = self.profile.to_dict()
        self._emit("profile_updated", out)
        self._training_next_check_at = 0.0
        self._attack_next_check_at = 0.0
        self._aux_wakeup.set()
        return out

    def get_proxy_status(self) -> dict:
        if self.proxy_pool:
            active = self.proxy_pool.get_active()
            return {
                "mode": "pool",
                "active": active.display_name if active else None,
                "alive": self.proxy_pool.alive_count(),
                "total": self.proxy_pool.total_count(),
            }
        return {
            "mode": "single" if self.proxy_raw else "direct",
            "active": self.proxy_raw or None,
            "alive": 1 if self.proxy_raw else 0,
            "total": 1 if self.proxy_raw else 0,
        }

    def _serialize_training_status(self) -> dict:
        now = time.monotonic()
        vo_state = self._training_states.get(TRAIN_TYPE_VO)
        van_state = self._training_states.get(TRAIN_TYPE_VAN)
        vo_dict = vo_state.to_dict(now) if vo_state is not None else None
        van_dict = van_state.to_dict(now) if van_state is not None else None
        return {
            "vo": vo_dict,
            "van": van_dict,
            "vo_next_ready_seconds": vo_dict["next_ready_seconds"] if vo_dict else 0,
            "van_next_ready_seconds": van_dict["next_ready_seconds"] if van_dict else 0,
        }

    def get_aux_status(self) -> dict:
        if self._boost_left_seconds > 0 and self._boost_checked_at is None:
            self._boost_checked_at = time.monotonic()
        if self._explore_left_seconds > 0 and self._explore_checked_at is None:
            self._explore_checked_at = time.monotonic()
        return {
            "boost_left_seconds": self._remaining_countdown(self._boost_left_seconds, self._boost_checked_at),
            "explore_left_seconds": self._remaining_countdown(self._explore_left_seconds, self._explore_checked_at),
            "ditrai_running": self._ditrai_running,
            "ditrai_status": self._ditrai_status,
            "chest_running": self._chest_running,
            "chest_progress": dict(self._chest_progress),
            "morale_running": self._morale_running,
            "morale_status": self._morale_status,
            "morale_gen_status": dict(self._morale_gen_status),
            "craft_running": self._craft_running,
            "craft_statuses": dict(self._craft_statuses),
            "army_upgrade_running": self._army_upgrade_running,
            "army_upgrade_once_running": self._army_upgrade_once_running,
            "army_upgrade_status": self._army_upgrade_status,
            "army_upgrade_item_statuses": dict(self._army_upgrade_item_statuses),
            "army_upgrade_state": self._army_upgrade_state.to_dict() if self._army_upgrade_state else None,
            "army_upgrade_stocks": {str(cid): dict(m) for cid, m in self._army_upgrade_stocks.items()},
            "battle_running": self._battle_running,
            "battle_id": self._battle_id,
            "battle_state": self._battle_state,
            "tactician_running": self._tac_running,
            "tactician_status": self._tac_status,
            "equip_running": self._equip_running,
            "equip_status": self._equip_status,
            "enhance_running": self._enhance_running,
            "enhance_progress": dict(self._enhance_progress),
            "enhance_resources": dict(self._enhance_resources),
            "transfer_running": self._transfer_running,
            "transfer_status": self._transfer_status,
            "resource_transfer_running": self._res_transfer_running,
            "resource_transfer_status": self._res_transfer_status,
            "army_transfer_running": self._army_xfer_running,
            "army_transfer_status": self._army_xfer_status,
            "armament_running": self._arm_running,
            "armament_status": self._arm_status,
            "rename_running": self._ren_running,
            "rename_status": self._ren_status,
            "rename_progress": dict(self._ren_progress),
            "add_points_running": self._add_pts_running,
            "add_points_status": self._add_pts_status,
            "add_points_progress": dict(self._add_pts_progress),
            "training_running": self._training_running,
            "training_status": self._training_status,
            "training": self._serialize_training_status(),
            "civil_leveling_running": self._civil_leveling_once_running or self.engine.is_running("civil_leveling"),
            "civil_leveling_loop_running": self.engine.is_running("civil_leveling"),
            "civil_leveling_status": self._civil_leveling_status,
            "civil_leveling_city_statuses": dict(self._civil_leveling_city_statuses),
            "nien_thu_announcement": self._nien_thu_ann,
            "general_visits": list(self._general_visits),
            "goiman_caller": self.get_goiman_caller_status(),
            "goiman_map_index": self.get_goiman_map_index_status(),
            "incoming_attacks": self._attack_monitor.serialize_snapshot(),
            "alliance_defense": self.get_alliance_defense_snapshot(),
        }

    def get_task_states(self) -> dict[str, dict]:
        return {
            "building": {"running": self.engine.is_running("building"), "status": self.engine.get_status("building")},
            "research": {"running": self.engine.is_running("research"), "status": self.engine.get_status("research")},
            "thaophat": {"running": self.engine.is_running("thaophat"), "status": self.engine.get_status("thaophat")},
            "binhman": {"running": self.engine.is_running("binhman"), "status": self.engine.get_status("binhman")},
            "goiman": {"running": self.engine.is_running("goiman"), "status": self.engine.get_status("goiman")},
            "nienthu": {"running": self.engine.is_running("nienthu"), "status": self.engine.get_status("nienthu")},
            "resource_monitor": {"running": self._res_monitor_running, "status": "Đang chạy..." if self._res_monitor_running else "Đã dừng"},
            "crafting": {"running": self._craft_running, "status": "Đang chạy..." if self._craft_running else "Đã dừng"},
            "army_upgrade": {
                "running": self._army_upgrade_running,
                "status": self._army_upgrade_status if self._army_upgrade_running else (self._army_upgrade_status or "Đã dừng"),
            },
            "transfer_loop": {"running": self._transfer_running, "status": self._transfer_status},
            "resource_transfer_loop": {"running": self._res_transfer_running, "status": self._res_transfer_status},
            "army_transfer": {"running": self._army_xfer_running, "status": self._army_xfer_status},
            "battle": {"running": self._battle_running, "status": "Đang chạy..." if self._battle_running else "Đã dừng"},
            "morale": {"running": self._morale_running, "status": self._morale_status},
            "ditrai": {"running": self._ditrai_running, "status": self._ditrai_status},
            "civil_leveling": {
                "running": self.engine.is_running("civil_leveling"),
                "status": self.engine.get_status("civil_leveling"),
            },
            "shire_defense": {
                "running": self._shire_defense_running,
                "status": self._shire_defense_status,
            },
            "county_defense": {
                "running": self._county_defense_running,
                "status": self._county_defense_status,
            },
        }

    def get_running_task_names(self) -> list[str]:
        states = self.get_task_states()
        return [name for name in RESUMABLE_TASKS if states.get(name, {}).get("running")]

    def get_status_snapshot(self) -> dict:
        states = self.get_task_states()
        label_map = {
            "building": "🏗️ Xây",
            "research": "🔬 NC",
            "thaophat": "⚔️ TP",
            "binhman": "🏕️ BM",
            "goiman": "🧛 GM",
            "nienthu": "🧧 NT",
            "resource_monitor": "📦 TN",
            "crafting": "🛡️ Rèn",
            "army_upgrade": "⬆️ Nâng QG",
            "transfer_loop": "🚚 CQG",
            "resource_transfer_loop": "🚚 CTN",
            "army_transfer": "🐎 CQG-QĐ",
            "civil_leveling": "📜 LV",
            "shire_defense": "🏰 TQ",
            "county_defense": "🏯 TH",
        }
        active = [lbl for tid, lbl in label_map.items() if states.get(tid, {}).get("running")]
        eff_status = "captcha" if self.captcha_required else ("connected" if self.status != "error" else "error")
        eff_text = "Cần giải Captcha" if self.captcha_required else ("Đang chạy" if active else self.status_text)
        atk_count = self._attack_monitor.active_count
        return {
            "account_key": self.account_key,
            "server_id": self.server_id,
            "username": self.username,
            "status": eff_status,
            "status_text": eff_text,
            "captcha_required": self.captcha_required,
            "captcha_reason": self.captcha_reason,
            "incoming_attack_count": atk_count,
            "under_attack": atk_count > 0,
            "tasks_summary": " | ".join(active) if active else "Nghỉ",
            "tasks": states,
            "proxy": self.get_proxy_status(),
        }

    def get_full_snapshot(self) -> dict:
        return {
            "summary": self.get_status_snapshot(),
            "profile": self.profile.to_dict(),
            "profile_filename": self.profile_path.name,
            "roster": serialize_roster(self.roster),
            "tech_levels": dict(self._tech_levels),
            "tech_current": self._tech_current,
            "aux": self.get_aux_status(),
            "logs": {ch: self.get_logs(ch) for ch in LOG_CHANNELS},
        }

    def _default_city_id(self) -> Optional[int]:
        if self.roster.cities:
            return self.roster.cities[0].id
        if self.roster.bases:
            return self.roster.bases[0].id
        return None

    # -------------------------------------------------------------------------
    # ROSTER / BUILDING / TECH SYNC
    # -------------------------------------------------------------------------
    def _ensure_roster_loaded(self) -> Roster:
        if not self.roster or not self.roster.bases:
            self.reload_roster()
        return self.roster

    def _trigger_roster_resync_async(self, missing_city_id: int) -> None:
        with self._roster_resync_lock:
            if self._roster_resync_inflight:
                return
            self._roster_resync_inflight = True

        def _worker():
            try:
                self.append_log("building", f"🔄 Căn cứ {missing_city_id} không còn tồn tại; đang đồng bộ lại danh sách căn cứ...")
                self.reload_roster()
            except Exception as exc:
                logger.warning(f"Đồng bộ lại roster sau khi mất căn cứ {missing_city_id} thất bại: {exc}")
            finally:
                with self._roster_resync_lock:
                    self._roster_resync_inflight = False

        threading.Thread(target=_worker, daemon=True).start()

    def reload_roster(self) -> dict:
        old_roster = self.roster
        roster = fetch_roster(self.gateway)
        if not getattr(roster, "has_reliable_generals", lambda: True)():
            raise RuntimeError("Không đọc được danh sách tướng từ máy chủ (/api/city/pageofficial).")
        if getattr(roster, "_cities_fetch_failed", False) and not roster.bases:
            raise RuntimeError("Không đọc được danh sách Thành từ máy chủ (/api/city/list).")

        # Bảo lưu quân số hợp lệ trước đó cho các căn cứ lỗi /api/city/pagemytroopslist (chỉ dùng hiển thị)
        preserve_stale_armies(old_roster, roster)

        self.roster = roster
        self._last_roster_err = None
        if roster.bases and getattr(roster, "has_reliable_bases", lambda: True)():
            with self._lock:
                sync_res = self.profile.sync_with_bases(roster.bases)
                if sync_res.changed:
                    self.save_profile()
                    profile_dict = self.profile.to_dict()
                else:
                    profile_dict = None
            if sync_res.changed:
                parts = []
                if sync_res.removed_ids:
                    parts.append(f"xóa {len(sync_res.removed_ids)} căn cứ không còn tồn tại ({sync_res.removed_ids})")
                if sync_res.added_ids:
                    parts.append(f"thêm {len(sync_res.added_ids)} căn cứ mới ({sync_res.added_ids})")
                if sync_res.renamed_ids:
                    parts.append(f"cập nhật tên {len(sync_res.renamed_ids)} căn cứ")
                if parts:
                    self.append_log("building", f"🔄 Đồng bộ danh sách căn cứ: {', '.join(parts)}.")
                if profile_dict is not None:
                    self._emit("profile_updated", profile_dict)
        data = serialize_roster(roster)
        self._emit("roster_updated", data)
        self._emit("status_changed", self.get_status_snapshot())
        return data

    def fetch_city_buildings(self, city_id: int) -> list[dict]:
        resp = (
            call_read_fn(
                lambda: self.gateway.building_list(city_id),
                max_attempts=3,
                retry_delay=0.3,
                gateway=self.gateway,
                log_label="/api/building/list",
            )
            or {}
        )
        buildings = resp.get("items") or resp.get("infos") or resp.get("buildings") or resp.get("build", [])
        plans = self._sync_city_buildings_from_raw(city_id, buildings, from_auto_cycle=False)
        return plans

    def _sync_city_buildings_from_raw(
        self, target_city_id: int, buildings: Any, from_auto_cycle: bool = False
    ) -> list[dict]:
        if not buildings:
            return []

        real_map: dict[int, dict] = {}
        if isinstance(buildings, dict):
            for pid_k, b_info in buildings.items():
                try:
                    pid = int(pid_k)
                    if isinstance(b_info, dict):
                        real_map[pid] = {
                            "gid": int(b_info.get("gid", 0)),
                            "level": int(b_info.get("level", 0)),
                            "name": b_info.get("name", ""),
                        }
                    elif isinstance(b_info, (list, tuple)) and len(b_info) >= 4:
                        real_map[pid] = {
                            "gid": int(b_info[1]),
                            "level": int(b_info[3]),
                            "name": str(b_info[2]) if len(b_info) > 2 else "",
                        }
                except (ValueError, TypeError):
                    pass
        elif isinstance(buildings, (list, tuple)):
            for b in buildings:
                if isinstance(b, dict):
                    pid = int(b.get("m_lpos") if b.get("m_lpos") is not None else b.get("pid", 0))
                    real_map[pid] = {
                        "gid": int(b.get("m_lgid") if b.get("m_lgid") is not None else b.get("gid", 0)),
                        "level": int(b.get("m_llevel") if b.get("m_llevel") is not None else b.get("level", 0)),
                        "name": str(b.get("m_szname") or b.get("name") or ""),
                    }
                elif isinstance(b, (list, tuple)) and len(b) >= 4:
                    pid = int(b[0])
                    real_map[pid] = {
                        "gid": int(b[1]),
                        "level": int(b[3]),
                        "name": str(b[2]) if len(b) > 2 else "",
                    }

        if not real_map:
            return []

        base = self.roster.base_by_id(target_city_id)
        base_name = base.name if base else str(target_city_id)

        from .profile import CityBuildingConfig

        city_cfg = self.profile.building.cities.get(str(target_city_id))
        cached_plans = list(city_cfg.plans) if city_cfg else []

        seen_pids = set()
        new_plans: list[dict] = []
        level_changes = []

        if not cached_plans:
            for pid, r_info in real_map.items():
                gid = int(r_info.get("gid", 1))
                name = BUILDING_NAMES.get(gid, r_info.get("name") or f"Công trình {gid}")
                lvl = int(r_info.get("level", 0))
                new_plans.append({
                    "pid": pid,
                    "gid": gid,
                    "name": name,
                    "cur_lvl": lvl,
                    "target_level": max(lvl + 1, 20),
                    "enabled": False,
                })
        else:
            for p in cached_plans:
                pid = int(p.get("pid", 0))
                if pid not in real_map:
                    continue
                seen_pids.add(pid)
                entry = dict(p)
                r_info = real_map[pid]
                old_lvl = int(p.get("cur_lvl", 0))
                new_lvl = int(r_info.get("level", 0))
                if new_lvl != old_lvl:
                    level_changes.append((pid, entry.get("name") or f"Ô {pid}", old_lvl, new_lvl))
                entry["cur_lvl"] = new_lvl
                if r_info.get("gid"):
                    entry["gid"] = r_info["gid"]
                    entry["name"] = BUILDING_NAMES.get(r_info["gid"], r_info.get("name") or entry.get("name", ""))
                new_plans.append(entry)

            for pid, r_info in real_map.items():
                if pid not in seen_pids:
                    gid = int(r_info.get("gid", 1))
                    name = BUILDING_NAMES.get(gid, r_info.get("name") or f"Công trình {gid}")
                    lvl = int(r_info.get("level", 0))
                    same_gid = [p for p in cached_plans if int(p.get("gid", 0)) == gid]
                    if same_gid and all(p.get("enabled", True) for p in same_gid):
                        non_loop_same = [p for p in same_gid if not p.get("loop_enabled")]
                        ref_plan = non_loop_same[0] if non_loop_same else None
                        group_tgt = (
                            int(ref_plan.get("target_level", max(lvl + 1, 20)))
                            if ref_plan is not None
                            else max(lvl + 1, 20)
                        )
                        new_plans.append({
                            "pid": pid,
                            "gid": gid,
                            "name": name,
                            "cur_lvl": lvl,
                            "target_level": group_tgt,
                            "enabled": True,
                        })
                    else:
                        new_plans.append({
                            "pid": pid,
                            "gid": gid,
                            "name": name,
                            "cur_lvl": lvl,
                            "target_level": lvl,
                            "enabled": False,
                        })

        with self._lock:
            if str(target_city_id) not in self.profile.building.cities:
                self.profile.building.cities[str(target_city_id)] = CityBuildingConfig(
                    name=base_name, enabled=True, plans=new_plans
                )
            else:
                self.profile.building.cities[str(target_city_id)].name = base_name
                self.profile.building.cities[str(target_city_id)].plans = new_plans
            if new_plans != cached_plans:
                self.save_profile()
                self._emit("profile_updated", self.profile.to_dict())

        if level_changes:
            ch_str = ", ".join(f"{nm} (cấp {ol}➔{nl})" for _, nm, ol, nl in level_changes[:3])
            if len(level_changes) > 3:
                ch_str += f", +{len(level_changes)-3} công trình"
            self.append_log("building", f"🔄 [{base_name}] Đồng bộ thực tế: {ch_str}")
        elif not from_auto_cycle:
            self.append_log("building", f"🔄 Đã tải {len(new_plans)} công trình thực tế của {base_name}.")

        return new_plans

    def fetch_city_techs(self, city_id: Optional[int] = None) -> dict:
        cid = city_id or self.profile.research.city_id or self._default_city_id()
        if not cid:
            raise ValueError("Không tìm thấy thành trì để tải kỹ thuật.")

        def _find_univ(target_cid: int):
            resp_bld = (
                call_read_fn(
                    lambda: self.gateway.building_list(target_cid),
                    max_attempts=3,
                    retry_delay=0.3,
                    gateway=self.gateway,
                    log_label="/api/building/list",
                )
                or {}
            )
            b_list = resp_bld.get("items") or resp_bld.get("infos") or resp_bld.get("buildings") or []
            for b in b_list:
                if isinstance(b, (list, tuple)) and len(b) >= 2 and int(b[1]) in (6, 59):
                    return int(b[0]), int(b[1])
                if isinstance(b, dict):
                    gid = int(b.get("m_lgid", b.get("gid", 0)) or 0)
                    if gid in (6, 59):
                        return int(b.get("m_lpos", b.get("pid", 0)) or 0), gid
            return None, None

        univ_pid, univ_gid = _find_univ(cid)
        if univ_pid is None:
            for c in self.roster.cities:
                if c.id == cid:
                    continue
                p, g = _find_univ(c.id)
                if p is not None:
                    cid, univ_pid, univ_gid = c.id, p, g
                    break

        if univ_pid is None:
            raise ValueError("Không tìm thấy Viện Đại Học / Thái Học Điện ở bất kỳ thành nào!")

        with gateway_city_context(self.gateway):
            self.gateway.set_current_city(cid)
            resp_tech = (
                self.gateway.call(
                    "Build.ashx", 2, {"pid": str(univ_pid), "gid": str(univ_gid), "tab": "1", "tid": str(cid), "_": ""}
                )
                or {}
            )
        if resp_tech.get("ret", 0) != 0:
            raise RuntimeError(f"Server trả mã lỗi {resp_tech.get('ret')} khi đọc kỹ thuật.")

        levels: dict[int, int] = {}
        for item in resp_tech.get("list", []):
            if isinstance(item, dict):
                levels[int(item.get("id", 0))] = int(item.get("level", 0))
            elif isinstance(item, (list, tuple)) and len(item) >= 3:
                try:
                    levels[int(item[0])] = int(item[2])
                except (ValueError, TypeError):
                    pass

        self._tech_levels = levels
        curr = resp_tech.get("current")
        self._tech_current = (
            {"name": curr[1], "cur": curr[2], "next": curr[3], "left": curr[4]}
            if isinstance(curr, (list, tuple)) and len(curr) >= 5
            else None
        )
        # Cập nhật current_level vào profile.research.techs nếu có
        if not self.profile.research.techs:
            self.profile.research.techs = [
                {
                    "id": tid,
                    "target_level": 20,
                    "name": tname,
                    "enabled": False,
                    "current_level": levels.get(tid, 0),
                }
                for tid, tname in sorted(TECH_NAMES.items())
            ]
        else:
            for t in self.profile.research.techs:
                tid = int(t.get("id", 0))
                if tid in TECH_NAMES:
                    t["name"] = TECH_NAMES[tid]
                if tid in levels:
                    t["current_level"] = levels[tid]
        self.profile.research.city_id = cid
        self.save_profile()
        self._emit("profile_updated", self.profile.to_dict())
        self._emit("techs_updated", {"city_id": cid, "levels": levels, "current": self._tech_current})
        self.append_log("logistics", f"✅ Đã tải cấp độ {len(levels)} kỹ thuật cho thành {cid}.")
        return {"city_id": cid, "levels": levels, "current": self._tech_current}

    # -------------------------------------------------------------------------
    # XÂY DỰNG / NGHIÊN CỨU / TÀI NGUYÊN / PHỤ TRỢ
    # -------------------------------------------------------------------------
    def start_building(self) -> None:
        self._ensure_roster_loaded()
        b_prof = self.profile.building
        valid_base_ids = {b.id for b in self.roster.bases} if self.roster and self.roster.bases else None
        selected_cids = [
            int(cid_str) for cid_str, cdata in b_prof.cities.items()
            if cid_str.lstrip("-").isdigit()
            and cdata.enabled
            and (valid_base_ids is None or int(cid_str) in valid_base_ids)
        ]
        if not selected_cids and self._default_city_id():
            selected_cids = [self._default_city_id()]  # type: ignore[list-item]
        if not selected_cids:
            raise ValueError("Chưa có căn cứ nào hợp lệ được chọn để xây dựng.")

        box_id = int(self.profile.resource.resource_box_id)
        res_city_set = set(self.profile.resource.resource_cities)
        max_boxes = max(1, _safe_int(b_prof.box_max, 5))
        spd_hours = max(0.0, _safe_float(b_prof.speedup_hours, 1.0))

        tasks: list[BuildingTask] = []
        for cid in selected_cids:
            cdata = b_prof.cities.get(str(cid))
            plan_dicts = cdata.plans if cdata else []
            plans = [
                BuildingPlan.from_dict(p)
                for p in (plan_dicts or [])
                if p.get("enabled", True)
            ]
            if not plans:
                continue
            base = self.roster.base_by_id(cid)
            bname = base.name if base else f"Căn cứ {cid}"
            city_open_box = bool(b_prof.auto_open_box and cid in res_city_set)
            tasks.append(
                BuildingTask(
                    gateway=self.gateway,
                    city_id=cid,
                    plans=plans,
                    max_slots=max(1, min(3, int(b_prof.slots or 3))),
                    auto_speedup=b_prof.auto_speedup,
                    speedup_hours=spd_hours,
                    paytype=b_prof.speedup_paytype,
                    auto_boost=b_prof.auto_boost,
                    auto_comfort=b_prof.auto_comfort,
                    auto_open_box=city_open_box,
                    box_id=box_id,
                    max_boxes_per_round=max_boxes,
                    auto_fallback_box=b_prof.auto_fallback_box,
                    even_upgrade=b_prof.even_upgrade,
                    notify=lambda m, cname=bname: self.append_log("building", f"[{cname}] {m}"),
                    city_name=bname,
                    on_sync_data=lambda target_cid, rdata: self._sync_city_buildings_from_raw(
                        target_cid, rdata, from_auto_cycle=True
                    ),
                    on_city_missing=self._trigger_roster_resync_async,
                    on_loop_direction_change=self._on_building_loop_direction_change,
                )
            )
        if not tasks:
            raise ValueError("Chưa có công trình nào được tích chọn trong các căn cứ đã bật.")

        interval = max(3.0, _safe_float(b_prof.interval, 20.0))
        self.engine.start("building", tasks, interval=interval, jitter=2.0)
        self._emit("status_changed", self.get_status_snapshot())

    def _on_building_loop_direction_change(self, city_id: int, pid: int, new_direction: str) -> None:
        direction = "down" if new_direction == "down" else "up"
        changed = False
        with self._lock:
            cdata = self.profile.building.cities.get(str(city_id))
            plans = cdata.plans if cdata else []
            for entry in plans:
                try:
                    if int(entry.get("pid", 0)) == int(pid) and entry.get("loop_enabled"):
                        if entry.get("loop_direction") != direction:
                            entry["loop_direction"] = direction
                            changed = True
                except (ValueError, TypeError):
                    continue
            if changed:
                self.save_profile()
                self._emit("profile_updated", self.profile.to_dict())

    def stop_building(self) -> None:
        self.engine.stop("building")
        self._emit("status_changed", self.get_status_snapshot())

    def start_research(self) -> None:
        r_prof = self.profile.research
        cid = r_prof.city_id or self._default_city_id()
        if not cid:
            raise ValueError("Vui lòng chọn Thành Nghiên Cứu.")
        plans = [
            TechPlan(
                tech_id=int(t["id"]),
                target_level=int(t.get("target_level", 20)),
                name=TECH_NAMES.get(int(t["id"])) or t.get("name", ""),
                enabled=True,
            )
            for t in r_prof.techs
            if t.get("enabled", False)
        ]
        if not plans:
            raise ValueError("Vui lòng tích chọn ít nhất 1 Kỹ Thuật Đại Học.")

        def _on_sync(target_cid: int, levels_map: dict, _t_stat: Any):
            if levels_map:
                self._tech_levels.update({int(k): int(v) for k, v in levels_map.items()})
                for t in self.profile.research.techs:
                    tid = int(t.get("id", 0))
                    if tid in levels_map:
                        t["current_level"] = int(levels_map[tid])
                self._emit("techs_updated", {"city_id": target_cid, "levels": self._tech_levels, "current": self._tech_current})

        task = ResearchTask(
            gateway=self.gateway,
            city_id=cid,
            plans=plans,
            auto_art_of_war=r_prof.art_speedup,
            even_research=r_prof.even_research,
            notify=lambda m: self.append_log("logistics", m),
            on_sync_data=_on_sync,
        )
        interval = max(3.0, _safe_float(r_prof.interval, 30.0))
        self.engine.start("research", task, interval=interval, jitter=2.0)
        self._emit("status_changed", self.get_status_snapshot())

    def stop_research(self) -> None:
        self.engine.stop("research")
        self._emit("status_changed", self.get_status_snapshot())

    def start_resource_monitor(self) -> None:
        if self._res_monitor_running:
            return
        self._ensure_roster_loaded()
        valid_base_ids = {b.id for b in self.roster.bases} if self.roster and self.roster.bases else None
        res_cids = [
            cid for cid in self.profile.resource.resource_cities
            if valid_base_ids is None or cid in valid_base_ids
        ]
        if not res_cids and self._default_city_id():
            res_cids = [self._default_city_id()]  # type: ignore[list-item]
        if not res_cids:
            raise ValueError("Vui lòng chọn ít nhất 1 thành hợp lệ để giám sát tài nguyên.")

        stop_ev = threading.Event()
        self._res_monitor_stop = stop_ev
        self._res_monitor_running = True
        self.append_log("building", f"▶️ Bắt đầu giám sát tài nguyên cho {len(res_cids)} thành...")
        market_cache = CityMarketCache()
        warned_conflicts: set[tuple[int, str]] = set()

        def _loop():
            while self._res_monitor_running and not stop_ev.is_set():
                r_cfg = self.profile.resource
                cur_valid_ids = {b.id for b in self.roster.bases} if self.roster and self.roster.bases else None
                raw_cids = list(r_cfg.resource_cities) or res_cids
                cids = [cid for cid in raw_cids if cur_valid_ids is None or cid in cur_valid_ids]

                settings = ResourceMonitorSettings(
                    gold_threshold=int(r_cfg.gold_threshold),
                    buy_pcts={
                        "wood": max(0.0, float(r_cfg.wood_pct)),
                        "iron": max(0.0, float(r_cfg.iron_pct)),
                        "stone": max(0.0, float(r_cfg.stone_pct)),
                        "food": max(0.0, float(r_cfg.food_pct)),
                    },
                    gold_box_id=int(r_cfg.gold_box_id),
                    tn_box_id=int(r_cfg.resource_box_id),
                    prefer_market_buy=bool(r_cfg.prefer_market_buy),
                    auto_sell_resource=bool(r_cfg.auto_sell_resource),
                    sell_threshold_pct=parse_sell_threshold_pct(r_cfg.sell_threshold_pct),
                )

                for cid in cids:
                    if not self._res_monitor_running or stop_ev.is_set():
                        break
                    try:
                        base = self.roster.base_by_id(cid)
                        cname = base.name if base else f"Thành {cid}"
                        res = process_city_resource_cycle(
                            self.gateway,
                            cid,
                            cname,
                            settings,
                            market_cache,
                            notify=lambda m: self.append_log("building", m),
                            warned_conflicts=warned_conflicts,
                        )
                        if res.get("city_missing"):
                            self._trigger_roster_resync_async(cid)
                            continue
                    except CaptchaRequired:
                        self._handle_captcha("Giám sát tài nguyên gặp Captcha (mã 110).")
                        if self._res_monitor_thread is threading.current_thread():
                            self._res_monitor_running = False
                        break
                    except Exception as exc:
                        self.append_log("building", f"❌ Lỗi giám sát TN thành {cid}: {exc}")
                if stop_ev.wait(30.0):
                    break
            if self._res_monitor_thread is threading.current_thread():
                self._res_monitor_running = False
                self._emit("status_changed", self.get_status_snapshot())

        self._res_monitor_thread = threading.Thread(target=_loop, daemon=True)
        self._res_monitor_thread.start()
        self._emit("status_changed", self.get_status_snapshot())

    def stop_resource_monitor(self) -> None:
        self._res_monitor_running = False
        self._res_monitor_stop.set()
        self.append_log("building", "⏹️ Đã dừng giám sát tài nguyên.")
        self._emit("status_changed", self.get_status_snapshot())

    def start_batch_open_chest(self, chest_name: str, times: int, city_id: Optional[int] = None) -> None:
        if self._chest_running:
            raise RuntimeError("Tiến trình Mở Rương Hàng Loạt đang chạy.")
        if chest_name not in CHEST_MAPPING:
            raise ValueError("Loại rương không hợp lệ.")
        if times <= 0:
            raise ValueError("Số lượt mở rương phải > 0.")

        needs_switch = chest_needs_city_switch(chest_name)
        city_name = ""
        if needs_switch:
            if not city_id or city_id <= 0:
                raise ValueError("Loại rương này yêu cầu chọn Thành hợp lệ (ID dương).")
            b = self.roster.base_by_id(city_id)
            city_name = b.name if b else str(city_id)

        self._chest_running = True
        self._chest_stop.clear()
        self._chest_progress = {"done": 0, "total": times, "pct": 0.0, "status": "Đang mở..."}
        self._emit("aux_updated", self.get_aux_status())

        def _worker():
            try:
                summary = run_batch_open_chest(
                    gateway=self.gateway,
                    chest_name=chest_name,
                    times=times,
                    city_id=city_id,
                    city_name=city_name,
                    max_workers=5,
                    stop_event=self._chest_stop,
                    on_log=lambda m: self.append_log("building", m),
                    on_progress=self._on_chest_progress,
                )
                if summary.get("aborted_reason") == "captcha":
                    self._handle_captcha("Mở rương hàng loạt gặp Captcha (mã 110).")
                self._chest_progress = {
                    "done": summary.get("completed", times),
                    "total": times,
                    "pct": (summary.get("completed", 0) / times * 100.0) if times else 100.0,
                    "status": f"Hoàn tất {summary.get('success_count', 0)}/{times}",
                }
                self.append_log(
                    "building",
                    f"🏁 Kết thúc mở [{chest_name}]: Thành công {summary.get('success_count', 0)}/{times}, Thất bại {summary.get('failed_count', 0)}.",
                )
            except Exception as exc:
                self._chest_progress["status"] = f"Lỗi: {exc}"
                self.append_log("building", f"❌ Lỗi mở rương hàng loạt: {exc}")
            finally:
                self._chest_running = False
                self._emit("aux_updated", self.get_aux_status())

        self._chest_thread = threading.Thread(target=_worker, daemon=True)
        self._chest_thread.start()

    def _on_chest_progress(self, done: int, total: int, pct: float) -> None:
        self._chest_progress = {"done": done, "total": total, "pct": round(pct, 1), "status": f"Đang mở ({done}/{total})"}
        self._emit("aux_updated", self.get_aux_status())

    def stop_batch_open_chest(self) -> None:
        self._chest_stop.set()
        self.append_log("building", "⏹️ Đang dừng tiến trình mở rương hàng loạt...")

    def run_explore(self, use_whip: bool = False, use_coin: bool = False, turns: int = 1) -> None:
        def _worker():
            try:
                if use_whip or use_coin:
                    clear_type = 1 if use_whip else 2
                    mode_name = "Roi" if clear_type == 1 else "Coin"
                    self.append_log("building", f"🧭 Bắt đầu Thám bảo {turns} lượt (Dùng {mode_name})...")
                    succ = 0
                    for idx in range(1, max(1, turns) + 1):
                        r0 = self.gateway.call("Common.ashx", 140, {"lAction": "0", "lParam": "0", "_": ""}) or {}
                        left = _safe_int(r0.get("left", 0), 0)
                        if left > 0:
                            r2 = self.gateway.call("Common.ashx", 140, {"lAction": "2", "lParam": str(clear_type), "_": ""}) or {}
                            if r2.get("ret", -1) != 0:
                                self.append_log("building", f"⚠️ Lượt {idx}/{turns}: Không thể xóa thời gian chờ bằng {mode_name}.")
                                break
                        r1 = self.gateway.call("Common.ashx", 140, {"lAction": "1", "lParam": "0", "_": ""}) or {}
                        if r1.get("ret", -1) == 0:
                            succ += 1
                            bonus = str(r1.get("bonus", "") or "")
                            m = re.search(r"获得：([^×<\n]+)", bonus)
                            raw_item = m.group(1).strip() if m else bonus.strip()
                            item = translate_game_term(raw_item) if raw_item else "Vật phẩm"
                            self.append_log("building", f"🧭 Thám bảo lượt {idx}/{turns}: Nhận được {item}")
                        else:
                            self.append_log("building", f"❌ Thám bảo lượt {idx}/{turns} thất bại.")
                            break
                    self.append_log("building", f"✅ Hoàn tất Thám bảo ({succ}/{turns} lượt).")
                self._check_explore_once()
            except Exception as exc:
                self.append_log("building", f"❌ Lỗi Thám bảo: {exc}")

        threading.Thread(target=_worker, daemon=True).start()

    def fetch_city_weapons(self, city_id: int) -> list[dict]:
        """Tải danh sách Quân giới hiện có trong kho Thành từ Common.ashx?id=16."""
        if int(city_id) <= 0:
            return []
        task = LogisticsTask(self.gateway, notify=lambda m: self.append_log("logistics", m))
        return task.get_city_weapon_stocks(int(city_id))

    def transfer_army(self, from_city_id: int, to_city_id: int, army_id: int, amount: int) -> None:
        if from_city_id <= 0 or to_city_id <= 0:
            raise ValueError("Chuyển quân giới bằng Chợ chỉ hỗ trợ giữa các Thành (không hỗ trợ Doanh trại).")
        if from_city_id == to_city_id:
            raise ValueError("Thành gửi và Thành nhận phải khác nhau.")
        if army_id <= 0 or amount <= 0:
            raise ValueError("Mã Quân giới và số lượng phải lớn hơn 0.")

        task = LogisticsTask(self.gateway, notify=lambda m: self.append_log("logistics", m))
        order = ArmyTransferOrder(from_city_id=from_city_id, to_city_id=to_city_id, army_id=army_id, amount=amount)

        def _worker():
            try:
                task.transfer_army(order)
            except CaptchaRequired:
                self._handle_captcha("Chuyển quân giới tạm dừng do Captcha (mã 110).")
            except Exception as exc:
                self.append_log("logistics", f"❌ Lỗi chuyển quân giới: {exc}")

        threading.Thread(target=_worker, daemon=True).start()

    def comfort_city(self, city_id: int) -> None:
        task = LogisticsTask(self.gateway, notify=lambda m: self.append_log("logistics", m))
        threading.Thread(target=lambda: task.comfort_city_if_needed(city_id), daemon=True).start()

    def claim_daily_reward(self) -> None:
        def _run() -> None:
            task = LogisticsTask(self.gateway, notify=lambda m: self.append_log("logistics", m))
            try:
                if task.claim_daily_reward():
                    self._last_daily_claim_date = _game_today_str()
            except CaptchaRequired:
                self._handle_captcha("Nhận thưởng hàng ngày gặp Captcha (mã 110).")
            except Exception as exc:
                self.append_log("logistics", f"❌ Lỗi nhận thưởng hàng ngày: {exc}")

        threading.Thread(target=_run, daemon=True).start()

    def tribute_city(self, city_id: int, building_gid: int = 1) -> None:
        cid = int(city_id)
        gid = int(building_gid)
        if cid <= 0:
            raise ValueError("Cống quận chỉ áp dụng cho Thành, không áp dụng cho Doanh trại.")
        if gid not in (1, 2):
            raise ValueError("Công trình Cống quận chỉ hỗ trợ Quan Phủ (1) hoặc Tường Thành (2).")

        def _worker():
            try:
                resp = self.gateway.call(
                    "OPT.ashx", 146, {"tid": str(cid), "gid": str(gid), "_": ""}
                ) or {}
                ret = resp.get("ret", -1)
                if ret == 110:
                    self._handle_captcha("Cống quận tạm dừng do Captcha.")
                elif ret == 0:
                    self.append_log("building", f"✅ Đã gửi lệnh Cống quận cho thành {cid}.")
                else:
                    self.append_log("building", f"⚠️ Cống quận thành {cid} trả về mã lỗi {ret}.")
            except CaptchaRequired:
                self._handle_captcha("Cống quận tạm dừng do Captcha.")
            except Exception as exc:
                self.append_log("building", f"❌ Lỗi Cống quận: {exc}")

        threading.Thread(target=_worker, daemon=True).start()

    def _check_tribute_once(self) -> None:
        """Cống quận tự động tối đa 1 lần/ngày cho các Thành đang bật Xây (bỏ qua Doanh trại)."""
        lg = self.profile.logistics
        today = _game_today_str()
        if not lg.tribute_enabled or self._tribute_last_date == today:
            return
        self._ensure_roster_loaded()
        if not self.roster or not self.roster.cities:
            return
        valid = {c.id for c in self.roster.cities}
        city_ids = [
            int(cid) for cid, cfg in self.profile.building.cities.items()
            if cfg.enabled and int(cid) > 0 and int(cid) in valid
        ]
        if not city_ids:
            return
        for cid in city_ids:
            self.tribute_city(cid, lg.tribute_building_gid)
        self._tribute_last_date = today

    # -------------------------------------------------------------------------
    # ĐÀO TẠO TƯỚNG (ĐIỂM TƯỚNG ĐÀI & TỤ HIỀN LẦU — LẶP LẠI HÀNG NGÀY)
    # -------------------------------------------------------------------------
    def _log_training(self, msg: str, *, forward_to_building: bool = False) -> None:
        self.append_log("training", msg)
        if forward_to_building:
            self.append_log("building", msg)

    def _check_general_visit_once(self) -> None:
        """Kiểm tra Danh tướng / Danh sỹ viếng thăm tại 1 Thành chính duy nhất (chu kỳ ~60s)."""
        if not self.profile.logistics.notify_general_visit:
            clear_general_visit_alerts(self.account_key)
            if self._general_visits:
                self._general_visits = []
                self._emit("aux_updated", self.get_aux_status())
            return

        now_mono = time.monotonic()
        if self._general_visit_last_check > 0.0 and (now_mono - self._general_visit_last_check) < 55.0:
            return
        self._general_visit_last_check = now_mono

        self._ensure_roster_loaded()
        cities = list(self.roster.cities or []) if self.roster else []
        city = select_general_visit_city(
            self.gateway,
            cities,
            preferred_city_id=self._general_visit_city_id,
        )
        if not city:
            return
        self._general_visit_city_id = int(city.id)

        try:
            visits = check_general_visits(self.gateway, city.id, city.name)
        except CaptchaRequired:
            self._handle_captcha("Kiểm tra Danh tướng viếng thăm gặp Captcha (mã 110).")
            return

        serialized = [v.to_dict() for v in visits]
        changed = serialized != self._general_visits
        self._general_visits = serialized
        if changed:
            self._emit("aux_updated", self.get_aux_status())

        sync_general_visit_alerts(
            account_key=self.account_key,
            visits=visits,
            config=self._notification_config(),
            on_log=lambda m: self.append_log("building", m),
            on_web_event=lambda ev: self._emit("notification", ev),
        )

    def fetch_training_status(self) -> dict:
        self._ensure_roster_loaded()
        cid = resolve_training_city_id(self.roster, self._default_city_id())
        if not cid:
            raise ValueError("Không tìm thấy Thành hợp lệ (> 0) để kiểm tra đào tạo tướng.")
        try:
            for ttype in ALL_TRAIN_TYPES:
                self._training_states[ttype] = fetch_training_state(self.gateway, ttype, cid)
        except CaptchaRequired:
            self._handle_captcha("Đọc trạng thái đào tạo tướng gặp Captcha (mã 110).")
            raise RuntimeError("Server yêu cầu xác nhận Captcha (mã 110).")
        self._emit("aux_updated", self.get_aux_status())
        return self._serialize_training_status()

    def run_training_now(self, train_type: Optional[int] = None) -> None:
        if self._training_running:
            raise RuntimeError("Tiến trình Đào Tạo Tướng đang chạy.")
        if train_type is not None:
            ttype = int(train_type)
            if ttype not in (TRAIN_TYPE_VAN, TRAIN_TYPE_VO):
                raise ValueError(f"Loại đào tạo không hợp lệ: {train_type}")
            types_to_run: tuple[int, ...] = (ttype,)
        else:
            types_to_run = ALL_TRAIN_TYPES

        tp = self.profile.training
        has_vo = bool(tp.vo_general_ids)
        has_van = bool(tp.van_general_ids)
        if types_to_run == (TRAIN_TYPE_VO,) and not has_vo:
            raise ValueError("Vui lòng chọn ít nhất 1 Võ tướng cho Điểm Tướng Đài.")
        if types_to_run == (TRAIN_TYPE_VAN,) and not has_van:
            raise ValueError("Vui lòng chọn ít nhất 1 Văn quan cho Tụ Hiền Lâu.")
        if not has_vo and not has_van:
            raise ValueError("Vui lòng chọn ít nhất 1 Võ tướng hoặc Văn quan để đào tạo.")

        self._ensure_roster_loaded()
        cid = resolve_training_city_id(self.roster, self._default_city_id())
        if not cid:
            raise ValueError("Không tìm thấy Thành hợp lệ (> 0) để đào tạo tướng.")

        self._training_running = True
        self._training_status = "Đang kiểm tra & đào tạo tướng..."
        self._emit("aux_updated", self.get_aux_status())

        def _worker():
            try:
                with self._training_lock:
                    summary = run_training_cycle(
                        self.gateway,
                        cid,
                        list(tp.vo_general_ids),
                        list(tp.van_general_ids),
                        roster=self.roster,
                        on_log=lambda m: self._log_training(m, forward_to_building=m.startswith("🎓")),
                        types_to_run=types_to_run,
                    )
                    self._training_states.update(summary.states)
                    if types_to_run == ALL_TRAIN_TYPES:
                        self._training_next_check_at = time.monotonic() + summary.next_check_seconds
                    if summary.trained:
                        self._training_status = f"Đã đào tạo {len(summary.trained)} tướng ({time.strftime('%H:%M:%S')})"
                    elif summary.failed:
                        self._training_status = f"Hoàn tất kiểm tra ({len(summary.failed)} lỗi)"
                    else:
                        self._training_status = f"Các ô đang hồi ({time.strftime('%H:%M:%S')})"
            except CaptchaRequired:
                self._training_status = "Tạm dừng (Captcha)"
                self._log_training("⚠️ Đào tạo tướng gặp Captcha (mã 110).")
                self._handle_captcha("Đào tạo tướng tạm dừng do Captcha (mã 110).")
            except Exception as exc:
                self._training_status = f"❌ Lỗi: {exc}"
                self._log_training(f"❌ Lỗi đào tạo tướng: {exc}")
            finally:
                self._training_running = False
                self._emit("aux_updated", self.get_aux_status())

        threading.Thread(target=_worker, daemon=True).start()

    def _check_training_once(self) -> None:
        if self.captcha_required:
            return
        tp = self.profile.training
        if not tp.enabled:
            return
        if not tp.vo_general_ids and not tp.van_general_ids:
            return
        now = time.monotonic()
        if now < self._training_next_check_at:
            return
        cid = resolve_training_city_id(self.roster, self._default_city_id())
        if not cid:
            return
        if not self._training_lock.acquire(blocking=False):
            return
        try:
            self._training_running = True
            summary = run_training_cycle(
                self.gateway,
                cid,
                list(tp.vo_general_ids),
                list(tp.van_general_ids),
                roster=self.roster,
                on_log=lambda m: self._log_training(m, forward_to_building=m.startswith("🎓")),
            )
            self._training_states.update(summary.states)
            self._training_next_check_at = time.monotonic() + summary.next_check_seconds
            if summary.trained:
                self._training_status = f"Tự động đào tạo {len(summary.trained)} tướng ({time.strftime('%H:%M:%S')})"
            elif summary.failed:
                self._training_status = f"Tự động kiểm tra ({len(summary.failed)} lỗi)"
            else:
                self._training_status = f"Đang chờ hết hồi ({time.strftime('%H:%M:%S')})"
            self._emit("aux_updated", self.get_aux_status())
        finally:
            self._training_running = False
            self._training_lock.release()

    def transfer_loop_orders(self) -> list[ArmyTransferOrder]:
        return [
            ArmyTransferOrder(
                from_city_id=int(o["from_city_id"]),
                to_city_id=int(o["to_city_id"]),
                army_id=int(o["army_id"]),
                amount=int(o["amount"]),
            )
            for o in self.profile.logistics.transfer_orders
        ]

    def start_transfer_loop(self) -> None:
        """Chạy lặp bảng Chuyển quân giới bằng Chợ; dừng ngay khi Thành nguồn thiếu hàng (ADR-0042)."""
        if self._transfer_running:
            return
        orders = self.transfer_loop_orders()
        if not orders:
            raise ValueError("Chưa có lệnh Chuyển quân giới nào trong bảng.")
        for order in orders:
            if order.from_city_id <= 0 or order.to_city_id <= 0 or order.from_city_id == order.to_city_id:
                raise ValueError("Chuyển quân giới bằng Chợ yêu cầu 2 Thành khác nhau (không hỗ trợ Doanh trại).")
        interval = max(3.0, _safe_float(self.profile.logistics.transfer_interval, 60.0))
        self._transfer_running = True
        self._transfer_stop.clear()
        self._transfer_status = f"Đang chạy lặp mỗi {int(interval)}s"

        def _loop():
            task = LogisticsTask(
                self.gateway,
                auto_comfort=False,
                auto_daily_reward=False,
                notify=lambda m: self.append_log("logistics", m),
            )
            stopped_reason: Optional[str] = None
            try:
                while not self._transfer_stop.is_set():
                    cur_orders = self.transfer_loop_orders()
                    if not cur_orders:
                        self.append_log("logistics", "⏹️ Không còn lệnh Chuyển quân giới — dừng vòng lặp.")
                        stopped_reason = "Đã dừng: không có lệnh"
                        return
                    for order in cur_orders:
                        if self._transfer_stop.is_set():
                            break
                        garrison = task.get_garrison_troops(order.from_city_id)
                        available = garrison.get(order.army_id, 0)
                        if available < order.amount:
                            wname = get_transfer_weapon_name(order.army_id)
                            self.append_log(
                                "logistics",
                                f"⏹️ Thành {order.from_city_id} thiếu {wname} (ID {order.army_id}) "
                                f"({available:,}/{order.amount:,}) — dừng vòng lặp Chuyển quân giới.",
                            )
                            stopped_reason = "Đã dừng: thiếu quân giới"
                            return
                        if not task.transfer_army(order):
                            stopped_reason = "Đã dừng: chuyển thất bại"
                            return
                    if self._transfer_stop.wait(interval):
                        break
            except CaptchaRequired:
                self._handle_captcha("Chuyển quân giới tạm dừng do Captcha.")
                stopped_reason = "Tạm dừng (Captcha)"
            except Exception as exc:
                self.append_log("logistics", f"❌ Lỗi vòng lặp Chuyển quân giới: {exc}")
                stopped_reason = f"Lỗi: {exc}"
            finally:
                self._transfer_status = stopped_reason or "Đã dừng"
                self._transfer_running = False
                self._emit("aux_updated", self.get_aux_status())
                self._emit("status_changed", self.get_status_snapshot())

        self._transfer_thread = threading.Thread(target=_loop, daemon=True)
        self._transfer_thread.start()
        self._emit("aux_updated", self.get_aux_status())
        self._emit("status_changed", self.get_status_snapshot())

    def stop_transfer_loop(self) -> None:
        self._transfer_running = False
        self._transfer_stop.set()
        self._army_xfer_running = False
        self._army_xfer_stop.set()
        self._transfer_status = "Đã dừng"
        self._emit("aux_updated", self.get_aux_status())
        self._emit("status_changed", self.get_status_snapshot())

    def resource_transfer_loop_orders(self) -> list[ResourceTransferOrder]:
        return [
            ResourceTransferOrder.from_dict(o)
            for o in self.profile.logistics.resource_transfer_orders
        ]

    def resolve_market_destination(self, from_city_id: int, dest_x: int, dest_y: int) -> dict:
        task = LogisticsTask(
            self.gateway,
            auto_comfort=False,
            auto_daily_reward=False,
            notify=lambda m: self.append_log("logistics", m),
            market_cache=self._market_cache,
        )
        resolved = task.resolve_market_destination(
            int(from_city_id),
            dest_x=int(dest_x),
            dest_y=int(dest_y),
        )
        return resolved.to_dict()

    def transfer_resources_once(self, order_data: dict) -> None:
        """Gửi 1 chuyến Chuyển Tài Nguyên bằng Chợ (bỏ qua ngưỡng giữ nguồn / trần kho đích)."""
        order = ResourceTransferOrder.from_dict(order_data)
        if order.from_city_id <= 0:
            raise ValueError("Chuyển Tài Nguyên bằng Chợ chỉ hỗ trợ xuất phát từ Thành.")
        if order.dest_type == "base":
            if not order.to_base_id:
                raise ValueError("Vui lòng chọn Căn Cứ đích.")
            if order.to_base_id == order.from_city_id:
                raise ValueError("Thành xuất phát và đích đến không được trùng nhau.")
        else:
            if order.dest_x is None or order.dest_y is None:
                raise ValueError("Vui lòng nhập đủ tọa độ đích (X, Y).")
        if order.total_amount() <= 0:
            raise ValueError("Số lượng tài nguyên phải lớn hơn 0 (Doanh trại không nhận Vàng).")

        def _work():
            task = LogisticsTask(
                self.gateway,
                auto_comfort=False,
                auto_daily_reward=False,
                notify=lambda m: self.append_log("logistics", m),
                market_cache=self._market_cache,
            )
            try:
                task.transfer_resources(order, enforce_caps=False)
            except CaptchaRequired:
                self._handle_captcha("Chuyển Tài Nguyên tạm dừng do Captcha (mã 110).")
            except Exception as exc:
                self.append_log("logistics", f"❌ Lỗi Chuyển Tài Nguyên: {exc}")

        threading.Thread(target=_work, daemon=True).start()

    def start_resource_transfer_loop(self) -> None:
        """Chạy lặp bảng Chuyển Tài Nguyên bằng Chợ; chờ Thương Đội/tài nguyên thay vì dừng."""
        if self._res_transfer_running:
            return
        orders = self.resource_transfer_loop_orders()
        if not orders:
            raise ValueError("Chưa có lệnh Chuyển Tài Nguyên nào trong bảng.")
        interval = max(3.0, _safe_float(self.profile.logistics.resource_transfer_interval, 60.0))
        self._res_transfer_running = True
        self._res_transfer_stop.clear()
        self._res_transfer_status = f"Đang chạy lặp mỗi {int(interval)}s"

        def _loop():
            task = LogisticsTask(
                self.gateway,
                auto_comfort=False,
                auto_daily_reward=False,
                notify=lambda m: self.append_log("logistics", m),
                market_cache=self._market_cache,
            )
            stopped_reason: Optional[str] = None
            try:
                while not self._res_transfer_stop.is_set():
                    lg = self.profile.logistics
                    cur_orders = self.resource_transfer_loop_orders()
                    if not cur_orders:
                        self.append_log("logistics", "⏹️ Không còn lệnh Chuyển Tài Nguyên — dừng vòng lặp.")
                        stopped_reason = "Đã dừng: không có lệnh"
                        return
                    keep_pct = int(lg.resource_transfer_keep_source_pct)
                    max_dest_pct = int(lg.resource_transfer_max_dest_pct)
                    sent_count = 0
                    for idx, order in enumerate(cur_orders):
                        if self._res_transfer_stop.is_set():
                            break
                        prev_bid = order.to_base_id
                        prev_lbl = order.dest_label
                        res = task.transfer_resources(
                            order,
                            enforce_caps=True,
                            keep_source_pct=keep_pct,
                            max_dest_pct=max_dest_pct,
                        )
                        if (
                            order.dest_type == "coord"
                            and (order.to_base_id != prev_bid or order.dest_label != prev_lbl)
                            and idx < len(lg.resource_transfer_orders)
                        ):
                            lg.resource_transfer_orders[idx]["to_base_id"] = order.to_base_id
                            lg.resource_transfer_orders[idx]["dest_label"] = order.dest_label
                        if res.ok:
                            sent_count += 1
                    ts = time.strftime("%H:%M:%S")
                    if sent_count > 0:
                        self._res_transfer_status = f"Đã gửi {sent_count} chuyến ({ts})"
                    else:
                        self._res_transfer_status = f"Đang chờ Thương Đội/tài nguyên ({ts})"
                    self._emit("aux_updated", self.get_aux_status())
                    wait_sec = max(3.0, _safe_float(lg.resource_transfer_interval, 60.0))
                    if self._res_transfer_stop.wait(wait_sec):
                        break
            except CaptchaRequired:
                self._handle_captcha("Chuyển Tài Nguyên tạm dừng do Captcha.")
                stopped_reason = "Tạm dừng (Captcha)"
            except Exception as exc:
                self.append_log("logistics", f"❌ Lỗi vòng lặp Chuyển Tài Nguyên: {exc}")
                stopped_reason = f"Lỗi: {exc}"
            finally:
                self._res_transfer_status = stopped_reason or "Đã dừng"
                self._res_transfer_running = False
                self._emit("aux_updated", self.get_aux_status())
                self._emit("status_changed", self.get_status_snapshot())

        self._res_transfer_thread = threading.Thread(target=_loop, daemon=True)
        self._res_transfer_thread.start()
        self._emit("aux_updated", self.get_aux_status())
        self._emit("status_changed", self.get_status_snapshot())

    def stop_resource_transfer_loop(self) -> None:
        self._res_transfer_running = False
        self._res_transfer_stop.set()
        self._res_transfer_status = "Đã dừng"
        self._emit("aux_updated", self.get_aux_status())
        self._emit("status_changed", self.get_status_snapshot())

    def start_army_transfer(
        self,
        from_city_id: Optional[int] = None,
        to_city_id: Optional[int] = None,
        weapon_id: Optional[int] = None,
        general_ids: Optional[list[int]] = None,
        *,
        loop: Optional[bool] = None,
    ) -> None:
        """Chạy Chuyển quân giới bằng Quân đội (điều phái Võ tướng qua lại giữa 2 Thành)."""
        if self._army_xfer_running:
            raise RuntimeError("Tiến trình Chuyển quân giới bằng Quân đội đang chạy.")
        lg = self.profile.logistics
        src_cid = int(lg.army_transfer_from_city_id if from_city_id is None else from_city_id)
        dst_cid = int(lg.army_transfer_to_city_id if to_city_id is None else to_city_id)
        wid = int(lg.army_transfer_weapon_id if weapon_id is None else weapon_id)
        raw_gids = lg.army_transfer_general_ids if general_ids is None else general_ids
        run_loop = bool(lg.army_transfer_loop if loop is None else loop)

        if src_cid <= 0 or dst_cid <= 0:
            raise ValueError("Chuyển quân giới bằng Quân đội chỉ hỗ trợ giữa các Thành.")
        if src_cid == dst_cid:
            raise ValueError("Thành chứa Quân giới và Thành nhận phải khác nhau.")
        clean_gids = [int(g) for g in raw_gids if int(g) > 0]
        if not clean_gids:
            raise ValueError("Vui lòng chọn ít nhất 1 Võ tướng.")
        if wid <= 0:
            raise ValueError("Vui lòng chọn Quân giới hợp lệ.")

        self._ensure_roster_loaded()
        self._army_xfer_running = True
        self._army_xfer_stop.clear()
        wname = get_transfer_weapon_name(wid)
        self._army_xfer_status = f"Đang chạy ({wname}, {len(clean_gids)} tướng)"

        def _set_status(msg: str) -> None:
            self._army_xfer_status = msg
            self._emit("aux_updated", self.get_aux_status())

        def _worker():
            task = ArmyWeaponTransferTask(self.gateway, notify=lambda m: self.append_log("logistics", m))
            final_status = "Đã dừng"
            try:
                res = task.run(
                    from_city_id=src_cid,
                    to_city_id=dst_cid,
                    weapon_id=wid,
                    general_ids=clean_gids,
                    roster=self.roster,
                    loop=run_loop,
                    stop_event=self._army_xfer_stop,
                    status_cb=_set_status,
                )
                if res.startswith("stopped_out_of_stock"):
                    final_status = "Đã dừng: hết quân giới nguồn"
                elif res.startswith("stopped_no_carriers"):
                    final_status = "Đã dừng: không có tướng hợp lệ"
                elif res.startswith("stopped_dispatch_failed"):
                    final_status = "Đã dừng: lỗi điều phái tướng"
                elif res.startswith("completed"):
                    final_status = "Hoàn tất"
            except CaptchaRequired:
                self._handle_captcha("Chuyển quân giới bằng Quân đội tạm dừng do Captcha.")
                final_status = "Tạm dừng (Captcha)"
            except Exception as exc:
                self.append_log("logistics", f"❌ Lỗi Chuyển quân giới bằng Quân đội: {exc}")
                final_status = f"Lỗi: {exc}"
            finally:
                self._army_xfer_running = False
                self._army_xfer_status = final_status
                self._emit("aux_updated", self.get_aux_status())
                self._emit("status_changed", self.get_status_snapshot())

        self._army_xfer_thread = threading.Thread(target=_worker, daemon=True)
        self._army_xfer_thread.start()
        self._emit("aux_updated", self.get_aux_status())
        self._emit("status_changed", self.get_status_snapshot())

    def stop_army_transfer(self) -> None:
        self._army_xfer_running = False
        self._army_xfer_stop.set()
        self._army_xfer_status = "Đã dừng"
        self._emit("aux_updated", self.get_aux_status())
        self._emit("status_changed", self.get_status_snapshot())

    # -------------------------------------------------------------------------
    # DI TRẠI ĐỘC LẬP
    # -------------------------------------------------------------------------
    def start_ditrai(self, camp_id: int, dest_x: int, dest_y: int) -> None:
        if self._ditrai_running:
            raise RuntimeError("Tiến trình Di Trại đang chạy.")
        camp = self.roster.base_by_id(camp_id)
        if not camp:
            raise ValueError("Không tìm thấy Doanh trại đã chọn.")

        self._ditrai_running = True
        self._ditrai_stop.clear()
        self._ditrai_status = f"🚀 Đang di chuyển tới ({dest_x}, {dest_y})..."
        self.append_log("building", f"🚀 Bắt đầu Di Trại {camp.name} từ ({camp.pos_x}, {camp.pos_y}) tới ({dest_x}, {dest_y})")
        self._emit("aux_updated", self.get_aux_status())

        def on_step(new_x: int, new_y: int, frozen: int):
            self.roster.update_camp_position(camp.id, new_x, new_y)
            self._emit("roster_updated", serialize_roster(self.roster))
            for rem in range(frozen, 0, -1):
                if self._ditrai_stop.is_set():
                    break
                self._ditrai_status = f"⏳ Đóng băng: {rem}s..."
                self._emit("aux_updated", self.get_aux_status())
                time.sleep(1)
            if not self._ditrai_stop.is_set():
                self._ditrai_status = "🏃 Đang di chuyển bước tiếp theo..."
                self._emit("aux_updated", self.get_aux_status())

        def _worker():
            ctx = TaskContext(self.gateway, None, TargetLocks(), notify=lambda m: self.append_log("building", m))
            task = DiTrai(
                ctx=ctx,
                camp_id=camp.id,
                origin=(camp.pos_x, camp.pos_y),
                destination=(dest_x, dest_y),
                max_step=2,
                sleep_fn=time.sleep,
                on_step=on_step,
                stop_event=self._ditrai_stop,
            )
            try:
                res = task.advance_to_destination()
                if res == "arrived":
                    self._ditrai_status = f"🎯 Đã đến đích ({dest_x}, {dest_y})!"
                    self.append_log("building", f"🎯 Di Trại {camp.name} đã đến đích ({dest_x}, {dest_y})!")
                elif res == "stopped":
                    self._ditrai_status = f"⏹️ Đã dừng tại ({task.origin[0]}, {task.origin[1]})"
                else:
                    self._ditrai_status = f"❌ Dừng: {res}"
            except CaptchaRequired:
                self._ditrai_status = "⚠️ Cần giải Captcha"
                self._handle_captcha("Di Trại gặp Captcha (mã 110).")
            except Exception as exc:
                self._ditrai_status = f"❌ Lỗi: {exc}"
                self.append_log("building", f"❌ Lỗi Di Trại: {exc}")
            finally:
                self._ditrai_running = False
                self._emit("aux_updated", self.get_aux_status())
                self._emit("status_changed", self.get_status_snapshot())

        self._ditrai_thread = threading.Thread(target=_worker, daemon=True)
        self._ditrai_thread.start()

    def stop_ditrai(self) -> None:
        self._ditrai_stop.set()
        self._ditrai_status = "⏹️ Đang dừng Di Trại..."
        self._emit("aux_updated", self.get_aux_status())

    # -------------------------------------------------------------------------
    # CHIẾN TRƯỜNG & MƯU LƯỢC
    # -------------------------------------------------------------------------
    def _build_combat_config(self, attack_action_mode: Optional[str] = None) -> CombatConfig:
        cb = self.profile.combat
        mode_code = attack_action_mode if attack_action_mode is not None else cb.attack_action_mode
        action_mode, fixed_id = resolve_combat_action_mode(mode_code)
        s_id = int(cb.stratagem_id) if int(cb.stratagem_id) in STRATAGEMS else 0

        return CombatConfig(
            auto_counter_formation=cb.auto_counter_formation,
            formation_window_seconds=int(cb.formation_window_seconds),
            attack_action_mode=action_mode,
            fixed_action_id=fixed_id,
            skip_confused_enemy=cb.skip_confused_enemy,
            leave_boss_last=cb.leave_boss_last,
            auto_cleanse_confusion=cb.auto_cleanse_confusion,
            emergency_retreat_threshold=int(cb.emergency_retreat_threshold),
            offensive_stratagem_id=s_id,
            auto_capture_boss=cb.auto_capture_boss,
            capture_boss_max_morale=int(cb.capture_boss_max_morale),
            notification_config=self._notification_config(),
            server_id=self.server_id,
            on_web_event=lambda ev: self._emit("notification", ev),
        )

    def _on_battle_state(self, state: BattleState) -> None:
        self._battle_state = serialize_battle_state(state)
        self._emit("battle_updated", {"battle_id": self._battle_id, "state": self._battle_state})

    def load_battle(self, battle_id: int) -> dict:
        self._battle_id = int(battle_id)
        ctrl = BattleController(self.gateway)
        state = ctrl.get_battle_info(self._battle_id)
        if not state or state.ret != 0:
            ret = state.ret if state else "None"
            self.append_log("battle", f"❌ Không tải được chiến trường ID {battle_id} (ret={ret})")
            raise RuntimeError(f"Không tải được chiến trường (ret={ret})")
        self._on_battle_state(state)
        self.append_log("battle", f"✅ Đã tải '{state.site}' (ID: {battle_id}, Hiệp: {state.bout}, Còn: {state.bout_left}s)")
        return self._battle_state or {}

    def start_battle_tracker(self, battle_id: int) -> None:
        if self._battle_running:
            return
        self._battle_id = int(battle_id)
        self._battle_running = True
        self._battle_stop.clear()
        cfg = self._build_combat_config()
        self.append_log("battle", f"🚀 Bắt đầu theo dõi & tác chiến chiến trường ID {battle_id}...")

        def _worker():
            ctrl = BattleController(self.gateway, config=cfg)
            try:
                ctrl.track_battle(
                    battle_id=self._battle_id,
                    on_log=lambda m: self.append_log("battle", m),
                    on_boss_alert=lambda m: self.append_log("battle", m),
                    on_state=self._on_battle_state,
                    stop_event=self._battle_stop,
                    config=cfg,
                )
                self.append_log("battle", "🏁 Đã hoàn tất phiên theo dõi chiến trường.")
            except Exception as exc:
                self.append_log("battle", f"❌ Lỗi tác chiến: {exc}")
            finally:
                self._battle_running = False
                self._emit("aux_updated", self.get_aux_status())
                self._emit("status_changed", self.get_status_snapshot())

        self._battle_thread = threading.Thread(target=_worker, daemon=True)
        self._battle_thread.start()
        self._emit("aux_updated", self.get_aux_status())

    def stop_battle_tracker(self) -> None:
        self._battle_stop.set()
        self._battle_running = False
        self.append_log("battle", "⏹️ Đã dừng theo dõi chiến trường.")
        self._emit("aux_updated", self.get_aux_status())

    def battle_change_formation(self, battle_id: int, position: int, formation_id: int) -> bool:
        ctrl = BattleController(self.gateway)
        st = ctrl.get_battle_info(battle_id)
        if not st:
            return False
        troop = next((t for t in st.our_troops if t.position == position), None)
        if not troop:
            return False
        ok = ctrl._change_formation_preserving_plan(troop, formation_id, battle_id=battle_id)
        if ok:
            self.append_log("battle", f"🔄 Đổi [{troop.general_name}] sang {FORMATION_NAMES.get(formation_id, formation_id)}")
            try:
                self.load_battle(battle_id)
            except Exception:
                pass
        return bool(ok)

    def battle_cast_stratagem(self, battle_id: int, position: int, stratagem_id: int) -> bool:
        ctrl = BattleController(self.gateway)
        ok = ctrl.cast_stratagem(battle_id, position, stratagem_id)
        sname = STRATAGEMS.get(stratagem_id, f"Mưu kế {stratagem_id}")
        if ok:
            self.append_log("battle", f"✨ Thi triển [{sname}] lên ô {position}")
            try:
                self.load_battle(battle_id)
            except Exception:
                pass
        return bool(ok)

    def battle_defend_all(self, battle_id: int) -> None:
        ctrl = BattleController(self.gateway)
        uid = self.gateway.get_user_id()
        st = ctrl.get_battle_info(battle_id)
        if not st:
            return
        my_troops = st.controllable_troops(uid)
        for our in my_troops:
            dest = our.target_id if our.target_id != 0 else (st.enemy_troops[0].position if st.enemy_troops else 0)
            ctrl.change_target_attack(battle_id, our.position, dest, action=3)
        self.append_log("battle", f"🛡️ Đã chuyển {len(my_troops)} đạo quân ta sang thế Phòng ngự (action 3)")
        try:
            self.load_battle(battle_id)
        except Exception:
            pass

    # -------------------------------------------------------------------------
    # THỦ QUẬN THÀNH & THỦ HUYỆN THÀNH LIÊN MINH (ADR-0062 — Member-only)
    # -------------------------------------------------------------------------
    def _persist_runtime_state(self) -> None:
        if self._workspace is not None:
            try:
                self._workspace._save_runtime_state()
            except Exception:
                pass

    def _pve_tasks_overlapping_shire(self, cfg: ShireDefenseConfig) -> list[str]:
        """Xác định các tác vụ PvE đang chạy cần tạm dừng cho Thủ Quận Thành."""
        running = [t for t in ("binhman", "thaophat", "goiman") if self.engine.is_running(t)]
        if not running:
            return []
        if cfg.pause_all_pve_on_shire_defense:
            return running

        target_gens = {int(g) for g in cfg.general_ids if int(g) > 0}
        target_bases = {int(b) for b in cfg.selected_base_ids if int(b) != 0}
        if not target_gens and not target_bases:
            return running

        matched: list[str] = []
        for tname in running:
            if tname == "thaophat":
                tp = self.profile.thao_phat
                tp_gens = {int(g) for g in (tp.generals or [])}
                tp_cid = int(tp.city_id or 0)
                if (target_gens and (target_gens & tp_gens)) or (target_bases and tp_cid in target_bases):
                    matched.append(tname)
            elif tname == "goiman":
                gm = self.profile.goi_man
                gm_gens = {int(g) for g in (gm.generals or [])}
                gm_cid = int(gm.city_id or 0)
                if (target_gens and (target_gens & gm_gens)) or (target_bases and gm_cid in target_bases):
                    matched.append(tname)
            elif tname == "binhman":
                bm = self.profile.binh_man
                bm_hit = False
                for bid_str, bcfg in (bm.bases or {}).items():
                    if not getattr(bcfg, "enabled", False):
                        continue
                    try:
                        bid = int(bid_str)
                    except (ValueError, TypeError):
                        continue
                    b_gens = {int(g) for g in (getattr(bcfg, "generals", None) or [])}
                    if (target_gens and (target_gens & b_gens)) or (target_bases and bid in target_bases):
                        bm_hit = True
                        break
                if bm_hit:
                    matched.append(tname)
        return matched

    def suspend_pve_for_shire(
        self,
        event_key: str,
        cfg: Optional[ShireDefenseConfig] = None,
    ) -> list[str]:
        """Tạm dừng Bình Man / Thảo Phạt / Gọi Man trước giờ Thủ Quận Thành (không sửa Profile)."""
        eff_cfg = cfg or self.profile.alliance_defense.shire
        with self._lock:
            existing = self._shire_suspended_pve
            if existing and existing.get("event_key") == event_key:
                return []
            to_stop = self._pve_tasks_overlapping_shire(eff_cfg)
            if not to_stop:
                return []
            merged_tasks = list(to_stop)
            if existing:
                for prev in existing.get("tasks", []):
                    if prev not in merged_tasks:
                        merged_tasks.append(prev)
            self._shire_suspended_pve = {
                "tasks": merged_tasks,
                "event_key": str(event_key),
                "suspended_at": time.time(),
            }
        for tname in to_stop:
            try:
                self.engine.stop(tname)
            except Exception:
                pass
        self._persist_runtime_state()
        self.append_log(
            "alliance_defense",
            f"⏸️ Đã tạm dừng {', '.join(to_stop)} để giữ tướng Thủ Quận Thành ({event_key}). "
            "Sẽ tự động khôi phục khi sự kiện kết thúc.",
        )
        self._emit("status_changed", self.get_status_snapshot())
        return to_stop

    def restore_pve_after_shire(self) -> list[str]:
        """Khôi phục lại đúng các tác vụ PvE đã tạm dừng sau khi sự kiện Quận thành kết thúc."""
        with self._lock:
            snap = self._shire_suspended_pve
            if not snap:
                return []
            tasks = [t for t in snap.get("tasks", []) if t in ("binhman", "thaophat", "goiman")]
            self._shire_suspended_pve = None
        self._persist_runtime_state()
        if not tasks:
            return []
        resumed = self.resume_tasks(tasks)
        self.append_log(
            "alliance_defense",
            f"▶️ Sự kiện Thủ Quận Thành đã kết thúc — đã khôi phục tác vụ PvE: {', '.join(resumed) or 'không có'}.",
        )
        self._emit("status_changed", self.get_status_snapshot())
        return resumed

    def _on_manual_pve_toggle(self, task_name: str) -> None:
        """Tôn trọng thao tác bật/dừng thủ công giữa kỳ Thủ Quận Thành."""
        changed = False
        with self._lock:
            snap = self._shire_suspended_pve
            if snap and task_name in snap.get("tasks", []):
                remaining = [t for t in snap.get("tasks", []) if t != task_name]
                if remaining:
                    self._shire_suspended_pve = {**snap, "tasks": remaining}
                else:
                    self._shire_suspended_pve = None
                changed = True
        if changed:
            self._persist_runtime_state()

    def _get_alliance_base_ids(self) -> list[int]:
        return [int(b.id) for b in (self.roster.bases or []) if int(b.id) != 0]

    def _get_county_coords(self, nid: int) -> tuple[int, int, int, str]:
        for c in self._county_cities:
            if c.nid == nid:
                return c.mid, c.x, c.y, (c.name if c.name and c.name != "Huyện thành" else f"Huyện ({c.x},{c.y})")
        return 0, 0, 0, f"Huyện #{nid}"

    def _get_county_eligible_generals(self, base_id: int, cfg: Any) -> list[int]:
        gens = fetch_shire_eligible_generals(self.gateway, base_id)
        if not gens:
            return []
        min_req = max(10000, int(getattr(cfg, "min_troops", 10000)))
        min_mor = int(getattr(cfg, "min_morale", 80))
        eligible = [
            g for g in gens if g.total_troops >= min_req and g.morale >= min_mor
        ]
        eligible.sort(key=lambda g: (g.total_troops, g.morale), reverse=True)
        return [g.hero_id for g in eligible[:3]]

    def _provision_for_shire_defense(self, cfg: ShireDefenseConfig) -> None:
        """Luyện sĩ khí trước khi báo danh Thủ Quận Thành (chỉ dùng MoraleTrainer, non-destructive)."""
        base_ids = list(cfg.selected_base_ids) if cfg.selected_base_ids else self._get_alliance_base_ids()
        if not base_ids:
            return
        target_gens = {int(g) for g in (cfg.general_ids or []) if int(g) > 0}
        trainer = MoraleTrainer(self.gateway)
        for bid in base_ids:
            gens = fetch_shire_eligible_generals(self.gateway, int(bid)) or []
            low_ids = [
                g.hero_id
                for g in gens
                if g.can_enroll
                and g.total_troops >= cfg.min_troops
                and g.morale < cfg.min_morale
                and (not target_gens or g.hero_id in target_gens)
            ]
            if not low_ids:
                continue
            self.append_log(
                "alliance_defense",
                f"🔥 Tự luyện sĩ khí cho {len(low_ids)} tướng tại căn cứ #{bid} (mục tiêu ≥ {cfg.min_morale}).",
            )
            trainer.adjust_squad_morale(
                base_id=int(bid),
                general_ids=low_ids,
                target_morale=int(cfg.min_morale),
                on_notify=lambda m: self.append_log("alliance_defense", f"   {m}"),
            )

    def get_alliance_defense_snapshot(self) -> dict[str, Any]:
        with self._lock:
            shire_running = self._shire_defense_running
            shire_status = self._shire_defense_status
            shire_state = self._shire_state.to_dict() if self._shire_state else None
            shire_enrolled = {
                str(sid): [t.to_dict() for t in items] for sid, items in self._shire_enrolled.items()
            }
            shire_occupied_counts = dict(self._shire_occupied_counts)
            suspended_pve = dict(self._shire_suspended_pve) if self._shire_suspended_pve else None
            county_running = self._county_defense_running
            county_status = self._county_defense_status
            county_cities = [c.to_dict() for c in self._county_cities]
            county_alarms = {str(nid): al.to_dict() for nid, al in self._county_alarms.items()}
            county_defends = {str(nid): dict(df) for nid, df in self._county_defends.items()}
        return {
            "shire_running": shire_running,
            "shire_status": shire_status,
            "shire_state": shire_state,
            "shire_enrolled": shire_enrolled,
            "shire_occupied_counts": shire_occupied_counts,
            "suspended_pve": suspended_pve,
            "county_running": county_running,
            "county_status": county_status,
            "county_window": compute_county_window_status(time.time()),
            "county_cities": county_cities,
            "county_alarms": county_alarms,
            "county_defends": county_defends,
        }

    def load_shire_status(self, force: bool = True) -> dict[str, Any]:
        state = fetch_shire_event(self.gateway, cache=self._alliance_city_cache, force=force)
        if state is None:
            raise RuntimeError("Không đọc được trạng thái sự kiện Quận thành (Common.ashx?id=144).")
        occ = fetch_occupied_shires(self.gateway)
        cfg = self.profile.alliance_defense.shire
        join_targets = state.joinable_shires(
            include_attack=cfg.join_attack_events,
            target_ids=cfg.target_shire_ids,
        )
        enrolled_map: dict[int, list[ShireTroopEntry]] = {}
        for sh in join_targets:
            troops = fetch_shire_enrolled_troops(self.gateway, sh.npccity_id)
            if troops is not None:
                enrolled_map[sh.npccity_id] = troops
        with self._lock:
            self._shire_state = state
            if occ is not None:
                self._shire_occupied_counts = occ
            self._shire_enrolled = enrolled_map
        snap = self.get_alliance_defense_snapshot()
        self._emit("alliance_defense_updated", snap)
        return snap

    def enroll_shire_now(
        self,
        npccity_id: int,
        hero_ids: Optional[list[int]] = None,
    ) -> dict[str, Any]:
        cid = int(npccity_id)
        cfg = self.profile.alliance_defense.shire
        ids = [int(h) for h in (hero_ids if hero_ids is not None else cfg.general_ids) if int(h) > 0]
        if not ids:
            raise ValueError("Vui lòng chọn ít nhất 1 võ tướng để báo danh Quận thành.")
        results = []
        for idx, hid in enumerate(ids[:5]):
            if idx > 0:
                time.sleep(0.25)
            ok, ret, err = enroll_shire_general(self.gateway, cid, hid)
            results.append({"hero_id": hid, "ok": ok, "ret": ret, "error": err})
            if ok:
                self.append_log("alliance_defense", f"✅ Đã báo danh tướng #{hid} vào Quận thành #{cid}.")
            else:
                self.append_log("alliance_defense", f"⚠️ Báo danh tướng #{hid} vào Quận #{cid} lỗi: {err}")
                if ret in (218, 219, 251, 253):
                    break
        snap = self.load_shire_status(force=True)
        return {"results": results, "snapshot": snap}

    def start_shire_defense(self) -> None:
        with self._lock:
            if self._shire_defense_running:
                return
            stop_evt = threading.Event()
            self._shire_defense_stop = stop_evt
            self._shire_defense_running = True
            self._shire_defense_status = "Đang khởi động..."

        def _on_state(st: ShireEventState, enrolled: dict[int, list[ShireTroopEntry]]) -> None:
            with self._lock:
                self._shire_state = st
                self._shire_enrolled = enrolled
            self._emit("alliance_defense_updated", self.get_alliance_defense_snapshot())

        def _on_status(txt: str) -> None:
            with self._lock:
                self._shire_defense_status = txt

        task = ShireDefenseTask(
            gateway=self.gateway,
            account_key=self.account_key,
            get_config=lambda: self.profile.alliance_defense.shire,
            get_notification_config=self._notification_config,
            get_combat_config=self._build_combat_config,
            get_base_ids=self._get_alliance_base_ids,
            suspend_pve_cb=self.suspend_pve_for_shire,
            restore_pve_cb=self.restore_pve_after_shire,
            provision_cb=self._provision_for_shire_defense,
            cache=self._alliance_city_cache,
            log_cb=lambda m: self.append_log("alliance_defense", m),
            web_event_cb=lambda ev: self._emit("notification", ev),
            on_state_cb=_on_state,
            on_status_cb=_on_status,
            on_captcha_cb=lambda msg: self._handle_captcha(f"Thủ Quận Thành tạm dừng do Captcha: {msg}"),
        )

        def _runner() -> None:
            try:
                task.run_loop(stop_evt)
            finally:
                with self._lock:
                    if self._shire_defense_stop is stop_evt:
                        self._shire_defense_running = False
                self._emit("status_changed", self.get_status_snapshot())
                self._emit("alliance_defense_updated", self.get_alliance_defense_snapshot())

        self._shire_defense_thread = threading.Thread(target=_runner, name=f"ShireDef-{self.account_key}", daemon=True)
        self._shire_defense_thread.start()
        self._emit("status_changed", self.get_status_snapshot())

    def stop_shire_defense(self) -> None:
        with self._lock:
            self._shire_defense_stop.set()
            self._shire_defense_running = False
            self._shire_defense_status = "Đã dừng"
        self._emit("status_changed", self.get_status_snapshot())

    def load_county_cities(self, force: bool = False) -> list[dict[str, Any]]:
        with self._lock:
            ally_id = self._shire_state.ally_id if self._shire_state else 0
        items = fetch_alliance_county_cities(
            self.gateway,
            cache=self._alliance_city_cache,
            ally_id=ally_id,
            force=force,
        )
        if items is None:
            raise RuntimeError("Không tải được danh sách Huyện thành (/Interfaces/Alliance_npc_cities.aspx).")
        with self._lock:
            self._county_cities = items
        self._emit("alliance_defense_updated", self.get_alliance_defense_snapshot())
        return [c.to_dict() for c in items]

    def check_county_watchlist_now(self) -> dict[str, Any]:
        cfg = self.profile.alliance_defense.county
        for nid in cfg.watchlist_nids:
            alarm = fetch_county_alarm(self.gateway, nid, cache=self._alliance_city_cache, force=True)
            df = fetch_county_defend_info(self.gateway, nid)
            with self._lock:
                if alarm is not None:
                    self._county_alarms[nid] = alarm
                if df is not None:
                    self._county_defends[nid] = df
        snap = self.get_alliance_defense_snapshot()
        self._emit("alliance_defense_updated", snap)
        return snap

    def resolve_county_nid(self, mid: int) -> int:
        nid = resolve_county_mid_to_nid(self.gateway, int(mid), cache=self._alliance_city_cache)
        if nid > 0:
            with self._lock:
                for c in self._county_cities:
                    if c.mid == int(mid):
                        c.nid = nid
                        break
            self._emit("alliance_defense_updated", self.get_alliance_defense_snapshot())
        return nid

    def preview_county_reinforce(
        self,
        nid: int,
        origin_base_id: int,
        general_ids: list[int],
    ) -> dict[str, Any]:
        mid, x, y, name = self._get_county_coords(int(nid))
        if not (x or y):
            raise ValueError(f"Chưa có tọa độ cho Huyện thành nid={nid}. Hãy tải danh sách và giải ID trước.")
        pv, ret, err = preview_reinforce(self.gateway, int(origin_base_id), x, y, general_ids)
        if pv is None:
            raise RuntimeError(err or f"Không xem trước được chi viện (ret={ret}).")
        return {"mid": mid, "name": name, "preview": pv.to_dict()}

    def reinforce_county_now(
        self,
        nid: int,
        origin_base_id: int,
        general_ids: list[int],
    ) -> dict[str, Any]:
        mid, x, y, name = self._get_county_coords(int(nid))
        if mid <= 0:
            raise ValueError(f"Chưa có tọa độ/mid cho Huyện thành nid={nid}.")
        clean_ids = [int(g) for g in general_ids if int(g) > 0]
        if not clean_ids:
            raise ValueError("Chưa chọn võ tướng chi viện.")
        cfg = self.profile.alliance_defense.county
        min_req = max(MIN_REINFORCE_TROOPS, int(cfg.min_troops))
        validated_ids: list[int] = []
        last_pv = None
        total_fee = 0
        for i in range(0, len(clean_ids), 3):
            batch = clean_ids[i:i + 3]
            pv, ret, err = preview_reinforce(self.gateway, int(origin_base_id), x, y, batch)
            if pv is None:
                raise RuntimeError(err or f"Không xem trước được chi viện (ret={ret}).")
            last_pv = pv
            total_fee += int(pv.money_fee or 0)
            if cfg.max_money_fee > 0 and total_fee > cfg.max_money_fee:
                raise ValueError(
                    f"Chi phí chi viện ({total_fee:,}) vượt hạn mức tối đa ({cfg.max_money_fee:,})."
                )
            if pv.generals:
                batch_valid = [
                    g["hero_id"]
                    for g in pv.generals
                    if (g["infantry"] + g["cavalry"] + g["bowman"] + g["mangonel"]) >= min_req
                    and g["morale"] >= cfg.min_morale
                ]
                if not batch_valid:
                    raise ValueError(
                        f"Không có tướng đạt ngưỡng chi viện (≥ {min_req:,} binh, sĩ khí ≥ {cfg.min_morale})."
                    )
                validated_ids.extend(batch_valid)
            else:
                validated_ids.extend(batch)
        ok, dret, derr = dispatch_reinforce(self.gateway, int(origin_base_id), mid, validated_ids)
        if not ok:
            raise RuntimeError(derr or f"Gửi chi viện thất bại (ret={dret}).")
        self.append_log(
            "alliance_defense",
            f"🛡️ Đã gửi chi viện {len(validated_ids)} tướng tới {name} (#{nid}) "
            f"(hành quân {last_pv.duration_seconds}s, phí {total_fee:,}).",
        )
        return {"ok": True, "preview": last_pv.to_dict(), "dispatched_general_ids": validated_ids}

    def recall_county_generals_now(
        self,
        origin_base_id: int,
        general_ids: Optional[list[int]] = None,
    ) -> dict[str, Any]:
        origin_id = int(origin_base_id)
        stationed = fetch_stationed_out_troops(self.gateway, origin_id)
        if stationed is None:
            raise RuntimeError("Không đọc được danh sách tướng trú đóng ngoài thành (Common.ashx?id=42).")
        allow = {int(g) for g in (general_ids or []) if int(g) > 0}
        results = []
        for st in stationed:
            if allow and st.general_id not in allow:
                continue
            ok, ret, err = recall_general(self.gateway, st.general_id, origin_id)
            results.append({"general_id": st.general_id, "name": st.general_name, "ok": ok, "ret": ret, "error": err})
            if ok:
                self.append_log("alliance_defense", f"↩️ Đã triệu hồi [{st.general_name}] về căn cứ #{origin_id}.")
            else:
                self.append_log("alliance_defense", f"⚠️ Triệu hồi [{st.general_name}] lỗi: {err}")
        return {"results": results}

    def start_county_defense(self) -> None:
        with self._lock:
            if self._county_defense_running:
                return
            stop_evt = threading.Event()
            self._county_defense_stop = stop_evt
            self._county_defense_running = True
            self._county_defense_status = "Đang khởi động..."

        def _on_alarms(alarms: dict[int, CountyAlarmState]) -> None:
            with self._lock:
                self._county_alarms.update(alarms)
            self._emit("alliance_defense_updated", self.get_alliance_defense_snapshot())

        def _on_status(txt: str) -> None:
            with self._lock:
                self._county_defense_status = txt

        task = CountyDefenseTask(
            gateway=self.gateway,
            account_key=self.account_key,
            get_config=lambda: self.profile.alliance_defense.county,
            get_notification_config=self._notification_config,
            get_combat_config=self._build_combat_config,
            get_county_coords=self._get_county_coords,
            get_eligible_generals=self._get_county_eligible_generals,
            cache=self._alliance_city_cache,
            log_cb=lambda m: self.append_log("alliance_defense", m),
            web_event_cb=lambda ev: self._emit("notification", ev),
            on_alarms_cb=_on_alarms,
            on_status_cb=_on_status,
            on_captcha_cb=lambda msg: self._handle_captcha(f"Thủ Huyện Thành tạm dừng do Captcha: {msg}"),
        )

        def _runner() -> None:
            try:
                task.run_loop(stop_evt)
            finally:
                with self._lock:
                    if self._county_defense_stop is stop_evt:
                        self._county_defense_running = False
                self._emit("status_changed", self.get_status_snapshot())
                self._emit("alliance_defense_updated", self.get_alliance_defense_snapshot())

        self._county_defense_thread = threading.Thread(target=_runner, name=f"CountyDef-{self.account_key}", daemon=True)
        self._county_defense_thread.start()
        self._emit("status_changed", self.get_status_snapshot())

    def stop_county_defense(self) -> None:
        with self._lock:
            self._county_defense_stop.set()
            self._county_defense_running = False
            self._county_defense_status = "Đã dừng"
        self._emit("status_changed", self.get_status_snapshot())

    # -------------------------------------------------------------------------
    # THẢO PHẠT / BÌNH MAN / GỌI DÂN / NIÊN THÚ
    # -------------------------------------------------------------------------
    def start_thaophat(self) -> None:
        tp = self.profile.thao_phat
        cid = tp.city_id or self._default_city_id()
        if not cid:
            raise ValueError("Vui lòng chọn căn cứ Thảo Phạt.")
        if not tp.generals:
            raise ValueError("Vui lòng chọn ít nhất 1 võ tướng xuất kích Thảo Phạt.")
        task_id = int(tp.mission_id) if int(tp.mission_id) in THAOPHAT_MISSIONS else 0
        target_army = TargetArmy(
            infantry=max(0, _safe_int(tp.target_infantry, 5000)),
            cavalry=max(0, _safe_int(tp.target_cavalry, 0)),
            archers=max(0, _safe_int(tp.target_archers, 0)),
        )
        interval = max(3.0, _safe_float(tp.interval, 10.0))

        runner = ThaoPhatAutoRunner(
            gateway=self.gateway,
            city_id=cid,
            task_id=task_id,
            general_ids=list(tp.generals),
            target_army=target_army,
            min_morale=max(0, min(100, _safe_int(tp.min_morale, 95))),
            auto_recruit=tp.auto_recruit,
            auto_morale=tp.auto_morale,
            check_interval=interval,
            log_callback=lambda m: self.append_log("thaophat", m),
            status_callback=lambda st: self._on_tp_runner_status(st),
        )
        self._on_manual_pve_toggle("thaophat")
        self.engine.start("thaophat", runner, interval=interval, jitter=2.0)
        self._emit("status_changed", self.get_status_snapshot())

    def _on_tp_runner_status(self, st: str) -> None:
        if "Captcha" in str(st):
            self._handle_captcha(str(st))

    def stop_thaophat(self) -> None:
        self._on_manual_pve_toggle("thaophat")
        self.engine.stop("thaophat")
        self._emit("status_changed", self.get_status_snapshot())

    def adjust_thaophat_troops(self) -> None:
        tp = self.profile.thao_phat
        cid = tp.city_id or self._default_city_id()
        if not cid or not tp.generals:
            raise ValueError("Vui lòng chọn căn cứ và ít nhất 1 võ tướng Thảo Phạt.")
        target_army = TargetArmy(
            infantry=max(0, _safe_int(tp.target_infantry, 5000)),
            cavalry=max(0, _safe_int(tp.target_cavalry, 0)),
            archers=max(0, _safe_int(tp.target_archers, 0)),
        )

        def _worker():
            try:
                self.append_log("thaophat", "⚔️ Bắt đầu biên chế quân đội Thảo Phạt...")
                fresh = fetch_roster(
                    self.gateway,
                    only_base_ids=[cid],
                    include_civil=False,
                    include_cities=False,
                )
                if not getattr(fresh, "has_reliable_armies", lambda _b: True)(cid):
                    self.append_log(
                        "thaophat",
                        "⚠️ Không đọc được quân số từ máy chủ (/api/city/pagemytroopslist), bỏ qua biên chế để tránh vượt định mức.",
                    )
                    return
                comfort_attempted: set[int] = set()
                exhausted_cities: set[int] = set()
                if tp.auto_recruit:
                    needed = 0
                    for gid in tp.generals:
                        a = fresh.army_of(gid)
                        if a is None:
                            self.append_log(
                                "thaophat",
                                f"⚠️ Không có dữ liệu quân số tin cậy cho tướng #{gid}, bỏ qua biên chế.",
                            )
                            return
                        needed += max(0, target_army.infantry - a.infantry)
                        needed += max(0, target_army.cavalry - a.cavalry)
                        needed += max(0, target_army.archers - a.archers)
                    if needed > 0:
                        avail = self.tp_executor.check_recruits(cid)
                        if avail is None:
                            self.append_log(
                                "thaophat",
                                "⚠️ Không đọc được số tân binh từ máy chủ (/api/city/pagearmament), bỏ qua chiêu mộ/biên chế.",
                            )
                            return
                        if avail < needed:
                            self.tp_executor.buy_recruits(
                                cid,
                                needed - avail,
                                comfort_attempted=comfort_attempted,
                                on_log=lambda m: self.append_log("thaophat", m),
                            )
                for gid in tp.generals:
                    self.tp_executor.adjust_troops(
                        cid, gid, fresh.army_of(gid), target_army,
                        auto_recruit=tp.auto_recruit,
                        on_log=lambda m: self.append_log("thaophat", m),
                        comfort_attempted=comfort_attempted if tp.auto_recruit else None,
                        exhausted_cities=exhausted_cities if tp.auto_recruit else None,
                        apply_min_batch_guard=False,
                    )
                self.append_log("thaophat", "🏁 Hoàn tất biên chế quân Thảo Phạt!")
                self.reload_roster()
            except Exception as exc:
                self.append_log("thaophat", f"❌ Lỗi biên chế Thảo Phạt: {exc}")

        threading.Thread(target=_worker, daemon=True).start()

    def _lookup_workspace_gateway(self, server_id: int, username: str) -> Optional[GatewayClient]:
        usr_norm = (username or "").strip().lower()
        if not usr_norm or int(server_id) != int(self.server_id):
            return None
        if self.username and self.username.strip().lower() == usr_norm:
            return self.gateway
        ws = getattr(self, "_workspace", None)
        if ws is None:
            return None
        with ws._lock:
            for sess in ws.sessions.values():
                if (
                    int(getattr(sess, "server_id", 0)) == int(server_id)
                    and str(getattr(sess, "username", "")).strip().lower() == usr_norm
                ):
                    return sess.gateway
        return None

    def _resolve_goiman_caller_password(self, username: str) -> str:
        usr = (username or "").strip()
        if not usr:
            return ""
        key = canonical_account_key(usr, self.server_id)
        pwd = self._goiman_caller_passwords.get(key, "")
        if pwd:
            return pwd
        ws = getattr(self, "_workspace", None)
        if ws is not None:
            with ws._lock:
                for sess in ws.sessions.values():
                    if (
                        int(getattr(sess, "server_id", 0)) == int(self.server_id)
                        and str(getattr(sess, "username", "")).strip().lower() == usr.lower()
                    ):
                        sess_pwd = getattr(sess, "_password", "")
                        if sess_pwd:
                            return sess_pwd
            vault = getattr(ws, "vault", None)
            if vault and vault.is_unlocked():
                try:
                    return vault.get_password(key)
                except VaultError:
                    return ""
        return ""

    def get_goiman_caller_status(self, username: Optional[str] = None) -> dict:
        usr = (
            username
            if username is not None
            else (self.profile.goi_man.caller_username or "")
        ).strip()
        if not usr:
            return {
                "username": "",
                "reused_session": False,
                "has_ram_password": False,
                "has_vault_password": False,
                "ready": False,
            }
        key = canonical_account_key(usr, self.server_id)
        reused = self._lookup_workspace_gateway(self.server_id, usr) is not None
        has_ram = bool(self._goiman_caller_passwords.get(key))
        ws = getattr(self, "_workspace", None)
        vault = getattr(ws, "vault", None) if ws is not None else None
        has_vault = False
        if vault and vault.is_unlocked():
            try:
                has_vault = bool(vault.get_password(key))
            except VaultError:
                has_vault = False
        return {
            "username": usr,
            "reused_session": reused,
            "has_ram_password": has_ram,
            "has_vault_password": has_vault,
            "ready": bool(reused or has_ram or has_vault),
        }

    def set_goiman_caller_credentials(
        self,
        username: str,
        password: str = "",
        save_to_vault: Optional[bool] = None,
    ) -> dict:
        usr = (username or "").strip()
        if not usr:
            raise ValueError("Vui lòng nhập tên Tài Khoản Gọi Hộ.")
        key = canonical_account_key(usr, self.server_id)
        if password:
            self._goiman_caller_passwords[key] = password

        ws = getattr(self, "_workspace", None)
        vault = getattr(ws, "vault", None) if ws is not None else None
        if save_to_vault is True:
            if not vault or not vault.is_unlocked():
                raise VaultError("Két Mật Khẩu Mã Hóa chưa được mở khóa.")
            eff_pwd = password or self._resolve_goiman_caller_password(usr)
            if not eff_pwd:
                raise ValueError(f"Vui lòng nhập mật khẩu cho Tài Khoản Gọi Hộ '{usr}' để lưu vào Két.")
            managed_acc = ws.accounts.get(key) if ws is not None else None
            eff_resume = bool(managed_acc.get("auto_resume", True)) if isinstance(managed_acc, dict) else False
            vault.set_entry(key, eff_pwd, auto_resume=eff_resume)
        elif save_to_vault is False and vault and vault.is_unlocked():
            managed_acc = ws.accounts.get(key) if ws is not None else None
            if not managed_acc:
                vault.remove_entry(key)

        status = self.get_goiman_caller_status(usr)
        self._emit("aux_updated", self.get_aux_status())
        return status

    def get_goiman_map_index_status(self) -> dict:
        if self.server_id <= 0:
            return {
                "server_id": 0,
                "completed": False,
                "cursor": 0,
                "total_chunks": 0,
                "active_chunks": 0,
                "pooled_targets": 0,
                "updated_at": 0.0,
            }
        return get_world_map_index(self.server_id, data_dir=self.data_dir).status_dict()

    def reset_goiman_map_index(self) -> dict:
        if self.server_id <= 0:
            return self.get_goiman_map_index_status()
        info = reset_world_map_index(self.server_id, data_dir=self.data_dir)
        self.append_log(
            "goiman",
            f"🔄 Đã xóa Chỉ Mục Bản Đồ Máy Chủ S{self.server_id}. Lượt Gọi Man tới sẽ lập lại chỉ mục.",
        )
        self._emit("aux_updated", self.get_aux_status())
        return info

    def _on_goiman_caller_alert(self, alert_type: str, msg: str) -> None:
        self._emit(
            "notification",
            {
                "level": "error" if alert_type == "login_failed" else "warning",
                "title": "Tài Khoản Gọi Hộ Gọi Man",
                "message": msg,
            },
        )

    def _build_goiman_caller_provider(self) -> Optional[HelperCallerSession]:
        gm = self.profile.goi_man
        if not gm.caller_enabled:
            return None
        target_types = list(gm.target_types) if gm.target_types else [VONG_LINH]
        if any(int(t) == VONG_LINH for t in target_types):
            raise ValueError(
                "Chế độ Tài Khoản Gọi Hộ chỉ hỗ trợ Man Thường (Cấp 1–10), không hỗ trợ Vong Linh (301)."
            )
        usr = (gm.caller_username or "").strip()
        if not usr:
            raise ValueError("Đã bật Tài Khoản Gọi Hộ nhưng chưa nhập tên tài khoản.")
        existing_gw = self._lookup_workspace_gateway(self.server_id, usr)
        pwd = self._resolve_goiman_caller_password(usr)
        if existing_gw is None and not pwd:
            raise ValueError(
                f"Chưa có mật khẩu cho Tài Khoản Gọi Hộ '{usr}'. Vui lòng nhập mật khẩu hoặc lưu Két."
            )
        return HelperCallerSession(
            server_id=self.server_id,
            username=usr,
            password=pwd,
            proxy_raw=self.proxy_raw,
            proxy_user=self.proxy_user,
            proxy_pass=self.proxy_pass,
            proxy_pool=self.proxy_pool,
            session_lookup=self._lookup_workspace_gateway,
            notify=lambda m: self.append_log("goiman", m),
        )

    def test_goiman_caller_login(
        self,
        username: str,
        password: str = "",
        save_to_vault: Optional[bool] = None,
    ) -> dict:
        usr = (username or "").strip()
        if not usr:
            raise ValueError("Vui lòng nhập tên Tài Khoản Gọi Hộ.")
        if password or save_to_vault is not None:
            self.set_goiman_caller_credentials(usr, password=password, save_to_vault=save_to_vault)
        pwd = self._resolve_goiman_caller_password(usr)
        provider = HelperCallerSession(
            server_id=self.server_id,
            username=usr,
            password=pwd,
            proxy_raw=self.proxy_raw,
            proxy_user=self.proxy_user,
            proxy_pass=self.proxy_pass,
            proxy_pool=self.proxy_pool,
            session_lookup=self._lookup_workspace_gateway,
            notify=lambda m: self.append_log("goiman", m),
        )
        info = provider.test_connection()
        if info["reused_session"]:
            self.append_log("goiman", f"✅ Tài Khoản Gọi Hộ '{usr}' đang đăng nhập sẵn — sẵn sàng dùng lại phiên.")
        else:
            self.append_log("goiman", f"✅ Kiểm tra đăng nhập Tài Khoản Gọi Hộ '{usr}' thành công!")
        status = self.get_goiman_caller_status(usr)
        self._emit("aux_updated", self.get_aux_status())
        return {**info, "status": status}

    def _create_goiman_task(self) -> GoiMan:
        gm = self.profile.goi_man
        cid = gm.city_id or self._default_city_id()
        if not cid:
            raise ValueError("Vui lòng chọn thành trì Gọi Man.")
        if not gm.generals:
            raise ValueError("Vui lòng chọn ít nhất 1 võ tướng xuất kích Gọi Man.")
        city = self.roster.base_by_id(cid)
        target_types = list(gm.target_types) if gm.target_types else [301]
        first_t = target_types[0]
        mode = "vong_linh" if first_t == 301 else "man"
        caller_provider = self._build_goiman_caller_provider()
        scanner = Scanner(
            self.gateway, self.shared_target_locks, delay=0.0, sleep=lambda _s: None,
            map_cache_ttl=4.0, capitals_cache_ttl=300.0,
        )
        ctx = TaskContext(self.gateway, scanner, self.shared_target_locks, notify=lambda m: self.append_log("goiman", m))
        target_army = TargetArmy(
            infantry=max(0, _safe_int(gm.target_infantry, 0)),
            cavalry=max(0, _safe_int(gm.target_cavalry, 0)),
            archers=max(0, _safe_int(gm.target_archers, 0)),
        )
        scan_full_map = bool(getattr(gm, "scan_full_map", True))
        map_index = (
            get_world_map_index(self.server_id, data_dir=self.data_dir)
            if scan_full_map and self.server_id > 0
            else None
        )
        extra_origins = [
            (b.pos_x, b.pos_y)
            for b in (self.roster.bases if self.roster else [])
            if b.id != cid and (b.pos_x, b.pos_y) != (0, 0)
        ]
        return GoiMan(
            ctx=ctx,
            generals=list(gm.generals),
            origin=(city.pos_x, city.pos_y) if city else (0, 0),
            radius=max(1, _safe_int(gm.radius, 5)),
            mode=mode,
            target_type=first_t,
            target_types=target_types,
            city_id=cid,
            auto_recover=gm.auto_recruit,
            refill_amount=500,
            sleep_fn=time.sleep,
            combat_config=self._build_combat_config(gm.attack_action_mode),
            on_battle_found=lambda bid: setattr(self, "_battle_id", bid),
            on_battle_state=self._on_battle_state,
            target_army=target_army,
            auto_recruit=gm.auto_recruit,
            auto_morale=gm.auto_morale,
            min_morale=max(0, min(100, _safe_int(gm.min_morale, 95))),
            auto_swap_tactician=bool(getattr(gm, "auto_swap_tactician", False)),
            min_tactician_stamina=parse_stamina_threshold(getattr(gm, "min_tactician_stamina", "30")),
            caller_provider=caller_provider,
            caller_username=gm.caller_username,
            on_caller_alert=self._on_goiman_caller_alert,
            even_troops=bool(getattr(gm, "even_troops", False)),
            scan_full_map=scan_full_map,
            world_map_index=map_index,
            extra_origins=extra_origins,
            on_map_index_progress=lambda _st: self._emit("aux_updated", self.get_aux_status()),
            dest_rotator=self._goiman_dest_rotator,
        )

    def start_goiman(self) -> None:
        self._on_manual_pve_toggle("goiman")
        task = self._create_goiman_task()
        interval = max(3.0, _safe_float(self.profile.goi_man.interval, 10.0))
        self.engine.start("goiman", task, interval=interval, jitter=2.0)
        self._emit("status_changed", self.get_status_snapshot())

    def stop_goiman(self) -> None:
        self._on_manual_pve_toggle("goiman")
        self.engine.stop("goiman")
        self._emit("status_changed", self.get_status_snapshot())

    def run_goiman_once(self) -> None:
        task = self._create_goiman_task()

        def _worker():
            try:
                res = task.run_once()
                self.append_log("goiman", f"⚡ Kết quả chạy 1 lượt Gọi Man: {res}")
            except CaptchaRequired:
                self._handle_captcha("Gọi Man gặp Captcha (mã 110).")
            except Exception as exc:
                self.append_log("goiman", f"❌ Lỗi chạy 1 lượt Gọi Man: {exc}")
            finally:
                task.close()

        threading.Thread(target=_worker, daemon=True).start()

    def adjust_goiman_troops(self) -> None:
        gm = self.profile.goi_man
        cid = gm.city_id or self._default_city_id()
        if not cid or not gm.generals:
            raise ValueError("Vui lòng chọn thành và võ tướng Gọi Man.")
        target_army = TargetArmy(
            infantry=max(0, _safe_int(gm.target_infantry, 0)),
            cavalry=max(0, _safe_int(gm.target_cavalry, 0)),
            archers=max(0, _safe_int(gm.target_archers, 0)),
        )
        min_morale = max(0, min(100, _safe_int(gm.min_morale, 95)))
        auto_swap_tac = bool(getattr(gm, "auto_swap_tactician", False))
        min_tac_stam = parse_stamina_threshold(getattr(gm, "min_tactician_stamina", "30"))
        even_troops = bool(getattr(gm, "even_troops", False))

        def _worker():
            try:
                self.append_log("goiman", "⚔️ Bắt đầu biên chế Gọi Man & Luyện sĩ khí...")
                prov = ArmyProvisioner(self.gateway, sleep_fn=time.sleep)
                with self.shared_target_locks.base_provision_lock(cid):
                    for gid in gm.generals:
                        prov.heal_general(cid, gid)
                    fresh = fetch_roster(self.gateway, only_base_ids=[cid])
                    if not getattr(fresh, "has_reliable_armies", lambda _b: True)(cid):
                        self.append_log(
                            "goiman",
                            "⚠️ Không đọc được quân số từ máy chủ (/api/city/pagemytroopslist), bỏ qua biên chế để tránh vượt định mức.",
                        )
                        return
                    city_gens = {g.id: g for g in fresh.generals_of(cid) if g.role == "vo"}
                    if auto_swap_tac:
                        auto_swap_low_stamina_tacticians(
                            gateway=self.gateway,
                            roster=fresh,
                            base_id=cid,
                            general_ids=list(gm.generals),
                            min_stamina_pct=min_tac_stam,
                            on_log=lambda m: self.append_log("goiman", m),
                        )
                    current_armies = {gid: fresh.army_of(gid) for gid in gm.generals}
                    troops_balanced = False
                    if even_troops:
                        current_armies, troops_balanced = prov.balance_troops(
                            base_id=cid,
                            general_ids=list(gm.generals),
                            current_armies=current_armies,
                            base_gens=city_gens,
                            on_log=lambda m: self.append_log("goiman", m),
                        )
                    troops_added = False
                    if target_army.total > 0 and gm.auto_recruit:
                        recruitable_gens, blocked_gens = partition_morale_blocked_generals(
                            list(gm.generals), city_gens
                        )
                        if blocked_gens:
                            self.append_log(
                                "goiman",
                                f"⏳ [Biên chế] Bỏ qua {format_morale_blocked_generals(blocked_gens)} vì đang Đếm Ngược Luyện Sĩ Khí.",
                            )
                        comfort_attempted: set[int] = set()
                        exhausted_cities: set[int] = set()
                        needed = 0
                        for gid in recruitable_gens:
                            a = current_armies.get(gid)
                            needed += max(0, target_army.infantry - (a.infantry if a else 0))
                            needed += max(0, target_army.cavalry - (a.cavalry if a else 0))
                            needed += max(0, target_army.archers - (a.archers if a else 0))
                        if needed > 0:
                            avail = prov.check_recruits(cid)
                            if avail is None:
                                self.append_log(
                                    "goiman",
                                    "⚠️ Không đọc được số tân binh từ máy chủ (/api/city/pagearmament), bỏ qua chiêu mộ/biên chế.",
                                )
                                return
                            if avail < needed:
                                prov.buy_recruits(
                                    cid,
                                    needed - avail,
                                    comfort_attempted=comfort_attempted,
                                    on_log=lambda m: self.append_log("goiman", m),
                                )
                        for gid in recruitable_gens:
                            res = prov.adjust_troops(
                                base_id=cid, general_id=gid, current_army=current_armies.get(gid),
                                target_army=target_army, auto_recruit=True,
                                on_log=lambda m: self.append_log("goiman", m),
                                comfort_attempted=comfort_attempted,
                                exhausted_cities=exhausted_cities,
                                apply_min_batch_guard=False,
                            )
                            if any(succ and diff > 0 for _, diff, succ, _ in (res or [])):
                                troops_added = True
                    if gm.auto_morale:
                        MoraleTrainer(self.gateway).adjust_squad_morale(
                            base_id=cid, general_ids=list(gm.generals), target_morale=min_morale,
                            base_gens=city_gens, on_notify=lambda m: self.append_log("goiman", m),
                            refresh_from_server=troops_added or troops_balanced,
                        )
                self.append_log("goiman", "🏁 Hoàn tất biên chế Gọi Man!")
                self.reload_roster()
            except CaptchaRequired:
                self._handle_captcha("Đổi Mưu sĩ Gọi Man gặp Captcha (mã 110).")
            except Exception as exc:
                self.append_log("goiman", f"❌ Lỗi biên chế Gọi Man: {exc}")

        threading.Thread(target=_worker, daemon=True).start()

    def _create_binhman_tasks(self) -> list[BinhMan]:
        bm = self.profile.binh_man
        enabled_bases = [
            b for b in self.roster.bases
            if bm.bases.get(str(b.id), BaseBinhManConfig()).enabled
        ]
        if not enabled_bases and bm.current_base_id:
            b = self.roster.base_by_id(bm.current_base_id)
            if b:
                enabled_bases = [b]
        if not enabled_bases:
            raise ValueError("Vui lòng chọn ít nhất 1 Căn Cứ Bình Man.")

        all_peers: list[BasePeer] = []
        for b in enabled_bases:
            cfg = bm.bases.get(str(b.id))
            if not cfg or not cfg.generals:
                continue
            t_types = cfg.target_types or [7, 8, 9, 10]
            all_peers.append(
                BasePeer(
                    base_id=b.id, ox=b.pos_x, oy=b.pos_y,
                    radius=_safe_int(cfg.radius, 10), target_types=t_types,
                    origin=(b.pos_x, b.pos_y), mantypes=t_types, name=b.name,
                )
            )

        tasks: list[BinhMan] = []
        for b in enabled_bases:
            cfg = bm.bases.get(str(b.id))
            if not cfg or not cfg.generals:
                continue
            mode = int(cfg.mode or 1)
            camp_id = cfg.camp_id if mode == 1 else None
            if mode == 1 and not camp_id:
                camp_id = b.id if b.is_camp else None
            parent_id = cfg.parent_city_id or b.id
            scanner = Scanner(
                self.gateway, self.shared_target_locks, delay=0.0, sleep=lambda _s: None,
                map_cache_ttl=4.0, capitals_cache_ttl=300.0,
            )
            ctx = TaskContext(
                self.gateway, scanner, self.shared_target_locks,
                notify=lambda m, bname=b.name: self.append_log("binhman", f"[{bname}] {m}"),
            )
            target_army = TargetArmy(
                infantry=max(0, int(cfg.target_infantry)),
                cavalry=max(0, int(cfg.target_cavalry)),
                archers=max(0, int(cfg.target_archers)),
            )
            b_types = cfg.target_types or [7, 8, 9, 10]
            stamina_th = max(0, int(cfg.stamina_threshold))
            army_th = max(0, int(cfg.army_threshold))
            tasks.append(
                BinhMan(
                    ctx=ctx,
                    generals=list(cfg.generals),
                    origin=(b.pos_x, b.pos_y),
                    radius=max(1, int(cfg.radius)),
                    man_types=b_types,
                    camp_id=camp_id,
                    parent_city_id=parent_id,
                    city_id=b.id if mode == 2 else parent_id,
                    return_threshold=army_th,
                    stamina_threshold=stamina_th,
                    army_threshold=army_th,
                    mode=mode,
                    sleep_fn=time.sleep,
                    combat_config=self._build_combat_config(cfg.attack_action_mode),
                    on_battle_found=lambda bid: setattr(self, "_battle_id", bid),
                    on_battle_state=self._on_battle_state,
                    target_army=target_army,
                    auto_recruit=cfg.auto_recruit,
                    auto_morale=cfg.auto_morale,
                    min_morale=max(0, min(100, _safe_int(cfg.min_morale, 95))),
                    peers=[p for p in all_peers if p.base_id != b.id],
                    non_blocking_relocate=True,
                    base_name=b.name,
                    auto_swap_tactician=bool(getattr(cfg, "auto_swap_tactician", False)),
                    min_tactician_stamina=parse_stamina_threshold(getattr(cfg, "min_tactician_stamina", "30")),
                    even_troops=bool(getattr(cfg, "even_troops", False)),
                )
            )
        if not tasks:
            raise ValueError("Không có căn cứ Bình Man nào có võ tướng khả dụng được chọn.")
        for t in tasks:
            tid = t.origin_id
            t.peers_fn = lambda for_id=tid: [
                BasePeer(
                    base_id=o.origin_id, ox=o.origin[0], oy=o.origin[1],
                    radius=o.radius, target_types=o.man_types,
                    origin=o.origin, mantypes=o.man_types, name=getattr(o, "base_name", ""),
                )
                for o in tasks if o.origin_id != for_id
            ]
        return tasks

    def start_binhman(self) -> None:
        self._on_manual_pve_toggle("binhman")
        tasks = self._create_binhman_tasks()
        interval = max(3.0, _safe_float(self.profile.binh_man.interval, 15.0))
        runnable = _BinhManRunnable(tasks, interval=interval, log_cb=lambda m: self.append_log("binhman", m))
        self.engine.start("binhman", runnable, interval=interval, jitter=2.0)
        self._emit("status_changed", self.get_status_snapshot())

    def stop_binhman(self) -> None:
        self._on_manual_pve_toggle("binhman")
        self.engine.stop("binhman")
        self._emit("status_changed", self.get_status_snapshot())

    def run_binhman_once(self) -> None:
        tasks = self._create_binhman_tasks()

        def _worker():
            for t in tasks:
                try:
                    res = t.run_once()
                    self.append_log("binhman", f"⚡ [{getattr(t, 'base_name', '')}] Kết quả 1 lượt: {res}")
                except CaptchaRequired:
                    self._handle_captcha("Bình Man 1 lượt gặp Captcha.")
                    break
                except Exception as exc:
                    self.append_log("binhman", f"❌ Lỗi Bình Man: {exc}")

        threading.Thread(target=_worker, daemon=True).start()

    def adjust_binhman_troops(self, base_id: Optional[int] = None) -> None:
        bm = self.profile.binh_man
        if base_id is not None:
            b = self.roster.base_by_id(base_id)
            if not b:
                raise ValueError("Không tìm thấy căn cứ.")
            targets = [b]
        else:
            targets = [b for b in self.roster.bases if bm.bases.get(str(b.id), BaseBinhManConfig()).enabled]
        if not targets:
            raise ValueError("Chưa chọn căn cứ Bình Man để biên chế.")

        def _worker():
            prov = ArmyProvisioner(self.gateway, sleep_fn=time.sleep)
            for b in targets:
                cfg = bm.bases.get(str(b.id), BaseBinhManConfig())
                if not cfg.generals:
                    continue
                try:
                    self.append_log("binhman", f"⚔️ [{b.name}] Đang biên chế {len(cfg.generals)} tướng...")
                    target_army = TargetArmy(
                        infantry=max(0, _safe_int(cfg.target_infantry, 0)),
                        cavalry=max(0, _safe_int(cfg.target_cavalry, 0)),
                        archers=max(0, _safe_int(cfg.target_archers, 0)),
                    )
                    min_morale = max(0, min(100, _safe_int(cfg.min_morale, 95)))
                    auto_swap_tac = bool(getattr(cfg, "auto_swap_tactician", False))
                    min_tac_stam = parse_stamina_threshold(getattr(cfg, "min_tactician_stamina", "30"))
                    even_troops = bool(getattr(cfg, "even_troops", False))
                    with self.shared_target_locks.base_provision_lock(b.id):
                        for gid in cfg.generals:
                            prov.heal_general(b.id, gid)
                        fresh = fetch_roster(self.gateway, only_base_ids=[b.id], include_civil=auto_swap_tac, include_cities=False)
                        if not getattr(fresh, "has_reliable_armies", lambda _b: True)(b.id):
                            self.append_log(
                                "binhman",
                                f"⚠️ [{b.name}] Không đọc được quân số từ máy chủ (/api/city/pagemytroopslist), bỏ qua biên chế để tránh vượt định mức.",
                            )
                            continue
                        gens = {g.id: g for g in fresh.generals_of(b.id) if g.role == "vo"}
                        if auto_swap_tac:
                            auto_swap_low_stamina_tacticians(
                                gateway=self.gateway,
                                roster=fresh,
                                base_id=b.id,
                                general_ids=list(cfg.generals),
                                min_stamina_pct=min_tac_stam,
                                on_log=lambda m, bn=b.name: self.append_log("binhman", f"[{bn}] {m}"),
                            )
                        current_armies = {gid: fresh.army_of(gid) for gid in cfg.generals}
                        troops_balanced = False
                        if even_troops:
                            current_armies, troops_balanced = prov.balance_troops(
                                base_id=b.id,
                                general_ids=list(cfg.generals),
                                current_armies=current_armies,
                                base_gens=gens,
                                on_log=lambda m, bn=b.name: self.append_log("binhman", f"[{bn}] {m}"),
                            )
                        troops_added = False
                        moved_to_parent = False
                        comfort_attempted: set[int] = set()
                        exhausted_cities: set[int] = set()
                        if target_army.total > 0:
                            recruitable_gens, blocked_gens = partition_morale_blocked_generals(
                                list(cfg.generals), gens
                            )
                            if blocked_gens:
                                self.append_log(
                                    "binhman",
                                    f"⏳ [{b.name}] Bỏ qua bổ sung/điều quân cho {format_morale_blocked_generals(blocked_gens)} vì đang Đếm Ngược Luyện Sĩ Khí.",
                                )
                            for gid in recruitable_gens:
                                res = prov.adjust_troops(
                                    base_id=b.id, general_id=gid, current_army=current_armies.get(gid),
                                    target_army=target_army, auto_recruit=(cfg.mode == 2 and cfg.auto_recruit),
                                    on_log=lambda m, bn=b.name: self.append_log("binhman", f"[{bn}] {m}"),
                                    comfort_attempted=comfort_attempted,
                                    exhausted_cities=exhausted_cities,
                                    apply_min_batch_guard=False,
                                )
                                if any(succ and diff > 0 for _, diff, succ, _ in (res or [])):
                                    troops_added = True
                            if cfg.mode == 1 and cfg.parent_city_id and str(cfg.parent_city_id).isdigit() and recruitable_gens:
                                post_armies = current_armies
                                can_move_parent = True
                                if troops_added:
                                    post_roster = fetch_roster(
                                        self.gateway,
                                        only_base_ids=[b.id],
                                        include_civil=False,
                                        include_cities=False,
                                    )
                                    if not getattr(post_roster, "has_reliable_armies", lambda _b: True)(b.id):
                                        self.append_log(
                                            "binhman",
                                            f"⚠️ [{b.name}] Không đọc lại được quân số từ máy chủ (/api/city/pagemytroopslist), bỏ qua điều về Thành mẹ.",
                                        )
                                        can_move_parent = False
                                    else:
                                        post_armies = {gid: post_roster.army_of(gid) for gid in cfg.generals}
                                if can_move_parent:
                                    prov.provision_camp_generals_with_parent_city(
                                        camp_id=b.id, parent_city_id=int(cfg.parent_city_id),
                                        general_ids=recruitable_gens, target_army=target_army,
                                        current_armies=post_armies,
                                        min_morale=min_morale,
                                        on_log=lambda m, bn=b.name: self.append_log("binhman", f"[{bn}] {m}"),
                                        apply_min_batch_guard=False,
                                    )
                                    moved_to_parent = True
                        if cfg.auto_morale:
                            MoraleTrainer(self.gateway).adjust_squad_morale(
                                base_id=b.id, general_ids=list(cfg.generals), target_morale=min_morale,
                                base_gens=gens, on_notify=lambda m, bn=b.name: self.append_log("binhman", f"[{bn}] {m}"),
                                refresh_from_server=troops_added or troops_balanced or moved_to_parent,
                            )
                except CaptchaRequired:
                    self._handle_captcha(f"Đổi Mưu sĩ Bình Man [{b.name}] gặp Captcha (mã 110).")
                    break
                except Exception as exc:
                    self.append_log("binhman", f"❌ [{b.name}] Lỗi biên chế: {exc}")
            self.append_log("binhman", "🏁 Hoàn tất biên chế Bình Man!")
            try:
                self.reload_roster()
            except Exception:
                pass

        threading.Thread(target=_worker, daemon=True).start()

    def start_nienthu(self) -> None:
        nt = self.profile.nien_thu
        cid = nt.city_id or self._default_city_id()
        if not cid:
            raise ValueError("Vui lòng chọn Thành/Trại đánh Niên Thú.")
        if not nt.generals:
            raise ValueError("Vui lòng chọn ít nhất 1 võ tướng đánh Niên Thú.")
        target_army = TargetArmy(
            infantry=max(0, _safe_int(nt.target_infantry, 0)),
            cavalry=max(0, _safe_int(nt.target_cavalry, 0)),
            archers=max(0, _safe_int(nt.target_archers, 0)),
        )
        ctx = TaskContext(
            gateway=self.gateway,
            scanner=Scanner(self.gateway, self.shared_target_locks),
            locks=self.shared_target_locks,
            notify=lambda m: self.append_log("nienthu", m),
        )

        def _on_ann(ann):
            vi_name = STATE_VI_NAMES.get(ann.state_id, ann.state_name)
            self._nien_thu_ann = {
                "state_id": ann.state_id,
                "state_name": ann.state_name,
                "vi_name": vi_name,
                "server_time": ann.server_time,
            }
            self._emit("aux_updated", self.get_aux_status())

        task = NienThuTask(
            ctx=ctx,
            general_ids=list(nt.generals),
            city_id=cid,
            target_army=target_army,
            auto_recruit=nt.auto_recruit,
            auto_morale=nt.auto_morale,
            min_morale=max(0, min(100, _safe_int(nt.min_morale, 95))),
            speed_up_march=nt.speed_up_march,
            speed_up_return=nt.speed_up_return,
            stop_on_jade=nt.stop_on_jade,
            use_world_chat=nt.use_world_chat,
            run_immediately=nt.run_immediately,
            on_announcement=_on_ann,
        )
        self.engine.start("nienthu", task, interval=5.0, jitter=1.0)
        self._emit("status_changed", self.get_status_snapshot())

    def stop_nienthu(self) -> None:
        self.engine.stop("nienthu")
        self._emit("status_changed", self.get_status_snapshot())

    # -------------------------------------------------------------------------
    # TỔNG QUAN: BAN THƯỞNG / SĨ KHÍ / QUÂN GIỚI / MƯU SĨ / TRANG BỊ
    # -------------------------------------------------------------------------
    def preview_reward_all(self) -> dict:
        fresh = fetch_roster(self.gateway)
        self.roster = fresh
        self._emit("roster_updated", serialize_roster(fresh))
        targets = collect_reward_targets(fresh)
        return {
            "count": len(targets),
            "van_count": sum(1 for t in targets if t.general.role == "van"),
            "vo_count": sum(1 for t in targets if t.general.role != "van"),
            "total_gold": sum(t.money_needed for t in targets),
        }

    def run_reward_all(self) -> dict:
        fresh = fetch_roster(self.gateway)
        summary = reward_all_generals(
            self.gateway, roster=fresh, on_log=lambda m: self.append_log("global", m)
        )
        if summary.success > 0:
            try:
                self.reload_roster()
            except Exception:
                pass
        return {
            "total": summary.total,
            "success": summary.success,
            "failed": summary.failed,
            "total_gold_spent": summary.total_gold_spent,
        }

    def start_morale_training(self, general_ids: list[int], target_morale: int = 100) -> None:
        if self._morale_running:
            raise RuntimeError("Tiến trình Luyện Sĩ Khí đang chạy.")
        targets = []
        id_set = set(int(g) for g in general_ids)
        for base in self.roster.bases:
            base_reliable = getattr(self.roster, "has_reliable_armies", lambda _b: True)(base.id)
            for g in self.roster.generals_of(base.id):
                if g.id not in id_set:
                    continue
                disp_fn = getattr(self.roster, "display_army_of", None)
                if callable(disp_fn):
                    army, army_rel = disp_fn(g.id, base.id)
                else:
                    army = self.roster.army_of(g.id)
                    army_rel = base_reliable
                if (not army or army.total <= 0) and army_rel:
                    continue
                targets.append({
                    "city_id": base.id,
                    "general_id": g.id,
                    "current_morale": g.morale,
                    "morale_reliable": bool(getattr(g, "morale_reliable", True)) and bool(army_rel),
                    "name": g.name,
                    "city_name": base.name,
                    "army": army,
                })
        if not targets:
            raise ValueError("Vui lòng chọn ít nhất 1 tướng có quân đội.")

        self._morale_running = True
        self._morale_stop.clear()
        self._morale_status = f"Đang luyện cho {len(targets)} tướng..."
        for t in targets:
            self._morale_gen_status[t["general_id"]] = "Đang luyện..."
        self._emit("aux_updated", self.get_aux_status())

        def _worker():
            trainer = MoraleTrainer(self.gateway)
            try:
                def _on_prog(completed, total, res):
                    gid = res["general_id"]
                    icon = "✅" if res["success"] else "❌"
                    self._morale_gen_status[gid] = f"{icon} {res['message']} ({res['final_morale']}/100)"
                    self._morale_status = f"Tiến độ: {completed}/{total} tướng..."
                    self._emit("aux_updated", self.get_aux_status())

                def _on_step(gid, cur, _tgt, msg):
                    self._morale_gen_status[gid] = f"{msg} ({cur}/100)"
                    self._emit("aux_updated", self.get_aux_status())

                results = trainer.train_multiple_generals(
                    targets=targets,
                    target_morale=target_morale,
                    stop_event=self._morale_stop,
                    on_progress=_on_prog,
                    on_step=_on_step,
                )
                succ = sum(1 for r in results.values() if r.get("success"))
                self._morale_status = f"Hoàn thành: {succ}/{len(targets)} tướng đạt {target_morale}."
                try:
                    self.reload_roster()
                except Exception:
                    pass
            except Exception as exc:
                self._morale_status = f"❌ Lỗi: {exc}"
            finally:
                self._morale_running = False
                self._emit("aux_updated", self.get_aux_status())

        self._morale_thread = threading.Thread(target=_worker, daemon=True)
        self._morale_thread.start()

    def stop_morale_training(self) -> None:
        self._morale_stop.set()
        self._morale_status = "Đang dừng luyện sĩ khí..."
        self._emit("aux_updated", self.get_aux_status())

    def craft_now(self, city_id: int) -> None:
        cfg = self.profile.crafting.cities.get(str(city_id))
        if not cfg:
            raise ValueError("Chưa cấu hình chế tạo cho thành này.")
        wids = list(cfg.weapon_ids)
        amount = max(1, int(cfg.amount))

        def _worker():
            crafter = WeaponCrafter(self.gateway)
            succ_cnt = 0
            err_msg = ""
            for wid in wids:
                succ, ret, msg = crafter.craft_once(city_id, wid, amount, notify=lambda m: self.append_log("crafting", m))
                if succ:
                    succ_cnt += 1
                else:
                    err_msg = msg
                    if ret == 32:
                        break
            self._craft_statuses[city_id] = (
                f"OK {succ_cnt}/{len(wids)} ({time.strftime('%H:%M:%S')})"
                if succ_cnt > 0
                else (err_msg or "Lỗi")
            )
            self._emit("aux_updated", self.get_aux_status())

        threading.Thread(target=_worker, daemon=True).start()

    def start_crafting(self) -> None:
        if self._craft_running:
            return
        self._ensure_roster_loaded()
        valid_city_ids = {c.id for c in self.roster.cities} if self.roster and self.roster.cities else None
        enabled = [
            c for cid_str, c in self.profile.crafting.cities.items()
            if c.enabled and (valid_city_ids is None or int(c.city_id or cid_str) in valid_city_ids)
        ]
        if not enabled:
            raise ValueError("Vui lòng bật ít nhất 1 thành hợp lệ để chế tạo quân giới.")
        self._craft_running = True
        self._craft_stop.clear()

        def _loop():
            crafter = WeaponCrafter(self.gateway, workshop_cache_ttl=300.0)
            while self._craft_running and not self._craft_stop.is_set():
                now = time.time()
                cur_valid_city_ids = {c.id for c in self.roster.cities} if self.roster and self.roster.cities else None
                for cid_str, cfg in list(self.profile.crafting.cities.items()):
                    if self._craft_stop.is_set():
                        break
                    if not cfg.enabled:
                        continue
                    cid = int(cfg.city_id or cid_str)
                    if cur_valid_city_ids is not None and cid not in cur_valid_city_ids:
                        continue
                    interval_sec = max(10.0, _safe_float(cfg.interval, 5.0) * 60.0)
                    if now - self._craft_last_run.get(cid, 0.0) >= interval_sec:
                        wids = list(cfg.weapon_ids)
                        amount = max(1, int(cfg.amount))
                        succ_cnt = 0
                        last_ret = 0
                        for idx, wid in enumerate(wids):
                            if self._craft_stop.is_set():
                                break
                            succ, ret, _msg = crafter.craft_once(
                                cid, wid, amount, notify=lambda m: self.append_log("crafting", m),
                                switch_city=(idx == 0),
                            )
                            last_ret = ret
                            if succ:
                                succ_cnt += 1
                            elif ret == 32:
                                break
                        self._craft_last_run[cid] = time.time()
                        self._craft_statuses[cid] = (
                            f"OK {succ_cnt}/{len(wids)} ({time.strftime('%H:%M:%S')})"
                            if succ_cnt > 0
                            else f"Thất bại (ret={last_ret})"
                        )
                        self._emit("aux_updated", self.get_aux_status())
                if self._craft_stop.wait(1.0):
                    break
            self._craft_running = False
            self._emit("status_changed", self.get_status_snapshot())

        self._craft_thread = threading.Thread(target=_loop, daemon=True)
        self._craft_thread.start()
        self._emit("status_changed", self.get_status_snapshot())

    def stop_crafting(self) -> None:
        self._craft_running = False
        self._craft_stop.set()
        self._emit("status_changed", self.get_status_snapshot())

    # -------------------------------------------------------------------------
    # NÂNG CẤP QUÂN GIỚI TẠI QUÂN GIỚI KHỐ (ADR-0055)
    # -------------------------------------------------------------------------
    def fetch_army_upgrade_status(self) -> dict:
        upgrader = ArmyEquipmentUpgrader(self.gateway)
        try:
            state = upgrader.fetch_status()
        except CaptchaRequired:
            self._handle_captcha("Đọc trạng thái Quân Giới Khố gặp Captcha (mã 110).")
            raise RuntimeError("Server yêu cầu xác nhận Captcha (mã 110).")
        if state is None:
            raise RuntimeError("Không đọc được trạng thái Quân Giới Khố (Common.ashx?id=149).")
        self._army_upgrade_state = state
        out = state.to_dict()
        self._emit("aux_updated", self.get_aux_status())
        return out

    def fetch_army_upgrade_city_stocks(self, city_id: int) -> dict:
        cid = _safe_int(city_id, 0)
        if cid <= 0:
            raise ValueError("Vui lòng chọn một Thành hợp lệ (ID dương).")
        upgrader = ArmyEquipmentUpgrader(self.gateway)
        try:
            stocks = upgrader.fetch_city_stocks(cid)
        except CaptchaRequired:
            self._handle_captcha("Tải tồn kho Quân Giới gặp Captcha (mã 110).")
            raise RuntimeError("Server yêu cầu xác nhận Captcha (mã 110).")
        self._army_upgrade_stocks[cid] = dict(stocks)
        upgradeable = []
        for wid in ARMY_UPGRADE_ORDER:
            pair = ARMY_UPGRADE_PAIRS[wid]
            cnt = int(stocks.get(wid, 0))
            upgradeable.append({
                "weapon_id": wid,
                "name": pair["src_name"],
                "dst_id": pair["dst_id"],
                "dst_name": pair["dst_name"],
                "category": pair["category"],
                "count": cnt,
            })
        self._emit("aux_updated", self.get_aux_status())
        return {
            "city_id": cid,
            "stocks": {str(k): int(v) for k, v in stocks.items()},
            "upgradeable": upgradeable,
        }

    def run_army_upgrade_once(
        self,
        city_id: int,
        weapon_id: int,
        batch_mode: str = "max_8h",
        amount: Any = 1000,
        reserve: Any = 0,
    ) -> None:
        if self._army_upgrade_once_running:
            raise RuntimeError("Đang thực hiện một lượt Nâng Cấp Quân Giới.")
        cid = _safe_int(city_id, 0)
        wid = _safe_int(weapon_id, 0)
        if cid <= 0:
            raise ValueError("Vui lòng chọn một Thành hợp lệ.")
        if get_upgrade_pair(wid) is None:
            raise ValueError(f"Quân giới #{wid} không hỗ trợ nâng cấp.")
        mode = "fixed" if str(batch_mode or "").strip() == "fixed" else "max_8h"
        amt = max(1, _safe_int(amount, 1000))
        res = max(0, _safe_int(reserve, 0))

        self._army_upgrade_once_running = True
        self._army_upgrade_status = f"Đang nâng cấp {get_upgrade_weapon_name(wid)}..."
        self._emit("aux_updated", self.get_aux_status())

        def _worker():
            try:
                upgrader = ArmyEquipmentUpgrader(self.gateway)
                ok, _ret, msg, new_state = upgrader.upgrade_once(
                    cid,
                    wid,
                    batch_mode=mode,
                    amount=amt,
                    reserve=res,
                    notify=lambda m: self.append_log("army_upgrade", m),
                )
                if new_state is not None:
                    self._army_upgrade_state = new_state
                self._army_upgrade_status = msg
                self._army_upgrade_item_statuses[f"{cid}:{wid}"] = (
                    f"Đang nâng ({time.strftime('%H:%M:%S')})" if ok else msg
                )
                if ok:
                    try:
                        self._army_upgrade_stocks[cid] = dict(upgrader.fetch_city_stocks(cid))
                    except CaptchaRequired:
                        raise
                    except Exception:
                        pass
            except CaptchaRequired:
                self._army_upgrade_status = "Tạm dừng (Captcha)"
                self.append_log("army_upgrade", "⚠️ Nâng Cấp Quân Giới gặp Captcha (mã 110).")
                self._handle_captcha("Nâng Cấp Quân Giới gặp Captcha (mã 110).")
            except Exception as exc:
                self._army_upgrade_status = f"❌ Lỗi: {exc}"
                self.append_log("army_upgrade", f"❌ Lỗi Nâng Cấp Quân Giới: {exc}")
            finally:
                self._army_upgrade_once_running = False
                self._emit("aux_updated", self.get_aux_status())

        threading.Thread(target=_worker, daemon=True).start()

    def start_army_upgrade(self) -> None:
        if self._army_upgrade_running:
            return
        self._ensure_roster_loaded()
        valid_city_ids = {c.id for c in self.roster.cities} if self.roster and self.roster.cities else None
        enabled_items = [
            it for it in self.profile.army_upgrade.items
            if it.enabled
            and it.city_id > 0
            and get_upgrade_pair(it.weapon_id) is not None
            and (valid_city_ids is None or it.city_id in valid_city_ids)
        ]
        if not enabled_items:
            raise ValueError("Vui lòng bật ít nhất 1 mục hợp lệ trong hàng đợi Nâng Cấp Quân Giới.")

        self._army_upgrade_running = True
        self._army_upgrade_stop.clear()
        self._army_upgrade_status = "Đang khởi chạy..."

        def _loop():
            upgrader = ArmyEquipmentUpgrader(self.gateway)
            try:
                while self._army_upgrade_running and not self._army_upgrade_stop.is_set():
                    state = upgrader.fetch_status()
                    if state is None:
                        self._army_upgrade_status = "Lỗi đọc Quân Giới Khố, thử lại sau 30s..."
                        self.append_log("army_upgrade", "⚠️ Không đọc được Common.ashx?id=149, thử lại sau 30s.")
                        self._emit("aux_updated", self.get_aux_status())
                        if self._army_upgrade_stop.wait(30.0):
                            break
                        continue

                    self._army_upgrade_state = state
                    if not state.is_unlocked:
                        self._army_upgrade_status = "Chưa đủ cấp Quân Giới Khố (ret=323)"
                        self.append_log(
                            "army_upgrade",
                            "⏹️ Dừng Nâng Cấp Quân Giới: Chưa đủ cấp Quân Giới Khố quận thành (ret=323).",
                        )
                        break

                    if state.is_busy:
                        rem = state.live_remaining_seconds()
                        active_name = get_upgrade_weapon_name(state.active_src_gid)
                        self._army_upgrade_status = (
                            f"Đang nâng {active_name} ×{state.active_src_amount:,} "
                            f"(chờ {format_duration_hms(rem)})"
                        )
                        self._emit("aux_updated", self.get_aux_status())
                        wait_s = max(1.0, float(rem) + UPGRADE_WAIT_BUFFER_SECONDS)
                        if self._army_upgrade_stop.wait(wait_s):
                            break
                        continue

                    cur_valid = {c.id for c in self.roster.cities} if self.roster and self.roster.cities else None
                    items = [
                        it for it in list(self.profile.army_upgrade.items)
                        if it.enabled
                        and it.city_id > 0
                        and get_upgrade_pair(it.weapon_id) is not None
                        and (cur_valid is None or it.city_id in cur_valid)
                    ]
                    if not items:
                        self._army_upgrade_status = "Hàng đợi trống"
                        self.append_log("army_upgrade", "⏹️ Hàng đợi Nâng Cấp Quân Giới trống.")
                        break

                    city_stocks_cache: dict[int, Optional[dict[int, int]]] = {}
                    had_stock_read_ok = False
                    dispatched = False
                    stop_now = False
                    need_wait_busy = False

                    for it in items:
                        if self._army_upgrade_stop.is_set() or not self._army_upgrade_running:
                            stop_now = True
                            break
                        cid = int(it.city_id)
                        wid = int(it.weapon_id)
                        item_key = f"{cid}:{wid}"
                        if cid not in city_stocks_cache:
                            try:
                                fetched = upgrader.fetch_city_stocks(cid)
                                city_stocks_cache[cid] = fetched
                                self._army_upgrade_stocks[cid] = dict(fetched)
                                had_stock_read_ok = True
                            except CaptchaRequired:
                                raise
                            except Exception as exc:
                                city_stocks_cache[cid] = None
                                self._army_upgrade_item_statuses[item_key] = f"Lỗi đọc kho ({exc})"
                                self.append_log("army_upgrade", f"⚠️ Thành {cid}: lỗi đọc kho ({exc}).")
                                continue
                        else:
                            if city_stocks_cache[cid] is not None:
                                had_stock_read_ok = True

                        stocks_map = city_stocks_cache[cid]
                        if stocks_map is None:
                            continue

                        stock = int(stocks_map.get(wid, 0))
                        reserve_val = max(0, _safe_int(it.reserve, 0))
                        amt_val = max(1, _safe_int(it.amount, 1000))
                        calc = calculate_upgrade_batch(
                            stock=stock,
                            reserve=reserve_val,
                            rate_per_1000=state.rate_per_1000,
                            batch_per_10min=state.batch_per_10min,
                            batch_mode=it.batch_mode,
                            fixed_amount=amt_val,
                        )
                        if calc.expected_output <= 0:
                            self._army_upgrade_item_statuses[item_key] = "Hết kho khả dụng"
                            continue

                        ok, ret, msg, new_state = upgrader.upgrade_once(
                            cid,
                            wid,
                            batch_mode=it.batch_mode,
                            amount=amt_val,
                            reserve=reserve_val,
                            notify=lambda m: self.append_log("army_upgrade", m),
                            state=state,
                            known_stock=stock,
                        )
                        if new_state is not None:
                            self._army_upgrade_state = new_state
                            state = new_state

                        if ok:
                            dispatched = True
                            rem_stock = max(0, stock - calc.send_amount)
                            stocks_map[wid] = rem_stock
                            self._army_upgrade_stocks[cid] = dict(stocks_map)
                            self._army_upgrade_item_statuses[item_key] = f"Đang nâng ({time.strftime('%H:%M:%S')})"
                            self._army_upgrade_status = msg
                            self._emit("aux_updated", self.get_aux_status())
                            break
                        if ret == 323:
                            self._army_upgrade_status = "Chưa đủ cấp Quân Giới Khố (ret=323)"
                            self._army_upgrade_item_statuses[item_key] = "Thiếu cấp Quân Giới Khố"
                            stop_now = True
                            break
                        if ret == 48:
                            need_wait_busy = True
                            break
                        if ret in (42, 321):
                            self._army_upgrade_item_statuses[item_key] = "Hết kho / Dưới mức tối thiểu"
                            continue

                        self._army_upgrade_item_statuses[item_key] = msg

                    if stop_now:
                        break
                    if dispatched or need_wait_busy:
                        continue
                    if had_stock_read_ok:
                        self._army_upgrade_status = "Hoàn tất / Hết kho"
                        self.append_log(
                            "army_upgrade",
                            "✅ Nâng Cấp Quân Giới: Hoàn tất / Hết kho khả dụng trên toàn bộ hàng đợi.",
                        )
                        break

                    self._army_upgrade_status = "Lỗi đọc kho Thành, thử lại sau 30s..."
                    self._emit("aux_updated", self.get_aux_status())
                    if self._army_upgrade_stop.wait(30.0):
                        break
            except CaptchaRequired:
                self._army_upgrade_status = "Tạm dừng (Captcha)"
                self.append_log("army_upgrade", "⚠️ Nâng Cấp Quân Giới gặp Captcha (mã 110).")
                self._handle_captcha("Nâng Cấp Quân Giới gặp Captcha (mã 110).")
            except Exception as exc:
                self._army_upgrade_status = f"❌ Lỗi: {exc}"
                self.append_log("army_upgrade", f"❌ Lỗi vòng lặp Nâng Cấp Quân Giới: {exc}")
            finally:
                self._army_upgrade_running = False
                self._emit("aux_updated", self.get_aux_status())
                self._emit("status_changed", self.get_status_snapshot())

        self._army_upgrade_thread = threading.Thread(target=_loop, daemon=True)
        self._army_upgrade_thread.start()
        self._emit("aux_updated", self.get_aux_status())
        self._emit("status_changed", self.get_status_snapshot())

    def stop_army_upgrade(self) -> None:
        self._army_upgrade_running = False
        self._army_upgrade_stop.set()
        self._army_upgrade_status = "Đã dừng"
        self._emit("aux_updated", self.get_aux_status())
        self._emit("status_changed", self.get_status_snapshot())

    def run_tactician_action(self, mode: str, general_ids: list[int], reassign: bool = False) -> None:
        if self._tac_running:
            raise RuntimeError("Đang xử lý Thiết lập Mưu sĩ.")
        if not general_ids:
            raise ValueError("Vui lòng chọn ít nhất 1 Võ tướng.")
        self._tac_running = True
        self._tac_stop.clear()
        self._tac_status = f"Đang xử lý Mưu sĩ ({mode})..."
        self._emit("aux_updated", self.get_aux_status())

        def _worker():
            try:
                fresh = fetch_roster(self.gateway)
                summary = configure_tacticians(
                    self.gateway,
                    roster=fresh,
                    selected_general_ids=list(general_ids),
                    mode=mode,
                    reassign_existing=reassign,
                    stop_event=self._tac_stop,
                    on_log=lambda m: self.append_log("tactician", m),
                )
                self._tac_status = f"Hoàn tất: {summary.assigned} biên chế, {summary.removed} tháo, {summary.failed} lỗi"
                self.reload_roster()
            except Exception as exc:
                self._tac_status = f"❌ Lỗi: {exc}"
                self.append_log("tactician", f"❌ Lỗi Mưu sĩ: {exc}")
            finally:
                self._tac_running = False
                self._emit("aux_updated", self.get_aux_status())

        threading.Thread(target=_worker, daemon=True).start()

    def stop_tactician_action(self) -> None:
        self._tac_stop.set()

    def _has_enabled_civil_leveling_city(self) -> bool:
        cl = self.profile.civil_leveling
        valid_city_ids = {c.id for c in self.roster.cities} if self.roster and self.roster.cities else None
        for cid_str, cfg in (cl.cities or {}).items():
            if not (cfg.mayor_enabled or cfg.advisor_enabled):
                continue
            try:
                cid = int(cfg.city_id or cid_str)
            except (TypeError, ValueError):
                continue
            if cid > 0 and (valid_city_ids is None or cid in valid_city_ids):
                return True
        return False

    def _on_civil_leveling_cycle_done(self, summary: CivilLevelingSummary, latest_roster: Roster) -> None:
        self._civil_leveling_city_statuses.update(summary.city_statuses)
        self._civil_leveling_status = (
            f"Kiểm tra {summary.checked_cities} thành: đổi {summary.swapped}, "
            f"bổ nhiệm {summary.appointed} ({time.strftime('%H:%M:%S')})"
        )
        if latest_roster and latest_roster.bases:
            self.roster = latest_roster
            if summary.swapped > 0 or summary.appointed > 0:
                self._emit("roster_updated", serialize_roster(latest_roster))
        self._emit("aux_updated", self.get_aux_status())

    def start_civil_leveling(self) -> None:
        self._ensure_roster_loaded()
        if not self._has_enabled_civil_leveling_city():
            raise ValueError("Vui lòng bật ít nhất 1 Thành (Thái thú hoặc Quân sư) để Luyện Văn.")
        cl = self.profile.civil_leveling
        interval_sec = max(60.0, parse_interval_minutes(cl.interval, 10.0) * 60.0)
        task = CivilLevelingTask(
            gateway=self.gateway,
            get_profile=lambda: self.profile.civil_leveling,
            on_log=lambda m: self.append_log("civil_leveling", m),
            on_cycle_done=self._on_civil_leveling_cycle_done,
            lock=self._civil_leveling_lock,
        )
        self._civil_leveling_status = "Đang khởi động..."
        self.engine.start("civil_leveling", task, interval=interval_sec, jitter=2.0)
        self._emit("aux_updated", self.get_aux_status())
        self._emit("status_changed", self.get_status_snapshot())

    def stop_civil_leveling(self) -> None:
        self.engine.stop("civil_leveling")
        self._civil_leveling_status = "Đang dừng..."
        self._emit("aux_updated", self.get_aux_status())
        self._emit("status_changed", self.get_status_snapshot())

    def run_civil_leveling_once(self) -> None:
        if self._civil_leveling_once_running:
            raise RuntimeError("Đang kiểm tra Luyện Văn.")
        self._ensure_roster_loaded()
        if not self._has_enabled_civil_leveling_city():
            raise ValueError("Vui lòng bật ít nhất 1 Thành (Thái thú hoặc Quân sư) để Luyện Văn.")
        self._civil_leveling_once_running = True
        self._civil_leveling_status = "Đang kiểm tra & đổi Văn quan..."
        self._emit("aux_updated", self.get_aux_status())

        def _worker():
            try:
                cl = self.profile.civil_leveling
                tl = parse_target_level(cl.target_level)
                with self._civil_leveling_lock:
                    summary, latest_roster = run_civil_leveling_cycle(
                        self.gateway,
                        city_configs=cl.cities,
                        target_level=tl,
                        roster=None,
                        on_log=lambda m: self.append_log("civil_leveling", m),
                    )
                self._on_civil_leveling_cycle_done(summary, latest_roster)
            except CaptchaRequired:
                self._civil_leveling_status = "Tạm dừng (Captcha)"
                self.append_log("civil_leveling", "⚠️ Luyện Văn gặp Captcha (mã 110).")
                self._handle_captcha("Luyện Văn gặp Captcha (mã 110).")
            except Exception as exc:
                self._civil_leveling_status = f"❌ Lỗi: {exc}"
                self.append_log("civil_leveling", f"❌ Lỗi Luyện Văn: {exc}")
            finally:
                self._civil_leveling_once_running = False
                self._emit("aux_updated", self.get_aux_status())

        threading.Thread(target=_worker, daemon=True).start()

    def fetch_equip_inventory(self) -> dict:
        inv = fetch_equipment_inventory(self.gateway)
        data = {
            "total_items": len(inv.items) if hasattr(inv, "items") else 0,
            "free_vo": [inv.count_free("vo", t) for t in EQUIP_TYPES] if hasattr(inv, "count_free") else [0, 0, 0, 0],
            "free_van": [inv.count_free("van", t) for t in EQUIP_TYPES] if hasattr(inv, "count_free") else [0, 0, 0, 0],
            "equipped_by_general": {
                str(gid): {
                    str(slot): item.short_label if hasattr(item, "short_label") else (item.name if hasattr(item, "name") else str(item))
                    for slot, item in slots.items()
                }
                for gid, slots in getattr(inv, "equipped_by_general", {}).items()
            },
        }
        self._equip_inventory = data
        return data

    def run_equip_action(
        self,
        mode: str,
        general_ids: list[int],
        reassign: bool = False,
        vo_stat_priority: Optional[str] = None,
        van_stat_priority: Optional[str] = None,
    ) -> None:
        if self._equip_running:
            raise RuntimeError("Đang xử lý Trang bị.")
        if not general_ids:
            raise ValueError("Vui lòng chọn ít nhất 1 tướng.")
        vo_prio = normalize_equip_priority(
            vo_stat_priority if vo_stat_priority is not None else self.profile.equip.vo_stat_priority,
            "vo",
        )
        van_prio = normalize_equip_priority(
            van_stat_priority if van_stat_priority is not None else self.profile.equip.van_stat_priority,
            "van",
        )
        if (
            vo_prio != self.profile.equip.vo_stat_priority
            or van_prio != self.profile.equip.van_stat_priority
        ):
            with self._lock:
                self.profile.equip.vo_stat_priority = vo_prio
                self.profile.equip.van_stat_priority = van_prio
            self.save_profile()
            self._emit("profile_updated", self.profile.to_dict())

        self._equip_running = True
        self._equip_stop.clear()
        self._equip_status = "Đang xử lý Trang bị..."
        self._emit("aux_updated", self.get_aux_status())

        def _worker():
            try:
                fresh = fetch_roster(self.gateway)
                summary = configure_equipment(
                    self.gateway,
                    roster=fresh,
                    selected_general_ids=list(general_ids),
                    mode=mode,
                    reassign_existing=reassign,
                    stop_event=self._equip_stop,
                    on_log=lambda m: self.append_log("equip", m),
                    vo_stat_priority=vo_prio,
                    van_stat_priority=van_prio,
                )
                self._equip_status = f"Hoàn tất: {summary.equipped} mặc, {summary.unequipped} tháo, {summary.failed} lỗi"
                self.fetch_equip_inventory()
                self.reload_roster()
            except Exception as exc:
                self._equip_status = f"❌ Lỗi: {exc}"
                self.append_log("equip", f"❌ Lỗi Trang bị: {exc}")
            finally:
                self._equip_running = False
                self._emit("aux_updated", self.get_aux_status())

        threading.Thread(target=_worker, daemon=True).start()

    def stop_equip_action(self) -> None:
        self._equip_stop.set()

    # -------------------------------------------------------------------------
    # CƯỜNG HÓA TRANG BỊ & HỦY TRANG BỊ (ADR-0043)
    # -------------------------------------------------------------------------
    def fetch_enhance_resources(self) -> dict:
        try:
            res = fetch_enhance_resources(self.gateway)
        except CaptchaRequired:
            self._handle_captcha("Tải tài nguyên cường hóa gặp Captcha (mã 110).")
            raise RuntimeError("Server yêu cầu xác nhận Captcha (mã 110).")
        self._enhance_resources = res.to_dict()
        self._enhance_progress["resources"] = dict(self._enhance_resources)
        self._emit("aux_updated", self.get_aux_status())
        return dict(self._enhance_resources)

    def fetch_enhance_items(self, equip_type: int) -> dict:
        try:
            grouped = fetch_warehouse_equipment(self.gateway, int(equip_type))
        except CaptchaRequired:
            self._handle_captcha("Tải kho trang bị gặp Captcha (mã 110).")
            raise RuntimeError("Server yêu cầu xác nhận Captcha (mã 110).")
        return {
            "equip_type": int(equip_type),
            "vo": [it.to_dict() for it in grouped.get("vo", [])],
            "van": [it.to_dict() for it in grouped.get("van", [])],
        }

    def fetch_enhance_materials(self, item_id: int) -> dict:
        if int(item_id) <= 0:
            raise ValueError("Mã trang bị không hợp lệ.")
        try:
            pool = fetch_enhance_materials(self.gateway, int(item_id))
        except CaptchaRequired:
            self._handle_captcha("Tải Phôi Cường Hóa gặp Captcha (mã 110).")
            raise RuntimeError("Server yêu cầu xác nhận Captcha (mã 110).")
        return pool.to_dict()

    def _on_enhance_progress(self, prog: EnhanceProgress) -> None:
        self._enhance_progress = prog.to_dict()
        if prog.resources:
            self._enhance_resources = dict(prog.resources)
        self._emit("aux_updated", self.get_aux_status())

    def start_enhance(self, payload: dict) -> None:
        if self._enhance_running:
            raise RuntimeError("Đang thực thi Cường Hóa hoặc Hủy Trang Bị.")
        protect_raw = payload.get("protect_from_level")
        protect_from = None if protect_raw in (None, "", 0, "0") else int(protect_raw)
        raw_mats = list(payload.get("material_keys") or [])
        while len(raw_mats) < 3:
            raw_mats.append("")
        cfg = EnhanceConfig(
            equip_type=int(payload.get("equip_type", 0)),
            role=str(payload.get("role", "")).strip(),
            item_id=int(payload.get("item_id", 0)),
            item_type_id=int(payload.get("item_type_id", 0)),
            start_level=int(payload.get("start_level", 1)),
            target_level=int(payload.get("target_level", 0)),
            protect_from_level=protect_from,
            material_from_level=int(payload.get("material_from_level", 1) or 1),
            material_keys=(
                str(raw_mats[0] or "").strip(),
                str(raw_mats[1] or "").strip(),
                str(raw_mats[2] or "").strip(),
            ),
            loop_count=int(payload.get("loop_count", 1) or 1),
        )
        cfg.validate()

        self._enhance_running = True
        self._enhance_stop.clear()
        self._enhance_progress = EnhanceProgress(
            running=True,
            mode="enhance",
            status="Đang chuẩn bị cường hóa...",
            item_type_id=cfg.item_type_id,
            current_item_id=cfg.item_id,
            current_level=cfg.start_level,
            target_level=cfg.target_level,
            item_index=1,
            total_items=cfg.loop_count,
            resources=dict(self._enhance_resources),
        ).to_dict()
        self._emit("aux_updated", self.get_aux_status())

        def _worker():
            try:
                summary = run_enhance_batch(
                    self.gateway,
                    cfg,
                    stop_event=self._enhance_stop,
                    on_log=lambda m: self.append_log("enhance", m),
                    on_progress=self._on_enhance_progress,
                )
                self._enhance_resources = summary.resources.to_dict()
            except CaptchaRequired:
                self._enhance_progress["running"] = False
                self._enhance_progress["status"] = "Tạm dừng (Captcha)"
                self.append_log("enhance", "⚠️ Gặp Captcha (mã 110) — đã dừng cường hóa.")
                self._handle_captcha("Cường hóa trang bị tạm dừng do Captcha (mã 110).")
            except Exception as exc:
                self._enhance_progress["running"] = False
                self._enhance_progress["status"] = f"❌ Lỗi: {exc}"
                self.append_log("enhance", f"❌ Lỗi cường hóa: {exc}")
            finally:
                self._enhance_running = False
                self._enhance_progress["running"] = False
                self._emit("aux_updated", self.get_aux_status())

        self._enhance_thread = threading.Thread(target=_worker, daemon=True)
        self._enhance_thread.start()

    def start_destroy_equipment(self, payload: dict) -> None:
        if self._enhance_running:
            raise RuntimeError("Đang thực thi Cường Hóa hoặc Hủy Trang Bị.")
        equip_type = int(payload.get("equip_type", 0))
        role = str(payload.get("role", "")).strip()
        item_id = int(payload.get("item_id", 0))
        item_type_id = int(payload.get("item_type_id", 0))
        level = int(payload.get("level", 1))
        quantity = int(payload.get("quantity", 1))
        confirm_high = bool(payload.get("confirm_high_level", False))

        if equip_type not in EQUIP_TYPES:
            raise ValueError(f"Loại trang bị không hợp lệ: {equip_type}")
        if role not in ("vo", "van"):
            raise ValueError(f"Phân hệ không hợp lệ: {role}")
        if item_id <= 0 or item_type_id <= 0:
            raise ValueError("Vui lòng chọn trang bị cần hủy.")
        if quantity < 1:
            raise ValueError("Số lượng hủy phải >= 1.")
        if level >= DESTROY_WARN_LEVEL and not confirm_high:
            raise ValueError(
                f"Trang bị cấp {level} (>= {DESTROY_WARN_LEVEL}) cần xác nhận bổ sung trước khi hủy."
            )

        self._enhance_running = True
        self._enhance_stop.clear()
        self._enhance_progress = EnhanceProgress(
            running=True,
            mode="destroy",
            status="Đang hủy trang bị...",
            item_type_id=item_type_id,
            current_item_id=item_id,
            current_level=level,
            target_level=level,
            destroyed_count=0,
            destroy_total=quantity,
            resources=dict(self._enhance_resources),
        ).to_dict()
        self._emit("aux_updated", self.get_aux_status())

        def _worker():
            try:
                run_destroy_batch(
                    self.gateway,
                    equip_type=equip_type,
                    role=role,
                    start_item_id=item_id,
                    item_type_id=item_type_id,
                    target_level=level,
                    quantity=quantity,
                    stop_event=self._enhance_stop,
                    on_log=lambda m: self.append_log("enhance", m),
                    on_progress=self._on_enhance_progress,
                )
            except CaptchaRequired:
                self._enhance_progress["running"] = False
                self._enhance_progress["status"] = "Tạm dừng (Captcha)"
                self.append_log("enhance", "⚠️ Gặp Captcha (mã 110) — đã dừng hủy trang bị.")
                self._handle_captcha("Hủy trang bị tạm dừng do Captcha (mã 110).")
            except Exception as exc:
                self._enhance_progress["running"] = False
                self._enhance_progress["status"] = f"❌ Lỗi: {exc}"
                self.append_log("enhance", f"❌ Lỗi hủy trang bị: {exc}")
            finally:
                self._enhance_running = False
                self._enhance_progress["running"] = False
                self._emit("aux_updated", self.get_aux_status())

        self._enhance_thread = threading.Thread(target=_worker, daemon=True)
        self._enhance_thread.start()

    def stop_enhance(self) -> None:
        self._enhance_stop.set()
        self.append_log("enhance", "⏹️ Đã gửi yêu cầu dừng tác vụ Cường Hóa / Hủy Trang Bị.")

    # -------------------------------------------------------------------------
    # ĐỒNG BỘ QUÂN GIỚI VÕ TƯỚNG (ADR-0041 / ADR-0042)
    # -------------------------------------------------------------------------
    def fetch_all_armaments(self) -> dict:
        self._ensure_roster_loaded()
        out: dict[str, dict] = {}
        seen: set[int] = set()
        for base in self.roster.bases:
            for gen in self.roster.generals_of(base.id):
                if gen.role != "vo" or gen.id in seen:
                    continue
                seen.add(gen.id)
                snap = fetch_armament(self.gateway, gen.id, base.id)
                if snap is not None:
                    out[str(gen.id)] = {
                        "infantry": list(snap.infantry),
                        "cavalry": list(snap.cavalry),
                        "bowman": list(snap.bowman),
                        "mangonel": snap.mangonel,
                        "battle_array": snap.battle_array,
                        "formation_name": FORMATION_NAMES.get(snap.battle_array, str(snap.battle_array)),
                        "labels": {s: snap.label(s) for s in ARM_ALL_SCOPES},
                        "summary": describe_armament(snap),
                    }
        return out

    def armament_template_info(self, general_id: int) -> dict:
        self._ensure_roster_loaded()
        loc = find_general_base(self.roster, int(general_id))
        if loc is None:
            raise ValueError("Không tìm thấy Võ tướng mẫu.")
        base_id, gen = loc
        snap = fetch_armament(self.gateway, gen.id, base_id)
        if snap is None:
            raise RuntimeError(f"Không đọc được cấu hình quân giới của {gen.name}.")
        return {
            "general_id": gen.id,
            "general_name": gen.name,
            "battle_array": snap.battle_array,
            "formation_name": FORMATION_NAMES.get(snap.battle_array, str(snap.battle_array)),
            "scopes": {
                s: {"name": ARM_SCOPE_NAMES[s], "eids": list(snap.eids(s)), "label": snap.label(s)}
                for s in ARM_ALL_SCOPES
            },
            "summary": describe_armament(snap),
        }

    def armament_compare(
        self, template_id: int, general_ids: list[int], scopes: list[str], sync_formation: bool = False
    ) -> dict:
        """Trả {general_id: 'match'|'diff'|'error'} so với tướng mẫu."""
        self._ensure_roster_loaded()
        tpl_loc = find_general_base(self.roster, int(template_id))
        if tpl_loc is None:
            raise ValueError("Không tìm thấy Võ tướng mẫu.")
        tpl = fetch_armament(self.gateway, tpl_loc[1].id, tpl_loc[0])
        if tpl is None:
            raise RuntimeError("Không đọc được cấu hình tướng mẫu.")
        out: dict[str, str] = {}
        for gid in general_ids:
            loc = find_general_base(self.roster, int(gid))
            if loc is None:
                out[str(gid)] = "error"
                continue
            cur = fetch_armament(self.gateway, loc[1].id, loc[0])
            if cur is None:
                out[str(gid)] = "error"
            else:
                out[str(gid)] = "match" if armament_matches(cur, tpl, scopes, sync_formation) else "diff"
        return out

    def run_armament_sync(
        self, template_id: int, general_ids: list[int], scopes: list[str], sync_formation: bool = False
    ) -> None:
        if self._arm_running:
            raise RuntimeError("Đang đồng bộ Quân Giới.")
        if not general_ids:
            raise ValueError("Vui lòng chọn ít nhất 1 Võ tướng đích.")
        self._ensure_roster_loaded()
        self._arm_running = True
        self._arm_stop.clear()
        self._arm_status = "Đang đồng bộ Quân Giới..."
        self._emit("aux_updated", self.get_aux_status())

        def _worker():
            try:
                fresh = fetch_roster(self.gateway)
                s = sync_armament(
                    self.gateway,
                    fresh,
                    int(template_id),
                    [int(x) for x in general_ids],
                    scopes=scopes,
                    sync_formation=sync_formation,
                    stop_event=self._arm_stop,
                    on_log=lambda m: self.append_log("armament", m),
                )
                self._arm_status = (
                    f"Hoàn tất: {s.synced} đồng bộ, {s.skipped_same} đã khớp, "
                    f"{s.skipped_busy} bận, {s.failed} lỗi"
                )
            except Exception as exc:
                self._arm_status = f"❌ Lỗi: {exc}"
                self.append_log("armament", f"❌ Lỗi đồng bộ Quân Giới: {exc}")
            finally:
                self._arm_running = False
                self._emit("aux_updated", self.get_aux_status())

        threading.Thread(target=_worker, daemon=True).start()

    def stop_armament_sync(self) -> None:
        self._arm_stop.set()

    # -------------------------------------------------------------------------
    # ĐỔI TÊN VĂN QUAN & VÕ TƯỚNG (ADR-0042)
    # -------------------------------------------------------------------------
    def preview_rename(self, general_ids: list[int], prefix: str, numbered: bool = True, start_index: int = 1) -> dict:
        self._ensure_roster_loaded()
        by_id = {}
        for base in self.roster.bases:
            for g in self.roster.generals_of(base.id):
                by_id.setdefault(g.id, (base.id, g))
        ordered = [by_id[int(i)] for i in general_ids if int(i) in by_id]
        plan = build_rename_plan(ordered, prefix, numbered=numbered, start_index=start_index)
        rows = []
        for cid, gen, new_name in plan:
            ok, err = validate_general_name(new_name)
            rows.append({
                "general_id": gen.id,
                "city_id": cid,
                "name": gen.name,
                "new_name": new_name,
                "width": general_name_width(new_name),
                "valid": ok,
                "error": err,
            })
        return {"max_width": RENAME_MAX_WIDTH, "rows": rows}

    def run_rename(self, items: list[dict]) -> None:
        if self._ren_running:
            raise RuntimeError("Đang đổi tên tướng.")
        pairs = [(int(i["general_id"]), str(i["new_name"])) for i in items]
        if not pairs:
            raise ValueError("Vui lòng chọn ít nhất 1 tướng để đổi tên.")
        self._ren_running = True
        self._ren_stop.clear()
        self._ren_status = "Đang đổi tên..."
        self._ren_progress = {"done": 0, "total": len(pairs)}
        self._emit("aux_updated", self.get_aux_status())

        def _on_prog(done: int, total: int) -> None:
            self._ren_progress = {"done": done, "total": total}
            self._emit("aux_updated", self.get_aux_status())

        def _worker():
            try:
                fresh = fetch_roster(self.gateway)
                s = rename_generals(
                    self.gateway,
                    fresh,
                    pairs,
                    stop_event=self._ren_stop,
                    on_log=lambda m: self.append_log("rename", m),
                    on_progress=_on_prog,
                )
                self._ren_status = (
                    f"Hoàn tất: {s.renamed} đổi, {s.skipped_same} trùng, "
                    f"{s.skipped_blocked} bị chặn, {s.invalid_name} tên sai, {s.failed} lỗi"
                )
                self.reload_roster()
            except Exception as exc:
                self._ren_status = f"❌ Lỗi: {exc}"
                self.append_log("rename", f"❌ Lỗi đổi tên: {exc}")
            finally:
                self._ren_running = False
                self._emit("aux_updated", self.get_aux_status())

        threading.Thread(target=_worker, daemon=True).start()

    def stop_rename(self) -> None:
        self._ren_stop.set()

    # -------------------------------------------------------------------------
    # CỘNG ĐIỂM VĂN QUAN & VÕ TƯỚNG (OPT.ashx?id=67)
    # -------------------------------------------------------------------------
    def run_add_points(
        self,
        general_ids: list[int],
        mode: str = ADD_POINT_MODE_PAIR_1_3,
        points_per_add: int = 10,
        times: int = 1,
        add_all: bool = False,
    ) -> None:
        if self._add_pts_running:
            raise RuntimeError("Đang cộng điểm tướng.")
        ids = [int(i) for i in general_ids]
        if not ids:
            raise ValueError("Vui lòng chọn ít nhất 1 tướng để cộng điểm.")
        if mode not in ADD_POINT_MODES:
            raise ValueError(f"Chế độ cộng điểm không hợp lệ: {mode}")
        pts = int(points_per_add)
        iters = int(times)
        if not add_all:
            if pts < 1 or pts > 500:
                raise ValueError("Số điểm mỗi lần phải từ 1 đến 500.")
            if not is_max_add_mode(mode) and iters < 1:
                raise ValueError("Số lần mỗi loại phải lớn hơn hoặc bằng 1.")

        self._add_pts_running = True
        self._add_pts_stop.clear()
        self._add_pts_status = "Đang cộng điểm..."
        self._add_pts_progress = {"done": 0, "total": len(ids)}
        self._emit("aux_updated", self.get_aux_status())

        def _on_prog(done: int, total: int) -> None:
            self._add_pts_progress = {"done": done, "total": total}
            self._emit("aux_updated", self.get_aux_status())

        def _worker():
            try:
                fresh = fetch_roster(self.gateway)
                s = add_points_generals(
                    self.gateway,
                    fresh,
                    ids,
                    mode=mode,
                    points_per_add=pts,
                    times=iters,
                    add_all=bool(add_all),
                    stop_event=self._add_pts_stop,
                    on_log=lambda m: self.append_log("add_points", m),
                    on_progress=_on_prog,
                )
                self._add_pts_status = (
                    f"Hoàn tất: +{s.total_points_added} điểm ({s.generals_succeeded} tướng), "
                    f"hết điểm {s.skipped_no_points}, lỗi {s.failed}"
                )
                if s.total_points_added > 0:
                    self.reload_roster()
            except Exception as exc:
                self._add_pts_status = f"❌ Lỗi: {exc}"
                self.append_log("add_points", f"❌ Lỗi cộng điểm: {exc}")
            finally:
                self._add_pts_running = False
                self._emit("aux_updated", self.get_aux_status())

        threading.Thread(target=_worker, daemon=True).start()

    def stop_add_points(self) -> None:
        self._add_pts_stop.set()

    # -------------------------------------------------------------------------
    # CAPTCHA / PROXY / RELOGIN / AUTO-RESUME / SHUTDOWN
    # -------------------------------------------------------------------------
    def resume_after_captcha(self) -> None:
        self.captcha_required = False
        self.captcha_reason = ""
        self.status = "connected"
        self.status_text = "Đã kết nối"
        reset_system_alert(self.account_key, "captcha")
        for tid in self.engine.list_tasks():
            self.engine.resume(tid)
        self.append_log("global", "▶️ Đã xác nhận giải Captcha — tiếp tục các tác vụ tạm dừng.")
        self._emit("status_changed", self.get_status_snapshot())
        self._aux_wakeup.set()

    def rotate_proxy(self) -> dict:
        if not self.proxy_pool:
            raise RuntimeError("Phiên này không dùng Bể Proxy (ProxyPool).")
        new_ep = self.proxy_pool.failover(self.session)
        if new_ep:
            self.append_log("global", f"🔄 Đã đổi sang proxy mới: {new_ep.display_name}")
        else:
            self.append_log("global", "❌ Không còn proxy khả dụng.")
        status = self.get_proxy_status()
        self._emit("proxy_updated", status)
        self._emit("status_changed", self.get_status_snapshot())
        return status

    def relogin(self) -> bool:
        if not self.gateway.relogin_callback:
            raise RuntimeError("Phiên không có mật khẩu trong RAM để đăng nhập lại tự động.")
        ok = bool(self.gateway.relogin_callback())
        if ok:
            self.status = "connected"
            self.status_text = "Đã kết nối"
            self.reload_roster()
        return ok

    def test_notification(self) -> None:
        dispatch_boss_alert(
            boss_name="[Thử Nghiệm] Tào Tháo",
            position=11,
            site="Chiến trường",
            battle_id=9999,
            server_id=self.server_id,
            config=self._notification_config(),
            on_log=lambda m: self.append_log("battle", m),
            on_web_event=lambda ev: self._emit("notification", ev),
        )

    def resume_tasks(self, task_names: list[str]) -> list[str]:
        started = []
        seen: set[str] = set()
        actions = {
            "building": self.start_building,
            "research": self.start_research,
            "thaophat": self.start_thaophat,
            "binhman": self.start_binhman,
            "goiman": self.start_goiman,
            "nienthu": self.start_nienthu,
            "resource_monitor": self.start_resource_monitor,
            "crafting": self.start_crafting,
            "army_upgrade": self.start_army_upgrade,
            "transfer_loop": self.start_transfer_loop,
            "resource_transfer_loop": self.start_resource_transfer_loop,
            "army_transfer": self.start_army_transfer,
            "civil_leveling": self.start_civil_leveling,
            "shire_defense": self.start_shire_defense,
            "county_defense": self.start_county_defense,
        }
        for name in task_names:
            norm_name = str(name or "").strip()
            if norm_name in seen:
                continue
            fn = actions.get(norm_name)
            if not fn:
                continue
            seen.add(norm_name)
            try:
                fn()
                started.append(norm_name)
            except Exception as exc:
                self.append_log("global", f"⚠️ Không thể tự động khôi phục tác vụ '{name}': {exc}")
        return started

    def stop_all_tasks(self, wait_timeout: Optional[float] = None) -> None:
        self.engine.stop_all(wait_timeout=wait_timeout)
        self._res_monitor_running = False
        self._res_monitor_stop.set()
        self._craft_running = False
        self._craft_stop.set()
        self._army_upgrade_running = False
        self._army_upgrade_stop.set()
        self._transfer_running = False
        self._transfer_stop.set()
        self._res_transfer_running = False
        self._res_transfer_stop.set()
        self._army_xfer_running = False
        self._army_xfer_stop.set()
        self._arm_stop.set()
        self._ren_stop.set()
        self._add_pts_stop.set()
        self._morale_stop.set()
        self._ditrai_stop.set()
        self._battle_stop.set()
        self._battle_running = False
        self._shire_defense_stop.set()
        self._shire_defense_running = False
        self._county_defense_stop.set()
        self._county_defense_running = False
        self._chest_stop.set()
        self._tac_stop.set()
        self._equip_stop.set()
        self._enhance_stop.set()
        self._emit("status_changed", self.get_status_snapshot())

    def destroy(self) -> None:
        self._destroyed = True
        self._aux_stop.set()
        self._aux_wakeup.set()
        clear_general_visit_alerts(self.account_key)
        clear_alliance_defense_alerts(self.account_key)
        try:
            self.save_profile()
        except Exception:
            pass
        self.stop_all_tasks(wait_timeout=1.5)


class WorkspaceManager:
    """Quản lý Không Gian Đa Tài Khoản headless dùng chung cho Web Server & CLI/Desktop."""

    def __init__(
        self,
        data_dir: Optional[Union[str, Path]] = None,
        acquire_lock: bool = False,
        vault_key: Optional[str] = None,
    ):
        self.data_dir = ensure_data_dir(data_dir)
        self._dir_lock: Optional[DataDirLock] = DataDirLock(self.data_dir) if acquire_lock else None
        if self._dir_lock is not None:
            self._dir_lock.acquire()

        effective_vault_key = (
            resolve_or_create_vault_key(self.data_dir) if vault_key is None else vault_key
        )
        self.vault = CredentialVault(data_dir=self.data_dir, master_key=effective_vault_key)
        self.alliance_city_cache = AllianceCityCache()
        self._lock = threading.RLock()
        self.accounts: dict[str, dict] = {}
        self.sessions: dict[str, AccountSession] = {}
        self.last_account: str = ""
        self._listeners: list[Callable[[str, str, dict], None]] = []

        self._load_accounts()

    def subscribe(self, listener: Callable[[str, str, dict], None]) -> None:
        with self._lock:
            if listener not in self._listeners:
                self._listeners.append(listener)

    def unsubscribe(self, listener: Callable[[str, str, dict], None]) -> None:
        with self._lock:
            if listener in self._listeners:
                self._listeners.remove(listener)

    def _broadcast(self, account_key: str, event_type: str, payload: dict) -> None:
        if event_type == "status_changed":
            try:
                self._save_runtime_state()
            except Exception:
                pass
        with self._lock:
            listeners = list(self._listeners)
        for fn in listeners:
            try:
                fn(account_key, event_type, payload)
            except Exception:
                pass

    def _load_accounts(self) -> None:
        registry = AccountRegistryStore.load(data_dir=self.data_dir)
        for key, entry in registry.accounts.items():
            self.accounts[key] = entry.to_dict()
        self.last_account = registry.last_account

    def persist_settings(self) -> None:
        with self._lock:
            entries: dict[str, AccountEntry] = {}
            for k, v in self.accounts.items():
                entry = AccountEntry.from_dict(v)
                if entry is not None:
                    entries[k] = entry
            last_acc = self.last_account if self.last_account in entries else next(iter(entries.keys()), "")
            registry = AccountRegistry(last_account=last_acc, accounts=entries)
        AccountRegistryStore.save(registry, data_dir=self.data_dir)

    def list_accounts(self) -> list[dict]:
        with self._lock:
            vault_keys = set(self.vault.list_saved_keys()) if self.vault.is_unlocked() else set()
            items = []
            for key, acc in self.accounts.items():
                sess = self.sessions.get(key)
                if sess:
                    summary = sess.get_status_snapshot()
                else:
                    summary = {
                        "account_key": key,
                        "server_id": _safe_int(acc.get("server"), 0),
                        "username": acc.get("username", ""),
                        "status": "disconnected",
                        "status_text": "Chưa đăng nhập",
                        "captcha_required": False,
                        "captcha_reason": "",
                        "incoming_attack_count": 0,
                        "under_attack": False,
                        "tasks_summary": "Nghỉ",
                        "tasks": {},
                        "proxy": {
                            "mode": "pool" if acc.get("proxy_url") else ("single" if acc.get("proxy") else "direct"),
                            "active": acc.get("proxy") or None,
                            "alive": 0,
                            "total": 0,
                        },
                    }
                summary["config"] = dict(acc)
                summary["has_vault_password"] = key in vault_keys
                items.append(summary)
            return items

    def add_or_update_account(
        self,
        *,
        server_id: int,
        username: str,
        proxy_url: str = "",
        proxy: str = "",
        proxy_user: str = "",
        proxy_pass: str = "",
        auto_resume: bool = True,
        auto_start_tasks: Optional[list[str]] = None,
        old_key: Optional[str] = None,
    ) -> dict:
        sid = parse_server_id(str(server_id))
        usr = (username or "").strip()
        if not usr:
            raise ValueError("Tên tài khoản không được để trống.")
        canonical = f"{usr} @ S{sid}"
        with self._lock:
            existing_cfg = self.accounts.get(canonical) or (self.accounts.get(old_key) if old_key else None) or {}
            if old_key and old_key != canonical and old_key in self.accounts:
                self.accounts.pop(old_key, None)
                if old_key in self.sessions:
                    self.sessions[canonical] = self.sessions.pop(old_key)
                    self.sessions[canonical].account_key = canonical
                self.vault.rename_entry(old_key, canonical)
            resolved_tasks = (
                _normalize_auto_start_tasks(auto_start_tasks)
                if auto_start_tasks is not None
                else _normalize_auto_start_tasks(existing_cfg.get("auto_start_tasks"))
            )
            self.accounts[canonical] = {
                "server": sid,
                "username": usr,
                "proxy_url": proxy_url.strip(),
                "proxy": proxy.strip(),
                "proxy_user": proxy_user.strip(),
                "proxy_pass": proxy_pass,
                "auto_resume": bool(auto_resume),
                "auto_start_tasks": resolved_tasks,
            }
            self.last_account = canonical
            self.persist_settings()
        self._broadcast(canonical, "accounts_changed", {"accounts": self.list_accounts()})
        return next(a for a in self.list_accounts() if a["account_key"] == canonical)

    def set_account_vault_password(
        self,
        account_key: str,
        *,
        save: bool,
        password: str = "",
        auto_resume: Optional[bool] = None,
    ) -> dict:
        """Lưu hoặc xóa mật khẩu game trong Két Mật Khẩu Mã Hóa cho một tài khoản."""
        with self._lock:
            acc = self.accounts.get(account_key)
            if not acc:
                raise KeyError(f"Không tìm thấy tài khoản '{account_key}'.")
            if save:
                sess = self.sessions.get(account_key)
                pwd = password or (sess._password if sess else "") or (
                    self.vault.get_password(account_key) if self.vault.is_unlocked() else ""
                )
                if not pwd:
                    raise ValueError("Vui lòng nhập mật khẩu game để lưu vào Két.")
                eff_resume = bool(acc.get("auto_resume", True)) if auto_resume is None else bool(auto_resume)
                self.vault.set_entry(account_key, pwd, auto_resume=eff_resume)
            else:
                self.vault.remove_entry(account_key)
        accounts = self.list_accounts()
        self._broadcast(account_key, "accounts_changed", {"accounts": accounts})
        return next(a for a in accounts if a["account_key"] == account_key)

    def update_account_autostart(
        self,
        account_key: str,
        *,
        auto_resume: Optional[bool] = None,
        auto_start_tasks: Optional[list[str]] = None,
    ) -> dict:
        """Cập nhật tùy chọn tự động khởi chạy khi server/bot khởi động."""
        with self._lock:
            acc = self.accounts.get(account_key)
            if not acc:
                raise KeyError(f"Không tìm thấy tài khoản '{account_key}'.")
            if auto_resume is not None:
                acc["auto_resume"] = bool(auto_resume)
            if auto_start_tasks is not None:
                acc["auto_start_tasks"] = _normalize_auto_start_tasks(auto_start_tasks)
            self.persist_settings()
            if auto_resume is not None and self.vault.is_unlocked() and self.vault.has_vault_file():
                try:
                    entry = self.vault.get_entry(account_key)
                    if entry and entry.get("password"):
                        self.vault.set_entry(account_key, entry["password"], auto_resume=bool(acc["auto_resume"]))
                except VaultError:
                    pass
        accounts = self.list_accounts()
        self._broadcast(account_key, "accounts_changed", {"accounts": accounts})
        return next(a for a in accounts if a["account_key"] == account_key)

    def delete_account(self, account_key: str) -> None:
        self.logout_account(account_key)
        with self._lock:
            self.accounts.pop(account_key, None)
            self.vault.remove_entry(account_key)
            self.persist_settings()
        self._broadcast(account_key, "accounts_changed", {"accounts": self.list_accounts()})

    def test_proxy_list(self, proxy_url: str) -> dict:
        url = (proxy_url or "").strip()
        if not url:
            raise ValueError("Vui lòng nhập URL danh sách Proxy.")
        pool = ProxyPool(url=url)
        count = pool.fetch_from_url()
        if count == 0:
            return {"count": 0, "alive": 0, "best": None, "message": "Không tìm thấy proxy hợp lệ."}
        alive = pool.check_all()
        best = {"display_name": alive[0].display_name, "latency": alive[0].latency} if alive else None
        msg = (
            f"Tìm thấy {len(alive)}/{count} proxy sống (Tốt nhất: {alive[0].display_name} - {alive[0].latency}s)"
            if alive
            else f"Đã tải {count} proxy nhưng toàn bộ không kết nối được game."
        )
        return {"count": count, "alive": len(alive), "best": best, "message": msg}

    def login_account(
        self,
        *,
        server_id: int,
        username: str,
        password: str = "",
        proxy_url: str = "",
        proxy: str = "",
        proxy_user: str = "",
        proxy_pass: str = "",
        save_to_vault: bool = False,
        auto_resume: bool = True,
        auto_start_tasks: Optional[list[str]] = None,
        old_key: Optional[str] = None,
        fetch_initial_roster: bool = True,
    ) -> AccountSession:
        sid = parse_server_id(str(server_id))
        usr = (username or "").strip()
        if not usr:
            raise ValueError("Tên tài khoản không được để trống.")
        canonical = f"{usr} @ S{sid}"

        pwd = password
        if not pwd and self.vault.is_unlocked():
            pwd = self.vault.get_password(canonical)
        if not pwd:
            raise LoginError("Vui lòng nhập mật khẩu tài khoản game.")

        p_url = (proxy_url or "").strip()
        p_raw = (proxy or "").strip()
        p_user = (proxy_user or "").strip()
        p_pass = proxy_pass or ""

        normalized_proxy = None
        if not p_url and p_raw:
            normalized_proxy = normalize_proxy_url(p_raw, username=p_user, password=p_pass)

        req_session = requests.Session()
        proxy_pool: Optional[ProxyPool] = None
        if p_url:
            proxy_pool = ProxyPool(url=p_url)
            count = proxy_pool.fetch_from_url()
            alive = proxy_pool.check_all()
            if not alive:
                raise LoginError(f"Tải được {count} proxy từ URL nhưng toàn bộ đều không kết nối được.")
            proxy_pool.apply_to_session(req_session)

        if not p_url and normalized_proxy:
            login(req_session, sid, usr, pwd, proxy=normalized_proxy)
        else:
            login(req_session, sid, usr, pwd)

        self.add_or_update_account(
            server_id=sid,
            username=usr,
            proxy_url=p_url,
            proxy=p_raw,
            proxy_user=p_user,
            proxy_pass=p_pass,
            auto_resume=auto_resume,
            auto_start_tasks=auto_start_tasks,
            old_key=old_key,
        )

        if save_to_vault:
            self.vault.set_entry(canonical, pwd, auto_resume=auto_resume)

        old_sess = self.sessions.pop(canonical, None)
        if old_sess:
            old_sess.destroy()

        acc_sess = AccountSession(
            account_key=canonical,
            session=req_session,
            server_id=sid,
            username=usr,
            password=pwd,
            proxy_raw=p_raw,
            proxy_user=p_user,
            proxy_pass=p_pass,
            proxy_url=p_url,
            proxy_pool=proxy_pool,
            data_dir=self.data_dir,
            event_cb=self._broadcast,
            workspace=self,
            alliance_city_cache=self.alliance_city_cache,
        )
        with self._lock:
            self.sessions[canonical] = acc_sess

        if fetch_initial_roster:
            try:
                acc_sess.reload_roster()
            except Exception as exc:
                acc_sess.append_log("global", f"⚠️ Không thể tải danh sách thành ngay sau đăng nhập: {exc}")
        acc_sess.start_aux_loop()

        self._broadcast(canonical, "accounts_changed", {"accounts": self.list_accounts()})
        return acc_sess

    def logout_account(self, account_key: str) -> None:
        with self._lock:
            sess = self.sessions.pop(account_key, None)
        if sess:
            sess.destroy()
        self._broadcast(account_key, "accounts_changed", {"accounts": self.list_accounts()})

    def get_session(self, account_key: str) -> AccountSession:
        with self._lock:
            sess = self.sessions.get(account_key)
        if not sess:
            raise KeyError(f"Tài khoản '{account_key}' chưa đăng nhập.")
        return sess

    def start_all_accounts(self) -> int:
        count = 0
        batch_tasks = [t for t in RESUMABLE_TASKS if t not in ("resource_monitor", "transfer_loop", "resource_transfer_loop")]
        with self._lock:
            sessions = list(self.sessions.values())
        for sess in sessions:
            try:
                started = sess.resume_tasks(batch_tasks)
                if started:
                    count += 1
            except Exception:
                pass
        return count

    def stop_all_accounts(self) -> int:
        with self._lock:
            sessions = list(self.sessions.values())
        for sess in sessions:
            sess.stop_all_tasks(wait_timeout=1.5)
        return len(sessions)

    def _save_runtime_state(self) -> None:
        state: dict[str, dict] = {"version": 1, "accounts": {}}
        with self._lock:
            for key, sess in self.sessions.items():
                entry: dict[str, Any] = {}
                running = sess.get_running_task_names()
                if running:
                    entry["running_tasks"] = running
                if getattr(sess, "_shire_suspended_pve", None):
                    entry["shire_suspended_pve"] = dict(sess._shire_suspended_pve)
                if entry:
                    state["accounts"][key] = entry
        atomic_write_text(runtime_state_path(self.data_dir), json.dumps(state, ensure_ascii=False, indent=2))

    def auto_restore_on_startup(self) -> dict:
        """Tự động đăng nhập lại từ Két Mật Khẩu Mã Hóa và khôi phục tác vụ (ADR-0039)."""
        if not self.vault.is_unlocked() or not self.vault.has_vault_file():
            return {"restored_accounts": [], "resumed_tasks": {}}

        saved_state = {}
        rpath = runtime_state_path(self.data_dir)
        if rpath.exists():
            try:
                saved_state = json.loads(rpath.read_text(encoding="utf-8")).get("accounts", {})
            except Exception:
                saved_state = {}

        restored = []
        resumed_tasks: dict[str, list[str]] = {}
        for key, acc in list(self.accounts.items()):
            try:
                entry = self.vault.get_entry(key)
            except VaultError as exc:
                logger.error(f"Không thể giải mã Két Mật Khẩu Mã Hóa khi khởi động: {exc}")
                break
            if not entry or not entry.get("password"):
                continue
            try:
                sess = self.login_account(
                    server_id=_safe_int(acc.get("server"), 0),
                    username=acc.get("username", ""),
                    password=entry["password"],
                    proxy_url=acc.get("proxy_url", ""),
                    proxy=acc.get("proxy", ""),
                    proxy_user=acc.get("proxy_user", ""),
                    proxy_pass=acc.get("proxy_pass", ""),
                    save_to_vault=False,
                    auto_resume=bool(acc.get("auto_resume", True)),
                )
                restored.append(key)
                saved_acc = saved_state.get(key, {})
                saved_suspended = saved_acc.get("shire_suspended_pve")
                suspended_set: set[str] = set()
                if isinstance(saved_suspended, dict) and saved_suspended.get("tasks"):
                    sess._shire_suspended_pve = dict(saved_suspended)
                    suspended_set = {str(t) for t in saved_suspended.get("tasks", [])}
                tasks_to_start = list(_normalize_auto_start_tasks(acc.get("auto_start_tasks")))
                if acc.get("auto_resume", True) and entry.get("auto_resume", True):
                    for tname in _normalize_auto_start_tasks(saved_acc.get("running_tasks", [])):
                        if tname not in tasks_to_start:
                            tasks_to_start.append(tname)
                if suspended_set:
                    tasks_to_start = [t for t in tasks_to_start if t not in suspended_set]
                if tasks_to_start:
                    resumed = sess.resume_tasks(tasks_to_start)
                    if resumed:
                        resumed_tasks[key] = resumed
            except Exception as exc:
                logger.warning(f"Tự khôi phục đăng nhập tài khoản '{key}' thất bại: {exc}")

        return {"restored_accounts": restored, "resumed_tasks": resumed_tasks}

    def graceful_shutdown(self) -> None:
        """Lưu trạng thái tác vụ đang chạy, dừng an toàn mọi phiên và nhả khóa dữ liệu."""
        try:
            self._save_runtime_state()
        except Exception as exc:
            logger.warning(f"Không thể lưu runtime_state.json khi tắt: {exc}")

        with self._lock:
            sessions = list(self.sessions.values())
        for sess in sessions:
            try:
                sess.destroy()
            except Exception:
                pass
        with self._lock:
            self.sessions.clear()

        if self._dir_lock is not None:
            self._dir_lock.release()
