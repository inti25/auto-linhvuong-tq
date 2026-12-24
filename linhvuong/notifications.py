"""Mô-đun thông báo đa kênh (Desktop Toast, Sound, Telegram Bot).

Chịu trách nhiệm:
- Phát Windows Desktop Toast Notification native không phụ thuộc thư viện bên ngoài.
- Phát âm thanh chuông cảnh báo hệ thống (winsound.MessageBeep).
- Gửi tin nhắn cảnh báo tới Telegram Bot API khi có cấu hình bot_token và chat_id.
- Cơ chế chống lặp (Deduplication) để mỗi BOSS trên mỗi chiến trường chỉ báo 1 lần duy nhất.
- Chạy bất đồng bộ đa luồng (daemon thread) không gây nghẽn tiến trình tác chiến hoặc giao diện.
"""

import html
import json
import logging
import platform
import subprocess
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Optional, Set, Tuple

import requests

from .i18n import translate_npc_troop_name

logger = logging.getLogger("linhvuong.notifications")
_ = platform.system()  # Warm platform uname cache before tests patch subprocess.Popen

# Bộ nhớ chống lặp: (battle_id, boss_position) -> đã thông báo
_notified_boss_keys: Set[Tuple[int, int]] = set()
_notified_system_keys: Set[Tuple[str, str]] = set()
EQUIPMENT_SHORTAGE_ALERT_COOLDOWN_SECONDS = 1800.0
_notified_equipment_keys: dict[Tuple[str, int, int, Tuple[int, ...]], float] = {}
# Bộ nhớ chống lặp viếng thăm: (account_key, gid) -> general_name đang hiện diện
_active_general_visits: dict[Tuple[str, int], str] = {}
ALLIANCE_DEFENSE_ALERT_TTL_SECONDS = 86400.0 * 7
_notified_alliance_defense_keys: dict[Tuple[str, str, str, str], float] = {}
_lock = threading.Lock()


def clear_alliance_defense_alerts(account_key: Optional[str] = None) -> None:
    """Xóa bộ nhớ chống lặp cảnh báo Thủ Quận / Thủ Huyện Liên Minh."""
    with _lock:
        if account_key is None:
            _notified_alliance_defense_keys.clear()
            return
        for k in list(_notified_alliance_defense_keys):
            if k[0] == account_key:
                _notified_alliance_defense_keys.pop(k, None)


def should_emit_alliance_defense_alert(
    account_key: str,
    event_key: str,
    stage_or_kind: str,
    milestone: str,
) -> bool:
    """Đánh dấu cảnh báo theo khóa chống lặp; trả True nếu chưa từng phát."""
    key = (str(account_key or ""), str(event_key or ""), str(stage_or_kind or ""), str(milestone or ""))
    now = time.time()
    with _lock:
        if len(_notified_alliance_defense_keys) > 500:
            cutoff = now - ALLIANCE_DEFENSE_ALERT_TTL_SECONDS
            for old_k, ts in list(_notified_alliance_defense_keys.items()):
                if ts < cutoff:
                    _notified_alliance_defense_keys.pop(old_k, None)
        if key in _notified_alliance_defense_keys:
            return False
        _notified_alliance_defense_keys[key] = now
        return True


def reset_notified_bosses() -> None:
    """Xóa bộ nhớ đệm chống lặp (phục vụ test suites hoặc khởi động lại phiên)."""
    with _lock:
        _notified_boss_keys.clear()
        _notified_system_keys.clear()
        _notified_equipment_keys.clear()
        _active_general_visits.clear()
        _notified_alliance_defense_keys.clear()


def reset_system_alert(account_key: str, event_type: Optional[str] = None) -> None:
    """Xóa trạng thái chống lặp cảnh báo hệ thống sau khi người dùng đã xử lý (ví dụ giải Captcha)."""
    with _lock:
        if event_type is None:
            for k in list(_notified_system_keys):
                if k[0] == account_key:
                    _notified_system_keys.discard(k)
            for k in list(_active_general_visits):
                if k[0] == account_key:
                    _active_general_visits.pop(k, None)
        else:
            _notified_system_keys.discard((account_key, event_type))


def clear_general_visit_alerts(account_key: str) -> None:
    """Xóa bộ nhớ chống lặp Danh tướng viếng thăm cho tài khoản khi tắt theo dõi hoặc hủy phiên."""
    with _lock:
        for k in list(_active_general_visits):
            if k[0] == account_key:
                _active_general_visits.pop(k, None)


def reset_equipment_shortage_alerts(
    account_key: Optional[str] = None,
    city_id: Optional[int] = None,
    soldier_type: Optional[int] = None,
) -> None:
    """Xóa trạng thái chống lặp cảnh báo hết quân giới khi đã bổ sung đủ hoặc reset phiên."""
    with _lock:
        if account_key is None and city_id is None and soldier_type is None:
            _notified_equipment_keys.clear()
            return
        for k in list(_notified_equipment_keys):
            if account_key is not None and k[0] != account_key:
                continue
            if city_id is not None and k[1] != int(city_id):
                continue
            if soldier_type is not None and k[2] != int(soldier_type):
                continue
            _notified_equipment_keys.pop(k, None)


