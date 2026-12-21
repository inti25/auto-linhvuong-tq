"""CLI: linhvuong <task> --config config.json

Hỗ trợ đầy đủ các phân hệ tự động hóa:
- Chiến đấu & Thảo phạt: thao-phat, binh-man, goi-man
- Xây dựng & Đại học: build (xay-dung), research (dai-hoc)
- Hậu cần & Điều phối: logistics (hau-can)

Mật khẩu lấy từ biến môi trường LINHVUONG_PASSWORD (ưu tiên) hoặc trường "password" trong config.
Quy hoạch xây dựng và nghiên cứu được đọc duy nhất từ Hồ Sơ Tài Khoản Riêng Biệt
(`auto_profile_{username}_{server_id}.json`, lược đồ v2) hoặc `--profile`.
"""

import argparse
import json
import logging
import os
import sys
import time
from pathlib import Path
from typing import Optional

import requests

from .auth import LoginError, login
from .gateway import GatewayClient
from .locks import TargetLocks
from .logger import setup_logger
from .profile import Profile, ProfileStore
from .scan import Scanner
from .tasks.base import CaptchaRequired, TaskContext
from .tasks.binh_man import BinhMan
from .tasks.building import BuildingPlan, BuildingTask
from .tasks.goi_man import GoiMan
from .tasks.logistics import ArmyTransferOrder, LogisticsTask
from .tasks.research import ResearchTask, TechPlan
from .tasks.thao_phat import ThaoPhat


def load_build_task(
    gateway: GatewayClient,
    cfg: dict,
    profile: Optional[Profile] = None,
) -> BuildingTask:
    plans: list[BuildingPlan] = []
    city_id = int(cfg.get("city_id", 0) or 0)
    auto_boost = bool(cfg.get("auto_boost", False))
    auto_speedup = bool(cfg.get("auto_speedup", False))
    auto_comfort = bool(cfg.get("auto_comfort", True))
    auto_open_box = bool(cfg.get("auto_open_box", False))
    even_upgrade = bool(cfg.get("even_upgrade", False))
    max_slots = int(cfg.get("max_slots", 3) or 3)
    speedup_hours = 1.0
    paytype = int(cfg.get("paytype", 2) or 2)
    box_id = 24
    max_boxes = 5
    auto_fallback_box = True

    if profile and profile.building:
        b_prof = profile.building
        max_slots = b_prof.slots
        auto_boost = b_prof.auto_boost
        auto_speedup = b_prof.auto_speedup
        speedup_hours = float(b_prof.speedup_hours)
        paytype = b_prof.speedup_paytype
        auto_comfort = b_prof.auto_comfort
        auto_open_box = b_prof.auto_open_box
        max_boxes = b_prof.box_max
        auto_fallback_box = b_prof.auto_fallback_box
        even_upgrade = b_prof.even_upgrade
        box_id = int(profile.resource.resource_box_id)

        target_cid_str = str(city_id) if city_id else ""
        if target_cid_str and target_cid_str in b_prof.cities:
            cdata = b_prof.cities[target_cid_str]
            for p in cdata.plans:
                if p.get("enabled", True):
                    plans.append(BuildingPlan.from_dict(p))
        elif b_prof.cities:
            for cid_str, cdata in b_prof.cities.items():
                if cdata.enabled and cdata.plans:
                    city_id = int(cid_str)
                    for p in cdata.plans:
                        if p.get("enabled", True):
                            plans.append(BuildingPlan.from_dict(p))
                    break

    return BuildingTask(
        gateway=gateway,
        city_id=city_id,
        plans=plans,
        max_slots=max_slots,
        auto_speedup=auto_speedup,
        speedup_hours=speedup_hours,
        paytype=paytype,
        auto_comfort=auto_comfort,
        auto_boost=auto_boost,
        auto_open_box=auto_open_box,
        box_id=box_id,
        max_boxes_per_round=max_boxes,
        auto_fallback_box=auto_fallback_box,
        even_upgrade=even_upgrade,
    )


