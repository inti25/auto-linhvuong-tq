"""Kho Lưu Trữ Danh Bạ Tài Khoản (`gui_settings.json` — lược đồ v2).

Dùng chung duy nhất cho ứng dụng Desktop (`gui.py`) và Bảng Điều Khiển Web (`runtime.py`)
để đảm bảo ghi nguyên tử (`atomic_write_text`), không mất trường `auto_resume` /
`auto_start_tasks`, và loại bỏ hoàn toàn các khóa phẳng / fallback cũ.
Tuyệt đối không lưu mật khẩu game trong tệp này.
"""

from dataclasses import asdict, dataclass, field
import json
import logging
from pathlib import Path
from typing import Optional, Any, Union

from .paths import atomic_write_text, settings_path

logger = logging.getLogger("linhvuong.accounts")

ACCOUNT_REGISTRY_VERSION = 2

RESUMABLE_TASKS: tuple[str, ...] = (
    "building",
    "research",
    "thaophat",
    "binhman",
    "goiman",
    "nienthu",
    "resource_monitor",
    "crafting",
    "army_upgrade",
    "transfer_loop",
    "resource_transfer_loop",
    "army_transfer",
    "civil_leveling",
    "shire_defense",
    "county_defense",
)

_RESUMABLE_TASK_SET = frozenset(RESUMABLE_TASKS)


def normalize_auto_start_tasks(raw: Any) -> list[str]:
    """Lọc danh sách tên tác vụ tự khởi chạy theo tập chuẩn `RESUMABLE_TASKS`."""
    if not isinstance(raw, (list, tuple, set)):
        return []
    out: list[str] = []
    for item in raw:
        name = str(item or "").strip()
        if name in _RESUMABLE_TASK_SET and name not in out:
            out.append(name)
    return out


def _parse_server_int(raw: Any) -> int:
    if raw is None or isinstance(raw, bool):
        return 0
    s = str(raw).strip()
    if s.lower().startswith("s"):
        s = s[1:].strip()
    return int(s) if s.isdigit() else 0


@dataclass
class AccountEntry:
    server: int
    username: str
    proxy_url: str = ""
    proxy: str = ""
    proxy_user: str = ""
    proxy_pass: str = ""
    auto_resume: bool = True
    auto_start_tasks: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.server = _parse_server_int(self.server)
        self.username = str(self.username or "").strip()
        self.proxy_url = str(self.proxy_url or "").strip()
        self.proxy = str(self.proxy or "").strip()
        self.proxy_user = str(self.proxy_user or "").strip()
        self.proxy_pass = str(self.proxy_pass or "")
        self.auto_resume = bool(self.auto_resume)
        self.auto_start_tasks = normalize_auto_start_tasks(self.auto_start_tasks)

    @property
    def canonical_key(self) -> str:
        return f"{self.username} @ S{self.server}"

    def is_valid(self) -> bool:
        return bool(self.username and self.server > 0)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Any) -> Optional["AccountEntry"]:
        if not isinstance(data, dict):
            return None
        entry = cls(
            server=_parse_server_int(data.get("server")),
            username=str(data.get("username", "") or "").strip(),
            proxy_url=str(data.get("proxy_url", "") or "").strip(),
            proxy=str(data.get("proxy", "") or "").strip(),
            proxy_user=str(data.get("proxy_user", "") or "").strip(),
            proxy_pass=str(data.get("proxy_pass", "") or ""),
            auto_resume=bool(data.get("auto_resume", True)),
            auto_start_tasks=normalize_auto_start_tasks(data.get("auto_start_tasks")),
        )
        return entry if entry.is_valid() else None


@dataclass
class AccountRegistry:
    version: int = ACCOUNT_REGISTRY_VERSION
    last_account: str = ""
    accounts: dict[str, AccountEntry] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        valid_accounts: dict[str, dict[str, Any]] = {}
        for key, entry in self.accounts.items():
            if not entry.is_valid():
                continue
            valid_accounts[key] = entry.to_dict()
        last = self.last_account if self.last_account in valid_accounts else next(iter(valid_accounts.keys()), "")
        return {
            "version": ACCOUNT_REGISTRY_VERSION,
            "last_account": last,
            "accounts": valid_accounts,
        }

    @classmethod
    def from_dict(cls, data: Any) -> "AccountRegistry":
        if not isinstance(data, dict):
            return cls()
        raw_accounts = data.get("accounts")
        accounts: dict[str, AccountEntry] = {}
        if isinstance(raw_accounts, dict):
            for key, raw_entry in raw_accounts.items():
                entry = AccountEntry.from_dict(raw_entry)
                if entry is not None:
                    accounts[str(key)] = entry
        raw_last = str(data.get("last_account", "") or "")
        last = raw_last if raw_last in accounts else next(iter(accounts.keys()), "")
        return cls(
            version=ACCOUNT_REGISTRY_VERSION,
            last_account=last,
            accounts=accounts,
        )


class AccountRegistryStore:
    """Nạp và lưu nguyên tử Danh Bạ Tài Khoản (`gui_settings.json` v2)."""

    @classmethod
    def resolve_path(
        cls,
        filepath: Optional[Union[str, Path]] = None,
        data_dir: Optional[Union[str, Path]] = None,
    ) -> Path:
        if filepath is not None:
            return Path(filepath)
        return settings_path(data_dir)

    @classmethod
    def load(
        cls,
        filepath: Optional[Union[str, Path]] = None,
        data_dir: Optional[Union[str, Path]] = None,
    ) -> AccountRegistry:
        target = cls.resolve_path(filepath=filepath, data_dir=data_dir)
        if not target.exists():
            return AccountRegistry()
        try:
            data = json.loads(target.read_text(encoding="utf-8"))
        except Exception as exc:
            logger.warning("Không thể đọc %s (%s); trả về danh bạ rỗng.", target, exc)
            return AccountRegistry()
        return AccountRegistry.from_dict(data)

    @classmethod
    def save(
        cls,
        registry: AccountRegistry,
        filepath: Optional[Union[str, Path]] = None,
        data_dir: Optional[Union[str, Path]] = None,
    ) -> Path:
        target = cls.resolve_path(filepath=filepath, data_dir=data_dir)
        content = json.dumps(registry.to_dict(), ensure_ascii=False, indent=2)
        return atomic_write_text(target, content)