@dataclass
class NotificationConfig:
    desktop_enabled: bool = True
    sound_enabled: bool = True
    web_enabled: bool = True
    telegram_enabled: bool = False
    telegram_alert_captcha: bool = True
    telegram_alert_disconnect: bool = True
    telegram_alert_general_visit: bool = True
    alliance_defense_alert_enabled: bool = True
    telegram_alert_alliance_defense: bool = True
    attack_alert_enabled: bool = True
    attack_alert_pvp_only: bool = False
    attack_check_interval_minutes: int = 5
    equipment_shortage_alert_enabled: bool = True
    boss_alert_enabled: bool = True
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""

    @staticmethod
    def _parse_attack_interval(val: Any) -> int:
        try:
            iv = int(str(val).strip())
        except (ValueError, TypeError):
            return 5
        return max(1, min(60, iv))

    def __post_init__(self) -> None:
        self.desktop_enabled = bool(self.desktop_enabled)
        self.sound_enabled = bool(self.sound_enabled)
        self.web_enabled = bool(self.web_enabled)
        self.telegram_enabled = bool(self.telegram_enabled)
        self.telegram_alert_captcha = bool(self.telegram_alert_captcha)
        self.telegram_alert_disconnect = bool(self.telegram_alert_disconnect)
        self.telegram_alert_general_visit = bool(self.telegram_alert_general_visit)
        self.alliance_defense_alert_enabled = bool(self.alliance_defense_alert_enabled)
        self.telegram_alert_alliance_defense = bool(self.telegram_alert_alliance_defense)
        self.attack_alert_enabled = bool(self.attack_alert_enabled)
        self.attack_alert_pvp_only = bool(self.attack_alert_pvp_only)
        self.attack_check_interval_minutes = self._parse_attack_interval(self.attack_check_interval_minutes)
        self.equipment_shortage_alert_enabled = bool(self.equipment_shortage_alert_enabled)
        self.boss_alert_enabled = bool(self.boss_alert_enabled)
        self.telegram_bot_token = str(self.telegram_bot_token or "").strip()
        self.telegram_chat_id = str(self.telegram_chat_id or "").strip()

    @classmethod
    def from_dict(cls, data: dict) -> "NotificationConfig":
        if not isinstance(data, dict):
            return cls()
        return cls(
            desktop_enabled=bool(data.get("desktop_enabled", True)),
            sound_enabled=bool(data.get("sound_enabled", True)),
            web_enabled=bool(data.get("web_enabled", True)),
            telegram_enabled=bool(data.get("telegram_enabled", False)),
            telegram_alert_captcha=bool(data.get("telegram_alert_captcha", True)),
            telegram_alert_disconnect=bool(data.get("telegram_alert_disconnect", True)),
            telegram_alert_general_visit=bool(data.get("telegram_alert_general_visit", True)),
            alliance_defense_alert_enabled=bool(data.get("alliance_defense_alert_enabled", True)),
            telegram_alert_alliance_defense=bool(data.get("telegram_alert_alliance_defense", True)),
            attack_alert_enabled=bool(data.get("attack_alert_enabled", True)),
            attack_alert_pvp_only=bool(data.get("attack_alert_pvp_only", False)),
            attack_check_interval_minutes=cls._parse_attack_interval(
                data.get("attack_check_interval_minutes", 5)
            ),
            equipment_shortage_alert_enabled=bool(data.get("equipment_shortage_alert_enabled", True)),
            boss_alert_enabled=bool(data.get("boss_alert_enabled", True)),
            telegram_bot_token=str(data.get("telegram_bot_token", "") or "").strip(),
            telegram_chat_id=str(data.get("telegram_chat_id", "") or "").strip(),
        )

    def to_dict(self) -> dict:
        return {
            "desktop_enabled": self.desktop_enabled,
            "sound_enabled": self.sound_enabled,
            "web_enabled": self.web_enabled,
            "telegram_enabled": self.telegram_enabled,
            "telegram_alert_captcha": self.telegram_alert_captcha,
            "telegram_alert_disconnect": self.telegram_alert_disconnect,
            "telegram_alert_general_visit": self.telegram_alert_general_visit,
            "alliance_defense_alert_enabled": self.alliance_defense_alert_enabled,
            "telegram_alert_alliance_defense": self.telegram_alert_alliance_defense,
            "attack_alert_enabled": self.attack_alert_enabled,
            "attack_alert_pvp_only": self.attack_alert_pvp_only,
            "attack_check_interval_minutes": self.attack_check_interval_minutes,
            "equipment_shortage_alert_enabled": self.equipment_shortage_alert_enabled,
            "boss_alert_enabled": self.boss_alert_enabled,
            "telegram_bot_token": self.telegram_bot_token,
            "telegram_chat_id": self.telegram_chat_id,
        }