def load_research_task(
    gateway: GatewayClient,
    cfg: dict,
    profile: Optional[Profile] = None,
) -> ResearchTask:
    plans: list[TechPlan] = []
    city_id = int(cfg.get("research_city_id", cfg.get("city_id", 0)) or 0)
    auto_art = bool(cfg.get("auto_art_of_war", False))
    even_research = bool(cfg.get("even_research", False))

    if profile and profile.research:
        r_prof = profile.research
        auto_art = r_prof.art_speedup
        even_research = r_prof.even_research
        if r_prof.city_id:
            city_id = r_prof.city_id
        for p in r_prof.techs:
            if p.get("enabled", True):
                plans.append(
                    TechPlan(
                        tech_id=int(p["id"]),
                        target_level=int(p.get("target_level", 20)),
                        name=str(p.get("name", "")),
                    )
                )

    return ResearchTask(
        gateway=gateway,
        city_id=city_id,
        plans=plans,
        auto_art_of_war=auto_art,
        even_research=even_research,
    )


def load_logistics_task(gateway: GatewayClient, cfg: dict) -> LogisticsTask:
    transfers = []
    for t in cfg.get("transfer_orders", []):
        transfers.append(
            ArmyTransferOrder(
                from_city_id=int(t["from_city_id"]),
                to_city_id=int(t["to_city_id"]),
                army_id=int(t["army_id"]),
                amount=int(t["amount"]),
            )
        )
    return LogisticsTask(
        gateway=gateway,
        transfer_orders=transfers,
        monitored_city_ids=cfg.get("monitored_city_ids", []),
        auto_comfort=cfg.get("auto_comfort", True),
        auto_daily_reward=cfg.get("auto_daily_reward", True),
    )


def build_task(
    name: str,
    ctx: TaskContext,
    cfg: dict,
    profile: Optional[Profile] = None,
):
    if name in ("build", "xay-dung"):
        return load_build_task(ctx.gateway, cfg, profile=profile)

    if name in ("research", "dai-hoc"):
        return load_research_task(ctx.gateway, cfg, profile=profile)

    if name in ("logistics", "hau-can"):
        return load_logistics_task(ctx.gateway, cfg)

    common = dict(
        generals=cfg.get("generals", []),
        origin=tuple(cfg.get("origin", (0, 0))),
        radius=cfg.get("radius", 5),
    )
    skip = cfg.get("skip_capital_radius", 0)

    if name == "goi-man":
        return GoiMan(
            ctx,
            skip_capital_radius=skip,
            mode=cfg.get("mode"),
            target_type=cfg.get("target_type", 301),
            target_types=cfg.get("target_types"),
            city_id=cfg.get("city_id", 0),
            auto_recover=bool(cfg.get("auto_recruit", False)),
            refill_amount=cfg.get("refill_amount", 500),
            scan_full_map=bool(cfg.get("scan_full_map", False)),
            **common,
        )

    types = cfg.get("man_types", [7])
    if name == "binh-man":
        army_th = int(cfg.get("army_threshold", 0) or 0)
        stamina_th = int(cfg.get("stamina_threshold", 0) or 0)
        return BinhMan(
            ctx,
            man_types=types,
            mode=cfg.get("mode"),
            city_id=cfg.get("city_id"),
            return_threshold=army_th,
            stamina_threshold=stamina_th,
            army_threshold=army_th,
            skip_capital_radius=skip,
            parent_city_id=cfg.get("parent_city_id"),
            camp_id=cfg.get("camp_id"),
            max_step=cfg.get("max_step", 2),
            auto_recover=bool(cfg.get("auto_recruit", False)),
            **common,
        )

    return ThaoPhat(ctx, man_types=types, **common)


