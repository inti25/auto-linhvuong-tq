import json
from unittest.mock import MagicMock, patch
import pytest

from linhvuong.cli import build_task, main
from linhvuong.gateway import GatewayClient
from linhvuong.locks import TargetLocks
from linhvuong.profile import CityBuildingConfig, Profile, ProfileStore
from linhvuong.scan import Scanner
from linhvuong.tasks.base import TaskContext
from linhvuong.tasks.binh_man import BinhMan
from linhvuong.tasks.building import BuildingTask
from linhvuong.tasks.goi_man import GoiMan
from linhvuong.tasks.logistics import LogisticsTask
from linhvuong.tasks.research import ResearchTask
from linhvuong.tasks.thao_phat import ThaoPhat


@pytest.fixture
def fake_ctx():
    gw = GatewayClient(57, MagicMock(), sleep=lambda s: None)
    locks = TargetLocks()
    scanner = Scanner(gw, locks, delay=0.0, sleep=lambda s: None)
    return TaskContext(gw, scanner, locks)


def test_build_task_returns_correct_types(fake_ctx):
    cfg = {
        "generals": [1, 2],
        "origin": [10, 20],
        "radius": 5,
        "city_id": 1001,
        "research_city_id": 1001,
        "stamina_threshold": 30,
        "army_threshold": 30,
        "transfer_orders": [{"from_city_id": 1001, "to_city_id": 1002, "army_id": 1, "amount": 500}],
    }

    t_gm = build_task("goi-man", fake_ctx, cfg)
    assert isinstance(t_gm, GoiMan)

    with pytest.raises(SystemExit):
        main(["goi-dan", "--config", "nonexistent.json"])

    t_bm = build_task("binh-man", fake_ctx, cfg)
    assert isinstance(t_bm, BinhMan)
    assert t_bm.stamina_threshold == 30
    assert t_bm.army_threshold == 30

    t_tp = build_task("thao-phat", fake_ctx, cfg)
    assert isinstance(t_tp, ThaoPhat)

    t_bld = build_task("build", fake_ctx, cfg)
    assert isinstance(t_bld, BuildingTask)

    t_res = build_task("research", fake_ctx, cfg)
    assert isinstance(t_res, ResearchTask)

    t_log = build_task("logistics", fake_ctx, cfg)
    assert isinstance(t_log, LogisticsTask)


def test_cli_main_once_mode(tmp_path):
    cfg_file = tmp_path / "config.json"
    cfg_file.write_text(
        json.dumps(
            {
                "server": 57,
                "username": "user1",
                "password": "pwd",
                "city_id": 1001,
                "generals": [10],
                "origin": [0, 0],
                "radius": 5,
            }
        ),
        encoding="utf-8",
    )

    with patch("linhvuong.cli.login") as mock_login, patch(
        "linhvuong.tasks.building.BuildingTask.run_once", return_value="boost_activated"
    ) as mock_run:
        ret = main(["build", "--config", str(cfg_file), "--once"])
        assert ret == 0
        mock_login.assert_called_once()
        mock_run.assert_called_once()


def test_cli_main_with_profile_v2(tmp_path, fake_ctx):
    cfg_file = tmp_path / "config.json"
    cfg_file.write_text(
        json.dumps(
            {
                "server": 57,
                "username": "user1",
                "password": "pwd",
            }
        ),
        encoding="utf-8",
    )

    prof = Profile()
    prof.building.slots = 3
    prof.resource.resource_box_id = 16
    prof.building.cities["2001"] = CityBuildingConfig(
        name="Thành Phố Mới",
        enabled=True,
        plans=[{"pid": 3, "gid": 4, "target_level": 15, "name": "Kho", "enabled": True}],
    )
    prof.research.city_id = 2001
    prof.research.techs = [{"id": 1, "target_level": 20, "name": "Làm thực", "enabled": True}]
    prof_file = tmp_path / "auto_profile_user1_57.json"
    ProfileStore.save(prof, prof_file)

    loaded_prof = ProfileStore.load(prof_file)
    bld_task = build_task("build", fake_ctx, {}, profile=loaded_prof)
    assert bld_task.city_id == 2001
    assert bld_task.box_id == 16
    assert len(bld_task.plans) == 1

    res_task = build_task("research", fake_ctx, {}, profile=loaded_prof)
    assert res_task.city_id == 2001
    assert len(res_task.plans) == 1
    assert res_task.plans[0].tech_id == 1

    with patch("linhvuong.cli.login") as mock_login, patch(
        "linhvuong.tasks.building.BuildingTask.run_once", return_value="boost_activated"
    ) as mock_run:
        ret = main(["build", "--config", str(cfg_file), "--profile", str(prof_file), "--once"])
        assert ret == 0
        mock_login.assert_called_once()
        mock_run.assert_called_once()
