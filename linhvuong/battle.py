"""Module quản lý và điều khiển chiến trường (BattleEngine / BattleController).

Hỗ trợ:
- Lấy thông tin chiến trường qua OPT.ashx?id=24.
- Nhận diện phe Ta / Phe Địch chính xác theo user_id (tránh nhầm lẫn khi phòng thủ).
- Tác chiến và phân bổ mục tiêu thông minh qua OPT.ashx?id=54 (thích ứng binh chủng, bỏ qua quân hỗn loạn, cô lập BOSS).
- Tự động tính toán ma trận tương khắc ngũ hành toàn cục 5x5 và đổi trận ở 10~15 giây cuối hiệp qua OPT.ashx?id=57.
- Phân tầng mưu lược chiến trường qua OPT.ashx?id=70: Tự động hóa giải Hỗn loạn (96), Rút lui khẩn cấp (92), Mưu kế chủ động (93, 95, 94).
- Ghi nhật ký chiến trường từng hiệp và tổng kết chiến quả sau trận đấu.
"""

import json
import logging
import random
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from .gateway import GatewayClient, call_read_fn

logger = logging.getLogger("linhvuong.battle")

FORMATION_NAMES = {
    1: "Trùy hình (锥形)",
    2: "Câu hình (钩形)",
    3: "Kê hình (箕形)",
    4: "Hạc dực (鹤翼)",
    5: "Ngư lân (鱼鳞)",
}

# Quy luật ngũ hành trận pháp Linh Vương (1 khắc 3, 3 khắc 5, 5 khắc 2, 2 khắc 4, 4 khắc 1):
COUNTER_MAP = {
    3: 1,  # Địch là Kê hình (3) -> Ta dùng Trùy hình (1)
    5: 3,  # Địch là Ngư lân (5) -> Ta dùng Kê hình (3)
    2: 5,  # Địch là Câu hình (2) -> Ta dùng Ngư lân (5)
    4: 2,  # Địch là Hạc dực (4) -> Ta dùng Câu hình (2)
    1: 4,  # Địch là Trùy hình (1) -> Ta dùng Hạc dực (4)
}

# Ma trận ngũ hành đối kháng toàn cục 5x5 từ WarFunc.cs trong LVClientCode:
# Hàng là quân ta (1..5), Cột là quân địch (1..5)
# Hệ số: 1.2 (Khắc mạnh), 1.1 (Ưu thế), 1.0 (Ngang bằng), 0.9 (Hơi yếu), 0.8 (Bị khắc)
ARRAY_VALUE = [
    [0.0, 0.0, 0.0, 0.0, 0.0, 0.0],
    [0.0, 1.0, 1.1, 1.2, 0.8, 0.9],  # Trùy (1): khắc Kê (1.2), bị Hạc khắc (0.8)
    [0.0, 0.9, 1.0, 1.1, 1.2, 0.8],  # Câu (2): khắc Hạc (1.2), bị Ngư khắc (0.8)
    [0.0, 0.8, 0.9, 1.0, 1.1, 1.2],  # Kê (3): khắc Ngư (1.2), bị Trùy khắc (0.8)
    [0.0, 1.2, 0.8, 0.9, 1.0, 1.1],  # Hạc (4): khắc Trùy (1.2), bị Câu khắc (0.8)
    [0.0, 1.1, 1.2, 0.8, 0.9, 1.0],  # Ngư (5): khắc Câu (1.2), bị Kê khắc (0.8)
]

ATTACK_ACTIONS = {
    0: "Tùy chọn (Mặc định)",
    1: "Tấn công phổ thông",
    2: "Đơn chiến",
    3: "Phòng ngự",
    4: "Rút lui",
    10: "Đột kích",
    11: "Mãnh công",
    12: "Thủy công",
    13: "Hỏa tiễn",
    14: "Phản kích",
}

ATTACK_ACTION_MODE_OPTIONS: tuple[tuple[str, str, str, int], ...] = (
    ("adaptive", "Tự thích ứng theo binh chủng", "adaptive", 13),
    ("fixed_13", "Cố định Hỏa tiễn (13 - Cung)", "fixed", 13),
    ("fixed_10", "Cố định Đột kích (10 - Kỵ)", "fixed", 10),
    ("fixed_11", "Cố định Mãnh công (11 - Bộ)", "fixed", 11),
    ("fixed_14", "Cố định Phản kích (14)", "fixed", 14),
    ("fixed_1", "Tấn công phổ thông (1)", "fixed", 1),
)

ATTACK_ACTION_COMBO_OPTIONS = [label for _, label, _, _ in ATTACK_ACTION_MODE_OPTIONS]
ATTACK_ACTION_MODES: dict[str, tuple[str, int]] = {
    code: (mode_kind, action_id) for code, _, mode_kind, action_id in ATTACK_ACTION_MODE_OPTIONS
}
_ATTACK_ACTION_LABELS: dict[str, str] = {
    code: label for code, label, _, _ in ATTACK_ACTION_MODE_OPTIONS
}
_ATTACK_LABEL_TO_MODE: dict[str, str] = {
    label: code for code, label, _, _ in ATTACK_ACTION_MODE_OPTIONS
}


def normalize_attack_action_mode(raw: Any) -> str:
    """Chuẩn hóa mã chế độ chiêu tấn công về 1 trong 6 mã chuẩn v2."""
    val = str(raw or "").strip()
    if val in ATTACK_ACTION_MODES:
        return val
    return "adaptive"


def resolve_combat_action_mode(mode_code: Any) -> tuple[str, int]:
    """Chuyển mã chế độ chiêu tấn công chuẩn v2 thành (mode_kind, fixed_action_id)."""
    return ATTACK_ACTION_MODES[normalize_attack_action_mode(mode_code)]


def attack_action_mode_from_label(label: str) -> str:
    """Ánh xạ nhãn hiển thị combobox sang mã chuẩn v2."""
    val = (label or "").strip()
    if val in _ATTACK_LABEL_TO_MODE:
        return _ATTACK_LABEL_TO_MODE[val]
    if val in ATTACK_ACTION_MODES:
        return val
    return "adaptive"


def attack_action_label_from_mode(mode_code: Any) -> str:
    """Ánh xạ mã chuẩn v2 sang nhãn hiển thị combobox."""
    return _ATTACK_ACTION_LABELS[normalize_attack_action_mode(mode_code)]


def parse_attack_action_combo(combo_val: str) -> tuple[str, int]:
    """Phân tích chuỗi chọn chiêu tấn công từ combobox thành (attack_action_mode, fixed_action_id)."""
    val = (combo_val or "").strip()
    if val in _ATTACK_LABEL_TO_MODE:
        return resolve_combat_action_mode(_ATTACK_LABEL_TO_MODE[val])
    if "13" in val:
        return "fixed", 13
    if "10" in val:
        return "fixed", 10
    if "11" in val:
        return "fixed", 11
    if "14" in val:
        return "fixed", 14
    if "(1)" in val or val == "1" or "phổ thông" in val.lower():
        return "fixed", 1
    return "adaptive", 13

STRATAGEMS = {
    0: "Không dùng",
    92: "Kim thiền thoát xác",
    93: "Phản khách vi chủ",
    94: "Quan môn tróc tặc",
    95: "Cầm tặc cầm vương",
    96: "Hủy bỏ trạng thái",
}

BOSS_FLAG = 32  # 0x20: Cờ duy nhất đánh dấu Thất Man BOSS (theo Dipan.SanGuo.Battle.js)


@dataclass
class BattleTroop:
    position: int
    player_name: str
    user_id: int
    general_name: str
    general_id: int
    city_id: int
    formation_id: int
    morale: int
    soldiers: int
    initial_soldiers: int
    flag: int
    is_boss: bool = False
    status: int = 0  # 0: Bình thường, 1: Hỗn loạn, 2/3: Khác
    infantry: int = 0
    cavalry: int = 0
    archers: int = 0
    siege: int = 0
    attack_action: int = 0
    target_id: int = 0
    tactician_id: int = 0
    tactician_name: str = ""

    @classmethod
    def from_raw(cls, raw: list) -> "BattleTroop":
        pos = raw[0] if len(raw) > 0 else 0
        pname = raw[1] if len(raw) > 1 else ""
        uid = raw[2] if len(raw) > 2 else 0
        gname = raw[3] if len(raw) > 3 else ""
        gid = raw[4] if len(raw) > 4 else 0
        cid = raw[6] if len(raw) > 6 else 0
        fid = raw[8] if len(raw) > 8 else 0
        morale = raw[9] if len(raw) > 9 else 0
        status = raw[10] if len(raw) > 10 else 0
        infantry = raw[11] if len(raw) > 11 else 0
        cavalry = raw[12] if len(raw) > 12 else 0
        archers = raw[13] if len(raw) > 13 else 0
        siege = raw[14] if len(raw) > 14 else 0
        attack_action = raw[15] if len(raw) > 15 else 0
        target_id = raw[16] if len(raw) > 16 else 0
        tactician_id = raw[17] if len(raw) > 17 else 0
        tactician_name = str(raw[18]) if len(raw) > 18 and raw[18] else ""
        try:
            flag = int(raw[19] or 0) if len(raw) > 19 else 0
        except (ValueError, TypeError):
            flag = 0

        # Số quân thực tế
        total_army = infantry + cavalry + archers + siege
        if cavalry > 0 or siege > 0:
            soldiers = total_army
            init_soldiers = soldiers
        elif archers > 0 and infantry > 0:
            # Hỗ trợ cả cấu trúc test legacy (raw[11]=quân hiện tại, raw[13]=quân ban đầu)
            # lẫn binh chủng hỗn hợp
            soldiers = raw[11]
            init_soldiers = raw[13] if raw[13] >= raw[11] else total_army
        elif archers > 0:
            soldiers = archers
            init_soldiers = archers
        elif infantry > 0:
            soldiers = infantry
            init_soldiers = infantry
        elif total_army > 0:
            soldiers = total_army
            init_soldiers = soldiers
        else:
            soldiers = raw[11] if len(raw) > 11 else 0
            init_soldiers = soldiers

        # Nhận diện BOSS chiến trường chỉ theo cờ flag == 32 (0x20), không dựa theo tên hay từ khóa.
        is_boss = flag == BOSS_FLAG
        return cls(
            position=pos,
            player_name=pname,
            user_id=uid,
            general_name=gname,
            general_id=gid,
            city_id=cid,
            formation_id=fid,
            morale=morale,
            soldiers=soldiers,
            initial_soldiers=init_soldiers,
            flag=flag,
            is_boss=is_boss,
            status=status,
            infantry=infantry,
            cavalry=cavalry,
            archers=archers,
            siege=siege,
            attack_action=attack_action,
            target_id=target_id,
            tactician_id=tactician_id,
            tactician_name=tactician_name,
        )

    def dominant_soldier_type(self) -> str:
        """Xác định loại binh chủng chiếm đa số của đạo quân."""
        counts = {
            "archers": self.archers,
            "cavalry": self.cavalry,
            "infantry": self.infantry,
            "siege": self.siege,
        }
        max_type = max(counts, key=counts.get)
        if counts[max_type] == 0:
            return "infantry"
        return max_type

    def optimal_action_for_unit(self) -> int:
        """Trả về phương thức tấn công tối ưu theo binh chủng chiếm đa số."""
        dom = self.dominant_soldier_type()
        if dom == "archers":
            return 13  # Hỏa tiễn
        elif dom == "cavalry":
            return 10  # Đột kích
        elif dom in ("infantry", "siege"):
            return 11  # Mãnh công
        return 1  # Tấn công phổ thông