def main(argv=None) -> int:
    raw_argv = list(argv) if argv is not None else sys.argv[1:]
    if raw_argv and raw_argv[0] == "web":
        try:
            from .web.server import main as web_main
        except ImportError as exc:
            raise SystemExit(
                "Thiếu gói phụ thuộc Web Server (fastapi, uvicorn, cryptography). "
                "Cài đặt bằng: pip install -e '.[web]'"
            ) from exc
        return web_main(raw_argv[1:])

    ap = argparse.ArgumentParser(prog="linhvuong")
    ap.add_argument(
        "task",
        choices=[
            "goi-man",
            "binh-man",
            "thao-phat",
            "build",
            "xay-dung",
            "research",
            "dai-hoc",
            "logistics",
            "hau-can",
        ],
        help="Nhiệm vụ cần thực hiện",
    )
    ap.add_argument("--config", default="config.json", help="File cấu hình đăng nhập CLI")
    ap.add_argument("--profile", default=None, help="Hồ Sơ Tài Khoản Riêng Biệt (lược đồ v2)")
    ap.add_argument("--once", action="store_true", help="Chỉ chạy 1 lượt rồi thoát")
    ap.add_argument("--proxy", default=None, help="Proxy URL (http://, https://, socks5://)")
    ap.add_argument("--proxy-user", default=None, help="Tài khoản xác thực proxy (tùy chọn)")
    ap.add_argument("--proxy-pass", default=None, help="Mật khẩu xác thực proxy (tùy chọn)")
    ap.add_argument("--debug", "-v", action="store_true", help="Bật chế độ ghi log chi tiết (DEBUG)")
    args = ap.parse_args(argv)

    with open(args.config, encoding="utf-8") as f:
        cfg = json.load(f)

    username = cfg.get("username", "").strip()
    server_id = int(cfg.get("server", 0) or 0)
    setup_logger(username=username or "guest", server_id=server_id, debug=args.debug, console=True)
    logger = logging.getLogger(f"linhvuong.cli.{args.task}")

    # Nạp Hồ Sơ Tài Khoản Riêng Biệt (ADR-0006, ADR-0012, ADR-0061)
    profile = None
    prof_path = None
    if args.profile:
        prof_path = Path(args.profile)
    elif username and server_id > 0:
        prof_path = ProfileStore.resolve_profile_path(username=username, server_id=server_id)

    if prof_path and prof_path.exists():
        try:
            profile = ProfileStore.load(prof_path)
            logger.info(f"📂 Đã nạp Hồ Sơ Cấu Hình: {prof_path.name}")
        except Exception as e:
            logger.warning(f"Không thể nạp hồ sơ cấu hình {prof_path}: {e}")

    password = os.environ.get("LINHVUONG_PASSWORD") or cfg.get("password")
    if not password:
        raise SystemExit("Thiếu mật khẩu (LINHVUONG_PASSWORD hoặc config).")

    proxy = args.proxy or cfg.get("proxy")
    proxy_user = args.proxy_user or cfg.get("proxy_user")
    proxy_pass = args.proxy_pass or cfg.get("proxy_pass")
    session = requests.Session()
    try:
        login(
            session,
            cfg["server"],
            cfg["username"],
            password,
            proxy=proxy,
            proxy_user=proxy_user,
            proxy_pass=proxy_pass,
        )
    except (LoginError, ValueError) as e:
        logger.error(f"Đăng nhập thất bại: {e}")
        raise SystemExit(str(e))

    def auto_relogin() -> bool:
        try:
            logger.info(
                f"Đang tự động đăng nhập lại tài khoản {cfg['username']} (Server {cfg['server']})..."
            )
            login(
                session,
                cfg["server"],
                cfg["username"],
                password,
                proxy=proxy,
                proxy_user=proxy_user,
                proxy_pass=proxy_pass,
            )
            return True
        except Exception as ex:
            logger.error(f"Tự động đăng nhập lại thất bại: {ex}")
            return False

    gateway = GatewayClient(cfg["server"], session, relogin_callback=auto_relogin)
    locks = TargetLocks()
    scanner = Scanner(
        gateway, locks, delay=cfg.get("scan_delay", 0.2), step=cfg.get("scan_step", 5)
    )
    ctx = TaskContext(gateway, scanner, locks)
    task = build_task(args.task, ctx, cfg, profile=profile)

    try:
        while True:
            res = task.run_once()
            logger.info(f"{args.task} -> {res}")
            if args.once:
                break
            time.sleep(cfg.get("loop_interval", 5))
    except CaptchaRequired:
        logger.warning("⚠️ Server yêu cầu Captcha! Dừng tác vụ.")
        return 2
    except KeyboardInterrupt:
        logger.info("Người dùng dừng tác vụ qua bàn phím.")
        scanner.stop()
        return 0
    except Exception as e:
        logger.exception(f"Lỗi ngoại lệ trong tác vụ CLI {args.task}: {e}")
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
