import json
import math
import threading

import pytest

from linhvuong.coords import MAP_MAX, MAP_MIN, coords_from_mid, mid_from_coords
from linhvuong.gateway import GatewayClient
from linhvuong.locks import LockReason, TargetLocks
from linhvuong.paths import world_map_index_path
from linhvuong.tasks.base import CaptchaRequired
from linhvuong.world_map_index import (
    WORLD_SCAN_STEP,
    WorldMapIndex,
    build_world_grid,
    chunk_has_activity,
    clear_world_map_index_registry,
    extract_wild_man_targets,
    get_world_map_index,
    reset_world_map_index,
    snap_coords_to_chunk_mid,
)


class _FakeSession:
    def __init__(self, map_views=None):
        self.map_views = map_views or {}
        self.requested_mids = []
        self.cookies = {"uid": "95"}

    def get(self, url, params=None, headers=None, timeout=None):
        class _Resp:
            def __init__(self, payload):
                self.status_code = 200
                self._payload = payload

            def json(self):
                return self._payload

        mid = int(params["mid"])
        self.requested_mids.append(mid)
        return _Resp(self.map_views.get(mid, {"npc_tent": []}))


def _make_gateway(map_views=None, server_id=53):
    sess = _FakeSession(map_views)
    gw = GatewayClient(server_id, sess, sleep=lambda _: None)
    return gw, sess


@pytest.fixture(autouse=True)
def _reset_registry():
    clear_world_map_index_registry()
    yield
    clear_world_map_index_registry()


def test_build_world_grid_covers_entire_map_and_is_concentric():
    grid = build_world_grid(WORLD_SCAN_STEP)
    assert len(grid) == 101 * 101

    centers = [coords_from_mid(m) for m in grid]
    dists = [math.hypot(x, y) for x, y in centers]
    assert dists == sorted(dists)
    assert centers[0] == (0, 0)

    # Kiểm tra 4 góc biên bản đồ [-656..656] đều nằm trong tầm ±6 của một tâm khung nhìn
    half = WORLD_SCAN_STEP // 2
    xs = sorted({x for x, _ in centers})
    ys = sorted({y for _, y in centers})
    assert xs[0] - half <= MAP_MIN and xs[-1] + half >= MAP_MAX
    assert ys[0] - half <= MAP_MIN and ys[-1] + half >= MAP_MAX


def test_snap_coords_to_chunk_mid_aligns_with_grid():
    grid_set = set(build_world_grid(WORLD_SCAN_STEP))
    for px, py in [(0, 0), (1, -2), (-656, 656), (656, -656), (123, -456)]:
        snapped = snap_coords_to_chunk_mid(px, py)
        assert snapped in grid_set
        sx, sy = coords_from_mid(snapped)
        assert abs(sx - px) <= 6 and abs(sy - py) <= 6


def test_chunk_has_activity_and_extract_wild_man():
    assert not chunk_has_activity(None)
    assert not chunk_has_activity({"npc_tent": [], "citys": [], "infos": [[mid_from_coords(1, 1), 1, 0, 0, 0, 0]]})
    assert chunk_has_activity({"infos": [[mid_from_coords(1, 1), 3, 0, 0, 0, 0]]})
    assert chunk_has_activity({"citys": [[1, "Lạc Dương", 5, mid_from_coords(2, 2)]]})
    assert chunk_has_activity({"npc_tent": [[100, 7, mid_from_coords(3, 3)]]})

    targets = extract_wild_man_targets(
        {
            "npc_tent": [
                [10, 7, mid_from_coords(5, -6)],
                [11, 301, mid_from_coords(1, 1)],  # Vong Linh không phải Man Thường 1..10
                [12, 10, mid_from_coords(-8, 9)],
            ]
        }
    )
    assert [(t.target_id, t.man_type, t.x, t.y) for t in targets] == [
        (10, 7, 5, -6),
        (12, 10, -8, 9),
    ]


