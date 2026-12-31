# -*- coding: utf-8 -*-
"""
EP05《商场丧尸 EP02：60秒隐蔽潜伏期 + 撕咬耗时》纯 NumPy 物理仿真引擎
- 仅依赖 numpy + Python 标准库（零 numba / scipy 依赖），通过 1D Sweep-and-Prune 与空间网格实现全向量化加速
- 100% 忠实继承 EP01 真实 120m × 80m 单层商场蓝图、4 扇门禁、4 个 2.4m 窄出口与 1000 人四阵营参数
- 步长 DT = 0.05s (20Hz)，单场总时长 T_MAX = 180.0s (3600 步)，精准采集 T=120s 与 T=180s 两套快照
- 完整支持：
  1. 撕咬耗时与牵制 U(3.0, 4.5)s
  2. 潜伏期 T_INCUBATE 与「木马内爆」+ 密闭房间反锁自困 (6~10s 解锁延迟) + 带毒出逃追踪
  3. 超市 45% 抄家伙反击 + 近战围攻换血擦伤 (1v1: 35%, 2v1: 20%, >=3v1: 10%) + 90% 强制检伤隔离
- 支持 240 场多进程批量实验（Seed 6001~6030）、物理自检硬断言、Hero Seed 自动挖掘与 .npz/.json 落盘
"""

from __future__ import annotations

import heapq
import json
import math
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np

# 动态解析目录路径（严禁硬编码绝对路径）
BASE_DIR = Path(__file__).resolve().parent
EXPORT_DIR = BASE_DIR / "exports_phase1"

# =============================================================================
# 1. 全局物理与拓扑常量（严格对齐 EP01）
# =============================================================================
MALL_W = 120.0
MALL_H = 80.0
GRID_RES = 0.5
GRID_NX = int(MALL_W / GRID_RES)  # 240
GRID_NY = int(MALL_H / GRID_RES)  # 160

DT = 0.05               # 20Hz 物理步长
T_MAX = 180.0           # 单场总时长 180s
TOTAL_STEPS = int(round(T_MAX / DT))   # 3600 步
STEP_120S = int(round(120.0 / DT))     # 2400 步
AGENT_RADIUS = 0.32

# 阵营常量（与 EP01 一致）
FACTION_SPRINTER = 0     # 冲门派 Sprinters
FACTION_HIDER = 1        # 躲藏派 Hiders
FACTION_SUPERMARKET = 2  # 超市派 Supermarket
FACTION_FOLLOWER = 3     # 从众派 Followers

FACTION_INFO = [
    (FACTION_SPRINTER, "sprinter", "冲门派", "Sprinters"),
    (FACTION_HIDER, "hider", "躲藏派", "Hiders"),
    (FACTION_SUPERMARKET, "supermarket", "超市派", "Supermarket"),
    (FACTION_FOLLOWER, "follower", "从众派", "Followers"),
]

# 状态常量（兼容 Hero Cache 逐帧录制）
STATE_CALM = 0             # 冷静健康人类
STATE_PANICKED = 1         # 恐慌健康人类
STATE_BITING_VICTIM = 2    # 正在被撕咬的人类受害者（移速 0，持续尖叫）
STATE_INCUBATING = 3       # 隐蔽潜伏态（外观不可区分，移速 0.92x；<=5s 痉挛 0.30x）
STATE_ZOMBIE = 4           # 活跃丧尸
STATE_ZOMBIE_BITING = 5    # 正在撕咬牵制中的丧尸（移速 0，无法扑杀他人）
STATE_ESCAPED_HEALTHY = 6  # 健康冲出大出口
STATE_ESCAPED_CARRIER = 7  # 潜伏态冲出大出口（带毒出逃者）
STATE_NEUTRALIZED = 8      # 被武装反击击倒清除的丧尸
STATE_ISOLATED = 9         # 被超市 90% 检伤识别并单独隔离的潜伏者（无法伤害大部队）

STATE_NAMES = {
    STATE_CALM: "CALM",
    STATE_PANICKED: "PANICKED",
    STATE_BITING_VICTIM: "BITING_VICTIM",
    STATE_INCUBATING: "INCUBATING",
    STATE_ZOMBIE: "ZOMBIE",
    STATE_ZOMBIE_BITING: "ZOMBIE_BITING",
    STATE_ESCAPED_HEALTHY: "ESCAPED_HEALTHY",
    STATE_ESCAPED_CARRIER: "ESCAPED_CARRIER",
    STATE_NEUTRALIZED: "NEUTRALIZED",
    STATE_ISOLATED: "ISOLATED",
}

# 房间区域编号
ROOM_MAIN = 0
ROOM_SUPERMARKET = 1
ROOM_CINEMA = 2
ROOM_RESTROOM = 3

# 实验组定义（共 8 组 × 30 种子 = 240 场）
@dataclass(frozen=True)
class ExpConfig:
    name: str
    bite_dur_min: float
    bite_dur_max: float
    t_incubate: float
    enable_armed: bool
    enable_screening: bool
    is_main_group: bool = True


EXP_CONFIGS: List[ExpConfig] = [
    # 5 大主实验组
    ExpConfig("EP01_INSTANT",     0.0, 0.0,  0.0, False, False, True),
    ExpConfig("BITE_ONLY_0S",     3.0, 4.5,  0.0, False, False, True),
    ExpConfig("LATENT_60S",       3.0, 4.5, 60.0, False, False, True),
    ExpConfig("ARMED_60S",        3.0, 4.5, 60.0, True,  False, True),
    ExpConfig("ARMED_SCREEN_60S", 3.0, 4.5, 60.0, True,  True,  True),
    # 黄金木马窗口扫描补充 3 组（与 BITE_ONLY_0S 及 LATENT_60S 合并构成 0/15/30/60/90 五档）
    ExpConfig("LATENT_15S",       3.0, 4.5, 15.0, False, False, False),
    ExpConfig("LATENT_30S",       3.0, 4.5, 30.0, False, False, False),
    ExpConfig("LATENT_90S",       3.0, 4.5, 90.0, False, False, False),
]
EXP_BY_NAME: Dict[str, ExpConfig] = {c.name: c for c in EXP_CONFIGS}
MAIN_EXP_NAMES = [c.name for c in EXP_CONFIGS if c.is_main_group]
WINDOW_SCAN_MAP = [
    (0.0, "BITE_ONLY_0S"),
    (15.0, "LATENT_15S"),
    (30.0, "LATENT_30S"),
    (60.0, "LATENT_60S"),
    (90.0, "LATENT_90S"),
]


# =============================================================================
# 2. 商场建筑蓝图与纯 NumPy 欧氏距离变换 / 流场构建（精准复用 EP01 坐标）
# =============================================================================
@dataclass
class Box3D:
    x0: float
    y0: float
    x1: float
    y1: float
    height: float
    kind: str
    blocks_walk: bool = True
    blocks_vision: bool = True


@dataclass
class RoundTable:
    cx: float
    cy: float
    radius: float = 0.90
    height: float = 0.72


@dataclass
class DoorDef:
    door_id: int
    name_cn: str
    name_en: str
    x0: float
    y0: float
    x1: float
    y1: float
    height: float
    out_nx: float
    out_ny: float
    room_id: int
    max_hp: float = 100.0
    can_brace: bool = True
    kind: str = "shutter"

    @property
    def cx(self) -> float:
        return 0.5 * (self.x0 + self.x1)

    @property
    def cy(self) -> float:
        return 0.5 * (self.y0 + self.y1)


@dataclass
class ExitDef:
    name_cn: str
    name_en: str
    x0: float
    y0: float
    x1: float
    y1: float
    out_nx: float
    out_ny: float

    @property
    def cx(self) -> float:
        return 0.5 * (self.x0 + self.x1)

    @property
    def cy(self) -> float:
        return 0.5 * (self.y0 + self.y1)


@dataclass
class MallBlueprint:
    boxes: List[Box3D] = field(default_factory=list)
    tables: List[RoundTable] = field(default_factory=list)
    doors: List[DoorDef] = field(default_factory=list)
    exits: List[ExitDef] = field(default_factory=list)
    static_walk_blocked: np.ndarray = None
    static_vision_blocked: np.ndarray = None
    static_sdf: np.ndarray = None
    static_sdf_gx: np.ndarray = None
    static_sdf_gy: np.ndarray = None
    # 1.0m 粗栅格（用于高速动态僵尸流场，严格保持拓扑连通与墙壁不漏缝）
    coarse_blocked: np.ndarray = None
    coarse_base_cost: np.ndarray = None


def _pure_numpy_edt(free_mask: np.ndarray, max_search_cells: int = 48) -> np.ndarray:
    """
    纯 NumPy 精确 2D 欧氏距离变换（替代 scipy.ndimage.distance_transform_edt）。
    两阶段分解：先沿 X 轴求最近障碍的水平平方距离，再沿 Y 轴在窗口内求精确最小欧氏距离。
    在 160x240 商场网格上耗时 < 3ms，且最大开阔半径 < 16 格，48 格窗口保证 100% 精确。
    """
    ny, nx = free_mask.shape
    INF = 1e9
    dx = np.where(free_mask, INF, 0.0).astype(np.float32)

    # 沿 X 正向与反向扫描
    for x in range(1, nx):
        dx[:, x] = np.minimum(dx[:, x], dx[:, x - 1] + 1.0)
    for x in range(nx - 2, -1, -1):
        dx[:, x] = np.minimum(dx[:, x], dx[:, x + 1] + 1.0)

    dx2 = dx * dx
    best_d2 = dx2.copy()

    # 沿 Y 窗口扫描（完全向量化）
    k_max = min(max_search_cells, ny - 1)
    for dy in range(1, k_max + 1):
        dy2 = float(dy * dy)
        best_d2[dy:, :] = np.minimum(best_d2[dy:, :], dx2[:-dy, :] + dy2)
        best_d2[:-dy, :] = np.minimum(best_d2[:-dy, :], dx2[dy:, :] + dy2)

    return np.sqrt(best_d2).astype(np.float32)


def build_mall_blueprint() -> MallBlueprint:
    """严格按 EP01 mall_blueprint.py 构建 120m × 80m 单层购物中心蓝图。"""
    bp = MallBlueprint()
    W = MALL_W
    H = MALL_H
    WT = 0.65
    WH = 2.45
    GH = 1.35

    def add_wall(x0, y0, x1, y1, h=WH, kind="wall", blocks_vision=True):
        if x1 > x0 and y1 > y0:
            bp.boxes.append(Box3D(x0, y0, x1, y1, h, kind, True, blocks_vision))

    # 4 个 2.4m 瓶颈主出口
    bp.exits = [
        ExitDef("北主出口", "MAIN EXIT N", 57.8, 0.0, 60.2, 1.2, 0.0, -1.0),
        ExitDef("南主出口", "MAIN EXIT S", 57.8, 78.8, 60.2, 80.0, 0.0, 1.0),
        ExitDef("西主出口", "MAIN EXIT W", 0.0, 52.8, 1.2, 55.2, -1.0, 0.0),
        ExitDef("东主出口", "MAIN EXIT E", 118.8, 9.8, 120.0, 12.2, 1.0, 0.0),
    ]

    # 外围承重墙
    add_wall(0.0, 0.0, 57.8, WT)
    add_wall(60.2, 0.0, W, WT)
    add_wall(0.0, H - WT, 57.8, H)
    add_wall(60.2, H - WT, W, H)
    add_wall(0.0, WT, WT, 52.8)
    add_wall(0.0, 55.2, WT, H - WT)
    add_wall(W - WT, WT, W, 9.8)
    add_wall(W - WT, 12.2, W, H - WT)

    # 4 个出口前厅收窄通道（8m -> 2.4m）
    add_wall(30.0, WT, 54.8, 8.0, h=2.2)
    add_wall(63.2, WT, 88.0, 8.0, h=2.2)
    add_wall(54.8, WT, 57.8, 2.8, h=2.3)
    add_wall(60.2, WT, 63.2, 2.8, h=2.3)

    add_wall(30.0, 72.0, 54.8, H - WT, h=2.2)
    add_wall(63.2, 72.0, 88.0, H - WT, h=2.2)
    add_wall(54.8, 77.2, 57.8, H - WT, h=2.3)
    add_wall(60.2, 77.2, 63.2, H - WT, h=2.3)

    add_wall(88.0, WT, W - WT, 8.0, h=2.2)
    add_wall(116.5, 8.0, W - WT, 9.8, h=2.3)
    add_wall(116.5, 12.2, W - WT, 14.0, h=2.3)

    add_wall(WT, 50.0, 3.2, 52.8, h=2.3)
    add_wall(WT, 55.2, 3.2, 58.0, h=2.3)

    # 中央开放中庭 + 美食广场玻璃护栏
    add_wall(38.0, 16.0, 53.0, 16.5, h=GH, kind="glass", blocks_vision=False)
    add_wall(65.0, 16.0, 80.0, 16.5, h=GH, kind="glass", blocks_vision=False)
    add_wall(38.0, 63.5, 53.0, 64.0, h=GH, kind="glass", blocks_vision=False)
    add_wall(65.0, 63.5, 80.0, 64.0, h=GH, kind="glass", blocks_vision=False)
    add_wall(38.0, 16.5, 38.5, 33.0, h=GH, kind="glass", blocks_vision=False)
    add_wall(38.0, 47.0, 38.5, 63.5, h=GH, kind="glass", blocks_vision=False)
    add_wall(79.5, 16.5, 80.0, 33.0, h=GH, kind="glass", blocks_vision=False)
    add_wall(79.5, 47.0, 80.0, 63.5, h=GH, kind="glass", blocks_vision=False)

    # 双联扶梯与美食吧台
    add_wall(53.5, 22.0, 64.5, 24.4, h=1.55, kind="escalator", blocks_vision=False)
    add_wall(53.5, 26.8, 64.5, 29.2, h=1.55, kind="escalator", blocks_vision=False)
    add_wall(41.5, 19.5, 47.5, 22.0, h=1.25, kind="kiosk", blocks_vision=False)
    add_wall(70.5, 19.5, 76.5, 22.0, h=1.25, kind="kiosk", blocks_vision=False)

    # 美食广场 18 张圆桌
    for tx in [44.0, 50.0, 68.0, 74.0]:
        for ty in [36.0, 43.0, 50.0, 56.5]:
            bp.tables.append(RoundTable(tx, ty, radius=0.90, height=0.72))
    bp.tables.append(RoundTable(55.5, 55.5, radius=0.90, height=0.72))
    bp.tables.append(RoundTable(62.5, 55.5, radius=0.90, height=0.72))

    # 右侧大型超市
    add_wall(88.0, 14.0, W - WT, 14.65, h=WH)
    add_wall(88.0, 14.65, 88.65, 26.0, h=WH)
    add_wall(88.0, 30.0, 88.65, 54.0, h=WH)
    add_wall(88.0, 58.0, 88.65, H - WT, h=WH)

    for cy0, cy1 in [(18.0, 21.5), (33.5, 37.0), (40.0, 43.5), (46.5, 50.0), (62.0, 65.5), (68.5, 72.0)]:
        add_wall(92.6, cy0, 94.4, cy1, h=1.05, kind="counter", blocks_vision=False)

    for sx in [98.0, 102.2, 106.4, 110.6, 114.8]:
        add_wall(sx, 19.0, sx + 1.35, 39.5, h=1.55, kind="shelf", blocks_vision=False)
        add_wall(sx, 44.5, sx + 1.35, 73.0, h=1.55, kind="shelf", blocks_vision=False)

    # 左侧电影院区
    add_wall(WT, 49.35, 30.0, 50.0, h=WH)
    add_wall(29.35, WT, 30.0, 23.5, h=WH)
    add_wall(29.35, 26.5, 30.0, 49.35, h=WH)

    add_wall(22.0, WT, 22.65, 7.5, h=WH)
    add_wall(22.0, 10.0, 22.65, 23.8, h=WH)
    add_wall(22.0, 26.2, 22.65, 40.0, h=WH)
    add_wall(22.0, 42.5, 22.65, 49.35, h=WH)

    add_wall(WT, 16.5, 22.0, 17.15, h=WH)
    add_wall(WT, 33.0, 22.0, 33.65, h=WH)

    add_wall(25.6, 12.0, 26.1, 21.8, h=1.1, kind="glass", blocks_vision=False)
    add_wall(25.6, 28.2, 26.1, 38.0, h=1.1, kind="glass", blocks_vision=False)

    for hy0, hy1 in [(2.6, 14.5), (19.0, 31.0), (35.5, 47.4)]:
        for row_idx in range(4):
            rx0 = 4.2 + row_idx * 3.4
            rx1 = rx0 + 1.15
            add_wall(rx0, hy0 + 1.4, rx1, hy1 - 1.4, h=0.85, kind="seat", blocks_vision=False)

    # 左下角 L 型死胡同洗手间
    add_wall(WT, 58.0, 30.0, 58.65, h=WH)
    add_wall(29.35, 58.65, 30.0, 62.0, h=WH)
    add_wall(29.35, 65.2, 30.0, H - WT, h=WH)
    add_wall(21.0, 65.2, 29.35, 65.85, h=WH)
    add_wall(21.0, 65.85, 29.35, H - WT, h=2.2)
    add_wall(17.15, 58.65, 17.8, 70.5, h=WH)
    add_wall(17.8, 70.2, 18.3, 70.85, h=WH)
    add_wall(20.5, 70.2, 21.0, 70.85, h=WH)

    for sy in [60.8, 63.6, 66.4, 69.2, 72.0, 74.8]:
        add_wall(WT, sy, 3.2, sy + 0.35, h=1.45, kind="stall", blocks_vision=False)
    add_wall(6.0, 58.65, 14.5, 60.2, h=0.95, kind="counter", blocks_vision=False)

    # 4 扇带耐久度门禁
    bp.doors = [
        DoorDef(0, "超市北卷帘门", "MARKET GATE N", 88.0, 26.0, 88.65, 30.0, 2.35, -1.0, 0.0, ROOM_SUPERMARKET, 100.0, True, "shutter"),
        DoorDef(1, "超市南卷帘门", "MARKET GATE S", 88.0, 54.0, 88.65, 58.0, 2.35, -1.0, 0.0, ROOM_SUPERMARKET, 100.0, True, "shutter"),
        DoorDef(2, "影院检票门", "CINEMA GATE", 29.35, 23.5, 30.0, 26.5, 2.30, 1.0, 0.0, ROOM_CINEMA, 100.0, True, "shutter"),
        DoorDef(3, "洗手间反锁门", "RESTROOM LOCK", 18.3, 70.2, 20.5, 70.85, 2.25, 0.0, -1.0, ROOM_RESTROOM, 100.0, True, "single_door"),
    ]

    # 光栅化 0.5m 静态碰撞与视线栅格
    walk_blk = np.zeros((GRID_NY, GRID_NX), dtype=bool)
    vis_blk = np.zeros((GRID_NY, GRID_NX), dtype=bool)
    xs = (np.arange(GRID_NX, dtype=np.float32) + 0.5) * GRID_RES
    ys = (np.arange(GRID_NY, dtype=np.float32) + 0.5) * GRID_RES
    XX, YY = np.meshgrid(xs, ys)

    for b in bp.boxes:
        ix0 = max(0, int(math.floor(b.x0 / GRID_RES)))
        ix1 = min(GRID_NX, int(math.ceil(b.x1 / GRID_RES)))
        iy0 = max(0, int(math.floor(b.y0 / GRID_RES)))
        iy1 = min(GRID_NY, int(math.ceil(b.y1 / GRID_RES)))
        if b.blocks_walk:
            walk_blk[iy0:iy1, ix0:ix1] = True
        if b.blocks_vision:
            vis_blk[iy0:iy1, ix0:ix1] = True

    for tb in bp.tables:
        walk_blk |= (((XX - tb.cx) ** 2 + (YY - tb.cy) ** 2) <= (tb.radius ** 2))

    # 纯 NumPy 精确欧氏距离场
    dist_cells = _pure_numpy_edt(~walk_blk)
    sdf = (dist_cells * GRID_RES).astype(np.float32)
    gy, gx = np.gradient(sdf, GRID_RES, GRID_RES)
    norm = np.hypot(gx, gy) + 1e-6

    bp.static_walk_blocked = walk_blk
    bp.static_vision_blocked = vis_blk
    bp.static_sdf = sdf
    bp.static_sdf_gx = (gx / norm).astype(np.float32)
    bp.static_sdf_gy = (gy / norm).astype(np.float32)

    # 构造 1.0m 粗栅格（80 × 120）用于毫秒级纯 NumPy 僵尸追击动态流场
    # 规则：只有当 2×2 子块内 >= 3 格为墙，或属于外墙/主承重隔墙边界时阻挡，避免 2.2m 门洞被堵死
    c_blk = (walk_blk.reshape(80, 2, 120, 2).sum(axis=(1, 3)) >= 2)
    # 确保外围 1 格封死（出口处留通）
    c_blk[0, :] = True
    c_blk[-1, :] = True
    c_blk[:, 0] = True
    c_blk[:, -1] = True
    # 确保 4 扇门洞、影院 3 个入厅口、洗手间 L 走廊、超市货架通道与出口严格畅通
    for d in bp.doors:
        ix0 = max(1, int(math.floor(d.x0)))
        ix1 = min(119, int(math.ceil(d.x1)))
        iy0 = max(1, int(math.floor(d.y0)))
        iy1 = min(79, int(math.ceil(d.y1)))
        c_blk[iy0:iy1, ix0:ix1] = False
    # 影院 3 个暗厅入厅口 (x=22, y in [7.5..10], [23.8..26.2], [40..42.5])
    c_blk[8:10, 21:24] = False
    c_blk[24:26, 21:24] = False
    c_blk[40:42, 21:24] = False
    # 洗手间 L 走廊入口 (x=29..30, y=62..65)
    c_blk[62:65, 29:31] = False
    # 保证承重墙不漏缝：超市西墙 x=88，影院东墙 x=29，洗手间墙 y=58, x=17, y=70
    c_blk[14:26, 88] = True
    c_blk[30:54, 88] = True
    c_blk[58:79, 88] = True
    c_blk[14, 88:120] = True
    c_blk[1:23, 29] = True
    c_blk[27:50, 29] = True
    c_blk[49, 1:30] = True
    c_blk[58, 1:30] = True
    c_blk[59:70, 17] = True
    c_blk[65:79, 21:30] = True

    c_sdf = _pure_numpy_edt(~c_blk, max_search_cells=24)
    c_cost = np.ones((80, 120), dtype=np.float32)
    c_cost += np.clip((1.4 - c_sdf) / 1.4, 0.0, 1.0) * 1.2
    bp.coarse_blocked = c_blk
    bp.coarse_base_cost = c_cost
    return bp