def play_alert_sound() -> None:
    """Phát âm thanh chuông cảnh báo hệ thống qua winsound (Windows)."""
    if platform.system().lower() != "windows":
        return
    try:
        import winsound

        winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
    except Exception as e:
        logger.debug(f"Không thể phát âm thanh cảnh báo: {e}")


def send_desktop_toast(title: str, message: str, sound: bool = True) -> bool:
    """Hiển thị Windows Desktop Toast Notification qua PowerShell Native."""
    if sound:
        play_alert_sound()

    if platform.system().lower() != "windows":
        logger.info(f"[{title}] {message}")
        return False

    # Làm sạch ký tự nháy kép hoặc xuống dòng để truyền an toàn vào PowerShell
    safe_title = title.replace('"', '""').replace("'", "''").replace("\r", " ").replace("\n", " ")
    safe_msg = message.replace('"', '""').replace("'", "''").replace("\r", " ").replace("\n", " ")

    ps_code = f"""
try {{
    [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
    $template = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02)
    $textNodes = $template.GetElementsByTagName('text')
    $textNodes.Item(0).AppendChild($template.CreateTextNode('{safe_title}')) | Out-Null
    $textNodes.Item(1).AppendChild($template.CreateTextNode('{safe_msg}')) | Out-Null
    $toast = [Windows.UI.Notifications.ToastNotification]::new($template)
    [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('LinhVuong').Show($toast)
}} catch {{}}
"""
    try:
        subprocess.Popen(
            ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps_code],
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        return True
    except Exception as e:
        logger.debug(f"Lỗi gửi Windows Desktop Toast: {e}")
        return False


def send_telegram_message(
    bot_token: str,
    chat_id: str,
    message: str,
    timeout: float = 6.0,
) -> tuple[bool, str]:
    """Gửi tin nhắn thông báo tới Telegram Bot."""
    token = bot_token.strip()
    cid = chat_id.strip()
    if not token or not cid:
        return False, "Thiếu Telegram Bot Token hoặc Chat ID"

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {
        "chat_id": cid,
        "text": message,
        "parse_mode": "HTML",
        "disable_web_page_preview": False,
    }
    try:
        resp = requests.post(url, json=payload, timeout=timeout)
        if resp.status_code == 200:
            return True, "Gửi tin nhắn Telegram thành công!"
        try:
            err_data = resp.json()
            desc = err_data.get("description", resp.text)
        except Exception:
            desc = resp.text
        return False, f"Telegram API lỗi (HTTP {resp.status_code}): {desc}"
    except requests.exceptions.Timeout:
        return False, "Hết thời gian chờ kết nối tới Telegram API (Timeout)"
    except Exception as e:
        return False, f"Không thể kết nối tới Telegram: {e}"


def dispatch_boss_alert(
    boss_name: str,
    position: int = 11,
    site: str = "Chiến trường",
    battle_id: int = 0,
    server_id: int = 0,
    map_coords: Optional[Tuple[int, int]] = None,
    config: Optional[NotificationConfig] = None,
    on_log: Optional[Callable[[str], None]] = None,
    bypass_dedup: bool = False,
    on_web_event: Optional[Callable[[dict], None]] = None,
    **kwargs,
) -> bool:
    """Điều phối thông báo BOSS đa kênh bất đồng bộ kèm cơ chế chống lặp (Deduplication)."""
    if "boss_position" in kwargs:
        position = kwargs["boss_position"]
    cfg = config or NotificationConfig()
    is_test_ping = bool(bypass_dedup) or battle_id == 9999
    if not is_test_ping and not cfg.boss_alert_enabled:
        return False
    key = (battle_id, position)

    if not is_test_ping:
        with _lock:
            if key in _notified_boss_keys:
                return False  # Đã thông báo cho Boss này trên chiến trường này
            _notified_boss_keys.add(key)

    coords_str = f"({map_coords[0]}, {map_coords[1]})" if map_coords else ""
    srv = server_id if server_id > 0 else 53
    battle_url = f"http://sg{srv}.dipan.com/battle/{battle_id}"

    # Định dạng tin nhắn văn bản
    plain_title = f"🐉 PHÁT HIỆN BOSS [{boss_name}]!"
    plain_body = f"Ô {position} | {site} {coords_str}\nLink: {battle_url}"

    telegram_msg = (
        f"🐉 <b>[Linh Vương] PHÁT HIỆN BOSS CHIẾN TRƯỜNG!</b>\n"
        f"👑 <b>Boss:</b> {boss_name} (Vị trí: Ô {position})\n"
        f"🗺️ <b>Thế lực:</b> {site} {coords_str}\n"
        f"⚔️ <b>Chiến trường:</b> <a href=\"{battle_url}\">{battle_url}</a>\n"
        f"🛡️ <i>Bot đang chuyển thế thủ để giữ Boss an toàn!</i>"
    )

    if on_log:
        try:
            on_log(f"🔔 [THÔNG BÁO] Phát hiện BOSS [{boss_name}] tại vị trí {position} ({site})! Đang phát cảnh báo đa kênh...")
        except Exception:
            pass

    if on_web_event and cfg.web_enabled:
        try:
            on_web_event({
                "kind": "boss",
                "title": plain_title,
                "body": plain_body,
                "sound": cfg.sound_enabled,
                "battle_id": battle_id,
                "battle_url": battle_url,
            })
        except Exception:
            pass

    def _worker():
        # 1. Desktop Toast & Sound
        if cfg.desktop_enabled:
            send_desktop_toast(plain_title, plain_body, sound=cfg.sound_enabled)
        elif cfg.sound_enabled:
            play_alert_sound()

        # 2. Telegram Webhook
        if cfg.telegram_enabled and cfg.telegram_bot_token and cfg.telegram_chat_id:
            ok, res_msg = send_telegram_message(
                bot_token=cfg.telegram_bot_token,
                chat_id=cfg.telegram_chat_id,
                message=telegram_msg,
            )
            if not ok and on_log:
                try:
                    on_log(f"⚠️ [Telegram] {res_msg}")
                except Exception:
                    pass

    t = threading.Thread(target=_worker, name="BossNotificationWorker", daemon=True)
    t.start()
    return True