@dataclass
class BattleState:
    ret: int
    site: str
    map_id: int
    bout: int
    bout_left: int
    attack_total: int
    defend_total: int
    attack_wait: int = 0
    defend_wait: int = 0
    is_attacker: bool = True
    our_troops: list[BattleTroop] = field(default_factory=list)
    enemy_troops: list[BattleTroop] = field(default_factory=list)
    boss_troops: list[BattleTroop] = field(default_factory=list)
    is_ended: bool = False

    def controllable_troops(self, current_user_id: int = 0) -> list[BattleTroop]:
        """Trả về các đạo quân phe ta thuộc quyền điều khiển của tài khoản hiện tại."""
        if current_user_id > 0:
            if any(t.user_id > 0 for t in self.our_troops):
                return [t for t in self.our_troops if t.user_id == current_user_id]
        return list(self.our_troops)

    @classmethod
    def from_json(
        cls,
        data: dict,
        current_user_id: int = 0,
        expected_side: Optional[str] = None,
    ) -> "BattleState":
        ret = data.get("ret", -1)
        if ret == 13:
            return cls(
                ret=13,
                site="",
                map_id=0,
                bout=0,
                bout_left=0,
                attack_total=0,
                defend_total=0,
                is_attacker=(expected_side != "defender"),
                is_ended=True,
            )

        all_troops = [BattleTroop.from_raw(raw_t) for raw_t in data.get("troops", [])]

        is_attacker = expected_side != "defender"
        our_troops = []
        enemy_troops = []
        boss_troops = []

        if current_user_id > 0:
            my_attack = [t for t in all_troops if t.position <= 10 and t.user_id == current_user_id]
            my_defend = [t for t in all_troops if t.position > 10 and t.user_id == current_user_id]
            if len(my_defend) > len(my_attack):
                is_attacker = False
            elif len(my_attack) > len(my_defend):
                is_attacker = True
            elif expected_side == "defender":
                is_attacker = False
            elif expected_side == "attacker":
                is_attacker = True
            else:
                is_attacker = True
        elif expected_side == "defender":
            is_attacker = False
        else:
            is_attacker = True

        if not is_attacker:
            our_troops = [t for t in all_troops if t.position > 10]
            enemy_troops = [t for t in all_troops if t.position <= 10]
        else:
            our_troops = [t for t in all_troops if t.position <= 10]
            enemy_troops = [t for t in all_troops if t.position > 10]

        for t in enemy_troops:
            if t.is_boss:
                boss_troops.append(t)

        is_ended = (ret != 0) or len(our_troops) == 0 or len(enemy_troops) == 0
        return cls(
            ret=ret,
            site=data.get("site", ""),
            map_id=data.get("mapid", 0),
            bout=data.get("bout", 1),
            bout_left=data.get("bout_left", 0),
            attack_total=data.get("attack_total", 0),
            defend_total=data.get("defend_total", 0),
            attack_wait=int(data.get("attack_wait", 0) or 0),
            defend_wait=int(data.get("defend_wait", 0) or 0),
            is_attacker=is_attacker,
            our_troops=our_troops,
            enemy_troops=enemy_troops,
            boss_troops=boss_troops,
            is_ended=is_ended,
        )


@dataclass
class GeneralBattleStats:
    general_id: int
    general_name: str
    initial_soldiers: int
    final_soldiers: int
    loss_soldiers: int
    initial_morale: int
    final_morale: int
    loss_morale: int
    formation_name: str = ""


@dataclass
class BattleReport:
    battle_id: int
    site: str
    total_bouts: int
    is_victory: bool
    initial_our_soldiers: int
    final_our_soldiers: int
    our_losses: int
    initial_morale: int
    final_morale: int
    initial_enemy_soldiers: int
    final_enemy_soldiers: int
    enemy_losses: int
    boss_detected: bool = False
    boss_name: str = ""
    general_stats: list[GeneralBattleStats] = field(default_factory=list)
    log_messages: list[str] = field(default_factory=list)


@dataclass
class CombatConfig:
    auto_counter_formation: bool = True
    formation_window_seconds: int = 15  # Đổi trận ở 10~15s cuối hiệp
    attack_action_mode: str = "adaptive"  # "adaptive" | "fixed" | "default"
    fixed_action_id: int = 13  # Mặc định Hỏa tiễn nếu fixed
    target_selection_mode: str = "most_troops"  # "most_troops" | "counter_formation"
    skip_confused_enemy: bool = True
    leave_boss_last: bool = True
    auto_cleanse_confusion: bool = True
    emergency_retreat_threshold: int = 0  # % quân số để rút lui khẩn cấp (0 = tắt)
    offensive_stratagem_id: int = 0  # 0: Không dùng, 93: Phản khách, 95: Cầm tặc...
    focus_fire_ratio: int = 1  # Số tướng đánh 1 mục tiêu (1, 2, 3)
    order_delay_seconds: float = 0.08  # Giãn cách giữa các lệnh OPT.ashx?id=54
    order_retry_attempts: int = 3  # Số lần thử lại khi OPT.ashx?id=54 thất bại tạm thời
    auto_capture_boss: bool = False  # Tự động bắt sống Boss bằng Coin khi sĩ khí < capture_boss_max_morale
    capture_boss_max_morale: int = 60  # Ngưỡng sĩ khí tối đa để kích hoạt Cầm Hoạch (action = 5)
    notification_config: Optional[Any] = None  # Cấu hình NotificationConfig phát cảnh báo đa kênh
    server_id: int = 0
    on_web_event: Optional[Callable[[dict], None]] = None