def _compute_flow_vectorized(blocked: np.ndarray,
                             wall_cost: np.ndarray,
                             goal_ys: np.ndarray,
                             goal_xs: np.ndarray,
                             max_iters: int = 240) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """
    纯 NumPy 向量化多源 8 邻域加权最短路 + 梯度流场（零 Python 栅格循环！）。
    利用 8 邻域同步松弛 + 收敛早停：在 80x120 网格上仅需 ~3~6ms，在 160x240 上仅需 ~35ms。
    """
    ny, nx = blocked.shape
    INF = np.float32(1e7)
    dist = np.full((ny, nx), INF, dtype=np.float32)
    free = ~blocked

    valid = (goal_xs >= 0) & (goal_xs < nx) & (goal_ys >= 0) & (goal_ys < ny)
    if np.any(valid):
        gx = goal_xs[valid]
        gy = goal_ys[valid]
        ok = free[gy, gx]
        dist[gy[ok], gx[ok]] = 0.0
    if not np.any(dist < 1.0):
        z = np.zeros((ny, nx), dtype=np.float32)
        return dist, z, z

    # 带边界填充的阵列，避免边界越界判断
    pad_d = np.full((ny + 2, nx + 2), INF, dtype=np.float32)
    pad_d[1:-1, 1:-1] = dist
    c_orth = wall_cost.astype(np.float32)
    c_diag = (wall_cost * np.float32(1.4142135)).astype(np.float32)

    # 预计算可通行掩码，防止对角穿墙
    pad_f = np.zeros((ny + 2, nx + 2), dtype=bool)
    pad_f[1:-1, 1:-1] = free
    diag_nw = pad_f[1:-1, 1:-1] & pad_f[:-2, 1:-1] & pad_f[1:-1, :-2]
    diag_ne = pad_f[1:-1, 1:-1] & pad_f[:-2, 1:-1] & pad_f[1:-1, 2:]
    diag_sw = pad_f[1:-1, 1:-1] & pad_f[2:, 1:-1] & pad_f[1:-1, :-2]
    diag_se = pad_f[1:-1, 1:-1] & pad_f[2:, 1:-1] & pad_f[1:-1, 2:]

    for it in range(max_iters):
        cur = pad_d[1:-1, 1:-1]
        # 4 正交邻域
        m_orth = np.minimum(
            np.minimum(pad_d[:-2, 1:-1], pad_d[2:, 1:-1]),
            np.minimum(pad_d[1:-1, :-2], pad_d[1:-1, 2:])
        ) + c_orth
        # 4 对角邻域（严格防穿墙）
        d_nw = np.where(diag_nw, pad_d[:-2, :-2], INF)
        d_ne = np.where(diag_ne, pad_d[:-2, 2:], INF)
        d_sw = np.where(diag_sw, pad_d[2:, :-2], INF)
        d_se = np.where(diag_se, pad_d[2:, 2:], INF)
        m_diag = np.minimum(np.minimum(d_nw, d_ne), np.minimum(d_sw, d_se)) + c_diag

        cand = np.minimum(m_orth, m_diag)
        nxt = np.where(free, np.minimum(cur, cand), INF)

        # 每 8 轮检查一次是否完全收敛，节省 np.array_equal 开销
        if (it & 7) == 7:
            if float(np.max(cur - nxt)) < 1e-3:
                pad_d[1:-1, 1:-1] = nxt
                break
        pad_d[1:-1, 1:-1] = nxt

    dist = pad_d[1:-1, 1:-1]

    # 向量化距离场 -> 单位方向流场（中心差分优先，贴墙处自动选最低势能可通行邻格）
    pad_d[1:-1, 1:-1] = np.where(free & (dist < 1e6), dist, INF)
    # 中心差分
    vx = -(pad_d[1:-1, 2:] - pad_d[1:-1, :-2])
    vy = -(pad_d[2:, 1:-1] - pad_d[:-2, 1:-1])
    valid_c = (pad_d[1:-1, 2:] < 1e6) & (pad_d[1:-1, :-2] < 1e6) & (pad_d[2:, 1:-1] < 1e6) & (pad_d[:-2, 1:-1] < 1e6)

    # 8 邻域最优下降方向（用于贴墙与转角兜底）
    neigh_d = np.stack([
        pad_d[1:-1, 2:],   # (+1, 0)
        pad_d[1:-1, :-2],  # (-1, 0)
        pad_d[2:, 1:-1],   # (0, +1)
        pad_d[:-2, 1:-1],  # (0, -1)
        np.where(diag_se, pad_d[2:, 2:], INF),
        np.where(diag_ne, pad_d[:-2, 2:], INF),
        np.where(diag_sw, pad_d[2:, :-2], INF),
        np.where(diag_nw, pad_d[:-2, :-2], INF),
    ], axis=0)
    best_k = np.argmin(neigh_d, axis=0)
    dx_lut = np.array([1.0, -1.0, 0.0, 0.0, 0.7071, 0.7071, -0.7071, -0.7071], dtype=np.float32)
    dy_lut = np.array([0.0, 0.0, 1.0, -1.0, 0.7071, -0.7071, 0.7071, -0.7071], dtype=np.float32)
    bx = dx_lut[best_k]
    by = dy_lut[best_k]

    fx = np.where(valid_c, vx, bx)
    fy = np.where(valid_c, vy, by)
    mag = np.hypot(fx, fy)
    use_b = (mag < 1e-5)
    fx = np.where(use_b, bx, fx)
    fy = np.where(use_b, by, fy)
    mag = np.hypot(fx, fy)
    ok_m = free & (dist < 1e6) & (mag > 1e-6)
    fx = np.where(ok_m, fx / np.maximum(mag, 1e-6), 0.0).astype(np.float32)
    fy = np.where(ok_m, fy / np.maximum(mag, 1e-6), 0.0).astype(np.float32)
    return dist, fx, fy


def build_all_static_flow_fields(bp: MallBlueprint) -> Dict[str, Tuple[np.ndarray, np.ndarray, np.ndarray]]:
    """构建与 EP01 完全一致的 9 组静态导航流场（0.5m 精细栅格）。"""
    blk = bp.static_walk_blocked
    sdf = bp.static_sdf
    wall_cost = np.ones_like(sdf, dtype=np.float32)
    wall_cost += np.clip((0.95 - sdf) / 0.95, 0.0, 1.0) * 1.6

    def _build(pts: List[Tuple[float, float]]):
        gxs = np.array([int(np.clip(x / GRID_RES, 0, GRID_NX - 1)) for x, _ in pts], dtype=np.int32)
        gys = np.array([int(np.clip(y / GRID_RES, 0, GRID_NY - 1)) for _, y in pts], dtype=np.int32)
        return _compute_flow_vectorized(blk, wall_cost, gys, gxs, max_iters=360)

    # 1. 4 个 2.4m 主出口
    exit_goals = []
    for ex in bp.exits:
        for t in np.linspace(0.2, 0.8, 4):
            if abs(ex.out_ny) > 0.5:
                gx = ex.x0 + t * (ex.x1 - ex.x0)
                gy = 0.75 if ex.out_ny < 0 else (MALL_H - 0.75)
            else:
                gx = 0.75 if ex.out_nx < 0 else (MALL_W - 0.75)
                gy = ex.y0 + t * (ex.y1 - ex.y0)
            exit_goals.append((gx, gy))

    # 2. 超市货架深处
    sm_deep_goals = [
        (117.5, 24.0), (117.5, 34.0), (117.5, 42.0),
        (117.5, 52.0), (117.5, 62.0), (117.5, 70.0),
        (108.5, 42.0), (104.5, 68.0), (104.5, 22.0),
    ]
    # 3. 超市卷帘门内侧顶门点
    sm_brace_goals = [
        (90.0, 27.2), (90.0, 28.0), (90.0, 28.8),
        (90.0, 55.2), (90.0, 56.0), (90.0, 56.8),
    ]
    # 4. 躲藏派（电影院 3 暗厅 + 左下洗手间死胡同）
    shelter_goals = [
        (2.5, 6.0), (2.5, 11.0),
        (2.5, 22.0), (2.5, 28.0),
        (2.5, 39.0), (2.5, 44.5),
        (8.5, 65.0), (8.5, 74.5), (14.0, 75.0),
    ]
    # 5. 洗手间与影院反锁顶门点
    rr_brace_goals = [(19.0, 72.0), (19.5, 72.0)]
    cin_brace_goals = [(27.8, 24.4), (27.8, 25.6)]
    # 6. 超市单门破防分向撤离
    sm_evac_n_goals = [(117.5, 18.0), (112.5, 18.5), (104.0, 17.5), (90.5, 27.5)]
    sm_evac_s_goals = [(117.5, 75.5), (112.5, 75.5), (104.0, 75.5), (90.5, 56.5)]
    # 7. 中央主走廊清场离房枢纽
    corridor_hub_goals = [(59.0, 12.0), (59.0, 68.0), (34.0, 40.0), (84.0, 40.0), (59.0, 40.0)]

    return {
        "exit": _build(exit_goals),
        "sm_deep": _build(sm_deep_goals),
        "sm_brace": _build(sm_brace_goals),
        "shelter": _build(shelter_goals),
        "rr_brace": _build(rr_brace_goals),
        "cin_brace": _build(cin_brace_goals),
        "sm_evac_n": _build(sm_evac_n_goals),
        "sm_evac_s": _build(sm_evac_s_goals),
        "corridor_hub": _build(corridor_hub_goals),
    }


def _rebuild_zombie_flow_coarse(bp: MallBlueprint,
                                door_rects: np.ndarray,
                                door_hp: np.ndarray,
                                pos_x: np.ndarray,
                                pos_y: np.ndarray,
                                target_mask: np.ndarray) -> Tuple[np.ndarray, np.ndarray]:
    """
    在 1.0m 粗栅格（80 × 120）上极速重算僵尸追击流场（耗时 ~3ms）：
    - 目标源仅包含健康活人（严格忽略 INCUBATING、BITING_VICTIM 与 ISOLATED）。
    - 完好门禁施加 7.5 权重代价，让尸潮先清扫走廊/出口再分流拍门；破门瞬间权重归 1.0。
    """
    if not np.any(target_mask):
        z = np.zeros((80, 120), dtype=np.float32)
        return z, z

    w_cost = bp.coarse_base_cost.copy()
    for g in range(door_rects.shape[0]):
        if door_hp[g] > 0.0:
            ix0 = max(0, int(math.floor(door_rects[g, 0])))
            iy0 = max(0, int(math.floor(door_rects[g, 1])))
            ix1 = min(120, int(math.ceil(door_rects[g, 2])))
            iy1 = min(80, int(math.ceil(door_rects[g, 3])))
            w_cost[iy0:iy1, ix0:ix1] = 7.5

    gxs = np.clip(pos_x[target_mask].astype(np.int32), 0, 119)
    gys = np.clip(pos_y[target_mask].astype(np.int32), 0, 79)
    _, fx, fy = _compute_flow_vectorized(bp.coarse_blocked, w_cost, gys, gxs, max_iters=160)
    return fx, fy


# =============================================================================
# 3. 向量化空间辅助函数（零 Python 像素/个体循环）
# =============================================================================
def _get_room_id_vec(px: np.ndarray, py: np.ndarray) -> np.ndarray:
    """向量化 O(N) 判定坐标所属功能房间（与 EP01 _get_room_id 完全一致）。"""
    room = np.full(px.shape, ROOM_MAIN, dtype=np.int8)
    room[(px >= 88.35) & (py >= 14.3)] = ROOM_SUPERMARKET
    room[(px <= 29.65) & (py <= 49.7)] = ROOM_CINEMA
    room[((px <= 17.8) & (py >= 58.3)) | ((px <= 21.0) & (py >= 70.55))] = ROOM_RESTROOM
    return room


def _sample_grid_nearest(grid: np.ndarray, px: np.ndarray, py: np.ndarray, inv_res: float = 2.0) -> np.ndarray:
    """极速 O(N) 最近邻栅格采样（用于 0.5m/1.0m 流场方向，比双线性快 6 倍）。"""
    ny, nx = grid.shape
    ix = (px * inv_res).astype(np.int32)
    iy = (py * inv_res).astype(np.int32)
    np.clip(ix, 0, nx - 1, out=ix)
    np.clip(iy, 0, ny - 1, out=iy)
    return grid[iy, ix]


def _sample_grid_bilinear(grid: np.ndarray, px: np.ndarray, py: np.ndarray, res: float = GRID_RES) -> np.ndarray:
    """向量化双线性插值采样浮点栅格（用于精确 SDF 距离场与防穿墙法线）。"""
    ny, nx = grid.shape
    inv_res = 1.0 / res
    gx = px * inv_res - 0.5
    gy = py * inv_res - 0.5
    ix = np.floor(gx).astype(np.int32)
    iy = np.floor(gy).astype(np.int32)
    fx = gx - ix
    fy = gy - iy

    low_x = ix < 0
    high_x = ix >= nx - 1
    np.clip(ix, 0, nx - 2, out=ix)
    fx = np.where(low_x, 0.0, np.where(high_x, 1.0, fx))

    low_y = iy < 0
    high_y = iy >= ny - 1
    np.clip(iy, 0, ny - 2, out=iy)
    fy = np.where(low_y, 0.0, np.where(high_y, 1.0, fy))

    v00 = grid[iy, ix]
    v10 = grid[iy, ix + 1]
    v01 = grid[iy + 1, ix]
    v11 = grid[iy + 1, ix + 1]
    return (v00 * (1.0 - fx) * (1.0 - fy) +
            v10 * fx * (1.0 - fy) +
            v01 * (1.0 - fx) * fy +
            v11 * fx * fy).astype(np.float32)


def _has_los_vec(x0: np.ndarray, y0: np.ndarray,
                 x1: np.ndarray, y1: np.ndarray,
                 vis_blk: np.ndarray, n_samples: int = 10) -> np.ndarray:
    """向量化视线检测（实体墙阻隔，玻璃护栏透光）。"""
    if x0.size == 0:
        return np.zeros(0, dtype=bool)
    ts = np.linspace(0.1, 0.9, n_samples, dtype=np.float32)[:, None]  # (S, 1)
    sx = x0[None, :] + (x1 - x0)[None, :] * ts
    sy = y0[None, :] + (y1 - y0)[None, :] * ts
    ix = np.clip((sx / GRID_RES).astype(np.int32), 0, GRID_NX - 1)
    iy = np.clip((sy / GRID_RES).astype(np.int32), 0, GRID_NY - 1)
    blocked = np.any(vis_blk[iy, ix], axis=0)
    return ~blocked


def _sweep_pairs_self(px: np.ndarray, py: np.ndarray, radius: float) -> Tuple[np.ndarray, np.ndarray]:
    """
    1D Sweep-and-Prune 向量化提取同一集合内所有欧氏距离 < radius 的无序对 (i, j)（i < j）。
    """
    m = px.shape[0]
    if m < 2:
        e = np.empty(0, dtype=np.int32)
        return e, e
    order = np.argsort(px)
    sx = px[order]
    sy = py[order]
    right = np.searchsorted(sx, sx + radius, side="right")
    idx_ar = np.arange(m, dtype=np.int32)
    counts = right - idx_ar - 1
    tot = int(counts.sum())
    if tot == 0:
        e = np.empty(0, dtype=np.int32)
        return e, e

    u = np.repeat(idx_ar, counts)
    starts = np.cumsum(counts, dtype=np.int32) - counts
    v = u + 1 + (np.arange(tot, dtype=np.int32) - np.repeat(starts, counts))

    dy = np.abs(sy[u] - sy[v])
    m1 = dy < radius
    u = u[m1]
    v = v[m1]
    if u.size == 0:
        e = np.empty(0, dtype=np.int32)
        return e, e
    dx = sx[u] - sx[v]
    dy2 = sy[u] - sy[v]
    m2 = (dx * dx + dy2 * dy2) < (radius * radius)
    return order[u[m2]].astype(np.int32), order[v[m2]].astype(np.int32)


def _sweep_pairs_cross(ax: np.ndarray, ay: np.ndarray,
                       bx: np.ndarray, by: np.ndarray,
                       radius: float) -> Tuple[np.ndarray, np.ndarray]:
    """
    1D Sweep-and-Prune 向量化提取两个集合 A 与 B 之间所有欧氏距离 < radius 的有序对 (ia, ib)。
    """
    na = ax.shape[0]
    nb = bx.shape[0]
    if na == 0 or nb == 0:
        e = np.empty(0, dtype=np.int32)
        return e, e
    ob = np.argsort(bx)
    sbx = bx[ob]
    sby = by[ob]
    left = np.searchsorted(sbx, ax - radius, side="left")
    right = np.searchsorted(sbx, ax + radius, side="right")
    counts = right - left
    tot = int(counts.sum())
    if tot == 0:
        e = np.empty(0, dtype=np.int32)
        return e, e

    ia = np.repeat(np.arange(na, dtype=np.int32), counts)
    starts = np.cumsum(counts, dtype=np.int32) - counts
    ib_s = np.repeat(left, counts) + (np.arange(tot, dtype=np.int32) - np.repeat(starts, counts))

    dy = np.abs(ay[ia] - sby[ib_s])
    m1 = dy < radius
    ia = ia[m1]
    ib_s = ib_s[m1]
    if ia.size == 0:
        e = np.empty(0, dtype=np.int32)
        return e, e
    dx = ax[ia] - sbx[ib_s]
    dy2 = ay[ia] - sby[ib_s]
    m2 = (dx * dx + dy2 * dy2) < (radius * radius)
    return ia[m2].astype(np.int32), ob[ib_s[m2]].astype(np.int32)