def test_incremental_indexing_persists_resumes_and_skips_dead_chunks(tmp_path):
    m0 = mid_from_coords(0, 0)
    m1 = mid_from_coords(13, 0)
    m2 = mid_from_coords(26, 0)
    m3 = mid_from_coords(39, 0)
    m4 = mid_from_coords(52, 0)
    grid = [m0, m1, m2, m3, m4]

    views = {
        m0: {"npc_tent": []},  # trống -> bị loại
        m1: {"infos": [[mid_from_coords(14, 0), 4, 0, 0, 0, 0]]},  # có mỏ
        m2: {"npc_tent": [[2001, 7, mid_from_coords(26, 1)]]},  # có Man 7
        m3: {"npc_tent": []},  # trống -> bị loại
        m4: {"citys": [[1, "Thành A", 3, mid_from_coords(52, 0)]]},  # có thành
    }
    gw, sess = _make_gateway(views)
    idx_path = world_map_index_path(53, data_dir=tmp_path)
    idx = WorldMapIndex(53, idx_path, grid=grid, empty_sweep_cooldown=60.0)
    locks = TargetLocks()

    # Lần 1: dừng sớm ngay khi thấy Man 7 ở m2 (cursor = 3), chưa quét m3, m4
    t1 = idx.find_target(gw, locks, 7, workers=1, delay=0.0)
    assert t1 is not None and t1.target_id == 2001
    assert idx.cursor == 3
    assert idx.completed is False
    assert set(idx.active_mids) == {m1, m2}
    assert idx_path.exists()

    # Khởi tạo lại từ đĩa -> tiếp tục từ cursor=3, tìm nốt m3, m4 rồi hoàn tất
    idx_reloaded = WorldMapIndex(53, idx_path, grid=grid, empty_sweep_cooldown=0.0)
    assert idx_reloaded.cursor == 3
    assert idx_reloaded.active_mids == [m1, m2]

    views[m2] = {"npc_tent": []}  # Man cũ hết
    views[m4]["npc_tent"] = [[4001, 7, mid_from_coords(53, 0)]]  # Man mới ở m4
    sess.requested_mids.clear()

    t2 = idx_reloaded.find_target(gw, locks, 7, workers=1, delay=0.0)
    assert t2 is not None and t2.target_id == 4001
    assert idx_reloaded.completed is True
    assert set(idx_reloaded.active_mids) == {m1, m2, m4}
    # Không quét lại m0, m1 ở lượt nối tiếp từ cursor=3
    assert m0 not in sess.requested_mids
    assert m1 not in sess.requested_mids

    # Sau khi hoàn tất, lượt quét mới CHỈ hỏi m1, m2, m4 (bỏ qua m0, m3 trống)
    views[m4]["npc_tent"] = []
    views[m1]["npc_tent"] = [[1001, 7, mid_from_coords(14, 0)]]
    sess.requested_mids.clear()
    t3 = idx_reloaded.find_target(gw, locks, 7, workers=1, delay=0.0)
    assert t3 is not None and t3.target_id == 1001
    assert m0 not in sess.requested_mids
    assert m3 not in sess.requested_mids
    assert set(sess.requested_mids).issubset({m1, m2, m4})


def test_shared_pool_ttl_locks_and_round_robin_cooldown(tmp_path):
    m0 = mid_from_coords(0, 0)
    m1 = mid_from_coords(13, 0)
    m2 = mid_from_coords(26, 0)
    grid = [m0, m1, m2]

    now_val = [100.0]
    views = {
        m0: {
            "citys": [[1, "C0", 2, m0]],
            "npc_tent": [
                [101, 8, mid_from_coords(1, 0)],
                [102, 7, mid_from_coords(2, 0)],
                [103, 7, mid_from_coords(3, 0)],
            ],
        },
        m1: {"infos": [[m1, 2, 0, 0, 0, 0]]},
        m2: {"infos": [[m2, 2, 0, 0, 0, 0]]},
    }
    gw, sess = _make_gateway(views)
    idx = WorldMapIndex(
        53,
        world_map_index_path(53, data_dir=tmp_path),
        grid=grid,
        pool_ttl=300.0,
        empty_sweep_cooldown=60.0,
        clock=lambda: now_val[0],
    )
    locks = TargetLocks()
    locks.try_lock(102, LockReason.CLAIMED, owner=999)

    # Quét tìm Man 8 -> đồng thời gom luôn 102, 103 (Man 7) vào Bộ Đệm
    t8 = idx.find_target(gw, locks, 8, workers=1, delay=0.0)
    assert t8 is not None and t8.target_id == 101

    # Tìm Man 7 -> lấy 103 từ Bộ Đệm (bỏ qua 102 đang bị khóa) mà KHÔNG gửi thêm request Map.ashx
    before_reqs = len(sess.requested_mids)
    t7 = idx.find_target(gw, locks, 7, workers=1, delay=0.0)
    assert t7 is not None and t7.target_id == 103
    assert len(sess.requested_mids) == before_reqs

    # TTL hết hạn -> mục tiêu trong pool hết hiệu lực
    idx.observe_chunk(m0, {"npc_tent": [[104, 7, mid_from_coords(1, 0)]]})
    now_val[0] += 301.0
    assert idx.pop_pooled_target(7, locks) is None

    # Hoàn tất quét trọn vòng không có Man 9 -> bật cooldown 60s
    views[m0]["npc_tent"] = []
    idx.completed = True
    idx.active_mids = [m0, m1, m2]
    idx.scan_cursor = 0
    sess.requested_mids.clear()

    assert idx.find_target(gw, locks, 9, workers=1, delay=0.0) is None
    assert len(sess.requested_mids) == 3

    # Trong thời gian cooldown 60s -> không gửi thêm request nào
    sess.requested_mids.clear()
    now_val[0] += 10.0
    assert idx.find_target(gw, locks, 9, workers=1, delay=0.0) is None
    assert sess.requested_mids == []

    # Hết 60s -> được phép quét lại
    now_val[0] += 55.0
    assert idx.find_target(gw, locks, 9, workers=1, delay=0.0) is None
    assert len(sess.requested_mids) == 3