def dispatch_system_alert(
    event_type: str,
    account_key: str,
    title: str,
    message: str,
    config: Optional[NotificationConfig] = None,
    on_log: Optional[Callable[[str], None]] = None,
    on_web_event: Optional[Callable[[dict], None]] = None,
    bypass_dedup: bool = False,
) -> bool:
    """Phát cảnh báo sự kiện hệ thống (CaptchaRequired, mất kết nối/proxy) qua Web & Telegram."""
    cfg = config or NotificationConfig()
    if not bypass_dedup:
        dedup_key = (account_key, event_type)
        with _lock:
            if dedup_key in _notified_system_keys:
                return False
            _notified_system_keys.add(dedup_key)

    if on_web_event and cfg.web_enabled:
        try:
            on_web_event({
                "kind": event_type,
                "account_key": account_key,
                "title": title,
                "body": message,
                "sound": cfg.sound_enabled,
            })
        except Exception:
            pass

    should_telegram = (
        cfg.telegram_enabled
        and cfg.telegram_bot_token
        and cfg.telegram_chat_id
        and (
            (event_type == "captcha" and cfg.telegram_alert_captcha)
            or (event_type == "disconnect" and cfg.telegram_alert_disconnect)
            or event_type not in ("captcha", "disconnect")
        )
    )
    if not should_telegram:
        return True

    icon = "⚠️" if event_type == "captcha" else "🔴"
    telegram_msg = (
        f"{icon} <b>[Linh Vương] {title}</b>\n"
        f"👤 <b>Tài khoản:</b> {account_key}\n"
        f"📝 {message}"
    )

    def _worker():
        ok, res_msg = send_telegram_message(
            bot_token=cfg.telegram_bot_token,
            chat_id=cfg.telegram_chat_id,
            message=telegram_msg,
        )
        if not ok and on_log:
            try:
                on_log(f"⚠️ [Telegram] {res_msg}")
            except Exception:
                pass

    threading.Thread(target=_worker, name="SystemNotificationWorker", daemon=True).start()
    return True


_VN_TZ = timezone(timedelta(hours=7))


def format_duration_hms(seconds: int) -> str:
    """Định dạng thời lượng (giây) thành HH:MM:SS (hoặc MM:SS nếu dưới 1 giờ)."""
    s = max(0, int(seconds))
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    if h > 0:
        return f"{h:02d}:{m:02d}:{sec:02d}"
    return f"{m:02d}:{sec:02d}"


def _format_attack_forces(attack: Any) -> str:
    gens = list(getattr(attack, "generals", None) or [])
    gen_names = [str(g[1] or f"Tướng #{g[0]}").strip() for g in gens if g]
    parts: list[str] = []
    if gen_names:
        parts.append(", ".join(gen_names))
    inf = int(getattr(attack, "infantry", -1))
    cav = int(getattr(attack, "cavalry", -1))
    arc = int(getattr(attack, "archers", -1))
    sie = int(getattr(attack, "siege", -1))
    if any(v >= 0 for v in (inf, cav, arc, sie)):
        fmt = lambda v: f"{v:,}" if v >= 0 else "?"
        parts.append(f"Bộ {fmt(inf)} / Kỵ {fmt(cav)} / Cung {fmt(arc)} / Xe {fmt(sie)}")
    return " | ".join(parts) if parts else "Chưa lộ"