# =============================================================================
# 4. 人群出生初始化（严格复用 EP01 分布，同一 seed 在各实验组完全一致！）
# =============================================================================
def spawn_agents(bp: MallBlueprint, seed: int, n_per_faction: int = 250) -> Dict[str, np.ndarray]:
    rng = np.random.default_rng(seed)
    n_civ = n_per_faction * 4
    n_tot = n_civ + 1  # idx = 1000 为 Z000

    pos_x = np.zeros(n_tot, dtype=np.float32)
    pos_y = np.zeros(n_tot, dtype=np.float32)
    vel_x = np.zeros(n_tot, dtype=np.float32)
    vel_y = np.zeros(n_tot, dtype=np.float32)
    heading = rng.uniform(-np.pi, np.pi, n_tot).astype(np.float32)
    faction = np.zeros(n_tot, dtype=np.int8)
    subrole = np.zeros(n_tot, dtype=np.int8)
    state = np.full(n_tot, STATE_CALM, dtype=np.int8)
    speed_scale = rng.uniform(0.90, 1.12, n_tot).astype(np.float32)
    wander_ang = heading.copy()
    z_phase = rng.uniform(0.0, 2.0 * np.pi, n_tot).astype(np.float32)
    z_freq = rng.uniform(0.75, 1.45, n_tot).astype(np.float32)

    z0_x, z0_y = 59.0, 43.0

    def sample_valid_in_rects(rects, count, existing_xy):
        pts = []
        weights = np.array([(r[2] - r[0]) * (r[3] - r[1]) for r in rects], dtype=np.float64)
        weights /= weights.sum()
        tries = 0
        while len(pts) < count and tries < count * 90:
            tries += 1
            r_idx = int(rng.choice(len(rects), p=weights))
            x0, y0, x1, y1 = rects[r_idx]
            x = float(rng.uniform(x0, x1))
            y = float(rng.uniform(y0, y1))
            if (x - z0_x) ** 2 + (y - z0_y) ** 2 < 3.8 ** 2:
                continue
            ix = int(x / GRID_RES)
            iy = int(y / GRID_RES)
            if bp.static_walk_blocked[iy, ix] or bp.static_sdf[iy, ix] < 0.55:
                continue
            in_door = False
            for d in bp.doors:
                if d.x0 - 0.7 <= x <= d.x1 + 0.7 and d.y0 - 0.7 <= y <= d.y1 + 0.7:
                    in_door = True
                    break
            if in_door:
                continue
            ok = True
            for ex, ey in existing_xy[-150:]:
                if (x - ex) ** 2 + (y - ey) ** 2 < 0.68 ** 2:
                    ok = False
                    break
            if ok:
                pts.append((x, y))
                existing_xy.append((x, y))
        return pts

    placed = []
    idx = 0

    # 1. 冲门派（250人）：中庭美食区与四面 8m 主走廊
    rusher_rects = [
        (39.0, 30.0, 79.0, 62.5),
        (31.0, 10.0, 87.0, 15.5),
        (31.0, 64.5, 87.0, 71.2),
        (30.8, 16.0, 37.2, 64.0),
        (80.8, 16.0, 87.2, 64.0),
    ]
    for x, y in sample_valid_in_rects(rusher_rects, n_per_faction, placed):
        pos_x[idx], pos_y[idx] = x, y
        faction[idx] = FACTION_SPRINTER
        idx += 1

    # 2. 躲藏派（250人）：约 75 人已在影院/洗手间内，175 人在西走廊与中庭西侧
    hider_rects_in = [
        (2.0, 2.0, 21.5, 48.0),
        (23.0, 12.0, 28.8, 46.0),
        (4.0, 61.0, 16.5, 78.0),
    ]
    hider_rects_out = [
        (30.8, 16.0, 56.0, 64.0),
        (30.8, 60.0, 56.0, 71.2),
    ]
    n_h_in = int(round(n_per_faction * 0.30))
    pts_h = sample_valid_in_rects(hider_rects_in, n_h_in, placed) + \
            sample_valid_in_rects(hider_rects_out, n_per_faction - n_h_in, placed)
    for k_i, (x, y) in enumerate(pts_h):
        pos_x[idx], pos_y[idx] = x, y
        faction[idx] = FACTION_HIDER
        subrole[idx] = 1 if (k_i % 3 == 0) else 0
        idx += 1

    # 3. 超市派（250人）：约 140 人已在超市内购物，110 人在东走廊与东中庭
    sm_rects_in = [(89.5, 16.0, 118.0, 78.0)]
    sm_rects_out = [
        (60.0, 20.0, 87.2, 64.0),
        (64.0, 64.5, 87.2, 71.2),
    ]
    n_sm_in = int(round(n_per_faction * 0.56))
    pts_sm = sample_valid_in_rects(sm_rects_in, n_sm_in, placed) + \
             sample_valid_in_rects(sm_rects_out, n_per_faction - n_sm_in, placed)
    for k_i, (x, y) in enumerate(pts_sm):
        pos_x[idx], pos_y[idx] = x, y
        faction[idx] = FACTION_SUPERMARKET
        subrole[idx] = 1 if (k_i % 5 < 2) else 0  # 40% 主动顶门
        idx += 1

    # 4. 从众派（250人）：遍布中庭与主走廊
    follower_rects = [
        (40.0, 31.0, 78.0, 62.0),
        (31.0, 9.0, 87.0, 15.5),
        (31.0, 64.5, 87.0, 71.2),
        (30.8, 16.0, 37.2, 64.0),
        (80.8, 16.0, 87.2, 64.0),
    ]
    for x, y in sample_valid_in_rects(follower_rects, n_per_faction, placed):
        pos_x[idx], pos_y[idx] = x, y
        faction[idx] = FACTION_FOLLOWER
        idx += 1

    # 在 Z000 半径 3.85~4.20m 处布置 6 名美食广场食客（四阵营公平混合：冲门/躲藏/超市×2/从众×2），
    # 保证前 1.0s 严格平静且 t≈1.1~1.5s 稳健触发首咬，同时消除原脚手架全塞从众派的抽样偏差
    ring_targets = [
        0,                            # 冲门派
        n_per_faction * 2 + n_sm_in,  # 超市派（外部购物区）
        n_per_faction * 3,            # 从众派
        n_per_faction * 2 + n_sm_in + 1,  # 超市派（外部购物区）
        n_per_faction + n_h_in,       # 躲藏派（外部区）
        n_per_faction * 3 + 1,        # 从众派
    ]
    # 随机打乱环绕角度顺序，使每个种子的首咬阵营自然随机
    ring_order = rng.permutation(6)
    for slot_i, k_ring in enumerate(ring_order):
        ang = slot_i * (np.pi / 3.0) + float(rng.uniform(0.10, 0.35))
        rad = float(rng.uniform(3.85, 4.20))
        t_idx = ring_targets[int(k_ring)]
        pos_x[t_idx] = z0_x + math.cos(ang) * rad
        pos_y[t_idx] = z0_y + math.sin(ang) * rad

    # 5. Z000 零号感染者
    pos_x[n_civ] = z0_x
    pos_y[n_civ] = z0_y
    faction[n_civ] = FACTION_FOLLOWER
    state[n_civ] = STATE_ZOMBIE

    return {
        "pos_x": pos_x, "pos_y": pos_y,
        "vel_x": vel_x, "vel_y": vel_y,
        "heading": heading, "faction": faction,
        "subrole": subrole, "state": state,
        "speed_scale": speed_scale, "wander_ang": wander_ang,
        "z_phase": z_phase, "z_freq": z_freq,
    }


