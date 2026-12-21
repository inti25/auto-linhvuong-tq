import importlib
import json
import pkgutil

import pytest

import linhvuong
from linhvuong.accounts import (
    ACCOUNT_REGISTRY_VERSION,
    AccountEntry,
    AccountRegistry,
    AccountRegistryStore,
)


def test_all_modules_can_be_imported():
    for mod in pkgutil.walk_packages(linhvuong.__path__, linhvuong.__name__ + "."):
        m = importlib.import_module(mod.name)
        assert m is not None


def test_account_registry_store_v2_roundtrip(tmp_path):
    settings_file = tmp_path / "gui_settings.json"
    reg = AccountRegistry(
        last_account="inti00 @ S57",
        accounts={
            "quilia @ S53": AccountEntry(
                server=53,
                username="quilia",
                proxy="socks5://171.244.41.79:6060",
                proxy_user="fotober",
                proxy_pass="pass1",
                auto_resume=True,
                auto_start_tasks=["building", "binhman"],
            ),
            "inti00 @ S57": AccountEntry(
                server=57,
                username="inti00",
                proxy_url="https://example.com/proxies.txt",
                auto_resume=False,
                auto_start_tasks=["goiman", "goidan", "unknown_task"],
            ),
        },
    )
    AccountRegistryStore.save(reg, filepath=settings_file)
    saved = json.loads(settings_file.read_text(encoding="utf-8"))

    assert saved["version"] == ACCOUNT_REGISTRY_VERSION == 2
    assert saved["last_account"] == "inti00 @ S57"
    assert "server" not in saved
    assert "username" not in saved
    assert "proxy" not in saved
    assert "password" not in saved

    assert saved["accounts"]["quilia @ S53"]["server"] == 53
    assert saved["accounts"]["quilia @ S53"]["auto_resume"] is True
    assert saved["accounts"]["quilia @ S53"]["auto_start_tasks"] == ["building", "binhman"]
    assert saved["accounts"]["inti00 @ S57"]["auto_resume"] is False
    assert saved["accounts"]["inti00 @ S57"]["auto_start_tasks"] == ["goiman"]

    loaded = AccountRegistryStore.load(filepath=settings_file)
    assert loaded.version == 2
    assert loaded.last_account == "inti00 @ S57"
    assert loaded.accounts["quilia @ S53"].auto_start_tasks == ["building", "binhman"]
    assert loaded.accounts["inti00 @ S57"].auto_resume is False
    assert loaded.accounts["inti00 @ S57"].proxy_url == "https://example.com/proxies.txt"


def test_account_registry_store_ignores_legacy_flat_and_aliases(tmp_path):
    settings_file = tmp_path / "gui_settings.json"
    settings_file.write_text(
        json.dumps(
            {
                "server": 53,
                "username": "legacy_user",
                "password": "secret",
                "passwrod": "typo_secret",
                "proxy_raw": "socks5://127.0.0.1:1080",
            }
        ),
        encoding="utf-8",
    )
    loaded = AccountRegistryStore.load(filepath=settings_file)
    assert loaded.accounts == {}
    assert loaded.last_account == ""

    settings_file.write_text(
        json.dumps(
            {
                "version": 1,
                "last_account": "u @ S58",
                "accounts": {
                    "u @ S58": {
                        "server": "58",
                        "username": "u",
                        "proxy_raw": "socks5://127.0.0.1:9999",
                        "password": "should_be_ignored",
                        "auto_start_tasks": ["goidan", "research"],
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    loaded2 = AccountRegistryStore.load(filepath=settings_file)
    entry = loaded2.accounts["u @ S58"]
    assert entry.server == 58
    assert entry.proxy == ""
    assert entry.auto_start_tasks == ["research"]
    assert "password" not in entry.to_dict()


def test_multi_account_app_preserves_web_autostart_fields(tmp_path, monkeypatch):
    from linhvuong.gui import MultiAccountApp

    settings_file = tmp_path / "gui_settings.json"
    monkeypatch.setattr("linhvuong.gui.SETTINGS", settings_file)

    initial = AccountRegistry(
        last_account="user1 @ S58",
        accounts={
            "user1 @ S58": AccountEntry(
                server=58,
                username="user1",
                proxy="socks5://127.0.0.1:1080",
                auto_resume=False,
                auto_start_tasks=["building", "research"],
            )
        },
    )
    AccountRegistryStore.save(initial, filepath=settings_file)

    dummy = object.__new__(MultiAccountApp)
    dummy.accounts = {}
    dummy.cards = {}
    dummy.current_key = "user1 @ S58"
    reg = AccountRegistryStore.load(filepath=settings_file)
    for k, entry in reg.accounts.items():
        dummy.accounts[k] = entry.to_dict()
        dummy.accounts[k]["password"] = "ram_only_secret"
        dummy.accounts[k]["session"] = object()

    dummy._persist_settings()
    saved = json.loads(settings_file.read_text(encoding="utf-8"))
    assert saved["version"] == 2
    assert "server" not in saved
    assert "password" not in saved["accounts"]["user1 @ S58"]
    assert saved["accounts"]["user1 @ S58"]["auto_resume"] is False
    assert saved["accounts"]["user1 @ S58"]["auto_start_tasks"] == ["building", "research"]