def dispatch_attack_alert(
    *,
    account_key: str,
    server_id: int = 0,
    stage: str = "initial",
    attack: Optional[Any] = None,
    battle: Optional[Any] = None,
    config: Optional[NotificationConfig] = None,
    on_log: Optional[Callable[[str], None]] = None,
    on_web_event: Optional[Callable[[dict], None]] = None,
) -> bool:
    """Điều phối cảnh báo quân tấn công (initial / urgent / battle) qua Thông Báo Đa Kênh."""
    cfg = config or NotificationConfig()
    srv = int(server_id) if int(server_id or 0) > 0 else 53
    acc_label = account_key or f"S{srv}"

    if stage == "battle" and battle is not None:
        title = "⚔️ ĐANG GIAO CHIẾN TẠI CĂN CỨ!"
        b_prefix = "[Trại]" if getattr(battle, "target_is_camp", False) else "[Thành]"
        b_name = getattr(battle, "target_base_name", "") or f"ID {getattr(battle, 'target_base_id', 0)}"
        bx = int(getattr(battle, "target_x", 0) or 0)
        by = int(getattr(battle, "target_y", 0) or 0)
        b_coords = f" ({bx}, {by})" if (bx or by) else ""
        target_label = f"{b_prefix} {b_name}{b_coords}"

        attackers = [str(x).strip() for x in (getattr(battle, "attackers", None) or []) if str(x).strip()]
        attacker_label = ", ".join(attackers) if attackers else "Địch đang giao chiến"
        next_left = int(getattr(battle, "next_round_left", 0) or 0)
        battle_id = int(getattr(battle, "battle_id", 0) or 0)
        battle_url = getattr(battle, "battle_url", "") or f"http://sg{srv}.dipan.com/battle/{battle_id}"

        plain_body = (
            f"Tài khoản: {acc_label} | Căn cứ: {target_label}\n"
            f"Địch: {attacker_label} | Hiệp tiếp theo: {format_duration_hms(next_left)}\n"
            f"Link: {battle_url}"
        )
        telegram_msg = (
            f"⚔️ <b>[Linh Vương] ĐANG GIAO CHIẾN TẠI CĂN CỨ!</b>\n"
            f"👤 <b>Tài khoản:</b> {html.escape(acc_label)}\n"
            f"🏰 <b>Căn cứ:</b> {html.escape(target_label)}\n"
            f"🎯 <b>Địch:</b> {html.escape(attacker_label)}\n"
            f"⏱️ <b>Hiệp tiếp theo:</b> {format_duration_hms(next_left)}\n"
            f"🔗 <b>Chiến trường:</b> <a href=\"{html.escape(battle_url)}\">{html.escape(battle_url)}</a>"
        )
        log_line = (
            f"⚔️ [QUÂN TẤN CÔNG] {target_label} đang giao chiến ({attacker_label})! "
            f"Chiến trường: {battle_url}"
        )
    elif attack is not None:
        title = (
            "🚨 KHẨN CẤP: QUÂN ĐỊCH SẮP TỚI (≤ 5 PHÚT)!"
            if stage == "urgent"
            else "🚨 CẢNH BÁO QUÂN TẤN CÔNG!"
        )
        b_prefix = "[Trại]" if getattr(attack, "target_is_camp", False) else "[Thành]"
        b_name = getattr(attack, "target_base_name", "") or f"ID {getattr(attack, 'target_base_id', 0)}"
        bx = int(getattr(attack, "target_x", 0) or 0)
        by = int(getattr(attack, "target_y", 0) or 0)
        b_coords = f" ({bx}, {by})" if (bx or by) else ""
        target_label = f"{b_prefix} {b_name}{b_coords}"

        is_pvp = bool(getattr(attack, "is_pvp", False))
        raw_src = str(getattr(attack, "source_name", "") or "Quân địch")
        src_name = translate_npc_troop_name(raw_src) if not is_pvp else raw_src
        sx = int(getattr(attack, "source_x", 0) or 0)
        sy = int(getattr(attack, "source_y", 0) or 0)
        atk_name = str(getattr(attack, "attacker_name", "") or "").strip()
        if is_pvp and atk_name:
            attacker_label = f"[PvP] {atk_name} — {src_name} ({sx}, {sy})"
        elif is_pvp:
            attacker_label = f"[PvP] {src_name} ({sx}, {sy})"
        else:
            attacker_label = f"[NPC] {src_name} ({sx}, {sy})"

        forces_label = _format_attack_forces(attack)
        now_ep = time.time()
        rem = int(attack.current_remaining_seconds(now_epoch=now_ep)) if hasattr(attack, "current_remaining_seconds") else int(getattr(attack, "remaining_seconds", 0) or 0)
        arr_ep = float(getattr(attack, "arrival_epoch", 0.0) or 0.0) or (now_ep + rem)
        eta_str = datetime.fromtimestamp(arr_ep, tz=_VN_TZ).strftime("%H:%M:%S")
        time_label = f"Còn {format_duration_hms(rem)} (dự kiến ~{eta_str})"
        battle_url = ""

        plain_body = (
            f"Tài khoản: {acc_label} | Căn cứ: {target_label}\n"
            f"Kẻ tấn công: {attacker_label}\n"
            f"Quân lực: {forces_label}\n"
            f"Thời gian: {time_label}"
        )
        header_tg = (
            "🚨 <b>[Linh Vương] KHẨN CẤP: QUÂN ĐỊCH SẮP TỚI!</b>"
            if stage == "urgent"
            else "🚨 <b>[Linh Vương] CẢNH BÁO QUÂN TẤN CÔNG!</b>"
        )
        telegram_msg = (
            f"{header_tg}\n"
            f"👤 <b>Tài khoản:</b> {html.escape(acc_label)}\n"
            f"🏰 <b>Căn cứ bị đánh:</b> {html.escape(target_label)}\n"
            f"🏴 <b>Kẻ tấn công:</b> {html.escape(attacker_label)}\n"
            f"🪖 <b>Quân lực:</b> {html.escape(forces_label)}\n"
            f"⏳ <b>Thời gian:</b> {html.escape(time_label)}"
        )
        tag = "KHẨN CẤP" if stage == "urgent" else "CẢNH BÁO"
        log_line = (
            f"🚨 [{tag} QUÂN TẤN CÔNG] {attacker_label} đang tiến đánh {target_label} | "
            f"{time_label} | Quân lực: {forces_label}"
        )
    else:
        return False

    if on_log:
        try:
            on_log(log_line)
        except Exception:
            pass

    if on_web_event and cfg.web_enabled:
        try:
            on_web_event({
                "kind": "attack",
                "stage": stage,
                "account_key": acc_label,
                "title": title,
                "body": plain_body,
                "sound": cfg.sound_enabled,
                "battle_url": battle_url,
            })
        except Exception:
            pass

    def _worker():
        if cfg.desktop_enabled:
            send_desktop_toast(title, plain_body, sound=cfg.sound_enabled)
        elif cfg.sound_enabled:
            play_alert_sound()

        if cfg.telegram_enabled and cfg.telegram_bot_token and cfg.telegram_chat_id:
            ok, res_msg = send_telegram_message(
                bot_token=cfg.telegram_bot_token,
                chat_id=cfg.telegram_chat_id,
                message=telegram_msg,
            )
            if not ok and on_log:
                try:
                    on_log(f"⚠️ [Telegram] {res_msg}")
                except Exception:
                    pass

    threading.Thread(target=_worker, name="AttackNotificationWorker", daemon=True).start()
    return True