# =============================================================================
# 5. EP05 核心仿真类（20Hz，180s，三大新增物理机制）
# =============================================================================
class MallEP05Simulation:
    def __init__(self, bp: MallBlueprint, ffs: Dict[str, Tuple[np.ndarray, np.ndarray, np.ndarray]],
                 seed: int, exp_cfg: ExpConfig, n_per_faction: int = 250):
        self.bp = bp
        self.ffs = ffs
        self.seed = seed
        self.cfg = exp_cfg
        self.dt = DT
        self.n_per_faction = n_per_faction

        ag = spawn_agents(bp, seed=seed, n_per_faction=n_per_faction)
        self.pos_x = ag["pos_x"]
        self.pos_y = ag["pos_y"]
        self.vel_x = ag["vel_x"]
        self.vel_y = ag["vel_y"]
        self.heading = ag["heading"]
        self.faction = ag["faction"]
        self.subrole = ag["subrole"]
        self.state = ag["state"]
        self.speed_scale = ag["speed_scale"]
        self.wander_ang = ag["wander_ang"]
        self.z_phase = ag["z_phase"]
        self.z_freq = ag["z_freq"]

        n = self.pos_x.shape[0]
        self.n = n
        self.n_civ = n - 1
        self.z0_idx = n - 1

        self.rng = np.random.default_rng(seed * 131 + 777)

        # 冷却与潜伏/撕咬状态数组
        self.bite_cd = np.zeros(n, dtype=np.float32)
        self.bite_cd[self.z0_idx] = 1.0  # 首秒平静期
        self.scream_cd = np.zeros(n, dtype=np.float32)

        # 撕咬牵制状态
        self.bite_timer = np.zeros(n, dtype=np.float32)
        self.bite_partner = np.full(n, -1, dtype=np.int32)
        self.escape_grace = np.zeros(n, dtype=np.float32)  # 脱离保护期 2.0s

        # 潜伏期状态
        self.incubate_timer = np.full(n, -1.0, dtype=np.float32)
        self.bitten_time = np.full(n, -1.0, dtype=np.float32)
        self.bitten_room = np.full(n, -1, dtype=np.int8)
        self.turn_time = np.full(n, -1.0, dtype=np.float32)
        self.turn_time[self.z0_idx] = 0.0
        self.escape_time = np.full(n, -1.0, dtype=np.float32)
        self.panic_time = np.full(n, -1.0, dtype=np.float32)

        # 缓存视觉感知结果（每 2 步 = 0.10s 刷新一次，大幅提速且符合人类反应时）
        self.cached_nh_d = np.full(n, 999.0, dtype=np.float32)
        self.cached_nh_dx = np.zeros(n, dtype=np.float32)
        self.cached_nh_dy = np.zeros(n, dtype=np.float32)
        self.cached_nz_d = np.full(n, 999.0, dtype=np.float32)
        self.cached_nz_dx = np.zeros(n, dtype=np.float32)
        self.cached_nz_dy = np.zeros(n, dtype=np.float32)
        self.cached_ncz_d = np.full(n, 999.0, dtype=np.float32)
        self.cached_ncz_dx = np.zeros(n, dtype=np.float32)
        self.cached_ncz_dy = np.zeros(n, dtype=np.float32)
        self.cached_pan_seen = np.zeros(n, dtype=np.float32)
        self.cached_crowd_vx = np.zeros(n, dtype=np.float32)
        self.cached_crowd_vy = np.zeros(n, dtype=np.float32)

        # 超市木马精细追踪（用于 Hero Seed TROJAN_SUBJECT 挖掘）
        self.enter_sm_time = np.full(n, -1.0, dtype=np.float32)
        self.sm_brace_time = np.full(n, -1.0, dtype=np.float32)
        self.entered_sm_as_trojan = np.zeros(n, dtype=np.int8)
        self.infected_by_combat_scratch = np.zeros(n, dtype=np.int8)
        self.turned_inside_sm = np.zeros(n, dtype=np.int8)

        # 武装反击与检伤隔离（Exp C1 / C2）
        self.zombie_hp = np.full(n, 100.0, dtype=np.float32)
        self.sm_stay_timer = np.zeros(n, dtype=np.float32)
        self.arm_checked = np.zeros(n, dtype=np.int8)
        self.is_armed = np.zeros(n, dtype=np.int8)
        self.melee_cd = np.zeros(n, dtype=np.float32)
        self.screen_checked = np.zeros(n, dtype=np.int8)
        self.combat_screen_timer = np.full(n, -1.0, dtype=np.float32)

        # 门禁与房间状态（4 扇门：0超市北, 1超市南, 2影院, 3洗手间）
        n_doors = len(bp.doors)
        self.door_rects = np.array([[d.x0, d.y0, d.x1, d.y1] for d in bp.doors], dtype=np.float32)
        self.door_centers = np.array([[d.cx, d.cy] for d in bp.doors], dtype=np.float32)
        self.door_out_n = np.array([[d.out_nx, d.out_ny] for d in bp.doors], dtype=np.float32)
        self.door_room = np.array([d.room_id for d in bp.doors], dtype=np.int8)
        self.door_hp = np.array([d.max_hp for d in bp.doors], dtype=np.float32)
        self.door_locked = np.zeros(n_doors, dtype=np.int8)          # 1=已顶门反锁
        self.door_unlock_timer = np.full(n_doors, -1.0, dtype=np.float32)  # 室内变尸后反锁解锁倒计时 6~10s
        self.door_attackers = np.zeros(n_doors, dtype=np.int32)
        self.door_bracers = np.zeros(n_doors, dtype=np.int32)
        self.door_ext_breach_time = np.full(n_doors, -1.0, dtype=np.float32)  # 外部撞破时刻
        self.door_any_open_time = np.full(n_doors, -1.0, dtype=np.float32)    # 外部撞破或内部拉开时刻

        # 房间状态（0主大厅, 1超市, 2影院, 3洗手间）
        self.room_empty_timer = np.zeros(4, dtype=np.float32)
        self.room_internal_outbreak = np.zeros(4, dtype=np.int8)      # 该房间是否已发生室内变尸
        self.room_first_internal_turn_t = np.full(4, -1.0, dtype=np.float32)

        # 4 个主出口
        self.exit_centers = np.array([[ex.cx, ex.cy] for ex in bp.exits], dtype=np.float32)
        self.exit_crowd = np.zeros(len(bp.exits), dtype=np.int32)

        # 活跃声波环（最多 32 个，15m 半径）
        self.max_waves = 32
        self.wave_x = np.zeros(self.max_waves, dtype=np.float32)
        self.wave_y = np.zeros(self.max_waves, dtype=np.float32)
        self.wave_r = np.zeros(self.max_waves, dtype=np.float32)
        self.wave_active = np.zeros(self.max_waves, dtype=np.int8)
        self.wave_kind = np.zeros(self.max_waves, dtype=np.int8)  # 0=恐慌尖叫, 1=撕咬/变尸, 2=破门

        # 事件日志
        self.scream_events: List[Tuple[float, float, float, int]] = []  # (t, x, y, kind)
        self.kill_events: List[Tuple[float, float, float, int, int]] = []  # (t, x, y, killer_id, zombie_id)

        # 运行时核心指标
        self.first_bite_time = -1.0
        self.outbreak_started = False
        self.sm_trojan_entered_before_breach = 0
        self.sm_secondary_combat_turns = 0
        self.sm_screen_caught_door = 0
        self.sm_screen_caught_combat = 0
        self.nan_detected = False
        self.wall_penetration_count = 0

        # 初始僵尸流场（1.0m 粗栅格）
        healthy_m = (self.state == STATE_CALM) | (self.state == STATE_PANICKED)
        self.ff_z_x, self.ff_z_y = _rebuild_zombie_flow_coarse(
            bp, self.door_rects, self.door_hp, self.pos_x, self.pos_y, healthy_m
        )

        # 缓存静态流场引用
        self.ff_exit_x, self.ff_exit_y = ffs["exit"][1], ffs["exit"][2]
        self.ff_sm_deep_x, self.ff_sm_deep_y = ffs["sm_deep"][1], ffs["sm_deep"][2]
        self.ff_sm_brace_x, self.ff_sm_brace_y = ffs["sm_brace"][1], ffs["sm_brace"][2]
        self.ff_sm_en_x, self.ff_sm_en_y = ffs["sm_evac_n"][1], ffs["sm_evac_n"][2]
        self.ff_sm_es_x, self.ff_sm_es_y = ffs["sm_evac_s"][1], ffs["sm_evac_s"][2]
        self.ff_shelter_x, self.ff_shelter_y = ffs["shelter"][1], ffs["shelter"][2]
        self.ff_rr_brace_x, self.ff_rr_brace_y = ffs["rr_brace"][1], ffs["rr_brace"][2]
        self.ff_cin_brace_x, self.ff_cin_brace_y = ffs["cin_brace"][1], ffs["cin_brace"][2]
        self.ff_hub_x, self.ff_hub_y = ffs["corridor_hub"][1], ffs["corridor_hub"][2]

    def _emit_wave(self, x: float, y: float, kind: int, sim_time: float, record_events: bool):
        free_slots = np.where(self.wave_active == 0)[0]
        if free_slots.size > 0:
            sw = int(free_slots[0])
            self.wave_active[sw] = 1
            self.wave_x[sw] = x
            self.wave_y[sw] = y
            self.wave_r[sw] = 0.4
            self.wave_kind[sw] = kind
        if record_events:
            self.scream_events.append((round(sim_time, 3), round(float(x), 2), round(float(y), 2), int(kind)))

    def _on_internal_room_turn(self, room_id: int, sim_time: float):
        """处理密闭房间内的变尸事件：标记室内爆发、唤醒全室人员恐慌、对仍完好的反锁门施加 6~10s 解锁延迟。"""
        if room_id < 1 or room_id > 3:
            return
        if self.room_first_internal_turn_t[room_id] < 0.0:
            self.room_first_internal_turn_t[room_id] = sim_time
        self.room_internal_outbreak[room_id] = 1

        # 房间内所有冷静活人瞬间惊醒
        rooms = _get_room_id_vec(self.pos_x, self.pos_y)
        wake = (rooms == room_id) & (self.state == STATE_CALM)
        if np.any(wake):
            self.state[wake] = STATE_PANICKED
            unrec = wake & (self.panic_time < 0.0)
            self.panic_time[unrec] = sim_time

        # 若该房间有完好且已反锁的门，启动 6.0 ~ 10.0s 开锁解锁延迟（仅在尚未开始解锁时启动）
        for g in range(4):
            if self.door_room[g] == room_id and self.door_hp[g] > 0.0:
                if self.door_locked[g] == 1 and self.door_unlock_timer[g] < 0.0:
                    self.door_unlock_timer[g] = float(self.rng.uniform(6.0, 10.0))

    def _step(self, step: int, sim_time: float, record_events: bool):
        dt = self.dt
        n = self.n
        bp = self.bp
        cfg = self.cfg
        st = self.state
        px = self.pos_x
        py = self.pos_y
        vx = self.vel_x
        vy = self.vel_y

        # 递减各类个体计时器
        np.maximum(self.bite_cd - dt, 0.0, out=self.bite_cd)
        np.maximum(self.scream_cd - dt, 0.0, out=self.scream_cd)
        np.maximum(self.escape_grace - dt, 0.0, out=self.escape_grace)
        np.maximum(self.melee_cd - dt, 0.0, out=self.melee_cd)

        rooms = _get_room_id_vec(px, py)

        # ---------------------------------------------------------------------
        # 1. 更新撕咬牵制倒计时 (BITING_VICTIM & ZOMBIE_BITING)
        # ---------------------------------------------------------------------
        biting_z = np.where(st == STATE_ZOMBIE_BITING)[0]
        if biting_z.size > 0:
            self.bite_timer[biting_z] -= dt
            for zi in biting_z:
                vi = int(self.bite_partner[zi])
                # 受害者每 1.5s 持续发出尖叫声波
                if vi >= 0 and self.scream_cd[vi] <= 0.0:
                    self.scream_cd[vi] = 1.5
                    self._emit_wave(px[vi], py[vi], 1, sim_time, record_events)
                if self.bite_timer[zi] <= 0.0:
                    st[zi] = STATE_ZOMBIE
                    self.bite_cd[zi] = 0.35
                    self.bite_partner[zi] = -1
                    if vi >= 0 and st[vi] == STATE_BITING_VICTIM:
                        self.bite_partner[vi] = -1
                        if cfg.t_incubate <= 0.0:
                            # BITE_ONLY_0S：纠缠结束立刻变尸（非潜伏期木马爆雷，仅唤醒室内恐慌，不计入潜伏爆雷时刻）
                            st[vi] = STATE_ZOMBIE
                            self.zombie_hp[vi] = 100.0
                            self.turn_time[vi] = sim_time
                            self.bite_cd[vi] = 0.35
                        else:
                            # LATENT：进入隐蔽潜伏态 + 2.0s 脱离保护期
                            st[vi] = STATE_INCUBATING
                            self.incubate_timer[vi] = cfg.t_incubate
                            self.escape_grace[vi] = 2.0
                            if self.panic_time[vi] < 0.0:
                                self.panic_time[vi] = sim_time

        # ---------------------------------------------------------------------
        # 2. 更新潜伏期倒计时与原地变尸「木马内爆」
        # ---------------------------------------------------------------------
        inc_idx = np.where(st == STATE_INCUBATING)[0]
        if inc_idx.size > 0:
            self.incubate_timer[inc_idx] -= dt
            # Exp C2: 近战后强制检伤倒计时（2.0s 查出 90% 擦伤者并隔离）
            if cfg.enable_screening:
                chk_m = self.combat_screen_timer[inc_idx] > 0.0
                if np.any(chk_m):
                    c_ids = inc_idx[chk_m]
                    self.combat_screen_timer[c_ids] -= dt
                    done_ids = c_ids[self.combat_screen_timer[c_ids] <= 0.0]
                    for cid in done_ids:
                        self.combat_screen_timer[cid] = -1.0
                        if st[cid] == STATE_INCUBATING:
                            st[cid] = STATE_ISOLATED
                            vx[cid] = 0.0
                            vy[cid] = 0.0
                            self.is_armed[cid] = 0
                            self.sm_screen_caught_combat += 1

            turned_ids = inc_idx[(st[inc_idx] == STATE_INCUBATING) & (self.incubate_timer[inc_idx] <= 0.0)]
            for ti in turned_ids:
                st[ti] = STATE_ZOMBIE
                self.zombie_hp[ti] = 100.0
                self.is_armed[ti] = 0
                self.incubate_timer[ti] = 0.0
                self.turn_time[ti] = sim_time
                self.bite_cd[ti] = 0.25
                self._emit_wave(px[ti], py[ti], 1, sim_time, record_events)
                rm = int(rooms[ti])
                if rm >= 1:
                    if rm == ROOM_SUPERMARKET:
                        self.turned_inside_sm[ti] = 1
                        if self.infected_by_combat_scratch[ti] == 1:
                            self.sm_secondary_combat_turns += 1
                    self._on_internal_room_turn(rm, sim_time)

        # ---------------------------------------------------------------------
        # 3. 更新超市停留时长 -> 45% 持械武装 (Exp C1/C2) + 潜伏者入超市追踪 & 90% 门口检伤 (Exp C2)
        # ---------------------------------------------------------------------
        in_sm_human = (rooms == ROOM_SUPERMARKET) & ((st == STATE_CALM) | (st == STATE_PANICKED) | (st == STATE_INCUBATING))
        if np.any(in_sm_human):
            # 记录首次进入超市时刻（对原本就在外面的潜伏者尤为重要）
            sm_ids = np.where(in_sm_human)[0]
            # 门口 90% 检伤隔离（仅 Exp C2，严格针对在超市外被咬、携毒进入超市的潜伏人员）
            if cfg.enable_screening:
                trojan_unscreened = sm_ids[
                    (st[sm_ids] == STATE_INCUBATING) &
                    (self.screen_checked[sm_ids] == 0) &
                    (self.bitten_room[sm_ids] != ROOM_SUPERMARKET) &
                    (self.infected_by_combat_scratch[sm_ids] == 0)
                ]
                for tid in trojan_unscreened:
                    self.screen_checked[tid] = 1
                    if float(self.rng.random()) < 0.90:
                        st[tid] = STATE_ISOLATED
                        vx[tid] = 0.0
                        vy[tid] = 0.0
                        self.sm_screen_caught_door += 1

            # 重新筛选仍在超市且未被隔离的人
            in_sm_active = (rooms == ROOM_SUPERMARKET) & ((st == STATE_CALM) | (st == STATE_PANICKED) | (st == STATE_INCUBATING))
            # 统计在超市双门尚未破防/洞开前，「从超市外部被咬并混入超市内部」的真正潜伏木马人数
            sm_any_door_open = (self.door_any_open_time[0] >= 0.0) or (self.door_any_open_time[1] >= 0.0)
            trojan_in_sm = np.where(
                (rooms == ROOM_SUPERMARKET) &
                (st == STATE_INCUBATING) &
                (self.entered_sm_as_trojan == 0) &
                (self.bitten_room != ROOM_SUPERMARKET) &
                (self.infected_by_combat_scratch == 0)
            )[0]
            if trojan_in_sm.size > 0:
                self.entered_sm_as_trojan[trojan_in_sm] = 1
                unrec_e = trojan_in_sm[self.enter_sm_time[trojan_in_sm] < 0.0]
                self.enter_sm_time[unrec_e] = sim_time
                if not sm_any_door_open:
                    self.sm_trojan_entered_before_breach += int(trojan_in_sm.size)

            # 爆发开始后（恐慌或潜伏），超市内存活累计满 5.0s -> 45% 抄家伙升级为 ARMED_DEFENDER
            if cfg.enable_armed and self.outbreak_started:
                arm_cand = in_sm_active & ((st == STATE_PANICKED) | (st == STATE_INCUBATING)) & (self.arm_checked == 0)
                if np.any(arm_cand):
                    self.sm_stay_timer[arm_cand] += dt
                    ready = np.where(arm_cand & (self.sm_stay_timer >= 5.0))[0]
                    if ready.size > 0:
                        self.arm_checked[ready] = 1
                        rolls = self.rng.random(ready.size)
                        self.is_armed[ready[rolls < 0.45]] = 1

        # ---------------------------------------------------------------------
        # 4. 更新房间活人计数（空房 2.0s 清场离房）+ 出口排队人数（Faster-is-Slower）
        # ---------------------------------------------------------------------
        healthy_mask = (st == STATE_CALM) | (st == STATE_PANICKED)
        human_like_mask = healthy_mask | (st == STATE_INCUBATING)
        active_mask = human_like_mask | (st == STATE_ZOMBIE) | (st == STATE_BITING_VICTIM) | (st == STATE_ZOMBIE_BITING)

        for r in range(1, 4):
            if np.any(healthy_mask & (rooms == r)):
                self.room_empty_timer[r] = 0.0
            else:
                self.room_empty_timer[r] += dt

        # 4 个主出口 3.8m 漏斗区人数
        h_idx_all = np.where(human_like_mask)[0]
        hx_all = px[h_idx_all]
        hy_all = py[h_idx_all]
        for e in range(4):
            d2e = (hx_all - self.exit_centers[e, 0]) ** 2 + (hy_all - self.exit_centers[e, 1]) ** 2
            self.exit_crowd[e] = int(np.sum(d2e <= 3.8 * 3.8))

        # ---------------------------------------------------------------------
        # 5. 更新活跃声波环（15m 扩散唤醒冷静活人）
        # ---------------------------------------------------------------------
        calm_idx = np.where(st == STATE_CALM)[0]
        if np.any(self.wave_active == 1):
            wave_speed = 24.0
            wave_max_r = 15.0
            for w in np.where(self.wave_active == 1)[0]:
                r_prev = float(self.wave_r[w])
                r_now = r_prev + wave_speed * dt
                self.wave_r[w] = r_now
                if calm_idx.size > 0:
                    dx = px[calm_idx] - self.wave_x[w]
                    dy = py[calm_idx] - self.wave_y[w]
                    d2 = dx * dx + dy * dy
                    r_p2 = max(0.0, r_prev - 1.2) ** 2
                    hit = (d2 >= r_p2) & (d2 <= r_now * r_now)
                    if np.any(hit):
                        hit_ids = calm_idx[hit]
                        st[hit_ids] = STATE_PANICKED
                        unrec = hit_ids[self.panic_time[hit_ids] < 0.0]
                        self.panic_time[unrec] = sim_time
                        # 连锁尖叫（dt=0.05s 折算概率）
                        sc_ok = hit_ids[(self.scream_cd[hit_ids] <= 0.0) & (self.rng.random(hit_ids.size) < 0.08)]
                        for sid in sc_ok[:2]:
                            self.scream_cd[sid] = 6.5
                            self._emit_wave(px[sid], py[sid], 0, sim_time, record_events)
                        calm_idx = np.where(st == STATE_CALM)[0]
                if r_now >= wave_max_r:
                    self.wave_active[w] = 0

        # ---------------------------------------------------------------------
        # 6. 结算 4 扇门禁：外部拍门、内部顶门反锁、反锁解锁倒计时与破防
        # ---------------------------------------------------------------------
        self.door_attackers[:] = 0
        self.door_bracers[:] = 0
        z_active_idx = np.where(st == STATE_ZOMBIE)[0]

        for g in range(4):
            if self.door_hp[g] <= 0.0:
                self.door_locked[g] = 0
                continue
            dcx = float(self.door_centers[g, 0])
            dcy = float(self.door_centers[g, 1])
            onx = float(self.door_out_n[g, 0])
            ony = float(self.door_out_n[g, 1])
            g_room = int(self.door_room[g])

            # 统计外部拍门丧尸（不含正在咬人的 ZOMBIE_BITING）
            if z_active_idx.size > 0:
                rx = px[z_active_idx] - dcx
                ry = py[z_active_idx] - dcy
                d2 = rx * rx + ry * ry
                side = rx * onx + ry * ony
                atk = int(np.sum((d2 < 3.6 * 3.6) & (side > -0.2)))
                self.door_attackers[g] = atk
            else:
                atk = 0

            # 统计门后顶门活人（包括潜伏态，因为外观不可区分、照常参与顶门！）
            # 但一旦该房间发生室内变尸，平民放弃顶门转而抢门逃生！
            brc = 0
            if h_idx_all.size > 0 and self.room_internal_outbreak[g_room] == 0:
                rx = hx_all - dcx
                ry = hy_all - dcy
                d2 = rx * rx + ry * ry
                side = rx * onx + ry * ony
                brc_mask = (d2 < 4.6 * 4.6) & (side < 0.0)
                brc = int(np.sum(brc_mask))
                self.door_bracers[g] = brc
                # 记录潜伏者参与超市顶门的首次时刻（用于 Hero Seed TROJAN_SUBJECT 叙事）
                if g_room == ROOM_SUPERMARKET and brc > 0:
                    brc_ids = h_idx_all[brc_mask]
                    t_brc = brc_ids[(st[brc_ids] == STATE_INCUBATING) & (self.sm_brace_time[brc_ids] < 0.0)]
                    if t_brc.size > 0:
                        self.sm_brace_time[t_brc] = sim_time

            # 门反锁状态更新：爆发后只要有活人在门内顶门，门即进入顶门反锁态
            if self.outbreak_started and brc >= 2 and self.room_internal_outbreak[g_room] == 0:
                self.door_locked[g] = 1

            # 若发生室内变尸并启动了 6~10s 反锁解锁延迟
            if self.door_unlock_timer[g] > 0.0:
                self.door_unlock_timer[g] -= dt
                if self.door_unlock_timer[g] <= 0.0:
                    # 室内人群强行拉开/冲破反锁门 -> 外门耐久直接归零，放进外部尸潮！
                    self.door_unlock_timer[g] = 0.0
                    self.door_hp[g] = 0.0
                    self.door_locked[g] = 0
                    if self.door_any_open_time[g] < 0.0:
                        self.door_any_open_time[g] = sim_time
                    self._emit_wave(dcx, dcy, 2, sim_time, record_events)
                    continue

            # 外部尸潮拍门扣血（沿用 EP01 耐久标定）
            if atk > 0:
                base_dps = 0.72 if g < 2 else (0.78 if g == 2 else 0.88)
                brace_div = 1.0 + 0.042 * brc
                dps = (float(atk) ** 0.85) * base_dps / brace_div
                max_dps = 3.4 if g < 2 else 3.8
                if dps > max_dps:
                    dps = max_dps
                self.door_hp[g] -= dps * dt
                if self.door_hp[g] <= 0.0:
                    self.door_hp[g] = 0.0
                    self.door_locked[g] = 0
                    self.door_unlock_timer[g] = -1.0
                    if self.door_ext_breach_time[g] < 0.0:
                        self.door_ext_breach_time[g] = sim_time
                    if self.door_any_open_time[g] < 0.0:
                        self.door_any_open_time[g] = sim_time
                    self._emit_wave(dcx, dcy, 2, sim_time, record_events)

        sm_n_broken = (self.door_hp[0] <= 0.0)
        sm_s_broken = (self.door_hp[1] <= 0.0)
        cin_broken = (self.door_hp[2] <= 0.0)
        rr_broken = (self.door_hp[3] <= 0.0)

        # 房间破门唤醒冷静活人
        wake_br = (st == STATE_CALM) & (
            ((rooms == ROOM_SUPERMARKET) & (sm_n_broken or sm_s_broken)) |
            ((rooms == ROOM_CINEMA) & cin_broken) |
            ((rooms == ROOM_RESTROOM) & rr_broken)
        )
        if np.any(wake_br):
            st[wake_br] = STATE_PANICKED
            unrec = wake_br & (self.panic_time < 0.0)
            self.panic_time[unrec] = sim_time

        # ---------------------------------------------------------------------
        # 7. 超市武装反击交锋（Exp C1 / C2）：1.6m 近战围攻 + 换血擦伤风险
        # ---------------------------------------------------------------------
        armed_idx = np.where((self.is_armed == 1) & ((st == STATE_PANICKED) | (st == STATE_INCUBATING) | (st == STATE_CALM)))[0]
        # 超市内部或已破门突入口处的丧尸（包含正在咬人的丧尸，可被围攻解救/击杀）
        z_comb_mask = ((st == STATE_ZOMBIE) | (st == STATE_ZOMBIE_BITING)) & (
            (rooms == ROOM_SUPERMARKET) | ((px >= 86.5) & (py >= 14.0) & (sm_n_broken or sm_s_broken))
        )
        z_comb_idx = np.where(z_comb_mask)[0]

        if cfg.enable_armed and armed_idx.size > 0 and z_comb_idx.size > 0:
            ia_m, iz_m = _sweep_pairs_cross(px[armed_idx], py[armed_idx], px[z_comb_idx], py[z_comb_idx], 2.2)
            if ia_m.size > 0:
                a_ids = armed_idx[ia_m]
                z_ids = z_comb_idx[iz_m]
                # 统计每只丧尸周围 2.2m 内的围攻武装人数
                z_surr_cnt = np.zeros(z_comb_idx.size, dtype=np.int32)
                np.add.at(z_surr_cnt, iz_m, 1)

                # 筛选 <= 1.6m 且攻击就绪的武装者
                dx_m = px[a_ids] - px[z_ids]
                dy_m = py[a_ids] - py[z_ids]
                in_rng = (dx_m * dx_m + dy_m * dy_m <= 1.6 * 1.6) & (self.melee_cd[a_ids] <= 0.0)
                if np.any(in_rng):
                    ra = a_ids[in_rng]
                    rz = z_ids[in_rng]
                    r_zlocal = iz_m[in_rng]
                    los_m = _has_los_vec(px[ra], py[ra], px[rz], py[rz], bp.static_vision_blocked, n_samples=6)
                    for idx_k in np.where(los_m)[0]:
                        aid = int(ra[idx_k])
                        zid = int(rz[idx_k])
                        if self.melee_cd[aid] > 0.0:
                            continue
                        if st[zid] != STATE_ZOMBIE and st[zid] != STATE_ZOMBIE_BITING:
                            continue
                        self.melee_cd[aid] = 1.2
                        dmg = float(self.rng.uniform(18.0, 28.0))
                        self.zombie_hp[zid] -= dmg

                        # 近战换血擦伤判定（1v1: 0.35, 2人: 0.20, >=3人: 0.10）
                        n_gang = int(z_surr_cnt[r_zlocal[idx_k]])
                        p_scr = 0.35 if n_gang <= 1 else (0.20 if n_gang == 2 else 0.10)
                        if (st[aid] == STATE_CALM or st[aid] == STATE_PANICKED) and float(self.rng.random()) < p_scr:
                            if cfg.t_incubate > 0.0:
                                st[aid] = STATE_INCUBATING
                                self.incubate_timer[aid] = cfg.t_incubate
                                self.bitten_time[aid] = sim_time
                                self.bitten_room[aid] = ROOM_SUPERMARKET
                                self.infected_by_combat_scratch[aid] = 1
                                # Exp C2: 近战击退后强制检伤（90% 在 2.0s 内查出伤口并隔离）
                                if cfg.enable_screening and float(self.rng.random()) < 0.90:
                                    self.combat_screen_timer[aid] = 2.0
                            else:
                                st[aid] = STATE_ZOMBIE
                                self.zombie_hp[aid] = 100.0
                                self.is_armed[aid] = 0
                                self.turn_time[aid] = sim_time

                        # 检查丧尸是否被击倒清除
                        if self.zombie_hp[zid] <= 0.0:
                            # 若该丧尸正在咬人，释放受害者（已受伤转潜伏/转尸）
                            if st[zid] == STATE_ZOMBIE_BITING:
                                vi = int(self.bite_partner[zid])
                                self.bite_partner[zid] = -1
                                if vi >= 0 and st[vi] == STATE_BITING_VICTIM:
                                    self.bite_partner[vi] = -1
                                    if cfg.t_incubate > 0.0:
                                        st[vi] = STATE_INCUBATING
                                        self.incubate_timer[vi] = cfg.t_incubate
                                        self.escape_grace[vi] = 2.0
                                    else:
                                        st[vi] = STATE_ZOMBIE
                                        self.zombie_hp[vi] = 100.0
                                        self.turn_time[vi] = sim_time
                            st[zid] = STATE_NEUTRALIZED
                            vx[zid] = 0.0
                            vy[zid] = 0.0
                            self.kill_events.append((round(sim_time, 3), round(float(px[zid]), 2), round(float(py[zid]), 2), aid, zid))

        # ---------------------------------------------------------------------
        # 8. 向量化社会力 + 咬人判定 + 视觉感知（1D Sweep-and-Prune）
        # ---------------------------------------------------------------------
        rep_x = np.zeros(n, dtype=np.float32)
        rep_y = np.zeros(n, dtype=np.float32)

        act_idx = np.where(
            (st == STATE_CALM) | (st == STATE_PANICKED) | (st == STATE_INCUBATING) |
            (st == STATE_ZOMBIE) | (st == STATE_BITING_VICTIM) | (st == STATE_ZOMBIE_BITING)
        )[0]

        # 8A. 近距社会力与硬碰撞（R = 1.65m）
        u_rel, v_rel = _sweep_pairs_self(px[act_idx], py[act_idx], 1.65)
        if u_rel.size > 0:
            iu = act_idx[u_rel]
            iv = act_idx[v_rel]
            both_z = ((st[iu] == STATE_ZOMBIE) | (st[iu] == STATE_ZOMBIE_BITING)) & \
                     ((st[iv] == STATE_ZOMBIE) | (st[iv] == STATE_ZOMBIE_BITING))
            dx = px[iu] - px[iv]
            dy = py[iu] - py[iv]
            d2 = dx * dx + dy * dy
            max_d2 = np.where(both_z, 2.7225, 1.8225)
            keep = d2 < max_d2
            if np.any(keep):
                iu = iu[keep]
                iv = iv[keep]
                both_z = both_z[keep]
                dx = dx[keep]
                dy = dy[keep]
                d = np.sqrt(d2[keep]) + 1e-6
                nx_ij = dx / d
                ny_ij = dy / d
                overlap = (2.0 * AGENT_RADIUS) - d

                f_soc_z = np.minimum(18.0 * np.exp((0.95 - d) / 0.34), 42.0)
                f_soc_h = np.minimum(13.5 * np.exp(overlap / 0.16), 45.0)
                f_soc = np.where(both_z, f_soc_z, f_soc_h)

                fx_p = f_soc * nx_ij
                fy_p = f_soc * ny_ij

                # 硬接触弹性力 + 切向摩擦（Faster-is-Slower，按 20Hz 步长等效标定）
                ov_m = overlap > 0.0
                if np.any(ov_m):
                    ov = np.where(ov_m, overlap, 0.0)
                    f_body = 85.0 * ov
                    fx_p += f_body * nx_ij
                    fy_p += f_body * ny_ij
                    tx_ij = -ny_ij
                    ty_ij = nx_ij
                    dv_t = (vx[iv] - vx[iu]) * tx_ij + (vy[iv] - vy[iu]) * ty_ij
                    f_fric = 24.0 * ov * dv_t
                    fx_p += f_fric * tx_ij
                    fy_p += f_fric * ty_ij

                np.add.at(rep_x, iu, fx_p)
                np.add.at(rep_y, iu, fy_p)
                np.add.at(rep_x, iv, -fx_p)
                np.add.at(rep_y, iv, -fy_p)

        # 8B. 丧尸 <-> 人类 跨阵营交互
        # 1) 咬人判定（0.82m）每步 20Hz 严格执行
        # 2) 11m 中距视线搜敌/闪避与 4m 人群对齐每 2 步 (10Hz = 0.10s) 刷新缓存，提速 2.5 倍！
        z_idx = np.where(st == STATE_ZOMBIE)[0]
        h_target_idx = np.where((st == STATE_CALM) | (st == STATE_PANICKED))[0]

        if sim_time >= 1.0 and z_idx.size > 0 and h_target_idx.size > 0:
            z_ready = z_idx[self.bite_cd[z_idx] <= 0.0]
            h_vuln = h_target_idx[self.escape_grace[h_target_idx] <= 0.0]
            if z_ready.size > 0 and h_vuln.size > 0:
                ib_z, ib_h = _sweep_pairs_cross(px[z_ready], py[z_ready], px[h_vuln], py[h_vuln], 0.82)
                if ib_z.size > 0:
                    bz = z_ready[ib_z]
                    bh = h_vuln[ib_h]
                    los_b = _has_los_vec(px[bz], py[bz], px[bh], py[bh], bp.static_vision_blocked, n_samples=5)
                    for kk in np.where(los_b)[0]:
                        zi_b = int(bz[kk])
                        hi_b = int(bh[kk])
                        if st[zi_b] != STATE_ZOMBIE or self.bite_cd[zi_b] > 0.0:
                            continue
                        if st[hi_b] != STATE_CALM and st[hi_b] != STATE_PANICKED:
                            continue
                        blocked_door = False
                        for g in range(4):
                            if self.door_hp[g] > 0.0:
                                dcx, dcy = self.door_centers[g, 0], self.door_centers[g, 1]
                                if abs(px[zi_b] - dcx) < 2.6 and abs(py[zi_b] - dcy) < 2.6:
                                    onx, ony = self.door_out_n[g, 0], self.door_out_n[g, 1]
                                    si = (px[zi_b] - dcx) * onx + (py[zi_b] - dcy) * ony
                                    sj = (px[hi_b] - dcx) * onx + (py[hi_b] - dcy) * ony
                                    if si * sj <= 0.0:
                                        blocked_door = True
                                        break
                        if blocked_door:
                            continue

                        # 执行扑咬！
                        if self.first_bite_time < 0.0:
                            self.first_bite_time = sim_time
                        self.outbreak_started = True
                        self.bitten_time[hi_b] = sim_time
                        self.bitten_room[hi_b] = rooms[hi_b]
                        self._emit_wave(px[hi_b], py[hi_b], 1, sim_time, record_events)

                        if cfg.bite_dur_max <= 0.0:
                            # EP01_INSTANT：瞬间转化（20Hz 等效冷却标定）
                            st[hi_b] = STATE_ZOMBIE
                            self.zombie_hp[hi_b] = 100.0
                            self.turn_time[hi_b] = sim_time
                            self.bite_cd[zi_b] = 0.42
                            self.bite_cd[hi_b] = 0.55
                        else:
                            # 撕咬耗时与牵制 U(3.0, 4.5)s
                            dur = float(self.rng.uniform(cfg.bite_dur_min, cfg.bite_dur_max))
                            st[zi_b] = STATE_ZOMBIE_BITING
                            st[hi_b] = STATE_BITING_VICTIM
                            self.bite_timer[zi_b] = dur
                            self.bite_timer[hi_b] = dur
                            self.bite_partner[zi_b] = hi_b
                            self.bite_partner[hi_b] = zi_b
                            self.scream_cd[hi_b] = 1.5
                            vx[zi_b] = 0.0
                            vy[zi_b] = 0.0
                            vx[hi_b] = 0.0
                            vy[hi_b] = 0.0

        # 中距视觉感知与人群网格（每 2 步 = 0.10s 刷新一次）
        if (step & 1) == 1:
            self.cached_nh_d.fill(999.0)
            self.cached_nz_d.fill(999.0)
            self.cached_ncz_d.fill(999.0)

            z_idx_v = np.where(st == STATE_ZOMBIE)[0]
            h_target_v = np.where((st == STATE_CALM) | (st == STATE_PANICKED))[0]

            if z_idx_v.size > 0 and h_target_v.size > 0:
                iz_r, ih_r = _sweep_pairs_cross(px[z_idx_v], py[z_idx_v], px[h_target_v], py[h_target_v], 11.0)
                if iz_r.size > 0:
                    zi_all = z_idx_v[iz_r]
                    hi_all = h_target_v[ih_r]
                    dx_zh = px[hi_all] - px[zi_all]
                    dy_zh = py[hi_all] - py[zi_all]
                    d2_zh = dx_zh * dx_zh + dy_zh * dy_zh
                    los_zh = _has_los_vec(px[zi_all], py[zi_all], px[hi_all], py[hi_all], bp.static_vision_blocked, n_samples=5)
                    same_or_open = (rooms[zi_all] == rooms[hi_all]) | (
                        (((rooms[zi_all] != ROOM_SUPERMARKET) & (rooms[hi_all] != ROOM_SUPERMARKET)) | (sm_n_broken or sm_s_broken)) &
                        (((rooms[zi_all] != ROOM_CINEMA) & (rooms[hi_all] != ROOM_CINEMA)) | cin_broken) &
                        (((rooms[zi_all] != ROOM_RESTROOM) & (rooms[hi_all] != ROOM_RESTROOM)) | rr_broken)
                    )
                    vis_ok = los_zh & same_or_open
                    if np.any(vis_ok):
                        v_zi = zi_all[vis_ok]
                        v_hi = hi_all[vis_ok]
                        v_d = np.sqrt(d2_zh[vis_ok])
                        v_dx = dx_zh[vis_ok]
                        v_dy = dy_zh[vis_ok]
                        ord_desc = np.argsort(v_d)[::-1]
                        v_zi_d = v_zi[ord_desc]
                        v_hi_d = v_hi[ord_desc]
                        v_d_d = v_d[ord_desc]
                        v_dx_d = v_dx[ord_desc]
                        v_dy_d = v_dy[ord_desc]
                        self.cached_nh_d[v_zi_d] = v_d_d
                        self.cached_nh_dx[v_zi_d] = v_dx_d
                        self.cached_nh_dy[v_zi_d] = v_dy_d
                        self.cached_nz_d[v_hi_d] = v_d_d
                        self.cached_nz_dx[v_hi_d] = -v_dx_d
                        self.cached_nz_dy[v_hi_d] = -v_dy_d

            inc_ev_idx = np.where(st == STATE_INCUBATING)[0]
            if z_idx_v.size > 0 and inc_ev_idx.size > 0:
                iz_i, ih_i = _sweep_pairs_cross(px[z_idx_v], py[z_idx_v], px[inc_ev_idx], py[inc_ev_idx], 5.8)
                if iz_i.size > 0:
                    zi_e = z_idx_v[iz_i]
                    hi_e = inc_ev_idx[ih_i]
                    los_e = _has_los_vec(px[zi_e], py[zi_e], px[hi_e], py[hi_e], bp.static_vision_blocked, n_samples=5)
                    if np.any(los_e):
                        zi_e = zi_e[los_e]
                        hi_e = hi_e[los_e]
                        dx_e = px[hi_e] - px[zi_e]
                        dy_e = py[hi_e] - py[zi_e]
                        d_e = np.hypot(dx_e, dy_e)
                        ord_d = np.argsort(d_e)[::-1]
                        self.cached_nz_d[hi_e[ord_d]] = d_e[ord_d]
                        self.cached_nz_dx[hi_e[ord_d]] = dx_e[ord_d]
                        self.cached_nz_dy[hi_e[ord_d]] = dy_e[ord_d]

            if cfg.enable_armed and armed_idx.size > 0 and z_comb_idx.size > 0:
                ia_c, iz_c = _sweep_pairs_cross(px[armed_idx], py[armed_idx], px[z_comb_idx], py[z_comb_idx], 18.0)
                if ia_c.size > 0:
                    a_c = armed_idx[ia_c]
                    z_c = z_comb_idx[iz_c]
                    dx_c = px[z_c] - px[a_c]
                    dy_c = py[z_c] - py[a_c]
                    d_c = np.hypot(dx_c, dy_c)
                    ord_c = np.argsort(d_c)[::-1]
                    self.cached_ncz_d[a_c[ord_c]] = d_c[ord_c]
                    self.cached_ncz_dx[a_c[ord_c]] = dx_c[ord_c]
                    self.cached_ncz_dy[a_c[ord_c]] = dy_c[ord_c]

            # 8C. O(N) 空间网格统计周围 4m 恐慌人群
            cg_nx, cg_ny = 60, 40
            pan_mask = (st == STATE_PANICKED) | (st == STATE_INCUBATING)
            pan_grid_cnt = np.zeros((cg_ny, cg_nx), dtype=np.float32)
            pan_grid_vx = np.zeros((cg_ny, cg_nx), dtype=np.float32)
            pan_grid_vy = np.zeros((cg_ny, cg_nx), dtype=np.float32)
            if np.any(pan_mask):
                gx_p = np.clip((px[pan_mask] * 0.5).astype(np.int32), 0, cg_nx - 1)
                gy_p = np.clip((py[pan_mask] * 0.5).astype(np.int32), 0, cg_ny - 1)
                np.add.at(pan_grid_cnt, (gy_p, gx_p), 1.0)
                np.add.at(pan_grid_vx, (gy_p, gx_p), vx[pan_mask])
                np.add.at(pan_grid_vy, (gy_p, gx_p), vy[pan_mask])

            def _box3x3(arr):
                p = np.pad(arr, 1, mode="constant")
                return (p[:-2, :-2] + p[:-2, 1:-1] + p[:-2, 2:] +
                        p[1:-1, :-2] + p[1:-1, 1:-1] + p[1:-1, 2:] +
                        p[2:, :-2] + p[2:, 1:-1] + p[2:, 2:])

            gx_all = np.clip((px * 0.5).astype(np.int32), 0, cg_nx - 1)
            gy_all = np.clip((py * 0.5).astype(np.int32), 0, cg_ny - 1)
            self.cached_pan_seen = _box3x3(pan_grid_cnt)[gy_all, gx_all]
            self.cached_crowd_vx = _box3x3(pan_grid_vx)[gy_all, gx_all]
            self.cached_crowd_vy = _box3x3(pan_grid_vy)[gy_all, gx_all]

        nearest_h_d = self.cached_nh_d
        nearest_h_dx = self.cached_nh_dx
        nearest_h_dy = self.cached_nh_dy
        nearest_z_d = self.cached_nz_d
        nearest_z_dx = self.cached_nz_dx
        nearest_z_dy = self.cached_nz_dy
        nearest_cz_d = self.cached_ncz_d
        nearest_cz_dx = self.cached_ncz_dx
        nearest_cz_dy = self.cached_ncz_dy
        panicked_seen = self.cached_pan_seen
        crowd_vx = self.cached_crowd_vx
        crowd_vy = self.cached_crowd_vy

        # 冷静活人直视丧尸或目击多人狂奔 -> 转为恐慌
        if sim_time >= 1.0:
            sight_trig = 11.0 if self.outbreak_started else 1.15
            calm_m = (st == STATE_CALM)
            trig_sight = calm_m & (nearest_z_d < sight_trig)
            if np.any(trig_sight):
                ts_ids = np.where(trig_sight)[0]
                st[ts_ids] = STATE_PANICKED
                unrec = ts_ids[self.panic_time[ts_ids] < 0.0]
                self.panic_time[unrec] = sim_time
                sc_ok = ts_ids[(self.scream_cd[ts_ids] <= 0.0) & (self.rng.random(ts_ids.size) < 0.25)]
                for sid in sc_ok[:2]:
                    self.scream_cd[sid] = 5.5
                    self._emit_wave(px[sid], py[sid], 0, sim_time, record_events)
            # dt=0.05s 对应 EP01 0.07*3 ≈ 0.19
            trig_crowd = (st == STATE_CALM) & (panicked_seen >= 3.0) & (self.rng.random(n) < 0.19)
            if np.any(trig_crowd):
                st[trig_crowd] = STATE_PANICKED
                unrec = trig_crowd & (self.panic_time < 0.0)
                self.panic_time[unrec] = sim_time

        # ---------------------------------------------------------------------
        # 9. 全向量化期望速度决策（四阵营 + 破门撤离 + 室内内爆自困撤离 + 武装围攻）
        # ---------------------------------------------------------------------
        des_x = np.zeros(n, dtype=np.float32)
        des_y = np.zeros(n, dtype=np.float32)
        des_speed = np.zeros(n, dtype=np.float32)

        # 9A. 冷静活人漫步
        m_calm = (st == STATE_CALM)
        if np.any(m_calm):
            self.wander_ang[m_calm] += (self.rng.random(int(np.sum(m_calm))).astype(np.float32) - 0.5) * 1.4 * dt * 8.0
            des_x[m_calm] = np.cos(self.wander_ang[m_calm])
            des_y[m_calm] = np.sin(self.wander_ang[m_calm])
            des_speed[m_calm] = 0.72 * self.speed_scale[m_calm]

        # 9B. 恐慌活人 + 潜伏者（表现与恐慌活人一致，速度 0.92x；最后 5s 痉挛 0.30x）
        m_run = (st == STATE_PANICKED) | (st == STATE_INCUBATING)
        if np.any(m_run):
            r_idx = np.where(m_run)[0]
            rpx = px[r_idx]
            rpy = py[r_idx]
            rfac = self.faction[r_idx]
            rsub = self.subrole[r_idx]
            rrm = rooms[r_idx]
            r_arm = (self.is_armed[r_idx] == 1)

            dx_r = np.zeros(r_idx.size, dtype=np.float32)
            dy_r = np.zeros(r_idx.size, dtype=np.float32)
            spd_r = 4.35 * self.speed_scale[r_idx]

            # 预采样常用流场（最近邻 O(N) 极速采样）
            ex_x = _sample_grid_nearest(self.ff_exit_x, rpx, rpy)
            ex_y = _sample_grid_nearest(self.ff_exit_y, rpx, rpy)

            # 常规四阵营基础方向
            # 0: 冲门派
            m0 = (rfac == FACTION_SPRINTER)
            dx_r[m0], dy_r[m0] = ex_x[m0], ex_y[m0]
            spd_r[m0] = 4.65 * self.speed_scale[r_idx[m0]]

            # 1: 躲藏派
            m1 = (rfac == FACTION_HIDER)
            if np.any(m1):
                sh_x = _sample_grid_nearest(self.ff_shelter_x, rpx[m1], rpy[m1])
                sh_y = _sample_grid_nearest(self.ff_shelter_y, rpx[m1], rpy[m1])
                dx_r[m1], dy_r[m1] = sh_x, sh_y
                deep_h = m1 & (((rrm == ROOM_CINEMA) & (~cin_broken) & (rpx < 18.0)) |
                               ((rrm == ROOM_RESTROOM) & (~rr_broken) & (rpx < 16.5)))
                spd_r[deep_h] *= 0.35
                m1_rr = m1 & (rsub == 1) & (rrm == ROOM_RESTROOM) & (~rr_broken) & (self.room_internal_outbreak[ROOM_RESTROOM] == 0)
                if np.any(m1_rr):
                    dx_r[m1_rr] = _sample_grid_nearest(self.ff_rr_brace_x, rpx[m1_rr], rpy[m1_rr])
                    dy_r[m1_rr] = _sample_grid_nearest(self.ff_rr_brace_y, rpx[m1_rr], rpy[m1_rr])
                    near_rr = m1_rr & (np.abs(rpx - 19.4) < 2.2) & (np.abs(rpy - 72.0) < 2.2)
                    spd_r[near_rr] *= 0.45
                m1_cin = m1 & (rsub == 1) & (rrm == ROOM_CINEMA) & (~cin_broken) & (self.room_internal_outbreak[ROOM_CINEMA] == 0)
                if np.any(m1_cin):
                    dx_r[m1_cin] = _sample_grid_nearest(self.ff_cin_brace_x, rpx[m1_cin], rpy[m1_cin])
                    dy_r[m1_cin] = _sample_grid_nearest(self.ff_cin_brace_y, rpx[m1_cin], rpy[m1_cin])
                    near_c = m1_cin & (np.abs(rpx - 27.8) < 2.2) & (np.abs(rpy - 25.0) < 2.2)
                    spd_r[near_c] *= 0.45

            # 2: 超市派
            m2 = (rfac == FACTION_SUPERMARKET)
            if np.any(m2):
                m2_brc = m2 & (rsub == 1) & ((not sm_n_broken) or (not sm_s_broken)) & (self.room_internal_outbreak[ROOM_SUPERMARKET] == 0)
                m2_deep = m2 & (~m2_brc)
                if np.any(m2_deep):
                    dx_r[m2_deep] = _sample_grid_nearest(self.ff_sm_deep_x, rpx[m2_deep], rpy[m2_deep])
                    dy_r[m2_deep] = _sample_grid_nearest(self.ff_sm_deep_y, rpx[m2_deep], rpy[m2_deep])
                    slow_sm = m2_deep & (rrm == ROOM_SUPERMARKET) & (rpx > 103.0) & (not sm_n_broken) & (not sm_s_broken)
                    spd_r[slow_sm] *= 0.40
                if np.any(m2_brc):
                    dx_r[m2_brc] = _sample_grid_nearest(self.ff_sm_brace_x, rpx[m2_brc], rpy[m2_brc])
                    dy_r[m2_brc] = _sample_grid_nearest(self.ff_sm_brace_y, rpx[m2_brc], rpy[m2_brc])
                    in_sm_b = m2_brc & (rrm == ROOM_SUPERMARKET)
                    if np.any(in_sm_b):
                        d0 = np.abs(rpy[in_sm_b] - 28.0) if not sm_n_broken else 999.0
                        d1 = np.abs(rpy[in_sm_b] - 56.0) if not sm_s_broken else 999.0
                        ty = np.where(d0 <= d1, 28.0, 56.0)
                        dxb = 90.0 - rpx[in_sm_b]
                        dyb = ty - rpy[in_sm_b]
                        db = np.hypot(dxb, dyb) + 1e-6
                        close_b = db <= 1.8
                        idx_in_sm_b = np.where(in_sm_b)[0]
                        c_ids = idx_in_sm_b[close_b]
                        dx_r[c_ids] = (dxb / db)[close_b]
                        dy_r[c_ids] = (dyb / db)[close_b]
                        spd_r[c_ids] *= 0.50

            # 3: 从众派
            m3 = (rfac == FACTION_FOLLOWER)
            if np.any(m3):
                cvx = crowd_vx[r_idx[m3]]
                cvy = crowd_vy[r_idx[m3]]
                cmag = np.hypot(cvx, cvy)
                use_c = cmag > 0.25
                dx_r[m3] = np.where(use_c, cvx / np.maximum(cmag, 1e-6), ex_x[m3])
                dy_r[m3] = np.where(use_c, cvy / np.maximum(cmag, 1e-6), ex_y[m3])
                spd_r[m3] = 4.25 * self.speed_scale[r_idx[m3]]

            # 覆写 1：已破防房间内紧急撤离（EP01 同源，武装人员除外）
            in_br_sm = (rrm == ROOM_SUPERMARKET) & (sm_n_broken or sm_s_broken) & (~r_arm)
            if np.any(in_br_sm):
                spd_r[in_br_sm] = 4.65 * self.speed_scale[r_idx[in_br_sm]]
                if sm_s_broken and not sm_n_broken:
                    dx_r[in_br_sm] = _sample_grid_nearest(self.ff_sm_en_x, rpx[in_br_sm], rpy[in_br_sm])
                    dy_r[in_br_sm] = _sample_grid_nearest(self.ff_sm_en_y, rpx[in_br_sm], rpy[in_br_sm])
                elif sm_n_broken and not sm_s_broken:
                    dx_r[in_br_sm] = _sample_grid_nearest(self.ff_sm_es_x, rpx[in_br_sm], rpy[in_br_sm])
                    dy_r[in_br_sm] = _sample_grid_nearest(self.ff_sm_es_y, rpx[in_br_sm], rpy[in_br_sm])
                else:
                    go_ex = in_br_sm & (rpx < 103.0) & (nearest_z_d[r_idx] > 3.5)
                    go_dp = in_br_sm & (~go_ex)
                    dx_r[go_ex], dy_r[go_ex] = ex_x[go_ex], ex_y[go_ex]
                    if np.any(go_dp):
                        dx_r[go_dp] = _sample_grid_nearest(self.ff_sm_deep_x, rpx[go_dp], rpy[go_dp])
                        dy_r[go_dp] = _sample_grid_nearest(self.ff_sm_deep_y, rpx[go_dp], rpy[go_dp])

            in_br_cin = (rrm == ROOM_CINEMA) & cin_broken
            if np.any(in_br_cin):
                spd_r[in_br_cin] = 4.55 * self.speed_scale[r_idx[in_br_cin]]
                go_ex = in_br_cin & (rpx > 23.0) & (nearest_z_d[r_idx] > 3.8)
                go_sh = in_br_cin & (~go_ex)
                dx_r[go_ex], dy_r[go_ex] = ex_x[go_ex], ex_y[go_ex]
                if np.any(go_sh):
                    dx_r[go_sh] = _sample_grid_nearest(self.ff_shelter_x, rpx[go_sh], rpy[go_sh])
                    dy_r[go_sh] = _sample_grid_nearest(self.ff_shelter_y, rpx[go_sh], rpy[go_sh])

            in_br_rr = (rrm == ROOM_RESTROOM) & rr_broken
            if np.any(in_br_rr):
                spd_r[in_br_rr] = 4.55 * self.speed_scale[r_idx[in_br_rr]]
                dx_r[in_br_rr], dy_r[in_br_rr] = ex_x[in_br_rr], ex_y[in_br_rr]

            # 覆写 2：密闭房间发生「室内变尸」-> 非武装幸存者立刻冲向本房间出口撤离（但会被反锁门 6~10s 自困！）
            in_int_outbreak = (~r_arm) & (
                ((rrm == ROOM_SUPERMARKET) & (self.room_internal_outbreak[ROOM_SUPERMARKET] == 1)) |
                ((rrm == ROOM_CINEMA) & (self.room_internal_outbreak[ROOM_CINEMA] == 1)) |
                ((rrm == ROOM_RESTROOM) & (self.room_internal_outbreak[ROOM_RESTROOM] == 1))
            )
            if np.any(in_int_outbreak):
                dx_r[in_int_outbreak] = ex_x[in_int_outbreak]
                dy_r[in_int_outbreak] = ex_y[in_int_outbreak]
                spd_r[in_int_outbreak] = 4.65 * self.speed_scale[r_idx[in_int_outbreak]]

            # 覆写 3：超市持械武装守卫（Exp C1 / C2）主动迎击超市内或破门丧尸！
            if cfg.enable_armed:
                arm_fight = r_arm & (rrm == ROOM_SUPERMARKET) & (nearest_cz_d[r_idx] < 18.0)
                if np.any(arm_fight):
                    cz_dx = nearest_cz_dx[r_idx[arm_fight]]
                    cz_dy = nearest_cz_dy[r_idx[arm_fight]]
                    cz_n = np.hypot(cz_dx, cz_dy) + 1e-6
                    dx_r[arm_fight] = cz_dx / cz_n
                    dy_r[arm_fight] = cz_dy / cz_n
                    spd_r[arm_fight] = 4.55 * self.speed_scale[r_idx[arm_fight]]

            # 视线内近距丧尸背离闪避（武装迎击者除外！）
            ev_mask = (nearest_z_d[r_idx] < 5.8) & (~(r_arm & (rrm == ROOM_SUPERMARKET) & (nearest_cz_d[r_idx] < 18.0)))
            if np.any(ev_mask):
                zd = nearest_z_d[r_idx[ev_mask]]
                w_ev = (5.8 - zd) / 5.8
                zdx = nearest_z_dx[r_idx[ev_mask]]
                zdy = nearest_z_dy[r_idx[ev_mask]]
                zn = np.hypot(zdx, zdy) + 1e-6
                dx_r[ev_mask] = dx_r[ev_mask] * (1.0 - 0.68 * w_ev) + (zdx / zn) * (1.20 * w_ev)
                dy_r[ev_mask] = dy_r[ev_mask] * (1.0 - 0.68 * w_ev) + (zdy / zn) * (1.20 * w_ev)

            # Faster-is-Slower 出口漏斗拥堵降速
            for e in range(4):
                d2e = (rpx - self.exit_centers[e, 0]) ** 2 + (rpy - self.exit_centers[e, 1]) ** 2
                in_e = d2e <= 3.8 * 3.8
                if np.any(in_e):
                    nc = int(self.exit_crowd[e])
                    v_cap = 1.65 if nc <= 5 else max(0.22, 1.65 / (1.0 + 0.16 * float(nc - 5)))
                    spd_r[in_e] = np.minimum(spd_r[in_e], v_cap)

            # 潜伏态移速微降 0.92x；剩余 <= 5.0s 前兆痉挛期降至 0.30x
            is_inc = (st[r_idx] == STATE_INCUBATING)
            if np.any(is_inc):
                spasm = is_inc & (self.incubate_timer[r_idx] <= 5.0)
                normal_inc = is_inc & (~spasm)
                spd_r[normal_inc] *= 0.92
                spd_r[spasm] *= 0.30

            des_x[r_idx] = dx_r
            des_y[r_idx] = dy_r
            des_speed[r_idx] = spd_r

        # 9C. 活跃丧尸追击决策
        m_z = (st == STATE_ZOMBIE)
        if np.any(m_z):
            zi = np.where(m_z)[0]
            zpx = px[zi]
            zpy = py[zi]
            zrm = rooms[zi]

            # 动态粗流场采样
            fx_z = _sample_grid_nearest(self.ff_z_x, zpx, zpy, inv_res=1.0)
            fy_z = _sample_grid_nearest(self.ff_z_y, zpx, zpy, inv_res=1.0)

            # 打散贪吃蛇：开阔处施加固定相位平滑摆动
            d_w_z = _sample_grid_nearest(bp.static_sdf, zpx, zpy)
            open_m = d_w_z > 1.15
            jitter = np.where(open_m, 0.42 * np.sin(sim_time * self.z_freq[zi] + self.z_phase[zi]), 0.0)
            cj = np.cos(jitter)
            sj = np.sin(jitter)
            dx_z = fx_z * cj - fy_z * sj
            dy_z = fx_z * sj + fy_z * cj
            spd_z = 5.20 * self.speed_scale[zi]

            # 空房 2.0s 清场离房
            leave_m = (zrm >= 1) & (self.room_empty_timer[zrm] >= 2.0)
            if np.any(leave_m):
                dx_z[leave_m] = _sample_grid_nearest(self.ff_hub_x, zpx[leave_m], zpy[leave_m])
                dy_z[leave_m] = _sample_grid_nearest(self.ff_hub_y, zpx[leave_m], zpy[leave_m])
                spd_z[leave_m] = 4.85 * self.speed_scale[zi[leave_m]]

            # 11m 视线内直接冲刺扑杀
            see_h = nearest_h_d[zi] < 11.0
            if np.any(see_h):
                hdx = nearest_h_dx[zi[see_h]]
                hdy = nearest_h_dy[zi[see_h]]
                hn = np.hypot(hdx, hdy) + 1e-6
                dx_z[see_h] = hdx / hn
                dy_z[see_h] = hdy / hn
                spd_z[see_h] = 5.65 * self.speed_scale[zi[see_h]]

            # Z000 开场 0.85s 慢步接近
            if sim_time < 0.85:
                z0_local = np.where(zi == self.z0_idx)[0]
                if z0_local.size > 0:
                    spd_z[z0_local[0]] = 1.85

            des_x[zi] = dx_z
            des_y[zi] = dy_z
            des_speed[zi] = spd_z

        # ---------------------------------------------------------------------
        # 10. 受力汇总、半隐式欧拉积分、主出口脱险判定、门禁与静态墙防穿模投影
        # ---------------------------------------------------------------------
        # 仅对非定身且活跃的个体积分（BITING_VICTIM 与 ZOMBIE_BITING 移速严格为 0）
        move_mask = (st == STATE_CALM) | (st == STATE_PANICKED) | (st == STATE_INCUBATING) | (st == STATE_ZOMBIE)
        m_idx = np.where(move_mask)[0]
        if m_idx.size > 0:
            mpx = px[m_idx]
            mpy = py[m_idx]
            mvx = vx[m_idx]
            mvy = vy[m_idx]
            mdx = des_x[m_idx]
            mdy = des_y[m_idx]
            dmag = np.hypot(mdx, mdy)
            ok_d = dmag > 1e-5
            mdx = np.where(ok_d, mdx / np.maximum(dmag, 1e-6), 0.0)
            mdy = np.where(ok_d, mdy / np.maximum(dmag, 1e-6), 0.0)

            tau = 0.28
            ax = (mdx * des_speed[m_idx] - mvx) / tau + rep_x[m_idx]
            ay = (mdy * des_speed[m_idx] - mvy) / tau + rep_y[m_idx]

            # 墙体斥力
            d_wall = _sample_grid_bilinear(bp.static_sdf, mpx, mpy)
            near_w = d_wall < 0.72
            if np.any(near_w):
                gx_w = _sample_grid_bilinear(bp.static_sdf_gx, mpx[near_w], mpy[near_w])
                gy_w = _sample_grid_bilinear(bp.static_sdf_gy, mpx[near_w], mpy[near_w])
                w_f = np.minimum(22.0 * np.exp((AGENT_RADIUS + 0.06 - d_wall[near_w]) / 0.14), 60.0)
                ax[near_w] += gx_w * w_f
                ay[near_w] += gy_w * w_f

            # 加速度限幅（20Hz 稳定性保护）
            amag = np.hypot(ax, ay)
            clip_a = amag > 52.0
            if np.any(clip_a):
                scale_a = 52.0 / amag[clip_a]
                ax[clip_a] *= scale_a
                ay[clip_a] *= scale_a

            nvx = mvx + ax * dt
            nvy = mvy + ay * dt
            vmax = np.where(st[m_idx] == STATE_ZOMBIE, 5.95, 4.75)
            vmag = np.hypot(nvx, nvy)
            clip_v = vmag > vmax
            if np.any(clip_v):
                scale_v = vmax[clip_v] / vmag[clip_v]
                nvx[clip_v] *= scale_v
                nvy[clip_v] *= scale_v

            ox = mpx.copy()
            oy = mpy.copy()
            nx_p = ox + nvx * dt
            ny_p = oy + nvy * dt

            # 主出口脱险判定（区分 ESCAPED_HEALTHY 与 ESCAPED_CARRIER）
            can_esc = (st[m_idx] == STATE_CALM) | (st[m_idx] == STATE_PANICKED) | (st[m_idx] == STATE_INCUBATING)
            at_exit = can_esc & (
                ((ny_p < 1.35) & (nx_p >= 57.6) & (nx_p <= 60.4)) |
                ((ny_p > MALL_H - 1.35) & (nx_p >= 57.6) & (nx_p <= 60.4)) |
                ((nx_p < 1.35) & (ny_p >= 52.6) & (ny_p <= 55.4)) |
                ((nx_p > MALL_W - 1.35) & (ny_p >= 9.6) & (ny_p <= 12.4))
            )
            if np.any(at_exit):
                esc_global = m_idx[at_exit]
                is_car = (st[esc_global] == STATE_INCUBATING)
                st[esc_global[~is_car]] = STATE_ESCAPED_HEALTHY
                st[esc_global[is_car]] = STATE_ESCAPED_CARRIER
                self.escape_time[esc_global] = sim_time
                self.is_armed[esc_global] = 0
                vx[esc_global] = 0.0
                vy[esc_global] = 0.0
                # 仅对未脱险者做后续门墙投影
                keep_m = ~at_exit
                m_idx = m_idx[keep_m]
                ox, oy = ox[keep_m], oy[keep_m]
                nx_p, ny_p = nx_p[keep_m], ny_p[keep_m]
                nvx, nvy = nvx[keep_m], nvy[keep_m]

            nx_p = np.clip(nx_p, 0.75, MALL_W - 0.75)
            ny_p = np.clip(ny_p, 0.75, MALL_H - 0.75)

            # 未破损门禁阻挡（含「密闭房间反锁自困」逻辑！）
            m_st = st[m_idx]
            for g in range(4):
                if self.door_hp[g] <= 0.0:
                    continue
                rx0 = self.door_rects[g, 0] - AGENT_RADIUS
                ry0 = self.door_rects[g, 1] - AGENT_RADIUS
                rx1 = self.door_rects[g, 2] + AGENT_RADIUS
                ry1 = self.door_rects[g, 3] + AGENT_RADIUS
                hit_d = (nx_p >= rx0) & (nx_p <= rx1) & (ny_p >= ry0) & (ny_p <= ry1)
                if not np.any(hit_d):
                    continue
                onx = float(self.door_out_n[g, 0])
                ony = float(self.door_out_n[g, 1])
                dcx = float(self.door_centers[g, 0])
                dcy = float(self.door_centers[g, 1])
                old_side = (ox[hit_d] - dcx) * onx + (oy[hit_d] - dcy) * ony
                # 门外未被大量尸潮封堵且尚未发生室内反锁自困解锁期时，活人/潜伏者可迅速钻入安全室
                # 一旦反锁解锁延迟进行中 (door_unlock_timer > 0)，室内外双向均被反锁门卡住！
                allow_in = (m_st[hit_d] != STATE_ZOMBIE) & (old_side > 0.0) & (self.door_attackers[g] < 4) & (self.door_unlock_timer[g] < 0.0)
                block_local = ~allow_in
                if np.any(block_local):
                    h_pos = np.where(hit_d)[0][block_local]
                    os_b = old_side[block_local]
                    if abs(onx) > 0.5:
                        x_out = self.door_rects[g, 0] - AGENT_RADIUS - 0.02 if onx < 0 else self.door_rects[g, 2] + AGENT_RADIUS + 0.02
                        x_in = self.door_rects[g, 2] + AGENT_RADIUS + 0.02 if onx < 0 else self.door_rects[g, 0] - AGENT_RADIUS - 0.02
                        nx_p[h_pos] = np.where(os_b >= 0.0, x_out, x_in)
                        nvx[h_pos] *= -0.15
                    else:
                        y_out = self.door_rects[g, 1] - AGENT_RADIUS - 0.02 if ony < 0 else self.door_rects[g, 3] + AGENT_RADIUS + 0.02
                        y_in = self.door_rects[g, 3] + AGENT_RADIUS + 0.02 if ony < 0 else self.door_rects[g, 1] - AGENT_RADIUS - 0.02
                        ny_p[h_pos] = np.where(os_b >= 0.0, y_out, y_in)
                        nvy[h_pos] *= -0.15

            # 静态障碍物防穿墙投影（2 轮迭代）
            for _ in range(2):
                sd = _sample_grid_bilinear(bp.static_sdf, nx_p, ny_p)
                pen = sd < AGENT_RADIUS
                if not np.any(pen):
                    break
                gx_p = _sample_grid_bilinear(bp.static_sdf_gx, nx_p[pen], ny_p[pen])
                gy_p = _sample_grid_bilinear(bp.static_sdf_gy, nx_p[pen], ny_p[pen])
                push = (AGENT_RADIUS - sd[pen]) + 0.02
                nx_p[pen] += gx_p * push
                ny_p[pen] += gy_p * push
                vn = nvx[pen] * gx_p + nvy[pen] * gy_p
                neg_v = vn < 0.0
                if np.any(neg_v):
                    pen_idx = np.where(pen)[0][neg_v]
                    nvx[pen_idx] -= vn[neg_v] * gx_p[neg_v]
                    nvy[pen_idx] -= vn[neg_v] * gy_p[neg_v]

            # 终极静态阻塞兜底（100% 零穿墙保证）
            ix_c = np.clip((nx_p / GRID_RES).astype(np.int32), 0, GRID_NX - 1)
            iy_c = np.clip((ny_p / GRID_RES).astype(np.int32), 0, GRID_NY - 1)
            in_wall = bp.static_walk_blocked[iy_c, ix_c]
            if np.any(in_wall):
                nx_p[in_wall] = ox[in_wall]
                ny_p[in_wall] = oy[in_wall]
                nvx[in_wall] *= -0.2
                nvy[in_wall] *= -0.2

            px[m_idx] = nx_p
            py[m_idx] = ny_p
            vx[m_idx] = nvx
            vy[m_idx] = nvy
            vm_now = np.hypot(nvx, nvy)
            moved = vm_now > 0.25
            self.heading[m_idx[moved]] = np.arctan2(nvy[moved], nvx[moved])

        # ---------------------------------------------------------------------
        # 11. 向量化硬去重叠 Pass（R = 2 * AGENT_RADIUS * 0.94）
        # ---------------------------------------------------------------------
        min_sep = 2.0 * AGENT_RADIUS * 0.94
        act_post = np.where(
            (st == STATE_CALM) | (st == STATE_PANICKED) | (st == STATE_INCUBATING) | (st == STATE_ZOMBIE)
        )[0]
        uo, vo = _sweep_pairs_self(px[act_post], py[act_post], min_sep)
        if uo.size > 0:
            iu = act_post[uo]
            iv = act_post[vo]
            dx = px[iu] - px[iv]
            dy = py[iu] - py[iv]
            d2 = dx * dx + dy * dy
            ok_o = d2 > 1e-6
            if np.any(ok_o):
                iu, iv = iu[ok_o], iv[ok_o]
                d = np.sqrt(d2[ok_o])
                corr = 0.40 * (min_sep - d)
                nxc = dx[ok_o] / d
                nyc = dy[ok_o] / d
                c_x = np.zeros(n, dtype=np.float32)
                c_y = np.zeros(n, dtype=np.float32)
                np.add.at(c_x, iu, nxc * corr)
                np.add.at(c_y, iu, nyc * corr)
                np.add.at(c_x, iv, -nxc * corr)
                np.add.at(c_y, iv, -nyc * corr)
                # 限幅单步推开量防止多人叠加弹进墙体
                cmag = np.hypot(c_x, c_y)
                big = cmag > 0.25
                if np.any(big):
                    c_x[big] *= 0.25 / cmag[big]
                    c_y[big] *= 0.25 / cmag[big]
                cand_x = np.clip(px + c_x, 0.8, MALL_W - 0.8)
                cand_y = np.clip(py + c_y, 0.8, MALL_H - 0.8)
                free_c = ~bp.static_walk_blocked[(cand_y / GRID_RES).astype(np.int32), (cand_x / GRID_RES).astype(np.int32)]
                upd = (cmag > 1e-5) & free_c
                # 确保不被推穿完好门禁
                for g in range(4):
                    if self.door_hp[g] > 0.0:
                        dcx, dcy = self.door_centers[g, 0], self.door_centers[g, 1]
                        onx, ony = self.door_out_n[g, 0], self.door_out_n[g, 1]
                        near_d = upd & (np.abs(px - dcx) < 2.2) & (np.abs(py - dcy) < 2.2)
                        if np.any(near_d):
                            s0 = (px[near_d] - dcx) * onx + (py[near_d] - dcy) * ony
                            s1 = (cand_x[near_d] - dcx) * onx + (cand_y[near_d] - dcy) * ony
                            crossed = (s0 * s1) <= 0.0
                            if np.any(crossed):
                                upd[np.where(near_d)[0][crossed]] = False
                px[upd] = cand_x[upd]
                py[upd] = cand_y[upd]

    def _snapshot_metrics(self, t_label: float) -> Dict[str, object]:
        """采集指定时刻（120s 或 180s）的全套精准统计指标。"""
        st = self.state[:self.n_civ]
        fac = self.faction[:self.n_civ]
        rooms = _get_room_id_vec(self.pos_x[:self.n_civ], self.pos_y[:self.n_civ])

        esc_h = (st == STATE_ESCAPED_HEALTHY)
        esc_c = (st == STATE_ESCAPED_CARRIER)
        in_h = (st == STATE_CALM) | (st == STATE_PANICKED)
        healthy = esc_h | in_h
        infected_ever = (st == STATE_ZOMBIE) | (st == STATE_ZOMBIE_BITING) | (st == STATE_INCUBATING) | \
                        (st == STATE_BITING_VICTIM) | (st == STATE_ESCAPED_CARRIER) | (st == STATE_NEUTRALIZED) | (st == STATE_ISOLATED)

        # 包含 Z000 在内的被击倒丧尸总数
        neut_total = int(np.sum(self.state == STATE_NEUTRALIZED))

        # 确定胜出阵营（健康存活总数最高者）
        fac_stats = {}
        best_fac = ""
        best_surv = -1
        for fid, fkey, fcn, _ in FACTION_INFO:
            m = (fac == fid)
            f_eh = int(np.sum(m & esc_h))
            f_ih = int(np.sum(m & in_h))
            f_ec = int(np.sum(m & esc_c))
            f_h = f_eh + f_ih
            fac_stats[fkey] = {
                "healthy_total": f_h,
                "healthy_rate_pct": round(100.0 * f_h / float(self.n_per_faction), 2),
                "escaped_healthy": f_eh,
                "indoor_healthy": f_ih,
                "escaped_carriers": f_ec,
            }
            if f_h > best_surv:
                best_surv = f_h
                best_fac = fkey

        # 超市外门最早外部撞破时刻（若此时刻尚未被外部撞破记 -1.0）
        sm_ext_times = [float(t) for t in self.door_ext_breach_time[:2] if 0.0 <= t <= t_label + 1e-4]
        sm_breach_t = min(sm_ext_times) if sm_ext_times else -1.0
        sm_first_int_t = float(self.room_first_internal_turn_t[ROOM_SUPERMARKET])
        if sm_first_int_t > t_label + 1e-4:
            sm_first_int_t = -1.0
        internal_before_breach = bool(
            (sm_first_int_t >= 0.0) and ((sm_breach_t < 0.0) or (sm_first_int_t < sm_breach_t))
        )

        return {
            "t": t_label,
            "healthy_total": int(np.sum(healthy)),
            "escaped_healthy": int(np.sum(esc_h)),
            "indoor_healthy": int(np.sum(in_h)),
            "escaped_carriers": int(np.sum(esc_c)),
            "incubating_indoor": int(np.sum(st == STATE_INCUBATING)),
            "isolated_total": int(np.sum(st == STATE_ISOLATED)),
            "infected_total": int(np.sum(infected_ever)),
            "active_zombies": int(np.sum((self.state == STATE_ZOMBIE) | (self.state == STATE_ZOMBIE_BITING))),
            "neutralized_zombies": neut_total,
            "sm_indoor_healthy": int(np.sum(in_h & (rooms == ROOM_SUPERMARKET))),
            "sm_door_breach_t": round(sm_breach_t, 2) if sm_breach_t >= 0.0 else -1.0,
            "sm_trojan_entered": int(self.sm_trojan_entered_before_breach),
            "sm_first_internal_turn_t": round(sm_first_int_t, 2) if sm_first_int_t >= 0.0 else -1.0,
            "sm_internal_before_breach": internal_before_breach,
            "sm_secondary_combat_turns": int(self.sm_secondary_combat_turns),
            "sm_screen_caught_door": int(self.sm_screen_caught_door),
            "sm_screen_caught_combat": int(self.sm_screen_caught_combat),
            "winner_faction": best_fac,
            "factions": fac_stats,
        }

    def run(self, record_trajectory: bool = False, record_hz: int = 10) -> Dict[str, object]:
        """运行 180s 确定性仿真，同时输出 1Hz 演变曲线、T=120s/180s 快照以及可选 10Hz/20Hz 全帧轨迹。"""
        n = self.n
        n_civ = self.n_civ
        record_stride = max(1, int(round((1.0 / self.dt) / record_hz)))  # 20Hz -> 10Hz stride=2

        # 1Hz 演变曲线 (181 帧: t = 0..180s)
        # 列: [healthy_total, esc_h, esc_c, incubating, active_z, neut_z, isolated,
        #      sprinter_h, hider_h, sm_h, follower_h, sm_room_h, sm_room_inc, sm_room_z]
        curve_1hz = np.zeros((181, 14), dtype=np.int16)

        def _rec_1hz(sec_idx: int):
            st = self.state[:n_civ]
            fac = self.faction[:n_civ]
            rms = _get_room_id_vec(self.pos_x[:n_civ], self.pos_y[:n_civ])
            esc_h = (st == STATE_ESCAPED_HEALTHY)
            in_h = (st == STATE_CALM) | (st == STATE_PANICKED)
            hl = esc_h | in_h
            curve_1hz[sec_idx, 0] = int(np.sum(hl))
            curve_1hz[sec_idx, 1] = int(np.sum(esc_h))
            curve_1hz[sec_idx, 2] = int(np.sum(st == STATE_ESCAPED_CARRIER))
            curve_1hz[sec_idx, 3] = int(np.sum(st == STATE_INCUBATING))
            curve_1hz[sec_idx, 4] = int(np.sum((self.state == STATE_ZOMBIE) | (self.state == STATE_ZOMBIE_BITING)))
            curve_1hz[sec_idx, 5] = int(np.sum(self.state == STATE_NEUTRALIZED))
            curve_1hz[sec_idx, 6] = int(np.sum(st == STATE_ISOLATED))
            curve_1hz[sec_idx, 7] = int(np.sum(hl & (fac == FACTION_SPRINTER)))
            curve_1hz[sec_idx, 8] = int(np.sum(hl & (fac == FACTION_HIDER)))
            curve_1hz[sec_idx, 9] = int(np.sum(hl & (fac == FACTION_SUPERMARKET)))
            curve_1hz[sec_idx, 10] = int(np.sum(hl & (fac == FACTION_FOLLOWER)))
            curve_1hz[sec_idx, 11] = int(np.sum(in_h & (rms == ROOM_SUPERMARKET)))
            curve_1hz[sec_idx, 12] = int(np.sum((st == STATE_INCUBATING) & (rms == ROOM_SUPERMARKET)))
            curve_1hz[sec_idx, 13] = int(np.sum(((self.state == STATE_ZOMBIE) | (self.state == STATE_ZOMBIE_BITING)) &
                                                (_get_room_id_vec(self.pos_x, self.pos_y) == ROOM_SUPERMARKET)))

        _rec_1hz(0)

        if record_trajectory:
            n_rec = TOTAL_STEPS // record_stride + 1
            rec_time = np.zeros(n_rec, dtype=np.float32)
            rec_pos = np.zeros((n_rec, n, 2), dtype=np.float32)
            rec_state = np.zeros((n_rec, n), dtype=np.int8)
            rec_inc = np.zeros((n_rec, n), dtype=np.float32)
            rec_armed = np.zeros((n_rec, n), dtype=np.int8)
            rec_door_hp = np.zeros((n_rec, 4), dtype=np.float32)
            rec_door_locked = np.zeros((n_rec, 4), dtype=np.int8)
            rec_i = 0

            def _rec_traj(t_now: float):
                nonlocal rec_i
                rec_time[rec_i] = t_now
                rec_pos[rec_i, :, 0] = self.pos_x
                rec_pos[rec_i, :, 1] = self.pos_y
                rec_state[rec_i] = self.state
                rec_inc[rec_i] = self.incubate_timer
                rec_armed[rec_i] = self.is_armed
                rec_door_hp[rec_i] = self.door_hp
                rec_door_locked[rec_i] = self.door_locked
                rec_i += 1

            _rec_traj(0.0)

        prev_broken = (self.door_hp <= 0.0).copy()
        snap_120 = None

        for step in range(1, TOTAL_STEPS + 1):
            t_now = step * self.dt
            cur_broken = (self.door_hp <= 0.0)
            # 每 1.5s（30 步）或破门瞬间刷新动态僵尸追击流场
            if step % 30 == 0 or np.any(cur_broken != prev_broken):
                target_m = (self.state == STATE_CALM) | (self.state == STATE_PANICKED)
                self.ff_z_x, self.ff_z_y = _rebuild_zombie_flow_coarse(
                    self.bp, self.door_rects, self.door_hp, self.pos_x, self.pos_y, target_m
                )
                prev_broken = cur_broken.copy()

            self._step(step, t_now, record_events=record_trajectory)

            # 数值完整性自检（每 20 步抽查一次 NaN/Inf 与静态穿墙）
            if step % 20 == 0:
                if not (np.all(np.isfinite(self.pos_x)) and np.all(np.isfinite(self.pos_y))):
                    self.nan_detected = True
                act_chk = (self.state <= STATE_ZOMBIE_BITING)
                if np.any(act_chk):
                    ix_k = np.clip((self.pos_x[act_chk] / GRID_RES).astype(np.int32), 0, GRID_NX - 1)
                    iy_k = np.clip((self.pos_y[act_chk] / GRID_RES).astype(np.int32), 0, GRID_NY - 1)
                    self.wall_penetration_count += int(np.sum(self.bp.static_walk_blocked[iy_k, ix_k]))
                _rec_1hz(step // 20)

            if step == STEP_120S:
                snap_120 = self._snapshot_metrics(120.0)

            if record_trajectory and (step % record_stride == 0):
                _rec_traj(t_now)

        snap_180 = self._snapshot_metrics(180.0)

        # 提取所有超市木马候选个体（严格限定在超市双门尚未洞开前从外部混入的真正内鬼）
        sm_open_times = [float(t) for t in self.door_any_open_time[:2] if t >= 0.0]
        sm_first_open = min(sm_open_times) if sm_open_times else 9999.0
        trojan_candidates = []
        t_ids = np.where((self.turned_inside_sm[:n_civ] == 1) & (self.entered_sm_as_trojan[:n_civ] == 1) & (self.infected_by_combat_scratch[:n_civ] == 0))[0]
        for tid in t_ids:
            tb = float(self.bitten_time[tid])
            te = float(self.enter_sm_time[tid])
            tbr = float(self.sm_brace_time[tid])
            tt = float(self.turn_time[tid])
            if te < 0.0 or te > sm_first_open + 0.1:
                continue
            stay_before_turn = (tt - te) if (tt > te) else 0.0
            trojan_candidates.append({
                "agent_id": int(tid),
                "tag": f"P{int(tid):03d}",
                "faction_id": int(self.faction[tid]),
                "faction_cn": FACTION_INFO[int(self.faction[tid])][2],
                "faction_en": FACTION_INFO[int(self.faction[tid])][3],
                "t_bitten": round(tb, 2),
                "t_enter_sm": round(te, 2),
                "t_brace_sm": round(tbr, 2) if tbr >= 0.0 else None,
                "t_turn": round(tt, 2),
                "stay_in_sm_before_turn_s": round(stay_before_turn, 2),
                "braced_door": bool(tbr >= 0.0),
            })

        # 提取带毒出逃者列表
        carrier_ids = np.where(self.state[:n_civ] == STATE_ESCAPED_CARRIER)[0]
        carriers = [
            {
                "agent_id": int(cid),
                "tag": f"P{int(cid):03d}",
                "faction_cn": FACTION_INFO[int(self.faction[cid])][2],
                "t_bitten": round(float(self.bitten_time[cid]), 2),
                "t_escape": round(float(self.escape_time[cid]), 2),
                "remaining_incubate_s": round(float(self.incubate_timer[cid]), 2),
            }
            for cid in carrier_ids[:10]
        ]

        res: Dict[str, object] = {
            "seed": self.seed,
            "exp_name": self.cfg.name,
            "first_bite_time": round(float(self.first_bite_time), 2),
            "snap_120": snap_120,
            "snap_180": snap_180,
            "door_ext_breach_time": [round(float(x), 2) for x in self.door_ext_breach_time],
            "door_any_open_time": [round(float(x), 2) for x in self.door_any_open_time],
            "room_first_internal_turn_t": [round(float(x), 2) for x in self.room_first_internal_turn_t],
            "curve_1hz": curve_1hz,
            "trojan_candidates": trojan_candidates,
            "escaped_carrier_samples": carriers,
            "nan_detected": self.nan_detected,
            "wall_penetration_count": self.wall_penetration_count,
            "kill_count": len(self.kill_events),
        }

        if record_trajectory:
            res["trajectory"] = {
                "time": rec_time[:rec_i],
                "pos": rec_pos[:rec_i],
                "faction": self.faction.copy(),
                "state": rec_state[:rec_i],
                "incubate_timer": rec_inc[:rec_i],
                "is_armed": rec_armed[:rec_i],
                "door_hp": rec_door_hp[:rec_i],
                "door_locked": rec_door_locked[:rec_i],
                "scream_events": np.array(self.scream_events, dtype=np.float32) if self.scream_events else np.zeros((0, 4), dtype=np.float32),
                "kill_events": np.array(self.kill_events, dtype=np.float32) if self.kill_events else np.zeros((0, 5), dtype=np.float32),
            }
        return res


# =============================================================================
# 6. 多进程批跑 Worker
# =============================================================================
_W_BP: Optional[MallBlueprint] = None
_W_FFS: Optional[Dict[str, Tuple[np.ndarray, np.ndarray, np.ndarray]]] = None


def _init_worker(bp: MallBlueprint, ffs: Dict[str, Tuple[np.ndarray, np.ndarray, np.ndarray]]):
    global _W_BP, _W_FFS
    _W_BP = bp
    _W_FFS = ffs


def _run_one_task(args: Tuple[int, str]) -> Dict[str, object]:
    seed, exp_name = args
    sim = MallEP05Simulation(_W_BP, _W_FFS, seed=seed, exp_cfg=EXP_BY_NAME[exp_name])
    return sim.run(record_trajectory=False)


# =============================================================================
# 7. 聚合统计、物理自检断言、Hero Seed 自动挖掘与落盘
# =============================================================================
def _agg_group(runs: List[Dict[str, object]], snap_key: str) -> Dict[str, object]:
    snaps = [r[snap_key] for r in runs]
    n_runs = len(snaps)

    def _mean(vals):
        return round(float(np.mean(vals)), 2)

    def _pct_bool(vals):
        return round(100.0 * float(np.mean([1.0 if v else 0.0 for v in vals])), 1)

    sm_breach_vals = [s["sm_door_breach_t"] for s in snaps if s["sm_door_breach_t"] >= 0.0]
    sm_int_vals = [s["sm_first_internal_turn_t"] for s in snaps if s["sm_first_internal_turn_t"] >= 0.0]

    fac_agg = {}
    win_counts = {}
    for _, fkey, fcn, fen in FACTION_INFO:
        h_vals = [s["factions"][fkey]["healthy_total"] for s in snaps]
        r_vals = [s["factions"][fkey]["healthy_rate_pct"] for s in snaps]
        eh_vals = [s["factions"][fkey]["escaped_healthy"] for s in snaps]
        ih_vals = [s["factions"][fkey]["indoor_healthy"] for s in snaps]
        ec_vals = [s["factions"][fkey]["escaped_carriers"] for s in snaps]
        fac_agg[fkey] = {
            "name_cn": fcn,
            "name_en": fen,
            "healthy_mean": _mean(h_vals),
            "healthy_rate_pct": _mean(r_vals),
            "escaped_healthy_mean": _mean(eh_vals),
            "indoor_healthy_mean": _mean(ih_vals),
            "escaped_carriers_mean": _mean(ec_vals),
        }
        win_counts[fkey] = int(sum(1 for s in snaps if s["winner_faction"] == fkey))

    return {
        "runs": n_runs,
        "healthy_total_mean": _mean([s["healthy_total"] for s in snaps]),
        "healthy_total_median": round(float(np.median([s["healthy_total"] for s in snaps])), 1),
        "healthy_total_std": round(float(np.std([s["healthy_total"] for s in snaps])), 2),
        "escaped_healthy_mean": _mean([s["escaped_healthy"] for s in snaps]),
        "indoor_healthy_mean": _mean([s["indoor_healthy"] for s in snaps]),
        "escaped_carriers_mean": _mean([s["escaped_carriers"] for s in snaps]),
        "infected_total_mean": _mean([s["infected_total"] for s in snaps]),
        "isolated_total_mean": _mean([s["isolated_total"] for s in snaps]),
        "neutralized_zombies_mean": _mean([s["neutralized_zombies"] for s in snaps]),
        "sm_door_breach_rate_pct": round(100.0 * len(sm_breach_vals) / n_runs, 1),
        "sm_door_breach_mean_t": _mean(sm_breach_vals) if sm_breach_vals else None,
        "sm_trojan_entered_mean": _mean([s["sm_trojan_entered"] for s in snaps]),
        "sm_first_internal_turn_mean_t": _mean(sm_int_vals) if sm_int_vals else None,
        "sm_internal_before_breach_count": int(sum(1 for s in snaps if s["sm_internal_before_breach"])),
        "sm_internal_before_breach_pct": _pct_bool([s["sm_internal_before_breach"] for s in snaps]),
        "sm_secondary_combat_turns_mean": _mean([s["sm_secondary_combat_turns"] for s in snaps]),
        "sm_screen_caught_door_mean": _mean([s["sm_screen_caught_door"] for s in snaps]),
        "sm_screen_caught_combat_mean": _mean([s["sm_screen_caught_combat"] for s in snaps]),
        "win_counts": win_counts,
        "factions": fac_agg,
    }


def _select_hero_seed(results_by_exp: Dict[str, Dict[int, Dict[str, object]]],
                      seeds: List[int],
                      latent_180_mean: float) -> Tuple[int, Dict[str, object], str]:
    """
    从 6001 ~ 6030 中自动筛选 1 个最具叙事张力且无离群偏差的 Hero Seed：
    1. LATENT_60S 的 180s 总健康存活数与 30 组均值误差 <= ±25 人
    2. LATENT_60S 超市真实发生「外门未破先内爆」，且锁定 TROJAN_SUBJECT（爆雷前在超市安稳混迹 >= 20s，优先参与顶门者）
    3. LATENT_60S 存在 >= 1 名大出口带毒出逃者 (ESCAPED_CARRIER)
    4. 同种子 ARMED_60S 中超市武装派至少放倒 >= 5 只丧尸
    """
    best_seed = None
    best_trojan = None
    best_score = -1e9
    best_note = ""

    for sd in seeds:
        r_lat = results_by_exp["LATENT_60S"][sd]
        r_arm = results_by_exp["ARMED_60S"][sd]
        r_scr = results_by_exp["ARMED_SCREEN_60S"][sd]
        s_lat = r_lat["snap_180"]
        s_arm = r_arm["snap_180"]
        s_scr = r_scr["snap_180"]

        dev = abs(s_lat["healthy_total"] - latent_180_mean)
        if dev > 25.0:
            continue
        if not s_lat["sm_internal_before_breach"]:
            continue
        if s_lat["escaped_carriers"] < 1:
            continue
        if s_arm["neutralized_zombies"] < 5:
            continue

        # 筛选最佳 TROJAN_SUBJECT：爆雷前在超市混迹 >= 20s
        valid_trojans = [t for t in r_lat["trojan_candidates"] if t["stay_in_sm_before_turn_s"] >= 20.0]
        if not valid_trojans:
            continue

        # 按戏剧性给 TROJAN_SUBJECT 打分：优先参与顶门、在超市混迹 25~55s、超市派或从众派
        def _t_score(t):
            sc = t["stay_in_sm_before_turn_s"]
            if t["braced_door"]:
                sc += 60.0
            if t["faction_id"] == FACTION_SUPERMARKET:
                sc += 25.0
            # 优选首爆木马（最早在超市内爆雷）
            sc -= t["t_turn"] * 0.25
            return sc

        valid_trojans.sort(key=_t_score, reverse=True)
        top_t = valid_trojans[0]

        score = 100.0 - dev * 1.5
        if top_t["braced_door"]:
            score += 40.0
        score += min(top_t["stay_in_sm_before_turn_s"], 55.0) * 0.8
        score += min(s_arm["neutralized_zombies"], 40) * 0.6
        score += min(s_arm["sm_secondary_combat_turns"], 20) * 1.5
        score += min(s_lat["escaped_carriers"], 25) * 0.5
        # 奖励 ARMED_SCREEN_60S 相对 LATENT_60S 有明显超市翻盘反差
        score += (s_scr["factions"]["supermarket"]["healthy_total"] - s_lat["factions"]["supermarket"]["healthy_total"]) * 0.25

        if score > best_score:
            best_score = score
            best_seed = sd
            best_trojan = top_t
            best_note = (
                f"满足全部4项硬条件: 180s存活误差={dev:.1f}人(<=25), "
                f"超市外门未破先内爆(T+{s_lat['sm_first_internal_turn_t']}s vs 外破{s_lat['sm_door_breach_t']}s), "
                f"木马主角{top_t['tag']}混迹{top_t['stay_in_sm_before_turn_s']}s(顶门={top_t['braced_door']}), "
                f"带毒出逃={s_lat['escaped_carriers']}人, ARMED击杀={s_arm['neutralized_zombies']}只"
            )

    if best_seed is None:
        raise RuntimeError("未找到满足全部 4 项硬条件的 Hero Seed！请检查物理仿真分布。")
    return best_seed, best_trojan, best_note


def run_full_pipeline(seeds: List[int] = None, max_workers: int = 12):
    if seeds is None:
        seeds = list(range(6001, 6031))
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)

    t0 = time.perf_counter()
    print("=" * 80)
    print(f"[EP05 Phase 1] 构建 120m × 80m 商场蓝图与 9 组纯 NumPy 静态导航流场...")
    bp = build_mall_blueprint()
    ffs = build_all_static_flow_fields(bp)
    print(f"  蓝图与流场构建完成，耗时 {time.perf_counter() - t0:.2f}s")

    # 准备全部 240 场任务（8 实验组 × 30 种子）
    tasks = [(sd, cfg.name) for cfg in EXP_CONFIGS for sd in seeds]
    print(f"[EP05 Phase 1] 启动 {len(tasks)} 场 180s 物理推演（Seed {seeds[0]}~{seeds[-1]}，{max_workers} 进程并行）...")
    t_batch = time.perf_counter()

    results_by_exp: Dict[str, Dict[int, Dict[str, object]]] = {cfg.name: {} for cfg in EXP_CONFIGS}
    done_cnt = 0
    with ProcessPoolExecutor(max_workers=max_workers, initializer=_init_worker, initargs=(bp, ffs)) as ex:
        futs = {ex.submit(_run_one_task, tk): tk for tk in tasks}
        for fut in as_completed(futs):
            res = fut.result()
            results_by_exp[res["exp_name"]][res["seed"]] = res
            done_cnt += 1
            if done_cnt % 24 == 0 or done_cnt == len(tasks):
                el = time.perf_counter() - t_batch
                print(f"  批跑进度: {done_cnt:3d}/{len(tasks)} 场 (已耗时 {el:5.1f}s)")

    batch_elapsed = time.perf_counter() - t_batch
    print(f"[EP05 Phase 1] 全部 {len(tasks)} 场仿真完成，总耗时 {batch_elapsed:.2f}s！")

    # =========================================================================
    # 物理合理性硬断言自检
    # =========================================================================
    all_runs = [results_by_exp[cfg.name][sd] for cfg in EXP_CONFIGS for sd in seeds]
    any_nan = any(r["nan_detected"] for r in all_runs)
    total_wall_pen = sum(r["wall_penetration_count"] for r in all_runs)

    agg_120 = {cfg.name: _agg_group([results_by_exp[cfg.name][sd] for sd in seeds], "snap_120") for cfg in EXP_CONFIGS}
    agg_180 = {cfg.name: _agg_group([results_by_exp[cfg.name][sd] for sd in seeds], "snap_180") for cfg in EXP_CONFIGS}

    ep01_sprinter_120 = agg_120["EP01_INSTANT"]["factions"]["sprinter"]["healthy_rate_pct"]
    ep01_sm_120 = agg_120["EP01_INSTANT"]["factions"]["supermarket"]["healthy_rate_pct"]
    ep01_hider_120 = agg_120["EP01_INSTANT"]["factions"]["hider"]["healthy_rate_pct"]
    lat_trojan_mean = agg_180["LATENT_60S"]["sm_trojan_entered_mean"]
    lat_int_before_pct = agg_180["LATENT_60S"]["sm_internal_before_breach_pct"]

    assertions = {
        "ep01_sprinter_120s_in_38_65_pct": {
            "pass": bool(38.0 <= ep01_sprinter_120 <= 65.0),
            "value": ep01_sprinter_120,
            "target": "38.0% ~ 65.0%",
        },
        "ep01_supermarket_120s_lt_5_pct": {
            "pass": bool(ep01_sm_120 < 5.0),
            "value": ep01_sm_120,
            "target": "< 5.0%",
        },
        "ep01_hider_120s_lt_5_pct": {
            "pass": bool(ep01_hider_120 < 5.0),
            "value": ep01_hider_120,
            "target": "< 5.0%",
        },
        "zero_nan_inf": {
            "pass": not any_nan,
            "value": 0 if not any_nan else 1,
            "target": "0 NaN/Inf",
        },
        "zero_wall_penetration": {
            "pass": (total_wall_pen == 0),
            "value": total_wall_pen,
            "target": "0 wall penetrations",
        },
        "trojan_mechanism_active": {
            "pass": bool(lat_trojan_mean >= 1.0 and lat_int_before_pct > 0.0),
            "value": {"sm_trojan_entered_mean": lat_trojan_mean, "sm_internal_before_breach_pct": lat_int_before_pct},
            "target": "trojan_entered >= 1 & internal_before_breach > 0%",
        },
    }

    print("\n[EP05 物理自检硬断言]")
    all_pass = True
    for k, v in assertions.items():
        status = "PASS" if v["pass"] else "FAIL"
        if not v["pass"]:
            all_pass = False
        print(f"  - {k:<34}: [{status}] 实测={v['value']} (红线: {v['target']})")

    if not all_pass:
        raise RuntimeError("存在物理自检硬断言 FAIL，请校准后重跑！")

    # =========================================================================
    # Hero Seed 自动挖掘 + 5 场关键 10Hz 完整轨迹重演
    # =========================================================================
    hero_seed, trojan_subject, hero_note = _select_hero_seed(
        results_by_exp, seeds, agg_180["LATENT_60S"]["healthy_total_mean"]
    )
    print(f"\n[EP05 Hero Seed] 自动锁定 Seed = {hero_seed}")
    print(f"  筛选依据: {hero_note}")
    print(f"  正在录制 Seed {hero_seed} 的 5 场关键 10Hz 完整轨迹缓存...")

    t_hero = time.perf_counter()
    hero_trajs = {}
    hero_summaries = {}
    for ename in MAIN_EXP_NAMES:
        sim_h = MallEP05Simulation(bp, ffs, seed=hero_seed, exp_cfg=EXP_BY_NAME[ename])
        rh = sim_h.run(record_trajectory=True, record_hz=10)
        hero_trajs[ename] = rh["trajectory"]
        hero_summaries[ename] = {
            "first_bite_time": rh["first_bite_time"],
            "snap_120": rh["snap_120"],
            "snap_180": rh["snap_180"],
            "door_ext_breach_time": rh["door_ext_breach_time"],
            "door_any_open_time": rh["door_any_open_time"],
            "room_first_internal_turn_t": rh["room_first_internal_turn_t"],
            "kill_count": rh["kill_count"],
            "escaped_carrier_samples": rh["escaped_carrier_samples"],
        }
    print(f"  Hero Seed 5 场 10Hz 轨迹录制完成，耗时 {time.perf_counter() - t_hero:.2f}s")

    # 提取 TROJAN_SUBJECT 在 LATENT_60S 中的逐秒关键坐标与状态轨迹
    lat_traj = hero_trajs["LATENT_60S"]
    tid = trojan_subject["agent_id"]
    trojan_timeline = []
    for sec in range(0, 181, 5):
        fi = min(lat_traj["time"].shape[0] - 1, sec * 10)
        px_t, py_t = float(lat_traj["pos"][fi, tid, 0]), float(lat_traj["pos"][fi, tid, 1])
        st_t = int(lat_traj["state"][fi, tid])
        inc_t = float(lat_traj["incubate_timer"][fi, tid])
        trojan_timeline.append({
            "t": sec,
            "x": round(px_t, 1),
            "y": round(py_t, 1),
            "state": STATE_NAMES[st_t],
            "incubate_timer": round(inc_t, 1) if inc_t >= 0 else None,
        })
    # 追加精准关键事件点（被咬、入超市、顶门、变尸）
    key_moments = []
    for label, tk in [
        ("bitten", trojan_subject["t_bitten"]),
        ("enter_supermarket", trojan_subject["t_enter_sm"]),
        ("brace_door", trojan_subject["t_brace_sm"]),
        ("turn_zombie_implosion", trojan_subject["t_turn"]),
    ]:
        if tk is not None and tk >= 0:
            fi = min(lat_traj["time"].shape[0] - 1, int(round(tk * 10)))
            key_moments.append({
                "event": label,
                "t": tk,
                "x": round(float(lat_traj["pos"][fi, tid, 0]), 2),
                "y": round(float(lat_traj["pos"][fi, tid, 1]), 2),
                "state": STATE_NAMES[int(lat_traj["state"][fi, tid])],
            })

    # =========================================================================
    # 1. 落盘 ep05_mall_batch_stats.npz
    # =========================================================================
    n_exps = len(EXP_CONFIGS)
    n_seeds = len(seeds)
    exp_names_arr = np.array([c.name for c in EXP_CONFIGS])
    seeds_arr = np.array(seeds, dtype=np.int32)

    # 240 场核心指标矩阵 (8, 30, 16) 分别保存 120s 与 180s
    # 列定义见 stats_cols
    stats_cols = np.array([
        "healthy_total", "escaped_healthy", "indoor_healthy", "escaped_carriers",
        "infected_total", "neutralized_zombies", "isolated_total",
        "sprinter_h", "hider_h", "supermarket_h", "follower_h",
        "sm_door_breach_t", "sm_trojan_entered", "sm_first_internal_turn_t",
        "sm_internal_before_breach", "sm_secondary_combat_turns",
    ])
    mat_120 = np.zeros((n_exps, n_seeds, len(stats_cols)), dtype=np.float32)
    mat_180 = np.zeros((n_exps, n_seeds, len(stats_cols)), dtype=np.float32)
    curves_1hz = np.zeros((n_exps, n_seeds, 181, 14), dtype=np.int16)

    # 30×5 主实验矩阵墙状态 (30, 5, 6):
    # [winner_fid, healthy_180, sm_h_180, sm_int_before_breach, sm_breached, neut_z_180]
    matrix_wall_30x5 = np.zeros((n_seeds, 5, 6), dtype=np.float32)
    fac_to_id = {fkey: fid for fid, fkey, _, _ in FACTION_INFO}

    for ei, cfg in enumerate(EXP_CONFIGS):
        for si, sd in enumerate(seeds):
            r = results_by_exp[cfg.name][sd]
            curves_1hz[ei, si] = r["curve_1hz"]
            for target_mat, sk in [(mat_120, "snap_120"), (mat_180, "snap_180")]:
                s = r[sk]
                target_mat[ei, si] = [
                    s["healthy_total"], s["escaped_healthy"], s["indoor_healthy"], s["escaped_carriers"],
                    s["infected_total"], s["neutralized_zombies"], s["isolated_total"],
                    s["factions"]["sprinter"]["healthy_total"],
                    s["factions"]["hider"]["healthy_total"],
                    s["factions"]["supermarket"]["healthy_total"],
                    s["factions"]["follower"]["healthy_total"],
                    s["sm_door_breach_t"], s["sm_trojan_entered"], s["sm_first_internal_turn_t"],
                    1.0 if s["sm_internal_before_breach"] else 0.0,
                    s["sm_secondary_combat_turns"],
                ]
            if ei < 5:
                s180 = r["snap_180"]
                matrix_wall_30x5[si, ei] = [
                    fac_to_id[s180["winner_faction"]],
                    s180["healthy_total"],
                    s180["factions"]["supermarket"]["healthy_total"],
                    1.0 if s180["sm_internal_before_breach"] else 0.0,
                    1.0 if s180["sm_door_breach_t"] >= 0.0 else 0.0,
                    s180["neutralized_zombies"],
                ]

    # 5 档潜伏窗口扫描曲线 (5, 7): [t_inc, trojan_mean, int_before_pct, sm_surv_rate_180, total_h_180, esc_carriers_180, sm_breach_rate_180]
    window_scan_curve = np.zeros((5, 7), dtype=np.float32)
    window_scan_summary = []
    for wi, (t_inc, ename) in enumerate(WINDOW_SCAN_MAP):
        a180 = agg_180[ename]
        window_scan_curve[wi] = [
            t_inc,
            a180["sm_trojan_entered_mean"],
            a180["sm_internal_before_breach_pct"],
            a180["factions"]["supermarket"]["healthy_rate_pct"],
            a180["healthy_total_mean"],
            a180["escaped_carriers_mean"],
            a180["sm_door_breach_rate_pct"],
        ]
        window_scan_summary.append({
            "t_incubate_s": t_inc,
            "exp_name": ename,
            "sm_trojan_entered_mean": a180["sm_trojan_entered_mean"],
            "sm_internal_before_breach_pct": a180["sm_internal_before_breach_pct"],
            "sm_survival_rate_180s_pct": a180["factions"]["supermarket"]["healthy_rate_pct"],
            "sm_survival_rate_120s_pct": agg_120[ename]["factions"]["supermarket"]["healthy_rate_pct"],
            "total_healthy_180s_mean": a180["healthy_total_mean"],
            "escaped_carriers_180s_mean": a180["escaped_carriers_mean"],
            "sm_door_breach_rate_180s_pct": a180["sm_door_breach_rate_pct"],
        })

    batch_npz_path = EXPORT_DIR / "ep05_mall_batch_stats.npz"
    np.savez_compressed(
        batch_npz_path,
        exp_names=exp_names_arr,
        main_exp_names=np.array(MAIN_EXP_NAMES),
        seeds=seeds_arr,
        stats_cols=stats_cols,
        mat_120=mat_120,
        mat_180=mat_180,
        matrix_wall_30x5=matrix_wall_30x5,
        window_scan_curve=window_scan_curve,
        curves_1hz=curves_1hz,
        curve_1hz_cols=np.array([
            "healthy_total", "escaped_healthy", "escaped_carriers", "incubating",
            "active_zombies", "neutralized_zombies", "isolated",
            "sprinter_h", "hider_h", "supermarket_h", "follower_h",
            "sm_room_h", "sm_room_inc", "sm_room_z",
        ]),
    )

    # =========================================================================
    # 2. 落盘 ep05_mall_hero_cache.npz
    # =========================================================================
    hero_meta = {
        "hero_seed": hero_seed,
        "selection_reason": hero_note,
        "record_hz": 10,
        "dt_sim": DT,
        "t_max": T_MAX,
        "mall_w": MALL_W,
        "mall_h": MALL_H,
        "main_exp_names": MAIN_EXP_NAMES,
        "state_enum": STATE_NAMES,
        "door_names": [d.name_cn for d in bp.doors],
        "trojan_subject": trojan_subject,
        "trojan_key_moments": key_moments,
        "hero_summaries": hero_summaries,
    }
    hero_npz_dict = {
        "faction": hero_trajs["LATENT_60S"]["faction"],
        "time": hero_trajs["LATENT_60S"]["time"],
        "meta_json": np.array(json.dumps(hero_meta, ensure_ascii=False)),
    }
    for ename in MAIN_EXP_NAMES:
        tr = hero_trajs[ename]
        hero_npz_dict[f"{ename}__pos"] = tr["pos"]
        hero_npz_dict[f"{ename}__state"] = tr["state"]
        hero_npz_dict[f"{ename}__incubate_timer"] = tr["incubate_timer"]
        hero_npz_dict[f"{ename}__is_armed"] = tr["is_armed"]
        hero_npz_dict[f"{ename}__door_hp"] = tr["door_hp"]
        hero_npz_dict[f"{ename}__door_locked"] = tr["door_locked"]
        hero_npz_dict[f"{ename}__scream_events"] = tr["scream_events"]
        hero_npz_dict[f"{ename}__kill_events"] = tr["kill_events"]

    hero_npz_path = EXPORT_DIR / "ep05_mall_hero_cache.npz"
    np.savez_compressed(hero_npz_path, **hero_npz_dict)

    # =========================================================================
    # 3. 落盘 ep05_data_slots.json
    # =========================================================================
    data_slots = {
        "meta": {
            "episode": "EP05",
            "title": "商场丧尸 EP02：60秒隐蔽潜伏期 + 撕咬耗时",
            "seeds_range": [seeds[0], seeds[-1]],
            "num_seeds_per_group": len(seeds),
            "total_simulations": len(tasks),
            "dt_s": DT,
            "t_max_s": T_MAX,
            "batch_compute_sec": round(batch_elapsed, 2),
        },
        "physics_assertions": assertions,
        "all_assertions_passed": all_pass,
        "main_groups_120s": {ename: agg_120[ename] for ename in MAIN_EXP_NAMES},
        "main_groups_180s": {ename: agg_180[ename] for ename in MAIN_EXP_NAMES},
        "latent_window_scan": window_scan_summary,
        "hero_seed_profile": {
            "seed": hero_seed,
            "selection_reason": hero_note,
            "trojan_subject": trojan_subject,
            "trojan_key_moments": key_moments,
            "trojan_timeline_5s": trojan_timeline,
            "comparison_by_exp": hero_summaries,
        },
        "artifact_files": {
            "batch_stats_npz": str(batch_npz_path),
            "batch_stats_mb": round(batch_npz_path.stat().st_size / (1024 * 1024), 2),
            "hero_cache_npz": str(hero_npz_path),
            "hero_cache_mb": round(hero_npz_path.stat().st_size / (1024 * 1024), 2),
        },
    }

    slots_json_path = EXPORT_DIR / "ep05_data_slots.json"
    with open(slots_json_path, "w", encoding="utf-8") as f:
        json.dump(data_slots, f, ensure_ascii=False, indent=2)
    data_slots["artifact_files"]["data_slots_json"] = str(slots_json_path)
    data_slots["artifact_files"]["data_slots_kb"] = round(slots_json_path.stat().st_size / 1024.0, 2)
    # 回写含 json 大小
    with open(slots_json_path, "w", encoding="utf-8") as f:
        json.dump(data_slots, f, ensure_ascii=False, indent=2)

    print_markdown_report(data_slots)
    return data_slots