class BattleEngine:
    def __init__(self, gateway: Any, config: Optional[CombatConfig] = None):
        self.gateway = gateway
        self.config = config or CombatConfig()
        self._general_plan_cache: dict[int, dict[str, int]] = {}
        self._last_orders_incomplete: bool = False
        self._normal_attack_only_generals: set[int] = set()
        self._last_formation_ret: Optional[int] = None
        self._last_world_movement_valid: bool = False

    @staticmethod
    def _parse_resp_json(resp: Any) -> Optional[dict]:
        try:
            data = resp.json()
            return data if isinstance(data, dict) else None
        except ValueError:
            raw = getattr(resp, "text", "") or ""
            m = re.search(r"ret:\s*(\d+)", raw)
            if m and "{" in raw and raw.count(":") == 1:
                return {"ret": int(m.group(1))}
            try:
                fixed = re.sub(r'([{,])\s*([a-zA-Z_]\w*)\s*:', r'\1"\2":', raw)
                parsed = json.loads(fixed)
                return parsed if isinstance(parsed, dict) else None
            except Exception:
                return None

    def _post_gateway(
        self,
        endpoint: str,
        api_id: int,
        payload: Any,
        referer_path: str = "/",
        query_suffix: Optional[str] = None,
    ) -> Optional[dict]:
        referer = f"{self.gateway.base_url}{referer_path}"
        if isinstance(self.gateway, GatewayClient):
            try:
                return self.gateway.call(
                    endpoint,
                    api_id,
                    payload,
                    referer=referer,
                    query_suffix=query_suffix,
                )
            except Exception:
                return None

        gw_call = getattr(self.gateway, "call", None)
        sess = getattr(self.gateway, "session", None)
        if callable(gw_call) and (sess is None or not hasattr(sess, "post")):
            try:
                return gw_call(endpoint, api_id, payload)
            except Exception:
                return None

        headers = self.gateway._headers()
        headers["Referer"] = referer
        headers["Origin"] = self.gateway.base_url
        url = f"{self.gateway.base_url}/GateWay/{endpoint}?id={api_id}"
        if query_suffix:
            url = f"{url}&{query_suffix}"
        mr = getattr(self.gateway, "max_retries", 3)
        max_retries = mr if isinstance(mr, int) else 3
        to = getattr(self.gateway, "timeout", 15)
        timeout = to if isinstance(to, (int, float)) else 15
        for _ in range(max_retries):
            try:
                resp = self.gateway.session.post(
                    url, data=payload, headers=headers, timeout=timeout
                )
                if resp.status_code in (200, 400):
                    return self._parse_resp_json(resp)
            except Exception:
                pass
        return None

    @property
    def current_user_id(self) -> int:
        """Trích xuất user_id của tài khoản hiện tại từ gateway session."""
        raw_uid = getattr(self.gateway, "user_id", None)
        if raw_uid is not None and not isinstance(raw_uid, bool):
            try:
                if isinstance(raw_uid, int) and raw_uid > 0:
                    return raw_uid
                if isinstance(raw_uid, str) and raw_uid.strip().isdigit() and int(raw_uid.strip()) > 0:
                    return int(raw_uid.strip())
            except (ValueError, TypeError):
                pass
        get_uid = getattr(self.gateway, "get_user_id", None)
        if callable(get_uid):
            try:
                uid_val = get_uid()
                if isinstance(uid_val, int) and not isinstance(uid_val, bool) and uid_val > 0:
                    return uid_val
                if isinstance(uid_val, str) and uid_val.strip().isdigit() and int(uid_val.strip()) > 0:
                    return int(uid_val.strip())
            except Exception:
                pass
        session = getattr(self.gateway, "session", None)
        cookies = getattr(session, "cookies", None) if session is not None else None
        if cookies is not None:
            for cookie_name in ("uid", "sg_cur_uid_1"):
                try:
                    val = cookies.get(cookie_name)
                    if val and str(val).isdigit() and int(val) > 0:
                        return int(val)
                except Exception:
                    try:
                        for c in cookies:
                            if getattr(c, "name", "") == cookie_name:
                                cval = getattr(c, "value", "")
                                if cval and str(cval).isdigit() and int(cval) > 0:
                                    return int(cval)
                    except Exception:
                        pass
        return 0

    def get_campaign_status(self) -> Optional[dict]:
        """Lấy thông tin chiến dịch / Thảo Phạt từ Common.ashx?id=3."""
        return self._post_gateway(
            "Common.ashx",
            3,
            "",
            referer_path="/report",
            query_suffix=str(random.random()),
        )

    def get_battle_info(
        self,
        battle_id: int = 0,
        expected_side: Optional[str] = None,
    ) -> Optional[BattleState]:
        """Lấy thông tin chi tiết chiến trường từ OPT.ashx?id=24."""
        data = self._post_gateway(
            "OPT.ashx",
            24,
            {"battleid": str(battle_id), "_": ""},
            referer_path=f"/battle/{battle_id}",
        )
        if isinstance(data, dict):
            return BattleState.from_json(
                data,
                current_user_id=self.current_user_id,
                expected_side=expected_side,
            )
        return None

    def get_battle_tips(self, battle_id: int = 0, last_tips_id: int = 0) -> tuple[int, list[str]]:
        """Lấy nhật ký chiến sự từ OPT.ashx?id=26."""
        data = self._post_gateway(
            "OPT.ashx",
            26,
            {"battleid": str(battle_id), "lasttipsid": str(last_tips_id), "_": ""},
            referer_path=f"/battle/{battle_id}",
        )
        if isinstance(data, dict) and data.get("ret") == 0:
            new_tips_id = data.get("last_tips_id", last_tips_id)
            lines = []
            for tip in data.get("tips", []):
                if len(tip) > 2 and tip[2]:
                    text = str(tip[2]).strip()
                    if text:
                        lines.append(text)
            return new_tips_id, lines
        return last_tips_id, []

    def _send_target_attack(
        self, battle_id: int, pos_id: int, dest_pos_id: int, action: int = 0
    ) -> tuple[bool, Optional[int]]:
        """Gửi 1 lệnh OPT.ashx?id=54 và trả về (thành_công, mã_ret)."""
        payload = {
            "action": str(action),
            "battleid": str(battle_id),
            "destposid": str(dest_pos_id),
            "posid": str(pos_id),
            "_": "",
        }
        data = self._post_gateway(
            "OPT.ashx",
            54,
            payload,
            referer_path=f"/battle/{battle_id}",
        )
        if isinstance(data, dict):
            ret = data.get("ret")
            return (ret == 0), ret
        return False, None

    def change_target_attack(
        self, battle_id: int, pos_id: int, dest_pos_id: int, action: int = 0
    ) -> bool:
        """Ra lệnh tác chiến & đổi mục tiêu qua OPT.ashx?id=54."""
        ok, _ = self._send_target_attack(battle_id, pos_id, dest_pos_id, action=action)
        return ok

    def _change_target_attack_reliable(
        self,
        battle_id: int,
        pos_id: int,
        dest_pos_id: int,
        action: int = 0,
        *,
        max_attempts: int = 3,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> tuple[bool, Optional[int]]:
        """Gửi OPT.ashx?id=54 có thử lại khi lỗi mạng / lỗi tạm thời."""
        attempts = max(1, int(max_attempts))
        last_ret: Optional[int] = None
        for attempt in range(attempts):
            ok, ret = self._send_target_attack(
                battle_id, pos_id, dest_pos_id, action=action
            )
            if ok:
                return True, 0
            last_ret = ret
            if ret in (110, 73, 13) or (ret == 40 and action >= 10):
                return False, ret
            if attempt < attempts - 1:
                sleep_fn(0.1 * (attempt + 1))
        return False, last_ret

    def cast_stratagem(self, battle_id: int, pos_id: int, stratagem_id: int) -> bool:
        """Thi triển mưu kế chiến trường qua OPT.ashx?id=70."""
        payload = {
            "lBattleID": str(battle_id),
            "lDestPosID": str(pos_id),
            "lPlusFunc": str(stratagem_id),
            "_": "",
        }
        data = self._post_gateway(
            "OPT.ashx",
            70,
            payload,
            referer_path=f"/battle/{battle_id}",
        )
        return bool(isinstance(data, dict) and data.get("ret") == 0)

    def can_capture_boss(self, battle_id: int, pos_id: int, dest_pos_id: int) -> dict:
        """Kiểm tra điều kiện bắt BOSS qua Common.ashx?id=71."""
        payload = {
            "battleid": str(battle_id),
            "posid": str(pos_id),
            "destposid": str(dest_pos_id),
            "_": "",
        }
        res = self._post_gateway("Common.ashx", 71, payload, referer_path=f"/battle/{battle_id}")
        return res if isinstance(res, dict) else {"ret": -1}

    def get_general_military_info(
        self,
        general_id: int,
        city_id: int = 0,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> Optional[dict]:
        """Lấy thông tin cấu hình tác chiến của võ tướng từ Common.ashx?id=12 (tối đa 3 lần thử)."""
        cur_city_id = int(city_id or 0)
        tried_zero_fallback = False
        for attempt in range(3):
            payload = {"lGeneralID": str(general_id), "lCityID": str(cur_city_id), "_": ""}
            data = self._post_gateway("Common.ashx", 12, payload, referer_path="/")
            if isinstance(data, dict) and data.get("ret") == 0:
                return data
            ret = data.get("ret") if isinstance(data, dict) else None
            if ret in (110, 73):
                return None
            if ret == 20 and cur_city_id != 0 and not tried_zero_fallback:
                cur_city_id = 0
                tried_zero_fallback = True
            if attempt < 2:
                sleep_fn(0.2)
        return None

    def _send_change_formation(
        self,
        general_id: int,
        formation_id: int,
        ratio_attack: int = 100,
        ratio_pk: int = 0,
        ratio_stra: int = 0,
        withdraw_loss: int = 0,
        withdraw_morale: int = 0,
        battle_id: int = 0,
    ) -> tuple[bool, Optional[int]]:
        """Gửi 1 lệnh OPT.ashx?id=57 và trả về (thành_công, mã_ret)."""
        if ratio_attack + ratio_pk + ratio_stra != 100:
            ratio_attack = 100
            ratio_pk = 0
            ratio_stra = 0

        payload = {
            "lGeneralID": str(general_id),
            "lRatioAttack": str(ratio_attack),
            "lRatioPK": str(ratio_pk),
            "lRatioStra": str(ratio_stra),
            "lBattleArray": str(formation_id),
            "lWithdrawLoss": str(withdraw_loss),
            "lWithdrawMorale": str(withdraw_morale),
            "_": "",
        }
        data = self._post_gateway(
            "OPT.ashx",
            57,
            payload,
            referer_path=f"/battle/{battle_id}",
        )
        if isinstance(data, dict):
            ret = data.get("ret")
            return (ret == 0), ret
        return False, None

    def _change_formation_reliable(
        self,
        general_id: int,
        formation_id: int,
        ratio_attack: int = 100,
        ratio_pk: int = 0,
        ratio_stra: int = 0,
        withdraw_loss: int = 0,
        withdraw_morale: int = 0,
        battle_id: int = 0,
        *,
        max_attempts: int = 3,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> tuple[bool, Optional[int]]:
        """Gửi OPT.ashx?id=57 có thử lại khi lỗi mạng / lỗi tạm thời."""
        attempts = max(1, int(max_attempts))
        last_ret: Optional[int] = None
        for attempt in range(attempts):
            ok, ret = self._send_change_formation(
                general_id,
                formation_id,
                ratio_attack=ratio_attack,
                ratio_pk=ratio_pk,
                ratio_stra=ratio_stra,
                withdraw_loss=withdraw_loss,
                withdraw_morale=withdraw_morale,
                battle_id=battle_id,
            )
            if ok:
                return True, 0
            last_ret = ret
            if ret in (110, 73, 13):
                return False, ret
            if attempt < attempts - 1:
                sleep_fn(0.1 * (attempt + 1))
        return False, last_ret

    def change_formation(
        self,
        general_id: int,
        formation_id: int,
        ratio_attack: int = 100,
        ratio_pk: int = 0,
        ratio_stra: int = 0,
        withdraw_loss: int = 0,
        withdraw_morale: int = 0,
        battle_id: int = 0,
    ) -> bool:
        """Đổi trận hình tướng ta qua OPT.ashx?id=57 (bảo toàn tỷ lệ gốc)."""
        ok, _ = self._send_change_formation(
            general_id,
            formation_id,
            ratio_attack=ratio_attack,
            ratio_pk=ratio_pk,
            ratio_stra=ratio_stra,
            withdraw_loss=withdraw_loss,
            withdraw_morale=withdraw_morale,
            battle_id=battle_id,
        )
        return ok

    def _change_formation_preserving_plan(
        self,
        our: BattleTroop,
        formation_id: int,
        battle_id: int = 0,
        *,
        max_attempts: int = 1,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> bool:
        """Đọc và cache tỷ lệ tác chiến gốc (Common.ashx?id=12) trước khi gửi OPT.ashx?id=57."""
        self._last_formation_ret = None
        if our.general_id <= 0:
            return False

        plan = self._general_plan_cache.get(our.general_id)
        if plan is None:
            info = self.get_general_military_info(
                our.general_id, city_id=our.city_id or 0, sleep_fn=sleep_fn
            )
            if not info:
                return False
            r_att = int(info.get("ratio_attack", 100) or 0)
            r_pk = int(info.get("ratio_PK", 0) or 0)
            r_stra = int(info.get("ratio_stratagem", 0) or 0)
            w_loss = int(info.get("withdraw_loss", 0) or 0)
            w_morale = int(info.get("withdraw_morale", 0) or 0)
            if r_att + r_pk + r_stra != 100:
                r_att, r_pk, r_stra = 100, 0, 0
            plan = {
                "ratio_attack": r_att,
                "ratio_pk": r_pk,
                "ratio_stra": r_stra,
                "withdraw_loss": w_loss,
                "withdraw_morale": w_morale,
            }
            self._general_plan_cache[our.general_id] = plan

        ok, ret = self._change_formation_reliable(
            our.general_id,
            formation_id,
            ratio_attack=plan["ratio_attack"],
            ratio_pk=plan["ratio_pk"],
            ratio_stra=plan["ratio_stra"],
            withdraw_loss=plan["withdraw_loss"],
            withdraw_morale=plan["withdraw_morale"],
            battle_id=battle_id,
            max_attempts=max_attempts,
            sleep_fn=sleep_fn,
        )
        self._last_formation_ret = ret
        return ok

    def pick_counter_formation(
        self,
        our_troop: BattleTroop,
        enemy_troops: list[BattleTroop],
        leave_boss_last: bool = True,
    ) -> tuple[Optional[int], str]:
        """Tính toán trận hình tối ưu bằng Ma trận tương khắc ngũ hành toàn cục 5x5."""
        targets = [t for t in enemy_troops if not (leave_boss_last and t.is_boss)]
        if not targets:
            targets = enemy_troops

        if not targets:
            return None, "Không tìm thấy quân địch"

        # Ưu tiên 1: Mục tiêu đang được chỉ định tấn công (target_id)
        if our_troop.target_id > 0:
            assigned_enemy = next((t for t in targets if t.position == our_troop.target_id), None)
            if assigned_enemy and assigned_enemy.formation_id in COUNTER_MAP:
                chosen = COUNTER_MAP[assigned_enemy.formation_id]
                desc = f"Khắc chế mục tiêu: {assigned_enemy.general_name} [{FORMATION_NAMES.get(assigned_enemy.formation_id, assigned_enemy.formation_id)}]"
                return chosen, desc

        # Ưu tiên 2: Địch đối diện trực tiếp (Công: pos + 10, Thủ: pos - 10)
        opp_pos = our_troop.position + 10 if our_troop.position <= 10 else our_troop.position - 10
        direct_enemy = next((t for t in targets if t.position == opp_pos), None)
        if direct_enemy and direct_enemy.formation_id in COUNTER_MAP:
            chosen = COUNTER_MAP[direct_enemy.formation_id]
            desc = f"Khắc chế đối diện: {direct_enemy.general_name} [{FORMATION_NAMES.get(direct_enemy.formation_id, direct_enemy.formation_id)}]"
            return chosen, desc

        # Ma trận ngũ hành đối kháng toàn cục
        formation_scores = {fid: 0.0 for fid in range(1, 6)}
        formation_counts = {fid: 0 for fid in range(1, 6)}

        for t in targets:
            if 1 <= t.formation_id <= 5:
                formation_counts[t.formation_id] += t.soldiers
                coeff = 0.5 if t.status == 1 else 1.0  # Quân địch hỗn loạn bị giảm trọng số
                weight = t.soldiers * (t.morale / 100.0) * coeff
                for my_fid in range(1, 6):
                    formation_scores[my_fid] += ARRAY_VALUE[my_fid][t.formation_id] * weight

        best_fid = max(formation_scores, key=formation_scores.get)
        top_count = max(formation_counts.values()) if formation_counts else 0

        desc = f"Khắc chế số đông ({top_count} quân): [{FORMATION_NAMES.get(best_fid, best_fid)}]"
        return best_fid, desc

    def assign_combat_orders(
        self,
        state: BattleState,
        battle_id: int = 0,
        config: Optional[CombatConfig] = None,
        on_log: Optional[Callable[[str], None]] = None,
        sleep_fn: Optional[Callable[[float], None]] = None,
    ) -> list[str]:
        """Phân bổ mục tiêu và phương thức tấn công thông minh qua OPT.ashx?id=54."""
        cfg = config or self.config
        sleeper = sleep_fn or time.sleep
        logs = []
        self._last_orders_incomplete = False
        controllable_ours = sorted(
            state.controllable_troops(self.current_user_id),
            key=lambda t: t.position,
        )
        if not controllable_ours or not state.enemy_troops:
            return logs

        # Kiểm tra điều kiện chỉ còn lại duy nhất BOSS
        non_boss_enemies = [e for e in state.enemy_troops if not e.is_boss]
        only_boss_left = bool(state.boss_troops and not non_boss_enemies)

        if only_boss_left and cfg.leave_boss_last:
            boss = state.boss_troops[0]

            # 1. Tự động bắt sống Boss bằng Coin khi sĩ khí < capture_boss_max_morale
            if cfg.auto_capture_boss and boss.morale < cfg.capture_boss_max_morale:
                lead_our = controllable_ours[0]
                chk = self.can_capture_boss(battle_id, lead_our.position, boss.position)
                fee = chk.get("fee", 0) if isinstance(chk, dict) else 0
                ratio = chk.get("ratio", 0) if isinstance(chk, dict) else 0
                ret = chk.get("ret", -1) if isinstance(chk, dict) else -1

                if ret == 30:  # Không đủ Coin
                    fee_msg = (
                        f"      ⚠️ [Bắt sống BOSS] Không đủ Coin ({fee} Coin) để bắt Boss [{boss.general_name}]. "
                        f"Chuyển toàn quân sang thế Phòng ngự."
                    )
                    if on_log:
                        on_log(fee_msg)
                    logs.append(fee_msg)
                    for our in controllable_ours:
                        self.change_target_attack(battle_id, our.position, boss.position, action=3)
                        our.attack_action = 3
                        our.target_id = boss.position
                    return logs

                ok = self.change_target_attack(battle_id, lead_our.position, boss.position, action=5)
                if ok:
                    lead_our.attack_action = 5
                    lead_our.target_id = boss.position
                    cap_msg = (
                        f"      🎯 [Cầm Hoạch] Tướng [{lead_our.general_name}] thi triển lệnh Bắt sống BOSS [{boss.general_name}] "
                        f"bằng Coin (Chi phí: {fee} Coin, Tỷ lệ: {ratio}%)!"
                    )
                    if on_log:
                        on_log(cap_msg)
                    logs.append(cap_msg)

                # Chuyển các tướng còn lại sang phòng ngự (action = 3) để tránh sát thương làm chết Boss
                for our in controllable_ours[1:]:
                    if our.attack_action != 3 or our.target_id != boss.position:
                        ok3 = self.change_target_attack(battle_id, our.position, boss.position, action=3)
                        if ok3:
                            our.attack_action = 3
                            our.target_id = boss.position
                            def_msg = f"      🛡️ [Bảo toàn BOSS] Tướng [{our.general_name}] chuyển thế Phòng ngự (3) yểm trợ"
                            if on_log:
                                on_log(def_msg)
                            logs.append(def_msg)
                return logs

            # 2. Tự động bắt nhưng sĩ khí còn cao (>= capture_boss_max_morale): Duy trì bào mòn sĩ khí
            elif cfg.auto_capture_boss and boss.morale >= cfg.capture_boss_max_morale:
                for our in controllable_ours:
                    act = 1  # Tấn công thường để hạ sĩ khí
                    ok = self.change_target_attack(battle_id, our.position, boss.position, action=act)
                    if ok:
                        our.attack_action = act
                        our.target_id = boss.position
                        wear_msg = (
                            f"      ⚔️ [Bào mòn BOSS] Sĩ khí Boss [{boss.general_name}] còn cao ({boss.morale}% >= {cfg.capture_boss_max_morale}%). "
                            f"Tướng [{our.general_name}] tấn công hạ sĩ khí..."
                        )
                        if on_log:
                            on_log(wear_msg)
                        logs.append(wear_msg)
                return logs

            # 3. Mặc định leave_boss_last: Cô lập BOSS, chuyển toàn bộ quân ta về thế Phòng ngự (3)
            for our in controllable_ours:
                if our.attack_action != 3 or our.target_id != boss.position:
                    ok = self.change_target_attack(battle_id, our.position, boss.position, action=3)
                    if ok:
                        our.attack_action = 3
                        our.target_id = boss.position
                        msg = (
                            f"      🛡️ [Bắt sống BOSS] Tướng [{our.general_name}] "
                            f"chuyển thế Phòng ngự (3) đối diện BOSS [{boss.general_name}]"
                        )
                        if on_log:
                            on_log(msg)
                        logs.append(msg)
            return logs

        # Danh sách mục tiêu hợp lệ
        valid_targets = [e for e in state.enemy_troops if not (cfg.leave_boss_last and e.is_boss)]
        if not valid_targets:
            valid_targets = state.enemy_troops

        # Sắp xếp mục tiêu: ưu tiên đạo quân chưa bị hỗn loạn, sau đó tới quân số lớn nhất, rồi vị trí
        def _target_priority(e: BattleTroop) -> tuple[int, int, int]:
            is_confused = 1 if (e.status == 1 and cfg.skip_confused_enemy) else 0
            return (is_confused, -e.soldiers, e.position)

        sorted_targets = sorted(valid_targets, key=_target_priority)

        sent_count = 0
        failed_orders: list[tuple[BattleTroop, BattleTroop, int, Optional[int]]] = []

        # Phân bổ tướng ta vào mục tiêu
        for idx, our in enumerate(controllable_ours):
            target_idx = (idx // max(1, cfg.focus_fire_ratio)) % len(sorted_targets)
            target = sorted_targets[target_idx]

            # Xác định action
            if cfg.attack_action_mode == "adaptive":
                action = our.optimal_action_for_unit()
            elif cfg.attack_action_mode == "fixed" and cfg.fixed_action_id > 0:
                action = cfg.fixed_action_id
            else:
                action = 1  # Phổ thông

            if (
                action >= 10
                and our.tactician_id == 0
                and our.general_id in self._normal_attack_only_generals
            ):
                action = 1

            # Gửi lệnh nếu mục tiêu hoặc phương thức thay đổi
            if our.target_id != target.position or our.attack_action != action:
                if sent_count > 0 and cfg.order_delay_seconds > 0:
                    sleeper(cfg.order_delay_seconds)
                sent_count += 1
                ok, last_ret = self._change_target_attack_reliable(
                    battle_id,
                    our.position,
                    target.position,
                    action=action,
                    max_attempts=cfg.order_retry_attempts,
                    sleep_fn=sleeper,
                )
                if not ok and action >= 10 and last_ret not in (110, 73, 13):
                    # Tướng không có mưu sĩ đi kèm (tactician_id == 0) không dùng được chiêu 10..14 -> lùi về Tấn công phổ thông (1)
                    first_ret = last_ret
                    ok, last_ret = self._change_target_attack_reliable(
                        battle_id,
                        our.position,
                        target.position,
                        action=1,
                        max_attempts=cfg.order_retry_attempts,
                        sleep_fn=sleeper,
                    )
                    if ok:
                        if first_ret == 40 and our.tactician_id == 0 and our.general_id > 0:
                            self._normal_attack_only_generals.add(our.general_id)
                        action = 1
                if ok:
                    our.target_id = target.position
                    our.attack_action = action
                    action_name = ATTACK_ACTIONS.get(action, f"Chiêu {action}")
                    msg = (
                        f"      🎯 Tướng [{our.general_name}] ({our.dominant_soldier_type()}) "
                        f"ra đòn [{action_name}] nhắm vào [{target.general_name}] (vị trí {target.position})"
                    )
                    if on_log:
                        on_log(msg)
                    logs.append(msg)
                else:
                    failed_orders.append((our, target, action, last_ret))

        if failed_orders:
            still_failed: list[tuple[BattleTroop, BattleTroop, int, Optional[int]]] = []
            if not any(r in (110, 73, 13) for _, _, _, r in failed_orders):
                if cfg.order_delay_seconds > 0:
                    sleeper(0.15)
                for f_idx, (our, target, action, _) in enumerate(failed_orders):
                    if f_idx > 0 and cfg.order_delay_seconds > 0:
                        sleeper(cfg.order_delay_seconds)
                    ok, last_ret = self._send_target_attack(
                        battle_id, our.position, target.position, action=action
                    )
                    if not ok and action >= 10 and last_ret not in (110, 73, 13):
                        first_ret = last_ret
                        ok, last_ret = self._send_target_attack(
                            battle_id, our.position, target.position, action=1
                        )
                        if ok:
                            if first_ret == 40 and our.tactician_id == 0 and our.general_id > 0:
                                self._normal_attack_only_generals.add(our.general_id)
                            action = 1
                    if ok:
                        our.target_id = target.position
                        our.attack_action = action
                        action_name = ATTACK_ACTIONS.get(action, f"Chiêu {action}")
                        msg = (
                            f"      🎯 Tướng [{our.general_name}] ({our.dominant_soldier_type()}) "
                            f"ra đòn [{action_name}] nhắm vào [{target.general_name}] (vị trí {target.position})"
                        )
                        if on_log:
                            on_log(msg)
                        logs.append(msg)
                    else:
                        still_failed.append((our, target, action, last_ret))
            else:
                still_failed = failed_orders

            if still_failed:
                self._last_orders_incomplete = True
                for our, target, action, last_ret in still_failed:
                    warn_msg = (
                        f"      ⚠️ Không chỉnh được tấn công cho [{our.general_name}] "
                        f"(ô {our.position} -> địch [{target.general_name}] ô {target.position}, "
                        f"chiêu {action}, ret={last_ret})"
                    )
                    if on_log:
                        on_log(warn_msg)
                    logs.append(warn_msg)

        return logs

    def execute_stratagems(
        self,
        state: BattleState,
        battle_id: int = 0,
        config: Optional[CombatConfig] = None,
        on_log: Optional[Callable[[str], None]] = None,
    ) -> list[str]:
        """Phân tầng thi triển mưu lược chiến trường qua OPT.ashx?id=70."""
        cfg = config or self.config
        logs = []
        for our in state.controllable_troops(self.current_user_id):
            # 1. Phản xạ tự giải Hỗn loạn (mưu kế 96)
            if cfg.auto_cleanse_confusion and our.status == 1:
                ok = self.cast_stratagem(battle_id, our.position, 96)
                if ok:
                    our.status = 0
                    msg = (
                        f"      ✨ Tướng [{our.general_name}] tự động thi triển mưu kế "
                        f"[Hủy bỏ trạng thái (96)], giải phóng Hỗn loạn!"
                    )
                    if on_log:
                        on_log(msg)
                    logs.append(msg)
                continue

            # 2. Rút lui khẩn cấp (mưu kế 92) khi quân số < ngưỡng an toàn
            if cfg.emergency_retreat_threshold > 0 and our.initial_soldiers > 0:
                health_pct = (our.soldiers / our.initial_soldiers) * 100
                if health_pct < cfg.emergency_retreat_threshold:
                    ok = self.cast_stratagem(battle_id, our.position, 92)
                    if ok:
                        msg = (
                            f"      🚨 Tướng [{our.general_name}] quân số rơi xuống {health_pct:.1f}% "
                            f"(< {cfg.emergency_retreat_threshold}%), kích hoạt [Kim thiền thoát xác (92)] rút lui an toàn!"
                        )
                        if on_log:
                            on_log(msg)
                        logs.append(msg)
                    continue

            # 3. Mưu kế chủ động ở hiệp 1 (93, 94, 95...)
            if state.bout == 1 and cfg.offensive_stratagem_id > 0:
                s_name = STRATAGEMS.get(cfg.offensive_stratagem_id, f"Mưu kế {cfg.offensive_stratagem_id}")
                ok = self.cast_stratagem(battle_id, our.position, cfg.offensive_stratagem_id)
                if ok:
                    msg = f"      📜 [Hiệp 1] Tướng [{our.general_name}] chủ động thi triển mưu kế [{s_name}]!"
                    if on_log:
                        on_log(msg)
                    logs.append(msg)

        return logs

    @staticmethod
    def _safe_int(val: Any, default: int = 0) -> int:
        try:
            return int(val)
        except (ValueError, TypeError):
            return default

    def _find_bases_for_generals(self, generals: list[int]) -> list[int]:
        if not generals:
            return []
        wanted = {int(g) for g in generals if g}
        page_official = getattr(self.gateway, "page_official", None)
        if not callable(page_official):
            return []
        resp32 = call_read_fn(
            lambda: page_official(2),
            validator=lambda r: isinstance(r.get("list"), list),
            max_attempts=3,
            retry_delay=0.3,
            gateway=self.gateway,
            log_label="/api/city/pageofficial",
        )
        if not isinstance(resp32, dict) or "list" not in resp32:
            return []
        bases: list[int] = []
        for entry in resp32.get("list", []):
            if not isinstance(entry, list) or len(entry) < 5:
                continue
            base_id = self._safe_int(entry[0])
            g_list = entry[4] if isinstance(entry[4], list) else []
            for g in g_list:
                if isinstance(g, list) and g:
                    gid = self._safe_int(g[0])
                    if gid in wanted and base_id not in bases:
                        bases.append(base_id)
        return bases

    def _resolve_tids_to_check(self, generals: list[int], origin_id: int = 0) -> list[int]:
        tids_to_check: list[int] = [origin_id] if origin_id else []
        if generals:
            for b in self._find_bases_for_generals(generals):
                if b not in tids_to_check:
                    tids_to_check.append(b)
        if 0 not in tids_to_check:
            tids_to_check.append(0)
        return tids_to_check

    def inspect_world_movements(
        self,
        generals: list[int],
        origin_id: int = 0,
        cached_tids: Optional[list[int]] = None,
    ) -> tuple[Optional[int], Optional[BattleState], Optional[int]]:
        """Kiểm tra quân đội thế giới qua Common.ashx?id=40 và Common.ashx?id=4.

        Trả về bộ 3:
        - active_battle_id: Mã chiến trường thực tế (nếu tướng trong danh sách đang giao chiến).
        - prefetched_state: Trạng thái chiến trường lấy sẵn (nếu đã gọi OPT.ashx?id=24 để xác minh).
        - outbound_march_left: Số giây còn lại của đạo quân đang hành quân tới mục tiêu (goto), hoặc None.
        """
        wanted = {int(g) for g in generals if g}
        tids_to_check = (
            list(cached_tids)
            if cached_tids is not None
            else self._resolve_tids_to_check(generals, origin_id=origin_id)
        )

        march_left: Optional[int] = None
        self._last_world_movement_valid = False

        for idx, tid in enumerate(tids_to_check):
            resp40 = self._post_gateway(
                "Common.ashx", 40, {"tid": str(tid), "_": ""}, referer_path="/"
            )
            if not resp40 or resp40.get("ret", 0) != 0:
                continue
            if "battle" in resp40 or "goto" in resp40:
                self._last_world_movement_valid = True
            if idx == 0 and "battle" not in resp40 and "goto" not in resp40:
                # Server mock đơn giản không mô phỏng Common.ashx?id=40 -> kiểm tra c4 fallback bên dưới
                pass

            battles = resp40.get("battle") or []
            for b in battles:
                if not isinstance(b, list) or not b:
                    continue
                raw_bid = self._safe_int(b[0])
                if raw_bid <= 0:
                    continue

                c4 = self._post_gateway(
                    "Common.ashx", 4, {"lBattleID": str(raw_bid), "_": ""}, referer_path="/"
                )
                real_bid = (
                    self._safe_int(c4.get("battle_id"), raw_bid)
                    if isinstance(c4, dict) and c4.get("battle_id")
                    else raw_bid
                )

                myside = c4.get("myside") if isinstance(c4, dict) else None
                if isinstance(myside, list) and myside:
                    matched = False
                    for row in myside:
                        if not isinstance(row, list):
                            continue
                        row_gids: set[int] = set()
                        if len(row) > 13:
                            gid13 = self._safe_int(row[13])
                            if gid13 > 0:
                                row_gids.add(gid13)
                        if len(row) > 4 and isinstance(row[1], str):
                            gid4 = self._safe_int(row[4])
                            if gid4 > 0:
                                row_gids.add(gid4)
                        if not wanted or (row_gids & wanted):
                            matched = True
                            break
                    if matched:
                        return real_bid, None, None
                    continue

                # Fallback khi myside trống: kiểm tra trực tiếp OPT.ashx?id=24
                st = self.get_battle_info(real_bid)
                if st and not st.is_ended:
                    if not wanted or any(t.general_id in wanted for t in st.our_troops):
                        return real_bid, st, None

            gotos = resp40.get("goto") or []
            for p in gotos:
                if not isinstance(p, list) or len(p) < 8:
                    continue
                # Trong barracks_ot.js: p[1] == 12 là đạo quân đang triệu hồi quay về (召回)
                if len(p) >= 14 and self._safe_int(p[1]) == 12:
                    continue

                gen_pairs = None
                if len(p) > 8 and isinstance(p[8], list):
                    gen_pairs = p[8]
                elif isinstance(p[7], list):
                    gen_pairs = p[7]

                march_gids: set[int] = set()
                if gen_pairs is not None:
                    for pair in gen_pairs:
                        if isinstance(pair, list) and pair:
                            gid = self._safe_int(pair[0])
                            if gid > 0:
                                march_gids.add(gid)

                if not wanted or (march_gids & wanted):
                    raw13 = self._safe_int(p[13], -1) if len(p) > 13 else -1
                    raw12 = self._safe_int(p[12], -1) if len(p) > 12 else -1
                    if 0 <= raw13 < 86400:
                        rem = raw13
                    elif 0 <= raw12 < 86400:
                        rem = raw12
                    else:
                        rem = 3
                    rem = max(0, rem)
                    if march_left is None or rem < march_left:
                        march_left = rem

            if march_left is not None:
                break

        # Fallback kiểm tra Common.ashx?id=4 với lBattleID="0" (nếu chưa thấy battle/goto trong Common.ashx?id=40)
        if march_left is None:
            c4_fallback = self._post_gateway(
                "Common.ashx", 4, {"lBattleID": "0", "_": ""}, referer_path="/"
            )
            if isinstance(c4_fallback, dict) and c4_fallback.get("ret", 0) == 0:
                bid4 = self._safe_int(c4_fallback.get("battle_id"))
                if bid4 > 0:
                    myside4 = c4_fallback.get("myside")
                    if isinstance(myside4, list) and myside4:
                        matched = False
                        for row in myside4:
                            if not isinstance(row, list):
                                continue
                            row_gids = set()
                            if len(row) > 13:
                                gid13 = self._safe_int(row[13])
                                if gid13 > 0:
                                    row_gids.add(gid13)
                            if len(row) > 4 and isinstance(row[1], str):
                                gid4 = self._safe_int(row[4])
                                if gid4 > 0:
                                    row_gids.add(gid4)
                            if not wanted or (row_gids & wanted):
                                matched = True
                                break
                        if matched:
                            return bid4, None, None
                    else:
                        st = self.get_battle_info(bid4)
                        if st and not st.is_ended:
                            if not wanted or any(t.general_id in wanted for t in st.our_troops):
                                return bid4, st, None

        return None, None, march_left

    def wait_and_track_world_battle(
        self,
        generals: list[int],
        origin_id: int = 0,
        on_log: Optional[Callable[[str], None]] = None,
        on_boss_alert: Optional[Callable[[str], None]] = None,
        on_battle_found: Optional[Callable[[int], None]] = None,
        on_state: Optional[Callable[[BattleState], None]] = None,
        stop_event: Optional[Any] = None,
        sleep_fn: Callable[[float], None] = time.sleep,
        config: Optional[CombatConfig] = None,
        max_wait_polls: int = 120,
        initial_grace_polls: int = 0,
    ) -> Optional[BattleReport]:
        """Tự động phát hiện chiến trường thế giới (hoặc chờ hành quân goto tới nơi) rồi vào điều khiển."""
        cfg = config or self.config
        polls = 0
        arrival_polls = 0
        initial_polls = 0
        was_marching = False
        cached_tids = self._resolve_tids_to_check(generals, origin_id=origin_id)
        while polls < max_wait_polls:
            if stop_event and stop_event.is_set():
                return None

            bid, prefetched_state, march_left = self.inspect_world_movements(
                generals=generals, origin_id=origin_id, cached_tids=cached_tids
            )
            if bid is not None:
                if on_battle_found:
                    on_battle_found(bid)
                if on_log:
                    on_log(
                        f"⚔️ Phát hiện chiến trường đang diễn ra (ID: {bid}), tự động vào chỉ huy & chỉnh trận hình..."
                    )
                return self.track_battle(
                    battle_id=bid,
                    on_log=on_log,
                    on_boss_alert=on_boss_alert,
                    auto_counter=cfg.auto_counter_formation,
                    leave_boss_last=cfg.leave_boss_last,
                    stop_event=stop_event,
                    sleep_fn=sleep_fn,
                    config=cfg,
                    initial_state=prefetched_state,
                    on_state=on_state,
                    expected_our_count=min(10, len(generals)) if generals else None,
                )

            if march_left is not None:
                was_marching = True
                arrival_polls = 0
                if on_log:
                    if march_left <= 5:
                        on_log(f"⚡ Quân ta sắp tới nơi (còn ~{march_left}s), chuẩn bị tiếp chiến...")
                    else:
                        on_log(f"⏳ Quân ta đang hành quân tới mục tiêu (còn ~{march_left}s)...")
                if march_left > 15:
                    wait_sec = min(15.0, float(march_left - 5))
                else:
                    wait_sec = min(5.0, max(1.0, float(march_left)))
                sleep_fn(wait_sec)
                polls += 1
                continue

            # Khi quân vừa tới nơi (was_marching) và chuyển sang hiệp đầu:
            # Server có thể mất 1-3 nhịp để khởi tạo chiến trường -> Thăm dò thêm trong grace window
            if was_marching and arrival_polls < 5:
                arrival_polls += 1
                if on_log and arrival_polls == 1:
                    on_log("⚔️ Quân ta đã tới vị trí mục tiêu, đang kết nối chiến trường...")
                sleep_fn(1.5)
                polls += 1
                continue

            if (
                not was_marching
                and self._last_world_movement_valid
                and initial_polls < max(0, int(initial_grace_polls))
            ):
                initial_polls += 1
                sleep_fn(1.0)
                polls += 1
                continue

            return None
        return None

    def track_battle(
        self,
        battle_id: int = 0,
        on_log: Optional[Callable[[str], None]] = None,
        on_boss_alert: Optional[Callable[[str], None]] = None,
        auto_counter: Optional[bool] = None,
        leave_boss_last: Optional[bool] = None,
        max_bouts: int = 30,
        stop_event: Optional[Any] = None,
        sleep_fn: Callable[[float], None] = time.sleep,
        config: Optional[CombatConfig] = None,
        initial_state: Optional[BattleState] = None,
        on_state: Optional[Callable[[BattleState], None]] = None,
        expected_our_count: Optional[int] = None,
        expected_side: Optional[str] = None,
    ) -> BattleReport:
        """Theo dõi diễn biến trận đánh qua từng hiệp và chỉ huy tác chiến toàn diện."""
        cfg = config or self.config
        if auto_counter is not None:
            cfg.auto_counter_formation = auto_counter
        if leave_boss_last is not None:
            cfg.leave_boss_last = leave_boss_last

        initial_our_soldiers = 0
        initial_enemy_soldiers = 0
        initial_soldiers_map: dict[int, int] = {}
        prev_soldiers_map: dict[int, int] = {}
        last_soldiers_map: dict[int, int] = {}
        general_names_map: dict[int, str] = {}
        last_formation_map: dict[int, int] = {}

        initial_morale: dict[int, int] = {}
        prev_morale: dict[int, int] = {}
        last_morale: dict[int, int] = {}

        last_our_soldiers = 0
        last_enemy_soldiers = 0
        bouts_count = 0
        site_name = ""
        boss_detected = False
        boss_name = ""
        last_tips_id = 0
        last_processed_bout = 0
        last_our_positions: set[int] = set()
        last_enemy_positions: set[int] = set()
        transition_retries = 0
        initial_check_attempts = 0
        logs: list[str] = []
        formation_switched_positions: set[int] = set()
        formation_failed_counts: dict[int, int] = {}
        bout1_wave_polls = 0

        def _register_new_troops(st: BattleState) -> None:
            nonlocal initial_our_soldiers, last_our_soldiers
            for t in st.our_troops:
                if t.general_id not in initial_soldiers_map:
                    init_s = t.initial_soldiers or t.soldiers
                    initial_soldiers_map[t.general_id] = init_s
                    prev_soldiers_map[t.general_id] = init_s
                    last_soldiers_map[t.general_id] = t.soldiers
                    initial_morale[t.general_id] = t.morale
                    prev_morale[t.general_id] = t.morale
                    last_morale[t.general_id] = t.morale
                    general_names_map[t.general_id] = t.general_name
                    last_formation_map[t.general_id] = t.formation_id
                    initial_our_soldiers += init_s
                    last_our_soldiers += t.soldiers

        def _needs_mid_bout_recheck(st: BattleState) -> bool:
            my_troops = st.controllable_troops(self.current_user_id)
            if self._last_orders_incomplete:
                return True
            if any(t.target_id == 0 for t in my_troops):
                return True
            if (
                st.bout == 1
                and expected_our_count is not None
                and len(my_troops) < expected_our_count
            ):
                return True
            if (st.is_attacker and st.attack_wait > 0) or (
                not st.is_attacker and st.defend_wait > 0
            ):
                return True
            return False

        def _log(msg: str):
            if on_log:
                on_log(msg)
            logs.append(msg)

        bouts_attempted = 0
        pending_initial_state = initial_state
        while bouts_attempted < max_bouts:
            if stop_event and stop_event.is_set():
                break

            if pending_initial_state is not None:
                state = pending_initial_state
                pending_initial_state = None
            elif expected_side is not None:
                state = self.get_battle_info(battle_id, expected_side=expected_side)
            else:
                state = self.get_battle_info(battle_id)
            if state is None or state.is_ended:
                if battle_id == 0 and bouts_count == 0 and initial_check_attempts < 10:
                    campaign = self.get_campaign_status()
                    if campaign:
                        c_status = campaign.get("status", 0)
                        curr = campaign.get("current", [])
                        countdown = curr[1] if len(curr) > 1 else 0
                        if c_status == 1:
                            _log(f"      ⏳ Quân ta đang di chuyển tới chiến trường (còn {countdown}s)...")
                            sleep_fn(min(5.0, max(1.0, float(countdown))))
                            initial_check_attempts += 1
                            continue
                        elif c_status == 2:
                            _log("      ⏳ Đang kết nối vào chiến trường...")
                            sleep_fn(2.0)
                            initial_check_attempts += 1
                            continue
                elif battle_id == 0 and bouts_count > 0 and transition_retries < 3:
                    campaign = self.get_campaign_status()
                    if campaign and campaign.get("status") == 2:
                        transition_retries += 1
                        sleep_fn(2.0)
                        continue
                break

            # Khi phát hiện hiệp đấu mới
            if state.bout != last_processed_bout:
                bouts_attempted += 1
                bouts_count = state.bout
                site_name = state.site or site_name
                last_processed_bout = state.bout
                transition_retries = 0
                formation_switched_positions = set()
                formation_failed_counts = {}
                bout1_wave_polls = 0

                curr_our_soldiers = sum(t.soldiers for t in state.our_troops)
                curr_enemy_soldiers = sum(t.soldiers for t in state.enemy_troops)

                if initial_our_soldiers == 0 and curr_our_soldiers > 0:
                    initial_our_soldiers = sum(
                        t.initial_soldiers or t.soldiers for t in state.our_troops
                    )
                    initial_enemy_soldiers = sum(
                        t.initial_soldiers or t.soldiers for t in state.enemy_troops
                    )
                    for t in state.our_troops:
                        init_s = t.initial_soldiers or t.soldiers
                        initial_soldiers_map[t.general_id] = init_s
                        prev_soldiers_map[t.general_id] = init_s
                        initial_morale[t.general_id] = t.morale
                        prev_morale[t.general_id] = t.morale

                last_our_soldiers = curr_our_soldiers
                last_enemy_soldiers = curr_enemy_soldiers

                for t in state.our_troops:
                    last_soldiers_map[t.general_id] = t.soldiers
                    last_morale[t.general_id] = t.morale
                    general_names_map[t.general_id] = t.general_name
                    last_formation_map[t.general_id] = t.formation_id

                # Phát hiện BOSS
                if state.boss_troops and not boss_detected:
                    boss_detected = True
                    boss = state.boss_troops[0]
                    boss_name = boss.general_name
                    extra = " Đang giữ lại để người chơi vào bắt sống!" if cfg.leave_boss_last else ""
                    alert_msg = f"🐉 PHÁT HIỆN BOSS [{boss_name}] tại vị trí {boss.position}!{extra}"
                    if on_boss_alert:
                        on_boss_alert(alert_msg)
                    if not on_boss_alert or on_boss_alert != on_log:
                        _log(alert_msg)

                    # Bắn thông báo đa kênh bất đồng bộ (Desktop Toast & Telegram)
                    try:
                        from .coords import coords_from_mid
                        from .notifications import dispatch_boss_alert

                        coords = coords_from_mid(state.map_id) if state.map_id else None
                        srv_id = getattr(cfg, "server_id", 0) or getattr(self.gateway, "server_id", 0)
                        dispatch_boss_alert(
                            boss_name=boss_name,
                            position=boss.position,
                            site=site_name,
                            battle_id=battle_id,
                            server_id=srv_id,
                            map_coords=coords,
                            config=getattr(cfg, "notification_config", None),
                            on_log=_log,
                            on_web_event=getattr(cfg, "on_web_event", None),
                        )
                    except Exception as e:
                        logger.debug(f"Lỗi kích hoạt thông báo đa kênh: {e}")

                _log(f"   ⚔️ [Chiến trường - Hiệp {state.bout}]")

                # 1. Thực thi Mưu lược chiến trường (OPT 70)
                self.execute_stratagems(state, battle_id, cfg, _log)

                # 2. Phân bổ mục tiêu và phương án tấn công (OPT 54)
                self.assign_combat_orders(state, battle_id, cfg, _log)

                last_our_positions = {t.position for t in state.our_troops}
                last_enemy_positions = {t.position for t in state.enemy_troops}

                if on_state:
                    on_state(state)

                # 3. Ghi log diễn biến hiệp đấu
                enemy_killed = max(0, initial_enemy_soldiers - curr_enemy_soldiers)
                gens_detail = []
                for t in state.our_troops:
                    base_s = initial_soldiers_map.get(t.general_id, t.soldiers)
                    loss = max(0, base_s - t.soldiers)
                    round_loss = max(
                        0, prev_soldiers_map.get(t.general_id, t.soldiers) - t.soldiers
                    )
                    init_m = initial_morale.get(t.general_id, t.morale)
                    m_diff = t.morale - init_m
                    m_diff_str = f" ({m_diff:+d})" if m_diff != 0 else ""
                    loss_str = f"-{loss}"
                    if round_loss > 0:
                        loss_str += f" (hiệp này: -{round_loss})"
                    fname = FORMATION_NAMES.get(t.formation_id, f"Trận {t.formation_id}")
                    status_str = " ⚠️[Hỗn loạn]" if t.status == 1 else ""
                    gens_detail.append(
                        f"[{t.general_name} ({fname}){status_str}]: {t.soldiers}/{base_s} quân (Thiệt hại: {loss_str}) | Sĩ khí: {t.morale}/100{m_diff_str}"
                    )

                for g_line in gens_detail:
                    _log(f"      🛡️ Phe ta: {g_line}")

                enemy_detail = []
                for e in state.enemy_troops:
                    efname = FORMATION_NAMES.get(e.formation_id, f"Trận {e.formation_id}")
                    boss_tag = " 👑[BOSS]" if e.is_boss else ""
                    confused_tag = " ⚠️[Hỗn loạn]" if e.status == 1 else ""
                    enemy_detail.append(
                        f"{e.general_name}{boss_tag}{confused_tag} ({e.soldiers} quân, {efname}, Sĩ khí: {e.morale})"
                    )
                enemy_str = ", ".join(enemy_detail)
                _log(
                    f"      🎯 Phe địch: Còn {curr_enemy_soldiers}/{initial_enemy_soldiers} quân "
                    f"(Đã tiêu diệt: {enemy_killed} quân) | Đội hình: {enemy_str}"
                )

                for t in state.our_troops:
                    prev_soldiers_map[t.general_id] = t.soldiers
                    prev_morale[t.general_id] = t.morale
            else:
                curr_our_pos = {t.position for t in state.our_troops}
                curr_enemy_pos = {t.position for t in state.enemy_troops}
                if (
                    curr_our_pos != last_our_positions
                    or curr_enemy_pos != last_enemy_positions
                    or self._last_orders_incomplete
                    or any(
                        t.target_id == 0
                        for t in state.controllable_troops(self.current_user_id)
                    )
                ):
                    _register_new_troops(state)
                    last_our_positions = curr_our_pos
                    last_enemy_positions = curr_enemy_pos
                    self.execute_stratagems(state, battle_id, cfg, _log)
                    self.assign_combat_orders(state, battle_id, cfg, _log)
                    if on_state:
                        on_state(state)

            # Lấy nhật ký chiến sự
            last_tips_id, new_tips = self.get_battle_tips(battle_id, last_tips_id)
            for tip_text in new_tips:
                _log(f"      📜 {tip_text}")

            wait_time = state.bout_left if (state.bout_left and 0 < state.bout_left < 180) else 5
            _log(f"      ⏳ Đếm ngược kết thúc hiệp {state.bout}: còn ~{wait_time}s...")

            def _try_switch_formations(curr_left: int) -> None:
                if not cfg.auto_counter_formation or curr_left > cfg.formation_window_seconds:
                    return
                pending_ours = [
                    t
                    for t in sorted(
                        state.controllable_troops(self.current_user_id),
                        key=lambda x: x.position,
                    )
                    if t.position not in formation_switched_positions
                    and formation_failed_counts.get(t.position, 0) < 2
                ]
                if not pending_ours:
                    return
                changed = False
                sent_57 = 0
                for our in pending_ours:
                    opt_fid, desc = self.pick_counter_formation(
                        our, state.enemy_troops, leave_boss_last=cfg.leave_boss_last
                    )
                    if not opt_fid or opt_fid == our.formation_id:
                        formation_switched_positions.add(our.position)
                        continue
                    if sent_57 > 0 and cfg.order_delay_seconds > 0:
                        sleep_fn(cfg.order_delay_seconds)
                    sent_57 += 1
                    ok = self._change_formation_preserving_plan(
                        our,
                        opt_fid,
                        battle_id=battle_id,
                        max_attempts=cfg.order_retry_attempts,
                        sleep_fn=sleep_fn,
                    )
                    if ok:
                        _log(
                            f"   🔄 [Cửa sổ cuối hiệp {state.bout} (~{curr_left}s)] Tướng [{our.general_name}] "
                            f"đổi sang {FORMATION_NAMES.get(opt_fid, opt_fid)} ({desc})"
                        )
                        our.formation_id = opt_fid
                        last_formation_map[our.general_id] = opt_fid
                        formation_switched_positions.add(our.position)
                        changed = True
                    else:
                        formation_failed_counts[our.position] = (
                            formation_failed_counts.get(our.position, 0) + 1
                        )
                        _log(
                            f"      ⚠️ Không đổi được trận hình cho [{our.general_name}] "
                            f"(ô {our.position}, ret={self._last_formation_ret})"
                        )
                        if self._last_formation_ret in (110, 73, 13):
                            break
                if changed and on_state:
                    on_state(state)

            # Nếu vào trận khi thời gian còn lại đã nằm trong cửa sổ cuối hiệp -> đổi trận ngay lập tức
            _try_switch_formations(wait_time)

            # Vòng lặp đếm ngược và kiểm tra Cửa Sổ Đổi Trận Cuối Hiệp
            elapsed = 0.0
            last_tips_poll = 0.0
            last_state_poll = 0.0
            step = 3.0 if wait_time > 10 else 1.5
            while elapsed < wait_time:
                if stop_event and stop_event.is_set():
                    break
                sleep_sec = min(step, wait_time - elapsed)
                sleep_fn(sleep_sec)
                elapsed += sleep_sec

                curr_left = max(0, wait_time - int(elapsed))

                if curr_left >= 1:
                    my_troops_now = state.controllable_troops(self.current_user_id)
                    poll_interval = (
                        3.0
                        if state.bout == 1
                        and (
                            (
                                expected_our_count is not None
                                and len(my_troops_now) < expected_our_count
                            )
                            or (len(state.our_troops) < 10 and bout1_wave_polls < 3)
                        )
                        else 5.0
                    )
                    bout1_wave_check = (
                        state.bout == 1
                        and len(state.our_troops) < 10
                        and wait_time > 3
                        and bout1_wave_polls < 3
                        and (elapsed - last_state_poll >= 3.0)
                    )
                    pending_check = _needs_mid_bout_recheck(state) and (
                        elapsed - last_state_poll >= poll_interval
                    )
                    if pending_check or bout1_wave_check:
                        last_state_poll = elapsed
                        if bout1_wave_check:
                            bout1_wave_polls += 1
                        refreshed = (
                            self.get_battle_info(battle_id, expected_side=expected_side)
                            if expected_side is not None
                            else self.get_battle_info(battle_id)
                        )
                        if refreshed is not None and not refreshed.is_ended:
                            if refreshed.bout != state.bout:
                                pending_initial_state = refreshed
                                break
                            state = refreshed
                            new_our_pos = {t.position for t in state.our_troops}
                            new_enemy_pos = {t.position for t in state.enemy_troops}
                            if (
                                new_our_pos != last_our_positions
                                or new_enemy_pos != last_enemy_positions
                                or self._last_orders_incomplete
                                or any(
                                    t.target_id == 0
                                    for t in state.controllable_troops(self.current_user_id)
                                )
                            ):
                                _register_new_troops(state)
                                if (
                                    state.bout == 1
                                    and new_our_pos != last_our_positions
                                    and len(state.our_troops) < 10
                                ):
                                    bout1_wave_polls = 0
                                last_our_positions = new_our_pos
                                last_enemy_positions = new_enemy_pos
                                self.execute_stratagems(state, battle_id, cfg, _log)
                                self.assign_combat_orders(state, battle_id, cfg, _log)
                                if on_state:
                                    on_state(state)

                # Đổi trận hình ở cửa sổ cuối hiệp (bout_left <= formation_window_seconds)
                _try_switch_formations(curr_left)

                if elapsed < wait_time and (elapsed - last_tips_poll >= 10.0 or wait_time <= 10):
                    last_tips_poll = elapsed
                    last_tips_id, new_tips = self.get_battle_tips(battle_id, last_tips_id)
                    for tip_text in new_tips:
                        _log(f"      📜 {tip_text}")

        # Hoàn tất trận đấu
        last_tips_id, new_tips = self.get_battle_tips(battle_id, last_tips_id)
        for tip_text in new_tips:
            _log(f"      📜 {tip_text}")

        is_victory = (last_our_soldiers > 0 and last_enemy_soldiers == 0) or (
            bouts_count > 0 and last_our_soldiers > 0
        )
        if bouts_count > 0 and last_our_soldiers > 0:
            last_enemy_soldiers = 0
            total_enemy_killed = initial_enemy_soldiers
        else:
            total_enemy_killed = max(0, initial_enemy_soldiers - last_enemy_soldiers)

        total_our_loss = max(0, initial_our_soldiers - last_our_soldiers)
        loss_pct = (
            round((total_our_loss / initial_our_soldiers * 100), 1)
            if initial_our_soldiers > 0
            else 0
        )
        kill_pct = (
            round((total_enemy_killed / initial_enemy_soldiers * 100), 1)
            if initial_enemy_soldiers > 0
            else 100
        )

        final_morale = (
            sum(last_morale.values()) // max(1, len(last_morale)) if last_morale else 0
        )
        init_morale = (
            sum(initial_morale.values()) // max(1, len(initial_morale)) if initial_morale else 0
        )
        morale_diff = final_morale - init_morale
        morale_diff_str = f"{morale_diff:+d}" if morale_diff != 0 else "0"

        gen_stats_list: list[GeneralBattleStats] = []
        for gid, init_s in initial_soldiers_map.items():
            fin_s = last_soldiers_map.get(gid, init_s)
            loss_s = max(0, init_s - fin_s)
            init_m = initial_morale.get(gid, 100)
            fin_m = last_morale.get(gid, init_m)
            loss_m = init_m - fin_m
            gname = general_names_map.get(gid, str(gid))
            fname = FORMATION_NAMES.get(last_formation_map.get(gid, 0), "Chưa rõ")
            gen_stats_list.append(
                GeneralBattleStats(
                    general_id=gid,
                    general_name=gname,
                    initial_soldiers=init_s,
                    final_soldiers=fin_s,
                    loss_soldiers=loss_s,
                    initial_morale=init_m,
                    final_morale=fin_m,
                    loss_morale=loss_m,
                    formation_name=fname,
                )
            )

        if bouts_count > 0:
            vic_title = (
                "🏆 [KẾT QUẢ CHIẾN ĐẤU] CHIẾN THẮNG!"
                if is_victory
                else "🏁 [KẾT QUẢ CHIẾN ĐẤU] TRẬN ĐẤU KẾT THÚC"
            )
            _log("   ==================================================")
            _log(f"   {vic_title} (Sau {bouts_count} hiệp giao chiến)")
            _log("   🛡️ THIỆT HẠI QUÂN TA:")
            _log(
                f"      - Tổng quân số: {last_our_soldiers}/{initial_our_soldiers} quân "
                f"(Thiệt hại: -{total_our_loss} quân, -{loss_pct}%)"
            )
            _log(
                f"      - Sĩ khí trung bình: {final_morale}/100 "
                f"(Ban đầu: {init_morale}/100, Biến động: {morale_diff_str})"
            )
            for gs in gen_stats_list:
                g_loss_pct = (
                    round((gs.loss_soldiers / gs.initial_soldiers * 100), 1)
                    if gs.initial_soldiers > 0
                    else 0
                )
                _log(
                    f"      👉 Tướng [{gs.general_name}]: Quân số {gs.final_soldiers}/{gs.initial_soldiers} "
                    f"(Thiệt hại: -{gs.loss_soldiers} quân, -{g_loss_pct}%) | Sĩ khí: {gs.final_morale}/100 (Giảm: -{gs.loss_morale})"
                )
            _log("   💀 KẾT QUẢ TIÊU DIỆT ĐỊCH:")
            _log(
                f"      - Đã tiêu diệt: {total_enemy_killed}/{initial_enemy_soldiers} quân ({kill_pct}%) "
                f"| Địch còn sống: {last_enemy_soldiers} quân"
            )
            if boss_detected:
                boss_status = (
                    "ĐÃ TIÊU DIỆT"
                    if last_enemy_soldiers == 0
                    else "CÒN SỐNG (SẴN SÀNG BẮT SỐNG)"
                )
                _log(f"   🐉 BOSS CHIẾN TRƯỜNG: [{boss_name}] -> Trạng thái: {boss_status}")
            _log("   ==================================================")

        return BattleReport(
            battle_id=battle_id,
            site=site_name,
            total_bouts=bouts_count,
            is_victory=is_victory,
            initial_our_soldiers=initial_our_soldiers,
            final_our_soldiers=last_our_soldiers,
            our_losses=total_our_loss,
            initial_morale=init_morale,
            final_morale=final_morale,
            initial_enemy_soldiers=initial_enemy_soldiers,
            final_enemy_soldiers=last_enemy_soldiers,
            enemy_losses=total_enemy_killed,
            boss_detected=boss_detected,
            boss_name=boss_name,
            general_stats=gen_stats_list,
            log_messages=logs,
        )


# Alias tương thích ngược
BattleController = BattleEngine