def dispatch_equipment_shortage_alert(
    *,
    account_key: str,
    event: Any,
    config: Optional[NotificationConfig] = None,
    on_log: Optional[Callable[[str], None]] = None,
    on_web_event: Optional[Callable[[dict], None]] = None,
    bypass_dedup: bool = False,
    cooldown_seconds: float = EQUIPMENT_SHORTAGE_ALERT_COOLDOWN_SECONDS,
    now_fn: Callable[[], float] = time.monotonic,
) -> bool:
    """Phát Thông Báo Đa Kênh khi Thành hết/thiếu quân giới lúc biên chế (ret=42)."""
    cfg = config or NotificationConfig()
    if not cfg.equipment_shortage_alert_enabled or event is None:
        return False

    city_id = int(getattr(event, "city_id", 0) or 0)
    city_name = str(getattr(event, "city_name", "") or "").strip()
    general_id = int(getattr(event, "general_id", 0) or 0)
    general_name = str(getattr(event, "general_name", "") or "").strip()
    soldier_type = int(getattr(event, "soldier_type", 0) or 0)
    requested = int(getattr(event, "requested", 0) or 0)
    provisioned = int(getattr(event, "provisioned", 0) or 0)
    missing_troops = int(getattr(event, "missing_troops", 0) or 0)
    items = tuple(getattr(event, "items", ()) or ())
    acc_label = str(account_key or "").strip() or "Tài khoản"

    item_ids = tuple(sorted(int(getattr(it, "equipment_id", 0) or 0) for it in items))
    dedup_key = (acc_label, city_id, soldier_type, item_ids)
    if not bypass_dedup:
        now_ts = float(now_fn())
        with _lock:
            last_ts = _notified_equipment_keys.get(dedup_key)
            if last_ts is not None and (now_ts - last_ts) < max(0.0, float(cooldown_seconds)):
                return False
            _notified_equipment_keys[dedup_key] = now_ts

    branch_name = {1: "Bộ binh", 2: "Kỵ binh", 3: "Cung binh"}.get(
        soldier_type, f"Binh chủng #{soldier_type}"
    )
    city_label = f"{city_name} (ID {city_id})" if city_name else f"Thành #{city_id}"
    gen_label = (
        f"{general_name} (#{general_id})"
        if general_name
        else (f"Tướng #{general_id}" if general_id else "Võ tướng")
    )
    if provisioned > 0:
        troop_summary = f"đã biên chế {provisioned:,}/{requested:,}, còn thiếu {missing_troops:,} lính"
    else:
        troop_summary = f"thiếu {missing_troops:,} lính (không biên chế được thêm)"

    item_lines_plain: list[str] = []
    item_lines_html: list[str] = []
    for it in items:
        dname = getattr(it, "display_name", "") or f"Quân giới #{getattr(it, 'equipment_id', 0)}"
        avail = int(getattr(it, "available", 0) or 0)
        needed = int(getattr(it, "needed", 0) or 0)
        item_lines_plain.append(f"{dname} (còn {avail:,} / cần {needed:,})")
        item_lines_html.append(f"• {html.escape(dname)}: còn {avail:,} / cần {needed:,}")

    items_plain = "; ".join(item_lines_plain) if item_lines_plain else "Kho thành không đủ quân giới phù hợp"
    items_html = "\n".join(item_lines_html) if item_lines_html else "• Kho thành không đủ quân giới phù hợp"

    title = "🛡️ HẾT QUÂN GIỚI KHI BIÊN CHẾ!"
    plain_body = (
        f"Tài khoản: {acc_label} | Thành: {city_label}\n"
        f"Tướng: {gen_label} | Binh chủng: {branch_name}\n"
        f"Tình trạng: {troop_summary}\n"
        f"Quân giới: {items_plain}"
    )
    telegram_msg = (
        f"🛡️ <b>[Linh Vương] HẾT QUÂN GIỚI KHI BIÊN CHẾ!</b>\n"
        f"👤 <b>Tài khoản:</b> {html.escape(acc_label)}\n"
        f"🏰 <b>Thành:</b> {html.escape(city_label)}\n"
        f"⚔️ <b>Tướng / Binh chủng:</b> {html.escape(gen_label)} — {html.escape(branch_name)}\n"
        f"📉 <b>Tình trạng:</b> {html.escape(troop_summary)}\n"
        f"📦 <b>Quân giới thiếu:</b>\n{items_html}"
    )
    log_line = f"🛡️ [HẾT QUÂN GIỚI] {city_label} — {branch_name} ({troop_summary}) | {items_plain}"

    if on_log:
        try:
            on_log(log_line)
        except Exception:
            pass

    if on_web_event and cfg.web_enabled:
        try:
            on_web_event(
                {
                    "kind": "equipment_shortage",
                    "account_key": acc_label,
                    "city_id": city_id,
                    "city_name": city_name,
                    "soldier_type": soldier_type,
                    "title": title,
                    "body": plain_body,
                    "sound": cfg.sound_enabled,
                }
            )
        except Exception:
            pass

    def _worker():
        if cfg.desktop_enabled:
            send_desktop_toast(title, plain_body, sound=cfg.sound_enabled)
        elif cfg.sound_enabled:
            play_alert_sound()

        if cfg.telegram_enabled and cfg.telegram_bot_token and cfg.telegram_chat_id:
            ok, res_msg = send_telegram_message(
                bot_token=cfg.telegram_bot_token,
                chat_id=cfg.telegram_chat_id,
                message=telegram_msg,
            )
            if not ok and on_log:
                try:
                    on_log(f"⚠️ [Telegram] {res_msg}")
                except Exception:
                    pass

    threading.Thread(
        target=_worker, name="EquipmentShortageNotificationWorker", daemon=True
    ).start()
    return True