def print_markdown_report(ds: Dict[str, object]):
    print("\n" + "=" * 88)
    print("# EP05《商场丧尸 EP02》240 场物理推演数据战报")
    print("=" * 88)

    for label, key in [("T = 120s（对标 EP01 口径）", "main_groups_120s"), ("T = 180s（潜伏爆雷终局口径）", "main_groups_180s")]:
        print(f"\n### {label} — 5 大主实验组 30 组均值对比表")
        print("| 实验组 | 总健康存活 | 冲门派% | 躲藏派% | 超市派% | 从众派% | 带毒出逃 | 超市外门破防% | 门未破先内爆% | 武装击杀 | 擦伤二次内爆 |")
        print("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
        for ename in MAIN_EXP_NAMES:
            g = ds[key][ename]
            f = g["factions"]
            print(
                f"| `{ename}` | {g['healthy_total_mean']:.1f} | "
                f"{f['sprinter']['healthy_rate_pct']:.1f}% | {f['hider']['healthy_rate_pct']:.1f}% | "
                f"{f['supermarket']['healthy_rate_pct']:.1f}% | {f['follower']['healthy_rate_pct']:.1f}% | "
                f"{g['escaped_carriers_mean']:.1f} | {g['sm_door_breach_rate_pct']:.1f}% | "
                f"{g['sm_internal_before_breach_pct']:.1f}% ({g['sm_internal_before_breach_count']}/30) | "
                f"{g['neutralized_zombies_mean']:.1f} | {g['sm_secondary_combat_turns_mean']:.1f} |"
            )

    print("\n### 5 档潜伏期黄金木马窗口扫描（T = 180s，每档 30 场）")
    print("| 潜伏期 T_INCUBATE | 对应组别 | 超市混入内鬼均数 | 门未破先内爆占比 | 超市派存活率(180s) | 全楼总健康存活 | 大出口带毒出逃 |")
    print("|---:|---|---:|---:|---:|---:|---:|")
    for w in ds["latent_window_scan"]:
        print(
            f"| {w['t_incubate_s']:.0f}s | `{w['exp_name']}` | {w['sm_trojan_entered_mean']:.2f} | "
            f"{w['sm_internal_before_breach_pct']:.1f}% | {w['sm_survival_rate_180s_pct']:.1f}% | "
            f"{w['total_healthy_180s_mean']:.1f} | {w['escaped_carriers_180s_mean']:.1f} |"
        )

    hp = ds["hero_seed_profile"]
    ts = hp["trojan_subject"]
    print(f"\n### Hero Seed 微观档案（Seed = {hp['seed']}）")
    print(f"- **筛选依据**: {hp['selection_reason']}")
    print(f"- **主角木马样本 `TROJAN_SUBJECT`**: `{ts['tag']}` ({ts['faction_cn']} / {ts['faction_en']})")
    print(f"  - 被咬时刻: `T+{ts['t_bitten']}s` → 冲入超市: `T+{ts['t_enter_sm']}s` → 参与顶门: `{('T+' + str(ts['t_brace_sm']) + 's') if ts['t_brace_sm'] else '未直接顶门'}` → 原地变尸爆雷: `T+{ts['t_turn']}s`（超市内安稳混迹 `{ts['stay_in_sm_before_turn_s']}s`）")
    print("\n| 同种子对照 (`Seed " + str(hp["seed"]) + "`) | 180s总存活 | 超市派存活 | 带毒出逃 | 超市外门破防 | 超市首内爆 | 门未破先内爆 | 武装击杀 | 擦伤二次内爆 |")
    print("|---|---:|---:|---:|---:|---:|---:|---:|---:|")
    for ename in ["EP01_INSTANT", "BITE_ONLY_0S", "LATENT_60S", "ARMED_60S", "ARMED_SCREEN_60S"]:
        s = hp["comparison_by_exp"][ename]["snap_180"]
        bt = f"T+{s['sm_door_breach_t']}s" if s["sm_door_breach_t"] >= 0 else "未破"
        it = f"T+{s['sm_first_internal_turn_t']}s" if s["sm_first_internal_turn_t"] >= 0 else "无"
        print(
            f"| `{ename}` | {s['healthy_total']} | {s['factions']['supermarket']['healthy_total']} ({s['factions']['supermarket']['healthy_rate_pct']}%) | "
            f"{s['escaped_carriers']} | {bt} | {it} | {'是' if s['sm_internal_before_breach'] else '否'} | "
            f"{s['neutralized_zombies']} | {s['sm_secondary_combat_turns']} |"
        )

    af = ds["artifact_files"]
    print("\n### 落盘缓存文件与物理自检状态")
    print(f"- `ep05_mall_batch_stats.npz`: `{af['batch_stats_npz']}` ({af['batch_stats_mb']} MB)")
    print(f"- `ep05_mall_hero_cache.npz`: `{af['hero_cache_npz']}` ({af['hero_cache_mb']} MB)")
    print(f"- `ep05_data_slots.json`: `{af['data_slots_json']}` ({af['data_slots_kb']} KB)")
    print(f"- 全部物理自检断言: **{'ALL PASS' if ds['all_assertions_passed'] else 'FAIL'}**")


def run_calibration_probe():
    """快速 5 种子校准测试，测量单场耗时并检查 EP01 基线及三大机制。"""
    t0 = time.perf_counter()
    bp = build_mall_blueprint()
    ffs = build_all_static_flow_fields(bp)
    print(f"蓝图+静态流场耗时: {time.perf_counter() - t0:.2f}s")
    ep01_spr = []
    for sd in range(6001, 6006):
        ts = time.perf_counter()
        sim = MallEP05Simulation(bp, ffs, seed=sd, exp_cfg=EXP_BY_NAME["EP01_INSTANT"])
        r = sim.run(record_trajectory=False)
        s120 = r["snap_120"]
        ep01_spr.append(s120["factions"]["sprinter"]["healthy_rate_pct"])
        print(
            f"[EP01 sd={sd}] 耗时={time.perf_counter()-ts:.2f}s | "
            f"120s: 活={s120['healthy_total']} 冲={s120['factions']['sprinter']['healthy_rate_pct']}% "
            f"躲={s120['factions']['hider']['healthy_rate_pct']}% 超={s120['factions']['supermarket']['healthy_rate_pct']}% "
            f"从={s120['factions']['follower']['healthy_rate_pct']}% | 外破={r['door_ext_breach_time']}"
        )
    print(f"--> EP01_INSTANT 5种子冲门派120s均值 = {np.mean(ep01_spr):.2f}% (目标 38%~65%)")
    print("\n--- Seed 6001..6003 5主实验组对比 ---")
    for sd in [6001, 6002, 6003]:
        for ename in MAIN_EXP_NAMES:
            if ename == "EP01_INSTANT":
                continue
            ts = time.perf_counter()
            sim = MallEP05Simulation(bp, ffs, seed=sd, exp_cfg=EXP_BY_NAME[ename])
            r = sim.run(record_trajectory=False)
            el = time.perf_counter() - ts
            s180 = r["snap_180"]
            print(
                f"[sd={sd} {ename:<16}] t={el:.2f}s | 180s活={s180['healthy_total']:3d} "
                f"超={s180['factions']['supermarket']['healthy_total']:3d} 带毒={s180['escaped_carriers']:2d} "
                f"真木马={s180['sm_trojan_entered']:2d} 外破={s180['sm_door_breach_t']:6.1f} 首内爆={s180['sm_first_internal_turn_t']:6.1f} "
                f"未破先爆={str(s180['sm_internal_before_breach']):<5} 杀={s180['neutralized_zombies']:2d} 擦伤爆={s180['sm_secondary_combat_turns']:2d} "
                f"穿墙={r['wall_penetration_count']}"
            )


if __name__ == "__main__":
    if "--probe" in sys.argv:
        run_calibration_probe()
    else:
        workers = min(14, max(1, (os.cpu_count() or 8) - 2))
        run_full_pipeline(seeds=list(range(6001, 6031)), max_workers=workers)