def test_stop_event_and_captcha_flush_without_empty_cooldown(tmp_path):
    m0 = mid_from_coords(0, 0)
    m1 = mid_from_coords(13, 0)
    m2 = mid_from_coords(26, 0)
    grid = [m0, m1, m2]

    stop_ev = threading.Event()
    calls = [0]

    class _InterruptGateway:
        def map_view(self, mid):
            calls[0] += 1
            if calls[0] == 1:
                return {"infos": [[m0, 3, 0, 0, 0, 0]]}
            stop_ev.set()
            return {"npc_tent": []}

    idx_path = world_map_index_path(53, data_dir=tmp_path)
    idx = WorldMapIndex(53, idx_path, grid=grid, empty_sweep_cooldown=60.0)
    out = idx.find_target(_InterruptGateway(), TargetLocks(), 7, workers=1, delay=0.0, stop_event=stop_ev)
    assert out is None
    assert idx.is_empty_sweep_cooling_down(7) == 0.0
    assert m0 in idx.active_mids
    saved = json.loads(idx_path.read_text(encoding="utf-8"))
    assert saved["active_mids"] == [m0]

    # Captcha ở giữa vòng -> ném CaptchaRequired và vẫn lưu tiến độ trước đó
    class _CaptchaGateway:
        def map_view(self, mid):
            if mid == m1:
                return {"ret": 110}
            return {"infos": [[mid, 2, 0, 0, 0, 0]]}

    idx2 = WorldMapIndex(53, world_map_index_path(54, data_dir=tmp_path), grid=grid)
    with pytest.raises(CaptchaRequired):
        idx2.find_target(_CaptchaGateway(), TargetLocks(), 7, workers=1, delay=0.0)
    assert m0 in idx2.active_mids


def test_registry_and_reset_world_map_index(tmp_path):
    idx = get_world_map_index(55, data_dir=tmp_path)
    idx.observe_chunk(mid_from_coords(0, 0), {"citys": [[1, "A", 1, mid_from_coords(0, 0)]]})
    idx.save()
    p = world_map_index_path(55, data_dir=tmp_path)
    assert p.exists()

    info = reset_world_map_index(55, data_dir=tmp_path)
    assert info["completed"] is False
    assert info["active_chunks"] == 0
    assert not p.exists()


def test_indexing_does_not_skip_failed_chunks_or_mark_empty_cooldown_on_none(tmp_path):
    m0 = mid_from_coords(0, 0)
    m1 = mid_from_coords(13, 0)
    m2 = mid_from_coords(26, 0)
    grid = [m0, m1, m2]

    fail_m1 = [True]

    class _FlakyGateway:
        def map_view(self, mid, cache_ttl=0.0):
            if mid == m0:
                return {"infos": [[m0, 3, 0, 0, 0, 0]]}
            if mid == m1:
                if fail_m1[0]:
                    return None
                return {"infos": [[m1, 4, 0, 0, 0, 0]]}
            return {"npc_tent": []}

    idx_path = world_map_index_path(58, data_dir=tmp_path)
    idx = WorldMapIndex(58, idx_path, grid=grid, empty_sweep_cooldown=60.0)
    out = idx.find_target(_FlakyGateway(), TargetLocks(), 7, workers=1, delay=0.0, sleep_fn=lambda _s: None)
    assert out is None
    assert idx.cursor == 1  # paused at m1, did NOT skip past failed chunk
    assert idx.completed is False
    assert idx.is_empty_sweep_cooling_down(7) == 0.0
    assert m0 in idx.active_mids
    assert m1 not in idx.active_mids

    # Once m1 recovers, resume indexes m1 properly into active_mids and completes
    fail_m1[0] = False
    out2 = idx.find_target(_FlakyGateway(), TargetLocks(), 7, workers=1, delay=0.0, sleep_fn=lambda _s: None)
    assert out2 is None
    assert idx.completed is True
    assert m1 in idx.active_mids