def dispatch_general_visit_alert(
    account_key: str,
    general_name: str,
    building_name: str = "Tửu Quán",
    role_label: str = "danh tướng",
    city_name: str = "",
    gid: int = 8,
    config: Optional[NotificationConfig] = None,
    on_log: Optional[Callable[[str], None]] = None,
    on_web_event: Optional[Callable[[dict], None]] = None,
) -> bool:
    """Phát thông báo đa kênh khi có Danh Tướng / Danh Sỹ viếng thăm tại Tửu Quán hoặc Quán Trọ."""
    cfg = config or NotificationConfig()
    place = f"{building_name} ({city_name})" if city_name else building_name
    plain_title = f"🌟 {role_label.capitalize()} [{general_name}] viếng thăm!"
    plain_body = f"Tài khoản {account_key} | {place}"

    telegram_msg = (
        f"🌟 <b>[Linh Vương] DANH TƯỚNG VIẾNG THĂM!</b>\n"
        f"👤 <b>Tài khoản:</b> {html.escape(account_key)}\n"
        f"🏯 <b>Địa điểm:</b> {html.escape(place)}\n"
        f"🎖️ <b>{html.escape(role_label.capitalize())}:</b> {html.escape(general_name)}"
    )

    if on_log:
        try:
            on_log(f"🌟 [Viếng thăm] Đang có {role_label} [{general_name}] viếng thăm trong {place}!")
        except Exception:
            pass

    if on_web_event and cfg.web_enabled:
        try:
            on_web_event({
                "kind": "general_visit",
                "account_key": account_key,
                "title": plain_title,
                "body": plain_body,
                "sound": cfg.sound_enabled,
                "gid": gid,
                "general_name": general_name,
                "building_name": building_name,
                "city_name": city_name,
            })
        except Exception:
            pass

    def _worker():
        if cfg.desktop_enabled:
            send_desktop_toast(plain_title, plain_body, sound=cfg.sound_enabled)
        elif cfg.sound_enabled:
            play_alert_sound()

        if (
            cfg.telegram_enabled
            and cfg.telegram_alert_general_visit
            and cfg.telegram_bot_token
            and cfg.telegram_chat_id
        ):
            ok, res_msg = send_telegram_message(
                bot_token=cfg.telegram_bot_token,
                chat_id=cfg.telegram_chat_id,
                message=telegram_msg,
            )
            if not ok and on_log:
                try:
                    on_log(f"⚠️ [Telegram] {res_msg}")
                except Exception:
                    pass

    threading.Thread(
        target=_worker, name="GeneralVisitNotificationWorker", daemon=True
    ).start()
    return True


def sync_general_visit_alerts(
    account_key: str,
    visits: list[Any],
    config: Optional[NotificationConfig] = None,
    on_log: Optional[Callable[[str], None]] = None,
    on_web_event: Optional[Callable[[dict], None]] = None,
) -> list[Any]:
    """Cập nhật trạng thái chống lặp theo phiên viếng thăm và phát thông báo cho khách mới đến."""
    by_gid = {int(v.gid): v for v in visits if getattr(v, "general_name", "")}
    newly_arrived: list[Any] = []
    with _lock:
        for gid in (8, 7):
            key = (account_key, gid)
            visit = by_gid.get(gid)
            if visit is None:
                _active_general_visits.pop(key, None)
                continue
            if _active_general_visits.get(key) != visit.general_name:
                _active_general_visits[key] = visit.general_name
                newly_arrived.append(visit)

    for v in newly_arrived:
        dispatch_general_visit_alert(
            account_key=account_key,
            general_name=v.general_name,
            building_name=v.building_name,
            role_label=v.role_label,
            city_name=v.city_name,
            gid=int(v.gid),
            config=config,
            on_log=on_log,
            on_web_event=on_web_event,
        )
    return newly_arrived


def dispatch_alliance_defense_alert(
    account_key: str,
    title: str,
    message: str,
    *,
    kind: str = "alliance_defense",
    event_key: str = "",
    stage_or_kind: str = "",
    milestone: str = "",
    battle_url: str = "",
    config: Optional[NotificationConfig] = None,
    on_log: Optional[Callable[[str], None]] = None,
    on_web_event: Optional[Callable[[dict], None]] = None,
    force: bool = False,
) -> bool:
    """Phát thông báo đa kênh cảnh báo sớm Thủ Quận / Thủ Huyện Liên Minh (ADR-0062)."""
    cfg = config or NotificationConfig()
    if not force and not cfg.alliance_defense_alert_enabled:
        return False
    if event_key and not force:
        if not should_emit_alliance_defense_alert(account_key, event_key, stage_or_kind, milestone):
            return False

    plain_title = str(title or "Cảnh báo Thủ Thành Liên Minh").strip()
    plain_body = str(message or "").strip()
    tg_lines = [
        f"🛡️ <b>[Linh Vương] {html.escape(plain_title)}</b>",
        f"👤 <b>Tài khoản:</b> {html.escape(str(account_key or ''))}",
    ]
    if plain_body:
        tg_lines.append(html.escape(plain_body))
    if battle_url:
        tg_lines.append(f'🔗 <a href="{html.escape(battle_url, quote=True)}">Vào chiến trường</a>')
    telegram_msg = "\n".join(tg_lines)

    if on_log:
        try:
            on_log(f"🔔 {plain_title} | {plain_body}" if plain_body else f"🔔 {plain_title}")
        except Exception:
            pass

    if on_web_event and cfg.web_enabled:
        try:
            on_web_event({
                "kind": kind,
                "account_key": account_key,
                "title": plain_title,
                "body": plain_body,
                "sound": cfg.sound_enabled,
                "event_key": event_key,
                "stage_or_kind": stage_or_kind,
                "milestone": milestone,
                "battle_url": battle_url,
            })
        except Exception:
            pass

    def _worker():
        if cfg.desktop_enabled:
            send_desktop_toast(plain_title, plain_body, sound=cfg.sound_enabled)
        elif cfg.sound_enabled:
            play_alert_sound()

        if (
            cfg.telegram_enabled
            and cfg.telegram_alert_alliance_defense
            and cfg.telegram_bot_token
            and cfg.telegram_chat_id
        ):
            ok, res_msg = send_telegram_message(
                bot_token=cfg.telegram_bot_token,
                chat_id=cfg.telegram_chat_id,
                message=telegram_msg,
            )
            if not ok and on_log:
                try:
                    on_log(f"⚠️ [Telegram] {res_msg}")
                except Exception:
                    pass

    threading.Thread(
        target=_worker, name="AllianceDefenseNotificationWorker", daemon=True
    ).start()
    return True
