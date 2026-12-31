# -*- coding: utf-8 -*-
"""
EP08《4 挺重机枪 vs 10000 古代大军》Phase 1 物理仿真引擎
严格遵守 Kevin造物局工程隔离与向量化性能规范：
- 100% NumPy 向量化数组运算 + 5m x 5m 空间网格哈希，严禁 10,000 人级 Python 循环
- dt = 0.05s (20Hz 物理步进)，单场最长 180.0s
- 8 组对照实验 x 30 个随机种子 (8001~8030) = 240 场蒙特卡洛物理推演
- 自动锁定代表性 Hero Seed 并导出 10Hz 轻量化轨迹与遥测缓存
"""

from __future__ import annotations

import json
import math
import os
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Tuple

import numpy as np

# ==================== 路径与全局物理常量 ====================
BASE_DIR = Path(__file__).resolve().parent
OUT_DIR = BASE_DIR / "exports_phase1"

MODEL_REF = (
    "MODEL REF: BALLISTIC BEATEN-ZONE / BARREL THERMODYNAMICS & "
    "MORALE CONTAGION SIM (N=10,000)"
)

N_AGENTS = 10000
DT = 0.05  # 20Hz 物理步进
T_MAX = 180.0
N_STEPS = int(round(T_MAX / DT))  # 3600 步
RECORD_STRIDE = 2  # 每 2 步 (0.1s / 10Hz) 采样 1 帧用于 Hero Cache

# 5m x 5m 空间网格参数
CELL_SIZE = 5.0
INV_CELL = 1.0 / CELL_SIZE
X_MIN, X_MAX = -120.0, 120.0
Y_MIN, Y_MAX = 0.0, 520.0
NX = int(round((X_MAX - X_MIN) / CELL_SIZE))  # 48
NY = int(round((Y_MAX - Y_MIN) / CELL_SIZE))  # 104
N_CELLS = NX * NY  # 4992

# int16 厘米坐标偏移（避免 y=520m=52000cm 超出 int16 [-32768, 32767] 范围）
POS_CM_OFFSET_X = 0
POS_CM_OFFSET_Y = 26000  # 260.0m，映射 y∈[0,520] -> [-26000, +26000]

# 智能体状态枚举
STATE_CHARGE = np.uint8(0)
STATE_SUPPRESSED = np.uint8(1)
STATE_FLEE = np.uint8(2)
STATE_DOWN = np.uint8(3)

# 兵种枚举
UNIT_INFANTRY = np.uint8(0)
UNIT_CAVALRY = np.uint8(1)
UNIT_ARCHER = np.uint8(2)

# 机枪停火原因枚举
MG_READY = np.uint8(0)
MG_RELOAD = np.uint8(1)
MG_BARREL_SWAP = np.uint8(2)
MG_RELAY = np.uint8(3)
MG_JAM = np.uint8(4)
MG_DISABLED = np.uint8(5)

# 终局枚举
OUTCOME_BREACHED = 0      # DEFENSE_BREACHED
OUTCOME_ROUTED = 1        # ARMY_ROUTED
OUTCOME_ANNIHILATED = 2   # ARMY_ANNIHILATED（仅真实战损 >= 95% 才可触发）
OUTCOME_STALEMATE = 3     # STALEMATE_TIMEOUT（严禁将超时伪装成全歼）
OUTCOME_NAMES = {
    OUTCOME_BREACHED: "DEFENSE_BREACHED",
    OUTCOME_ROUTED: "ARMY_ROUTED",
    OUTCOME_ANNIHILATED: "ARMY_ANNIHILATED",
    OUTCOME_STALEMATE: "STALEMATE_TIMEOUT",
}

# 弹药单发重量 (7.62x51mm 含弹链约 30g)
ROUND_WEIGHT_KG = 0.030

# 种子范围
SEEDS = list(range(8001, 8031))

# 8 组实验顺序
SCENARIO_ORDER = [
    "A1_SYNC_OVERHEAT",
    "A2_STAGGER_CROSSFIRE",
    "A3_MAXIM_WATERCOOLED",
    "B1_MORALE_OPEN",
    "B2_CANYON_30M",
    "C1_CAVALRY_AIRCOOLED",
    "C1_CAVALRY_MAXIM",
    "C2_NIGHT_SMOKE_ARROWS",
]


@dataclass(frozen=True)
class WeaponSpec:
    """重机枪武器物理参数基准"""
    name: str
    is_watercooled: bool
    rpm: float
    belt_size: int
    reload_time: float
    barrel_swap_time: float
    combined_swap_time: float
    traverse_half_deg: float
    relay_time: float
    barrel_mass_kg: float
    barrel_cp: float
    heat_per_round_j: float
    overheat_temp_c: float
    water_mass_kg: float


WEAPON_AIRCOOLED = WeaponSpec(
    name="AIRCOOLED_762",
    is_watercooled=False,
    rpm=700.0,
    belt_size=250,
    reload_time=8.0,
    barrel_swap_time=12.0,
    combined_swap_time=14.0,
    traverse_half_deg=35.0,
    relay_time=5.0,
    barrel_mass_kg=2.8,
    barrel_cp=460.0,
    heat_per_round_j=2900.0,  # 2.8*460=1288 J/K -> 约 225~245 发冲破 500°C
    overheat_temp_c=500.0,
    water_mass_kg=0.0,
)

WEAPON_MAXIM = WeaponSpec(
    name="MAXIM_WATERCOOLED",
    is_watercooled=True,
    rpm=500.0,
    belt_size=250,
    reload_time=8.0,
    barrel_swap_time=0.0,
    combined_swap_time=8.0,
    traverse_half_deg=30.0,
    relay_time=14.0,
    barrel_mass_kg=3.2,
    barrel_cp=460.0,
    heat_per_round_j=3000.0,  # 4.0L 水从 20°C 升至 100°C 约需 1.34MJ -> ~447 发沸腾
    overheat_temp_c=999.0,
    water_mass_kg=4.0,
)


@dataclass(frozen=True)
class ScenarioConfig:
    """单场景完整物理配置"""
    name: str
    act: int
    weapon: WeaponSpec
    staggered: bool
    morale_enabled: bool
    canyon_mode: bool
    cavalry_flank: bool
    night_smoke_arrows: bool
    vis_range_m: float
    oblique_bonus: float
    base_yaw_deg: Tuple[float, float, float, float]
    t_max_s: float = 180.0
    morale_profile: str = "none"  # "none" | "b1_realistic" | "c1c2_locked"


SCENARIOS: Dict[str, ScenarioConfig] = {
    "A1_SYNC_OVERHEAT": ScenarioConfig(
        name="A1_SYNC_OVERHEAT",
        act=1,
        weapon=WEAPON_AIRCOOLED,
        staggered=False,
        morale_enabled=False,
        canyon_mode=False,
        cavalry_flank=False,
        night_smoke_arrows=False,
        vis_range_m=450.0,
        oblique_bonus=1.00,
        base_yaw_deg=(0.0, 0.0, 0.0, 0.0),
        t_max_s=420.0,
        morale_profile="none",
    ),
    "A2_STAGGER_CROSSFIRE": ScenarioConfig(
        name="A2_STAGGER_CROSSFIRE",
        act=1,
        weapon=WEAPON_AIRCOOLED,
        staggered=True,
        morale_enabled=False,
        canyon_mode=False,
        cavalry_flank=False,
        night_smoke_arrows=False,
        vis_range_m=450.0,
        oblique_bonus=1.14,  # ±25° 交叉斜射火网提升纵深贯穿效率
        base_yaw_deg=(18.0, 10.0, -10.0, -18.0),
        t_max_s=420.0,
        morale_profile="none",
    ),
    "A3_MAXIM_WATERCOOLED": ScenarioConfig(
        name="A3_MAXIM_WATERCOOLED",
        act=1,
        weapon=WEAPON_MAXIM,
        staggered=True,
        morale_enabled=False,
        canyon_mode=False,
        cavalry_flank=False,
        night_smoke_arrows=False,
        vis_range_m=450.0,
        oblique_bonus=1.12,
        base_yaw_deg=(16.0, 8.0, -8.0, -16.0),
        t_max_s=420.0,
        morale_profile="none",
    ),
    "B1_MORALE_OPEN": ScenarioConfig(
        name="B1_MORALE_OPEN",
        act=2,
        weapon=WEAPON_AIRCOOLED,
        staggered=True,
        morale_enabled=True,
        canyon_mode=False,
        cavalry_flank=False,
        night_smoke_arrows=False,
        vis_range_m=450.0,
        oblique_bonus=1.14,
        base_yaw_deg=(18.0, 10.0, -10.0, -18.0),
        t_max_s=180.0,
        morale_profile="b1_realistic",
    ),
    "B2_CANYON_30M": ScenarioConfig(
        name="B2_CANYON_30M",
        act=2,
        weapon=WEAPON_AIRCOOLED,
        staggered=True,
        morale_enabled=False,
        canyon_mode=True,
        cavalry_flank=False,
        night_smoke_arrows=False,
        vis_range_m=450.0,
        oblique_bonus=1.18,
        base_yaw_deg=(6.0, 3.0, -3.0, -6.0),
        t_max_s=420.0,
        morale_profile="none",
    ),
    "C1_CAVALRY_AIRCOOLED": ScenarioConfig(
        name="C1_CAVALRY_AIRCOOLED",
        act=3,
        weapon=WEAPON_AIRCOOLED,
        staggered=True,
        morale_enabled=True,
        canyon_mode=False,
        cavalry_flank=True,
        night_smoke_arrows=False,
        vis_range_m=450.0,
        oblique_bonus=1.12,
        base_yaw_deg=(18.0, 10.0, -10.0, -18.0),
        t_max_s=180.0,
        morale_profile="c1c2_locked",
    ),
    "C1_CAVALRY_MAXIM": ScenarioConfig(
        name="C1_CAVALRY_MAXIM",
        act=3,
        weapon=WEAPON_MAXIM,
        staggered=True,
        morale_enabled=True,
        canyon_mode=False,
        cavalry_flank=True,
        night_smoke_arrows=False,
        vis_range_m=450.0,
        oblique_bonus=1.12,
        base_yaw_deg=(18.0, 10.0, -10.0, -18.0),
        t_max_s=180.0,
        morale_profile="c1c2_locked",
    ),
    "C2_NIGHT_SMOKE_ARROWS": ScenarioConfig(
        name="C2_NIGHT_SMOKE_ARROWS",
        act=3,
        weapon=WEAPON_AIRCOOLED,
        staggered=True,
        morale_enabled=True,
        canyon_mode=False,
        cavalry_flank=False,
        night_smoke_arrows=True,
        vis_range_m=60.0,
        oblique_bonus=1.00,
        base_yaw_deg=(12.0, 6.0, -6.0, -12.0),
        t_max_s=180.0,
        morale_profile="c1c2_locked",
    ),
}


def _box_sum_2d(grid: np.ndarray, radius: int) -> np.ndarray:
    """
    基于二维前缀和的 (2*radius+1) x (2*radius+1) 快速窗口求和（纯 NumPy 向量化）。
    用于 5m 网格上半径 15m (radius=3 -> 7x7 格) 的士气伤亡/溃逃传染场统计。
    """
    ny, nx = grid.shape
    padded = np.pad(grid, ((radius + 1, radius), (radius + 1, radius)), mode="constant")
    cs = padded.cumsum(axis=0).cumsum(axis=1)
    y1 = 2 * radius + 1
    x1 = 2 * radius + 1
    return (
        cs[y1 : y1 + ny, x1 : x1 + nx]
        - cs[0:ny, x1 : x1 + nx]
        - cs[y1 : y1 + ny, 0:nx]
        + cs[0:ny, 0:nx]
    )


def _init_formation(
    cfg: ScenarioConfig, rng: np.random.Generator
) -> Tuple[
    np.ndarray,
    np.ndarray,
    np.ndarray,
    np.ndarray,
    np.ndarray,
    np.ndarray,
    np.ndarray,
    np.ndarray,
    np.ndarray,
]:
    """初始化 10,000 名古代大军阵列坐标、兵种、血量、士气、出击延迟与侧翼标签"""
    x = np.empty(N_AGENTS, dtype=np.float32)
    y = np.empty(N_AGENTS, dtype=np.float32)
    unit_type = np.zeros(N_AGENTS, dtype=np.uint8)
    hp = np.ones(N_AGENTS, dtype=np.float32)
    morale = rng.uniform(0.75, 1.0, size=N_AGENTS).astype(np.float32)
    discipline = np.ones(N_AGENTS, dtype=np.float32)
    flank_side = np.zeros(N_AGENTS, dtype=np.int8)
    release_t = np.zeros(N_AGENTS, dtype=np.float32)
    archer_stop_y = np.zeros(N_AGENTS, dtype=np.float32)

    if cfg.canyon_mode:
        # B2: 30m 窄峡谷 (x ∈ [-14.5, 14.5])，50 列 x 200 排纵深拥堵方阵，前沿 y = 420m
        cols = 50
        rows = N_AGENTS // cols  # 200
        xs = np.linspace(-14.2, 14.2, cols, dtype=np.float32)
        ys = np.linspace(420.0, 519.0, rows, dtype=np.float32)
        gx, gy = np.meshgrid(xs, ys)
        x[:] = gx.ravel() + rng.uniform(-0.22, 0.22, size=N_AGENTS).astype(np.float32)
        y[:] = gy.ravel() + rng.uniform(-0.20, 0.20, size=N_AGENTS).astype(np.float32)
        x = np.clip(x, -14.7, 14.7)
        y = np.clip(y, 419.5, 519.5)

    elif cfg.cavalry_flank:
        # C1: 7,500 步兵正面牵制 (x ∈ [-74, 74], y ∈ [420, 518])
        #   + 2,500 重骑兵左右两翼包抄 (每翼 1,250 骑)
        n_inf = 7500
        n_cav_wing = 1250
        # 正面步兵: 150 列 x 50 排
        xs_i = np.linspace(-74.0, 74.0, 150, dtype=np.float32)
        ys_i = np.linspace(420.0, 518.0, 50, dtype=np.float32)
        gx_i, gy_i = np.meshgrid(xs_i, ys_i)
        x[:n_inf] = gx_i.ravel() + rng.uniform(-0.35, 0.35, size=n_inf).astype(np.float32)
        y[:n_inf] = gy_i.ravel() + rng.uniform(-0.40, 0.40, size=n_inf).astype(np.float32)
        unit_type[:n_inf] = UNIT_INFANTRY
        hp[:n_inf] = 1.0
        # 正面步兵拥有高纪律（在 C1 战役中执行死战牵制任务，掩护两翼骑兵包抄）
        morale[:n_inf] = rng.uniform(0.85, 1.0, size=n_inf).astype(np.float32)
        discipline[:n_inf] = 0.45

        # 左右两翼重骑兵: 每翼 25 列 x 50 排，沿最外侧边线 (x ∈ ±[98, 119]) 高速迂回绕出 ±40° 射界盲区
        xs_cl = np.linspace(-118.5, -98.0, 25, dtype=np.float32)
        ys_c = np.linspace(420.0, 518.0, 50, dtype=np.float32)
        gx_cl, gy_cl = np.meshgrid(xs_cl, ys_c)
        s1, e1 = n_inf, n_inf + n_cav_wing
        x[s1:e1] = gx_cl.ravel() + rng.uniform(-0.30, 0.30, size=n_cav_wing).astype(np.float32)
        y[s1:e1] = gy_cl.ravel() + rng.uniform(-0.40, 0.40, size=n_cav_wing).astype(np.float32)
        unit_type[s1:e1] = UNIT_CAVALRY
        hp[s1:e1] = rng.uniform(1.8, 2.2, size=n_cav_wing).astype(np.float32)
        morale[s1:e1] = rng.uniform(0.86, 1.0, size=n_cav_wing).astype(np.float32)
        discipline[s1:e1] = 0.52  # 精锐重骑兵高纪律士气，仅在遭持续近距密集火网重创时溃散
        flank_side[s1:e1] = -1

        xs_cr = np.linspace(98.0, 118.5, 25, dtype=np.float32)
        gx_cr, gy_cr = np.meshgrid(xs_cr, ys_c)
        s2, e2 = e1, N_AGENTS
        x[s2:e2] = gx_cr.ravel() + rng.uniform(-0.30, 0.30, size=n_cav_wing).astype(np.float32)
        y[s2:e2] = gy_cr.ravel() + rng.uniform(-0.40, 0.40, size=n_cav_wing).astype(np.float32)
        unit_type[s2:e2] = UNIT_CAVALRY
        hp[s2:e2] = rng.uniform(1.8, 2.2, size=n_cav_wing).astype(np.float32)
        morale[s2:e2] = rng.uniform(0.86, 1.0, size=n_cav_wing).astype(np.float32)
        discipline[s2:e2] = 0.52
        flank_side[s2:e2] = 1

    elif cfg.night_smoke_arrows:
        # C2: 2,000 弓箭手 (位于 140~180m 处，即 y ∈ [160, 200]，处于 60m 夜雾直瞄盲区外)
        #   + 8,000 极度散兵线步兵 (5m 大间距波次推进，前沿起于 y = 420m)
        n_arch = 2000
        n_skirm = N_AGENTS - n_arch  # 8000

        # 弓箭手阵线: 100 列 x 20 排，y ∈ [162, 198] (距 y=20m 阵地 142~178m)
        xs_a = np.linspace(-112.0, 112.0, 100, dtype=np.float32)
        ys_a = np.linspace(162.0, 198.0, 20, dtype=np.float32)
        gx_a, gy_a = np.meshgrid(xs_a, ys_a)
        x[:n_arch] = gx_a.ravel() + rng.uniform(-0.8, 0.8, size=n_arch).astype(np.float32)
        y[:n_arch] = gy_a.ravel() + rng.uniform(-0.8, 0.8, size=n_arch).astype(np.float32)
        unit_type[:n_arch] = UNIT_ARCHER
        hp[:n_arch] = 1.0
        morale[:n_arch] = rng.uniform(0.85, 1.0, size=n_arch).astype(np.float32)
        discipline[:n_arch] = 0.60
        archer_stop_y[:n_arch] = y[:n_arch]

        # 8,000 散兵线: 按 48 人/横排 (5.0m 横向大间距) 分 167 波从 y = 420m 阶梯前出
        # 每波间隔 1.56s (= 5.0m / 3.2m/s)，保证进入战场后严格维持 5m x 5m 极度疏散密度
        per_wave = 48
        idx_s = np.arange(n_skirm, dtype=np.int32)
        wave_id = idx_s // per_wave
        col_id = idx_s % per_wave
        # 横向 5m 均匀散开 + 轻微交错
        x_s = -117.5 + col_id.astype(np.float32) * 5.0 + ((wave_id % 2) * 2.0 - 1.0)
        x_s += rng.uniform(-0.9, 0.9, size=n_skirm).astype(np.float32)
        x[n_arch:] = np.clip(x_s, -119.0, 119.0)
        # 初始队列停留在后方集结区 y ∈ [420, 518]，按 wave_id 依次错开 1.56s 发起冲锋
        y_init_s = 420.0 + (wave_id.astype(np.float32) % 49) * 2.0
        y[n_arch:] = np.clip(
            y_init_s + rng.uniform(-0.4, 0.4, size=n_skirm).astype(np.float32),
            420.0,
            519.0,
        )
        # 第一波立即出发，后续波次维持 5m 纵向大间距依次推进（前 25 波直接出发覆盖 125m 纵深）
        # 为保证前波到达 y=20m 时已有充足散兵群，将 wave_id 对应的等待时间设为 wave_id * 1.45s，
        # 扣除其初始多出的 (y_init_s - 420)/3.2s，使所有波次过 y=420m 时严格间隔 ~5m
        desired_pass_t = wave_id.astype(np.float32) * 1.55
        travel_to_420 = (y[n_arch:] - 420.0) / 3.2
        release_t[n_arch:] = np.maximum(0.0, desired_pass_t - travel_to_420)
        unit_type[n_arch:] = UNIT_INFANTRY
        hp[n_arch:] = 1.0
        morale[n_arch:] = rng.uniform(0.85, 1.0, size=n_skirm).astype(np.float32)
        discipline[n_arch:] = 0.55  # 夜雾散兵突击队心理抗压更高

    else:
        # 标准开阔平地 10,000 步兵方阵 (200m 正面 x 50 排纵深，前沿 y = 420m)
        cols = 200
        rows = 50
        xs = np.linspace(-99.5, 99.5, cols, dtype=np.float32)
        ys = np.linspace(420.0, 518.0, rows, dtype=np.float32)
        gx, gy = np.meshgrid(xs, ys)
        x[:] = gx.ravel() + rng.uniform(-0.35, 0.35, size=N_AGENTS).astype(np.float32)
        y[:] = gy.ravel() + rng.uniform(-0.40, 0.40, size=N_AGENTS).astype(np.float32)
        unit_type[:] = UNIT_INFANTRY
        hp[:] = 1.0

    return x, y, unit_type, hp, morale, discipline, flank_side, release_t, archer_stop_y


def _init_mg_positions(cfg: ScenarioConfig) -> Tuple[np.ndarray, np.ndarray]:
    """返回 4 挺重机枪的部署坐标 (mx, my)"""
    if cfg.canyon_mode:
        # 30m 峡谷口 y = 15~30m 阶梯交叉火力部署
        mx = np.array([-11.5, -4.0, 4.0, 11.5], dtype=np.float32)
        my = np.array([16.0, 26.0, 26.0, 16.0], dtype=np.float32)
    else:
        # 开阔平地防线 y = 20m，横向间隔 45m
        mx = np.array([-67.5, -22.5, 22.5, 67.5], dtype=np.float32)
        my = np.array([20.0, 20.0, 20.0, 20.0], dtype=np.float32)
    return mx, my


def run_single_simulation(
    scenario_name: str,
    seed: int,
    record_hero: bool = False,
) -> Dict[str, Any]:
    """
    运行单场 10,000 人物理仿真。
    当 record_hero=True 时，同步按 10Hz 记录全量 int16 位置、状态与机枪遥测数组。
    """
    cfg = SCENARIOS[scenario_name]
    wp = cfg.weapon
    # 使用场景索引与种子混合构造确定性独立随机流
    sc_idx = SCENARIO_ORDER.index(scenario_name)
    rng = np.random.default_rng(seed * 100 + sc_idx * 7 + 13)

    # 初始化部队
    (
        x,
        y,
        unit_type,
        hp,
        morale,
        discipline,
        flank_side,
        release_t,
        archer_stop_y,
    ) = _init_formation(cfg, rng)
    state = np.full(N_AGENTS, STATE_CHARGE, dtype=np.uint8)
    suppress_timer = np.zeros(N_AGENTS, dtype=np.float32)

    is_inf = unit_type == UNIT_INFANTRY
    is_cav = unit_type == UNIT_CAVALRY
    is_arch = unit_type == UNIT_ARCHER
    has_cav = bool(np.any(is_cav))
    has_arch = bool(np.any(is_arch))

    # 初始化 4 挺机枪状态
    mx, my = _init_mg_positions(cfg)
    base_yaw = np.deg2rad(np.array(cfg.base_yaw_deg, dtype=np.float32))
    aim_yaw = base_yaw.copy()
    target_x = mx + 250.0 * np.sin(base_yaw)
    target_y = my + 250.0 * np.cos(base_yaw)
    target_dist = np.full(4, 250.0, dtype=np.float32)
    has_target = np.zeros(4, dtype=np.bool_)

    traverse_half_rad = math.radians(wp.traverse_half_deg)
    rps = wp.rpm / 60.0
    barrel_heat_cap = wp.barrel_mass_kg * wp.barrel_cp  # J/K
    water_heat_cap = wp.water_mass_kg * 4186.0 if wp.is_watercooled else 1.0
    water_latent_j = 2_260_000.0  # J/kg

    # 3 根枪管循环（1 根在用 + 2 根备用自然冷却，符合真实重机枪班配置）
    barrel_temps = np.full((4, 3), 20.0, dtype=np.float32)
    active_barrel = np.zeros(4, dtype=np.int32)
    water_temp = np.full(4, 20.0, dtype=np.float32)
    water_mass = np.full(4, wp.water_mass_kg, dtype=np.float32)

    belt_ammo = np.full(4, wp.belt_size, dtype=np.int32)
    round_accum = np.zeros(4, dtype=np.float32)
    downtime = np.zeros(4, dtype=np.float32)
    downtime_reason = np.full(4, MG_READY, dtype=np.uint8)
    pending_yaw = base_yaw.copy()
    crew_hp = np.ones(4, dtype=np.float32)  # C2 箭雨消耗机枪组生命值
    crew_suppressed = np.zeros(4, dtype=np.float32)

    # 交错轮射初始相位控制（对称编组：内侧 1,2 先开火，外侧 0,3 延迟错峰实现 2+2 零静默窗轮射）
    stagger_hold = np.zeros(4, dtype=np.float32)
    if cfg.staggered and not cfg.night_smoke_arrows:
        if wp.is_watercooled:
            stagger_hold[0] = 15.0
            stagger_hold[3] = 15.0
        else:
            stagger_hold[0] = 16.5
            stagger_hold[3] = 16.5

    # 记录每名骑兵的初始侧翼冲锋泳道（防止千骑挤向单线造成人工拥堵）
    cav_lane_x = x.copy()

    # 机枪累计统计
    mg_total_rounds = np.zeros(4, dtype=np.int32)
    mg_barrel_swaps = np.zeros(4, dtype=np.int32)
    mg_relays = np.zeros(4, dtype=np.int32)
    mg_jams = np.zeros(4, dtype=np.int32)
    max_barrel_temp = 20.0
    max_water_temp = 20.0

    # 关键时间里程碑
    first_overheat_t = -1.0
    first_barrel_swap_t = -1.0
    first_blackout_t = -1.0
    first_water_boil_t = -1.0
    first_rout_t = -1.0
    first_relay_t = -1.0
    first_fog_fire_t = -1.0
    first_mg_disabled_t = -1.0
    peak_simultaneous_blackout_s = 0.0
    cur_blackout_s = 0.0
    ever_fired = False

    # 空间网格状态
    fallen_grid = np.zeros(N_CELLS, dtype=np.int32)
    # 5 秒滚动伤亡环形缓冲（每 0.25s = 5 步切换 1 槽，共 20 槽）
    RING_SLOTS = 20
    cas_ring = np.zeros((RING_SLOTS, NY, NX), dtype=np.int16)
    cas_5s_grid = np.zeros((NY, NX), dtype=np.int32)
    ring_idx = 0

    # 网格中心物理坐标预计算（加速目标检索）
    cell_cx = (X_MIN + (np.arange(NX, dtype=np.float32) + 0.5) * CELL_SIZE)
    cell_cy = (Y_MIN + (np.arange(NY, dtype=np.float32) + 0.5) * CELL_SIZE)
    grid_cx_2d, grid_cy_2d = np.meshgrid(cell_cx, cell_cy)
    grid_cx_flat = grid_cx_2d.ravel()
    grid_cy_flat = grid_cy_2d.ravel()

    # 按场景配置仿真时长上限（无士气死战场景放宽至 420.0s 以打到真实物理结局）
    t_max_sc = cfg.t_max_s
    n_steps_sc = int(round(t_max_sc / DT))

    # 若需录制 Hero Cache，预先分配 10Hz 缓冲（结束后若超过 180s 自动降采样至 5Hz 控体积）
    max_frames = (n_steps_sc // RECORD_STRIDE) + 1
    if record_hero:
        rec_times = np.zeros(max_frames, dtype=np.float32)
        rec_pos_cm = np.zeros((max_frames, N_AGENTS, 2), dtype=np.int16)
        rec_state = np.zeros((max_frames, N_AGENTS), dtype=np.uint8)
        rec_mg_yaw = np.zeros((max_frames, 4), dtype=np.float32)
        rec_mg_firing = np.zeros((max_frames, 4), dtype=np.uint8)
        rec_mg_btemp = np.zeros((max_frames, 4), dtype=np.float32)
        rec_mg_wtemp = np.zeros((max_frames, 4), dtype=np.float32)
        rec_mg_belt = np.zeros((max_frames, 4), dtype=np.int16)
        rec_mg_down = np.zeros((max_frames, 4), dtype=np.float32)
        rec_mg_reason = np.zeros((max_frames, 4), dtype=np.uint8)
        rec_mg_rounds = np.zeros((max_frames, 4), dtype=np.int32)
        rec_alive = np.zeros(max_frames, dtype=np.int32)
        rec_down = np.zeros(max_frames, dtype=np.int32)
        rec_flee_ratio = np.zeros(max_frames, dtype=np.float32)
        rec_min_dist = np.zeros(max_frames, dtype=np.float32)
        rec_ammo_kg = np.zeros(max_frames, dtype=np.float32)
        frame_ptr = 0

    outcome = OUTCOME_STALEMATE
    end_time = t_max_sc
    min_enemy_dist_overall = 400.0
    mg_firing_flag = np.zeros(4, dtype=np.uint8)

    # 缓存网格密度
    live_grid_1d = np.zeros(N_CELLS, dtype=np.int32)
    flee_grid_1d = np.zeros(N_CELLS, dtype=np.int32)
    cav_grid_1d = np.zeros(N_CELLS, dtype=np.int32)

    # ==================== 主时间步循环 (dt = 0.05s) ====================
    for step in range(n_steps_sc + 1):
        t = step * DT

        # 1. 5m x 5m 空间网格哈希统计（纯 NumPy bincount）
        gx = np.clip(((x - X_MIN) * INV_CELL).astype(np.int32), 0, NX - 1)
        gy = np.clip(((y - Y_MIN) * INV_CELL).astype(np.int32), 0, NY - 1)
        cell_id = gy * NX + gx

        alive_mask = state != STATE_DOWN
        flee_mask = state == STATE_FLEE
        threat_mask = (state == STATE_CHARGE) | (state == STATE_SUPPRESSED)
        # C2 中处于静止曲射的弓箭手不算近战突进威胁，但算存活敌军
        advancing_threat = threat_mask & (~is_arch) if has_arch else threat_mask

        live_count = int(np.count_nonzero(alive_mask))
        down_count = N_AGENTS - live_count
        flee_count = int(np.count_nonzero(flee_mask))
        flee_ratio = (flee_count / live_count) if live_count > 0 else 0.0

        # 计算最近非溃逃敌人距防线最小距离
        if np.any(advancing_threat):
            # 距最近运行机枪的欧氏距离
            ax = x[advancing_threat]
            ay = y[advancing_threat]
            active_mg_idx = np.flatnonzero(downtime_reason != MG_DISABLED)
            if active_mg_idx.size > 0:
                dx_m = ax[:, None] - mx[None, active_mg_idx]
                dy_m = ay[:, None] - my[None, active_mg_idx]
                d2_min = np.min(dx_m * dx_m + dy_m * dy_m, axis=1)
                cur_min_dist = float(math.sqrt(float(np.min(d2_min))))
                breach_count = int(np.count_nonzero(d2_min < 64.0))  # 8.0m^2 = 64.0
            else:
                cur_min_dist = float(np.min(np.maximum(0.0, ay - 20.0)))
                breach_count = 999
        else:
            cur_min_dist = 400.0
            breach_count = 0

        if cur_min_dist < min_enemy_dist_overall:
            min_enemy_dist_overall = cur_min_dist

        # 记录 10Hz Hero Cache 帧
        if record_hero and (step % RECORD_STRIDE == 0):
            rec_times[frame_ptr] = t
            rec_pos_cm[frame_ptr, :, 0] = np.rint(x * 100.0 - POS_CM_OFFSET_X).astype(np.int16)
            rec_pos_cm[frame_ptr, :, 1] = np.rint(y * 100.0 - POS_CM_OFFSET_Y).astype(np.int16)
            rec_state[frame_ptr] = state
            rec_mg_yaw[frame_ptr] = np.rad2deg(aim_yaw)
            rec_mg_firing[frame_ptr] = mg_firing_flag
            for g in range(4):
                rec_mg_btemp[frame_ptr, g] = barrel_temps[g, active_barrel[g]]
            rec_mg_wtemp[frame_ptr] = water_temp
            rec_mg_belt[frame_ptr] = belt_ammo.astype(np.int16)
            rec_mg_down[frame_ptr] = downtime
            rec_mg_reason[frame_ptr] = downtime_reason
            rec_mg_rounds[frame_ptr] = mg_total_rounds
            rec_alive[frame_ptr] = live_count
            rec_down[frame_ptr] = down_count
            rec_flee_ratio[frame_ptr] = flee_ratio
            rec_min_dist[frame_ptr] = cur_min_dist
            rec_ammo_kg[frame_ptr] = float(np.sum(mg_total_rounds)) * ROUND_WEIGHT_KG
            frame_ptr += 1

        # 2. 终局判据检查（严格防打假：绝不允许超时伪装成 ARMY_ANNIHILATED）
        all_mg_disabled = bool(np.all(downtime_reason == MG_DISABLED))
        if breach_count > 40 or all_mg_disabled:
            outcome = OUTCOME_BREACHED
            end_time = t
            break
        if cfg.morale_enabled and live_count > 0 and flee_ratio > 0.70 and cur_min_dist > 30.0:
            outcome = OUTCOME_ROUTED
            end_time = t
            break
        if down_count >= int(0.95 * N_AGENTS):
            outcome = OUTCOME_ANNIHILATED
            end_time = t
            break
        if step == n_steps_sc:
            outcome = OUTCOME_STALEMATE
            end_time = t_max_sc
            break

        # 3. 统计网格密度（存活、溃逃、骑兵）
        live_grid_1d = np.bincount(cell_id[alive_mask], minlength=N_CELLS)
        flee_grid_1d = np.bincount(cell_id[flee_mask], minlength=N_CELLS)
        threat_grid_1d = np.bincount(cell_id[threat_mask], minlength=N_CELLS)
        if has_cav:
            cav_threat = threat_mask & is_cav
            cav_grid_1d = np.bincount(cell_id[cav_threat], minlength=N_CELLS)

        # 每 5 步 (0.25s) 推进伤亡环形缓冲
        if step % 5 == 0:
            ring_idx = (ring_idx + 1) % RING_SLOTS
            cas_5s_grid -= cas_ring[ring_idx]
            cas_ring[ring_idx].fill(0)

        # 4. C2 弓箭手曲射压制暴露机枪组（处于 60m 夜雾盲区外，140~180m 抛物线箭雨）
        if cfg.night_smoke_arrows:
            active_archers = int(np.count_nonzero(alive_mask & is_arch & (~flee_mask)))
            if active_archers > 0 and t >= 15.0:
                arch_scale = active_archers / 2000.0
                for g in range(4):
                    if downtime_reason[g] == MG_DISABLED:
                        continue
                    # 黑暗未开火时区域抛射，开火暴露枪口焰后遭集中曲射打击
                    is_flashing = mg_firing_flag[g] == 1
                    dmg_rate = (0.032 if is_flashing else 0.0085) * arch_scale
                    crew_hp[g] -= float(rng.exponential(dmg_rate * DT))
                    if is_flashing or rng.random() < 0.35 * arch_scale:
                        crew_suppressed[g] = min(1.0, crew_suppressed[g] + (0.35 if is_flashing else 0.12) * DT * 5.0)
                    else:
                        crew_suppressed[g] = max(0.0, crew_suppressed[g] - 0.12 * DT)
                    if crew_hp[g] <= 0.0:
                        crew_hp[g] = 0.0
                        downtime_reason[g] = MG_DISABLED
                        downtime[g] = 999.0
                        if first_mg_disabled_t < 0.0:
                            first_mg_disabled_t = t

        # 5. 机枪热力学散热、停火倒计时与目标检索
        # 所有 12 根枪管（含备用枪管）均按自然对流 + 辐射散热
        dT_amb = barrel_temps - 20.0
        if wp.is_watercooled:
            # 水冷机枪：枪管热量快速传导至 4.0L 水套
            for g in range(4):
                ab = active_barrel[g]
                T_b = barrel_temps[g, ab]
                T_w = water_temp[g]
                # 枪管-水套热交换
                q_bw = 380.0 * (T_b - T_w) * DT  # J
                barrel_temps[g, ab] -= q_bw / barrel_heat_cap
                if water_temp[g] < 100.0:
                    water_temp[g] += q_bw / water_heat_cap
                    if water_temp[g] >= 100.0:
                        excess = (water_temp[g] - 100.0) * water_heat_cap
                        water_temp[g] = 100.0
                        water_mass[g] = max(0.0, water_mass[g] - excess / water_latent_j)
                        if first_water_boil_t < 0.0:
                            first_water_boil_t = t
                else:
                    # 100°C 沸腾冒蒸汽：潜热吸收全部过剩热量
                    water_mass[g] = max(0.0, water_mass[g] - max(0.0, q_bw) / water_latent_j)
                # 水套对外微弱散热
                if water_temp[g] > 20.0:
                    water_temp[g] = max(20.0, water_temp[g] - 0.0012 * (water_temp[g] - 20.0) * DT)
                if water_temp[g] > max_water_temp:
                    max_water_temp = float(water_temp[g])
        else:
            # 气冷钢质枪管自然对流 + 辐射冷却
            T_k = barrel_temps + 273.15
            rad_cool = 5.2e-11 * (T_k ** 4 - 293.15 ** 4)  # K/s (500°C 时约 18 K/s? 调整为真实 ~2.2 K/s)
            # 精确校准: 5.67e-8 * 0.82 * 0.11m^2 / 1288 = 3.97e-12; 在 773K 时 3.97e-12 * 3.5e11 = 1.39 K/s
            rad_cool = 4.2e-12 * (T_k ** 4 - 293.15 ** 4)
            conv_cool = 0.011 * dT_amb
            barrel_temps -= (conv_cool + rad_cool) * DT
            np.maximum(barrel_temps, 20.0, out=barrel_temps)

        # 推进停火计时器与交错等待
        for g in range(4):
            if downtime_reason[g] == MG_DISABLED:
                continue
            if stagger_hold[g] > 0.0:
                stagger_hold[g] = max(0.0, stagger_hold[g] - DT)
                # 若任意敌人逼近 130m 内，或内侧队友进入换管/换链，外侧立刻打破错峰接棒火力
                if cur_min_dist < 130.0:
                    stagger_hold[g] = 0.0
                else:
                    partner = 1 if g == 0 else (2 if g == 3 else (0 if g == 1 else 3))
                    if downtime[partner] > 0.0:
                        stagger_hold[g] = 0.0

            if downtime[g] > 0.0:
                downtime[g] -= DT
                if downtime[g] <= 0.0:
                    downtime[g] = 0.0
                    reason = downtime_reason[g]
                    if reason == MG_RELOAD:
                        belt_ammo[g] = wp.belt_size
                    elif reason == MG_BARREL_SWAP:
                        # 换上最冷的备用枪管；若合并换链则补满弹链
                        other_b = [b for b in range(3) if b != active_barrel[g]]
                        coolest = other_b[0] if barrel_temps[g, other_b[0]] <= barrel_temps[g, other_b[1]] else other_b[1]
                        active_barrel[g] = coolest
                        if belt_ammo[g] <= 45:
                            belt_ammo[g] = wp.belt_size
                    elif reason == MG_RELAY:
                        base_yaw[g] = pending_yaw[g]
                        aim_yaw[g] = pending_yaw[g]
                    downtime_reason[g] = MG_READY

        # 每 5 步 (0.25s) 为 4 挺机枪更新目标单元格（纯网格向量化扫描，极速）
        if step % 5 == 0:
            occ_cells = np.flatnonzero(threat_grid_1d > 0)
            if occ_cells.size > 0:
                occ_x = grid_cx_flat[occ_cells]
                occ_y = grid_cy_flat[occ_cells]
                occ_cnt = threat_grid_1d[occ_cells].astype(np.float32)
                occ_cav = cav_grid_1d[occ_cells].astype(np.float32) if has_cav else None

                for g in range(4):
                    if downtime_reason[g] == MG_DISABLED:
                        has_target[g] = False
                        continue
                    dx_c = occ_x - mx[g]
                    dy_c = occ_y - my[g]
                    dist_c = np.sqrt(dx_c * dx_c + dy_c * dy_c)
                    in_vis = (dist_c <= cfg.vis_range_m) & (dy_c > -12.0)
                    if not np.any(in_vis):
                        has_target[g] = False
                        continue

                    sub_dx = dx_c[in_vis]
                    sub_dy = dy_c[in_vis]
                    sub_dist = dist_c[in_vis]
                    sub_cnt = occ_cnt[in_vis]
                    sub_x = occ_x[in_vis]
                    sub_y = occ_y[in_vis]
                    sub_yaw = np.arctan2(sub_dx, np.maximum(sub_dy, 1.0))

                    # 威胁评分：按预计触阵时间 (TTA) + 密度 + 射界亲和度
                    if has_cav:
                        sub_cav = occ_cav[in_vis]
                        eff_spd = np.where(sub_cav > 0, 11.0, 3.3)
                    else:
                        eff_spd = np.where(sub_y < 120.0, 4.5, 3.2)

                    tta = sub_dist / eff_spd
                    in_arc = np.abs(sub_yaw - base_yaw[g]) <= traverse_half_rad
                    has_in_arc = bool(np.any(in_arc))
                    # 若当前射界内仍有密集目标，绝不无谓拆架转向；仅当射界外出现高速侧翼骑兵(TTA<17s)或射界内无目标时才转架
                    if has_cav:
                        urgent_flank = (~in_arc) & (sub_cav > 0) & (sub_y < 195.0)
                        arc_weight = np.where(in_arc, 1.0, np.where(urgent_flank, 5.0, 0.02))
                    else:
                        arc_weight = np.where(in_arc, 1.0, 0.02 if has_in_arc else 1.0)
                    # 扇区归属 + 交错横扫：在交错模式下按时间正弦扫射扇面，均匀封锁整条正面防线
                    if cfg.staggered and not cfg.canyon_mode and not cfg.night_smoke_arrows:
                        sweep_phase = math.sin(1.05 * t + g * 1.57)
                        pref_x = mx[g] + 130.0 * math.sin(float(base_yaw[g]) + 0.38 * sweep_phase)
                    else:
                        pref_x = mx[g] + 120.0 * math.sin(float(base_yaw[g]))
                    sector_w = 1.0 / (1.0 + np.abs(sub_x - pref_x) / 85.0)
                    if has_cav:
                        # 骑兵远距 (>195m) 时先受正面 7500 步兵牵制；突进至 y < 195m 侧翼危险区后，同侧外枪与内枪紧急转火拦截
                        if g == 0:
                            cav_side_boost = np.where(sub_cav > 0, np.where((sub_x < -85.0) & (sub_y < 195.0), 18.0, 0.15), 1.0)
                        elif g == 3:
                            cav_side_boost = np.where(sub_cav > 0, np.where((sub_x > 85.0) & (sub_y < 195.0), 18.0, 0.15), 1.0)
                        elif g == 1:
                            cav_side_boost = np.where(sub_cav > 0, np.where((sub_x < -85.0) & (sub_y < 185.0), 14.0, 0.15), 1.0)
                        else:
                            cav_side_boost = np.where(sub_cav > 0, np.where((sub_x > 85.0) & (sub_y < 185.0), 14.0, 0.15), 1.0)
                    else:
                        cav_side_boost = 1.0

                    score = (
                        (1.0 / (tta + 3.0))
                        * (0.55 + 0.45 * np.minimum(sub_cnt / 8.0, 1.8))
                        * arc_weight
                        * sector_w
                        * cav_side_boost
                    )
                    best_i = int(np.argmax(score))
                    chosen_yaw = float(sub_yaw[best_i])
                    target_x[g] = float(sub_x[best_i])
                    target_y[g] = float(sub_y[best_i])
                    target_dist[g] = float(sub_dist[best_i])
                    has_target[g] = True

                    # 检查是否超出三脚架常规射界 -> 触发大角度重架/转架停火
                    if downtime_reason[g] == MG_READY and abs(chosen_yaw - float(base_yaw[g])) > traverse_half_rad:
                        downtime_reason[g] = MG_RELAY
                        downtime[g] = wp.relay_time
                        pending_yaw[g] = chosen_yaw
                        mg_relays[g] += 1
                        if first_relay_t < 0.0:
                            first_relay_t = t
            else:
                has_target[:] = False

        # 6. 4 挺重机枪开火结算、弹道杀伤区与枪管升温
        mg_firing_flag[:] = 0
        for g in range(4):
            if (
                downtime_reason[g] != MG_READY
                or stagger_hold[g] > 0.0
                or not has_target[g]
            ):
                continue

            # 平滑转向目标角
            des_yaw = math.atan2(float(target_x[g] - mx[g]), max(float(target_y[g] - my[g]), 1.0))
            yaw_diff = des_yaw - float(aim_yaw[g])
            max_slew = math.radians(40.0) * DT
            if abs(yaw_diff) <= max_slew:
                aim_yaw[g] = des_yaw
            else:
                aim_yaw[g] += math.copysign(max_slew, yaw_diff)

            # 受 C2 箭雨压制时射速下降
            eff_rps = rps * (1.0 - 0.45 * float(crew_suppressed[g]))
            round_accum[g] += eff_rps * DT
            shots = int(math.floor(round_accum[g]))
            if shots <= 0:
                continue
            round_accum[g] -= shots
            shots = min(shots, int(belt_ammo[g]))
            if shots <= 0:
                continue

            mg_firing_flag[g] = 1
            ever_fired = True
            if cfg.night_smoke_arrows and first_fog_fire_t < 0.0:
                first_fog_fire_t = t

            # 扣弹与枪管升温
            belt_ammo[g] -= shots
            mg_total_rounds[g] += shots
            ab = active_barrel[g]
            barrel_temps[g, ab] += (shots * wp.heat_per_round_j) / barrel_heat_cap
            cur_btemp = float(barrel_temps[g, ab])
            if cur_btemp > max_barrel_temp:
                max_barrel_temp = cur_btemp

            # 过热散布与卡壳物理（仅气冷枪管逼近/超过 500°C 时触发）
            heat_disp_factor = 1.0
            if not wp.is_watercooled and cur_btemp >= 450.0:
                heat_disp_factor = max(0.58, 1.0 - 0.0055 * (cur_btemp - 450.0))
                # 同步过热模式 A1 未主动控温，475°C+ 卡壳率骤升
                jam_prob = 0.009 if (not cfg.staggered and cur_btemp >= 475.0) else 0.0025
                if rng.random() < jam_prob * shots:
                    downtime_reason[g] = MG_JAM
                    downtime[g] = 3.5
                    mg_jams[g] += 1

            # 弹道杀伤区 (Beaten Zone) 结算
            tx = float(target_x[g])
            ty = float(target_y[g])
            dist_g = max(5.0, float(target_dist[g]))
            sin_t = math.sin(float(aim_yaw[g]))
            cos_t = math.cos(float(aim_yaw[g]))

            # 沿掠地弹道杀伤廊道 (0~35m 纵深) 采样局部网格密度 ρ（反映平射弹丸贯穿纵深多排步兵）
            rho_samples = []
            for step_c in (0.0, 10.0, 20.0, 30.0):
                px = tx + sin_t * step_c
                py = ty + cos_t * step_c
                cgx = min(NX - 1, max(0, int((px - X_MIN) * INV_CELL)))
                cgy = min(NY - 1, max(0, int((py - Y_MIN) * INV_CELL)))
                rho_samples.append(float(live_grid_1d[cgy * NX + cgx]))
            # 取前缘均值与纵深峰值的加权（前排倒下后，低伸弹道直接穿透打入后排密集区）
            rho_local = 0.45 * (sum(rho_samples) / 4.0) + 0.55 * max(rho_samples)

            # 连续杀伤密度律: E_hit(ρ) = E_max * (1 - exp(-alpha * ρ))
            # 密集步兵 ρ≈12.5 -> ~1.25~1.48 人/发；5m 极度散兵 ρ≈1.0 -> ~0.18 人/发
            e_max = 1.50 if (cfg.canyon_mode or cfg.oblique_bonus > 1.05) else 1.40
            alpha_rho = 0.16
            e_base = e_max * (1.0 - math.exp(-alpha_rho * rho_local))
            f_range = 1.0 / (1.0 + 0.25 * (dist_g / 450.0) ** 2)
            f_vis = 0.82 if cfg.night_smoke_arrows else 1.0
            # A1 过热散布放大与交错斜射加成
            expected_hits = e_base * f_range * heat_disp_factor * f_vis * cfg.oblique_bonus * shots

            # 在目标包围盒内筛选候选单位（纯向量化，覆盖斜射掠地弹道与音爆压制廊道）
            is_crossfire = cfg.oblique_bonus > 1.05 and not cfg.night_smoke_arrows
            sup_half_w = 26.0 if is_crossfire else 9.0
            sup_back_d = 75.0 if is_crossfire else 28.0
            box_hw = sup_half_w + 10.0
            cand_mask = (
                alive_mask
                & (x >= tx - box_hw)
                & (x <= tx + box_hw)
                & (y >= ty - 22.0)
                & (y <= ty + sup_back_d + 10.0)
            )
            cand_idx = np.flatnonzero(cand_mask)
            if cand_idx.size > 0:
                rx = x[cand_idx] - mx[g]
                ry = y[cand_idx] - my[g]
                # 垂直射线偏离距离与沿射线深度
                d_perp = np.abs(rx * cos_t - ry * sin_t)
                d_long = rx * sin_t + ry * cos_t

                # 压制与超音速弹道音爆覆盖区（交错斜射火网形成连续宽幅压制幕）
                sup_sub = (d_perp <= sup_half_w) & (d_long >= dist_g - 20.0) & (d_long <= dist_g + sup_back_d)
                if np.any(sup_sub):
                    sup_ids = cand_idx[sup_sub]
                    sup_dur = 3.2 if is_crossfire else 1.5
                    suppress_timer[sup_ids] = np.maximum(suppress_timer[sup_ids], sup_dur)
                    # 仅非溃逃单位切为 SUPPRESSED
                    nf = state[sup_ids] != STATE_FLEE
                    state[sup_ids[nf]] = STATE_SUPPRESSED

                # 核心杀伤区 (宽 ±3.5m，斜射掠地纵深 55m，过热时散布扩大且命中率衰减)
                bz_half_w = 3.5 / heat_disp_factor
                bz_depth = 55.0 if is_crossfire else 28.0
                hit_sub = (d_perp <= bz_half_w) & (d_long >= dist_g - 14.0) & (d_long <= dist_g + bz_depth)
                hit_pool = cand_idx[hit_sub]
                if hit_pool.size > 0 and expected_hits > 0.0:
                    # 若命中池含骑兵，考虑战马受弹截面积更大 (+45%)
                    if has_cav and np.any(is_cav[hit_pool]):
                        expected_hits *= 1.45
                    k_hits = int(rng.poisson(expected_hits))
                    k_hits = min(k_hits, 3 * shots, int(hit_pool.size))
                    if k_hits > 0:
                        chosen = rng.choice(hit_pool, size=k_hits, replace=False)
                        hp[chosen] -= 1.0
                        newly_down = chosen[hp[chosen] <= 0.0]
                        if newly_down.size > 0:
                            state[newly_down] = STATE_DOWN
                            alive_mask[newly_down] = False
                            # 更新永久倒地阻碍网格 & 5秒滚动伤亡网格
                            nd_cells = cell_id[newly_down]
                            np.add.at(fallen_grid, nd_cells, 1)
                            nd_gy = nd_cells // NX
                            nd_gx = nd_cells % NX
                            np.add.at(cas_ring[ring_idx], (nd_gy, nd_gx), 1)
                            np.add.at(cas_5s_grid, (nd_gy, nd_gx), 1)

            # 检查过热红线与弹链耗尽（仅当未处于卡壳时）
            if downtime_reason[g] == MG_READY:
                hit_overheat = (not wp.is_watercooled) and (cur_btemp >= wp.overheat_temp_c)
                if hit_overheat and first_overheat_t < 0.0:
                    first_overheat_t = t
                # 交错模式在 490°C 主动预防性换管，同步模式撞破 500°C 红线强制换管
                swap_trigger = (not wp.is_watercooled) and (
                    cur_btemp >= (492.0 if cfg.staggered else wp.overheat_temp_c)
                )
                belt_empty = belt_ammo[g] <= 0
                if swap_trigger:
                    downtime_reason[g] = MG_BARREL_SWAP
                    # 若同时接近打空弹链（余弹 <= 45 发），合并换管+换链耗时 14.0s
                    downtime[g] = wp.combined_swap_time if belt_ammo[g] <= 45 else wp.barrel_swap_time
                    mg_barrel_swaps[g] += 1
                    if first_barrel_swap_t < 0.0:
                        first_barrel_swap_t = t
                elif belt_empty:
                    downtime_reason[g] = MG_RELOAD
                    downtime[g] = wp.reload_time

        # 统计集体静默窗（4 挺机枪全部处于停火/换管/换链/卡壳状态，且交战已开始）
        if ever_fired and np.all(downtime > 0.0) and not all_mg_disabled:
            if first_blackout_t < 0.0:
                first_blackout_t = t
            cur_blackout_s += DT
            if cur_blackout_s > peak_simultaneous_blackout_s:
                peak_simultaneous_blackout_s = cur_blackout_s
        else:
            cur_blackout_s = 0.0

        # 7. 压制计时衰减
        sup_active = suppress_timer > 0.0
        if np.any(sup_active):
            suppress_timer[sup_active] -= DT
            recovered = sup_active & (suppress_timer <= 0.0) & (state == STATE_SUPPRESSED)
            suppress_timer[suppress_timer < 0.0] = 0.0
            state[recovered] = STATE_CHARGE

        # 8. 人类士气传染场更新（每 2 步更新一次加速并等效缩放 dt）
        if cfg.morale_enabled and (step % 2 == 0):
            dt_m = DT * 2.0
            live_2d = live_grid_1d.reshape(NY, NX)
            flee_2d = flee_grid_1d.reshape(NY, NX)

            cas_15m = _box_sum_2d(cas_5s_grid, 3).ravel()
            live_15m = _box_sum_2d(live_2d, 3).ravel()

            active_m_idx = np.flatnonzero((state == STATE_CHARGE) | (state == STATE_SUPPRESSED))
            if active_m_idx.size > 0:
                c_ids = cell_id[active_m_idx]
                c_cas = cas_15m[c_ids].astype(np.float32)
                c_live = live_15m[c_ids].astype(np.float32)

                if cfg.morale_profile == "b1_realistic":
                    # B1 防打假真实心理崩溃节奏：
                    # - 恐慌向后排传染收敛为 ±5m 真实溃兵逆流碰撞传递（杜绝 6.7s 跨越 100m 的超音速瞬移）
                    # - 压制音爆仅在中近距杀伤区 (<320m) 显著衰减士气，使 10,000 人真实推进至 150~260m 并承受 12%~28% 战损后崩溃
                    flee_contact = _box_sum_2d(flee_2d, 1).ravel()
                    live_contact = _box_sum_2d(live_2d, 1).ravel()
                    r_cas = c_cas / (c_live + c_cas + 8.0)
                    dm_cas = 0.21 * r_cas

                    is_sup_m = (state[active_m_idx] == STATE_SUPPRESSED).astype(np.float32)
                    prox = np.clip((300.0 - (y[active_m_idx] - 20.0)) / 220.0, 0.0, 1.0)
                    dm_sup = is_sup_m * (0.004 + 0.028 * prox)

                    r_flee = flee_contact[c_ids].astype(np.float32) / (live_contact[c_ids].astype(np.float32) + 6.0)
                    dm_flee = 0.16 * r_flee
                else:
                    # C1 / C2 严格锁定原始已验证物理参数与机制不变
                    flee_15m = _box_sum_2d(flee_2d, 3).ravel()
                    c_flee = flee_15m[c_ids].astype(np.float32)

                    r_cas = c_cas / (c_live + c_cas + 6.0)
                    dm_cas = 0.42 * r_cas

                    is_sup_m = (state[active_m_idx] == STATE_SUPPRESSED).astype(np.float32)
                    prox = np.clip(1.0 - (y[active_m_idx] - 20.0) / 380.0, 0.0, 1.0)
                    dm_sup = is_sup_m * (0.032 + 0.068 * prox)

                    r_flee = c_flee / (c_live + 6.0)
                    dm_flee = 0.18 * r_flee

                # 扣除士气
                morale[active_m_idx] -= (dm_cas + dm_sup + dm_flee) * discipline[active_m_idx] * dt_m
                np.maximum(morale[active_m_idx], 0.0, out=morale[active_m_idx])

                # M_i < 0.25 切换为溃逃 (FLEE)
                broken = active_m_idx[morale[active_m_idx] < 0.25]
                if broken.size > 0:
                    state[broken] = STATE_FLEE
                    if first_rout_t < 0.0:
                        first_rout_t = t

        # 9. 智能体向量化运动结算（冲锋 / 侧翼包抄 / 倒地阻碍 / 峡谷拥堵 / 溃逃逆流）
        # 计算所有存活单位所在网格的阻碍系数
        alive_ids = np.flatnonzero(alive_mask)
        if alive_ids.size > 0:
            a_cell = cell_id[alive_ids]
            n_fallen_local = fallen_grid[a_cell].astype(np.float32)
            n_live_local = live_grid_1d[a_cell].astype(np.float32)
            n_flee_local = flee_grid_1d[a_cell].astype(np.float32)

            # 倒地阻碍效应: 移速衰减 30%~55%
            drag_fallen = 0.55 * (1.0 - np.exp(-n_fallen_local / 6.0))
            f_obstacle = 1.0 - drag_fallen

            # 窄口拥堵“越急越慢”效应
            if cfg.canyon_mode:
                f_crowd = 1.0 / (1.0 + 0.045 * np.maximum(0.0, n_live_local - 16.0))
            else:
                f_crowd = 1.0 / (1.0 + 0.012 * np.maximum(0.0, n_live_local - 22.0))

            a_state = state[alive_ids]
            a_utype = unit_type[alive_ids]
            a_x = x[alive_ids]
            a_y = y[alive_ids]

            # 基础速度
            base_spd = np.where(
                a_utype == UNIT_CAVALRY,
                11.0,
                np.where(a_y <= 120.0, 4.5, 3.2),
            ).astype(np.float32)

            # 弓箭手就位后静止曲射
            if has_arch:
                arch_hold = (a_utype == UNIT_ARCHER) & (a_state != STATE_FLEE)
                base_spd = np.where(arch_hold, 0.0, base_spd)

            # C2 散兵波次错峰出击控制
            if cfg.night_smoke_arrows:
                waiting = t < release_t[alive_ids]
                base_spd = np.where(waiting, 0.0, base_spd)

            # 压制降速：步兵在交错火网持续压制下匍匐缓进 (0.36x，A1 静默窗恢复 1.0x 狂飙)；
            # 冲锋重骑兵不卧倒，高速冲锋期间仅略微受阻 (0.86x)，直至击倒或战马惊厥溃散
            sup_inf_factor = 0.36 if (cfg.oblique_bonus > 1.05) else 0.58
            sup_unit_factor = np.where(a_utype == UNIT_CAVALRY, 0.86, sup_inf_factor)
            f_sup = np.where(a_state == STATE_SUPPRESSED, sup_unit_factor, 1.0).astype(np.float32)

            # 逆流溃兵对冲锋队列的碰撞降速
            is_flee_a = a_state == STATE_FLEE
            f_counter = np.where(
                is_flee_a,
                1.0,
                1.0 / (1.0 + 0.14 * n_flee_local),
            ).astype(np.float32)

            # 溃逃速度（步兵 4.2 m/s，骑兵 11.5 m/s）
            spd = np.where(
                is_flee_a,
                np.where(a_utype == UNIT_CAVALRY, 11.5, 4.2) * (0.7 + 0.3 * f_obstacle),
                base_spd * f_obstacle * f_crowd * f_sup * f_counter,
            ).astype(np.float32)

            # 运动方向向量 (vx, vy)
            vx = np.zeros_like(a_x)
            vy = np.where(is_flee_a, 1.0, -1.0).astype(np.float32)

            # 近距突击汇聚：进入 y < 80m 的非溃逃单位自动扑向最近运行机枪
            close_charge = (~is_flee_a) & (a_y < 80.0) & (base_spd > 0.0)
            if np.any(close_charge):
                active_mg_idx = np.flatnonzero(downtime_reason != MG_DISABLED)
                if active_mg_idx.size > 0:
                    cx_sub = a_x[close_charge]
                    cy_sub = a_y[close_charge]
                    d2_all = (cx_sub[:, None] - mx[None, active_mg_idx]) ** 2 + (
                        cy_sub[:, None] - my[None, active_mg_idx]
                    ) ** 2
                    nearest_k = active_mg_idx[np.argmin(d2_all, axis=1)]
                    ddx = mx[nearest_k] - cx_sub
                    ddy = my[nearest_k] - cy_sub
                    dn = np.maximum(np.sqrt(ddx * ddx + ddy * ddy), 1e-3)
                    vx[close_charge] = ddx / dn
                    vy[close_charge] = ddy / dn

            # C1 两翼重骑兵绕出 ±40° 射界盲区闪击轨迹（保持 24m 宽纵队泳道全速 11 m/s 驰骋）
            if has_cav:
                cav_adv = (~is_flee_a) & (a_utype == UNIT_CAVALRY)
                if np.any(cav_adv):
                    a_flank = flank_side[alive_ids]
                    # 阶段 1 (y >= 72m): 沿各自外侧泳道 (x ∈ ±[94, 118]) 全速南下，不挤压拥堵
                    phase1 = cav_adv & (a_y >= 72.0)
                    if np.any(phase1):
                        tx_p1 = cav_lane_x[alive_ids[phase1]]
                        ddx = tx_p1 - a_x[phase1]
                        ddy = np.full_like(ddx, -40.0)
                        dn = np.sqrt(ddx * ddx + ddy * ddy)
                        vx[phase1] = ddx / dn
                        vy[phase1] = ddy / dn
                    # 阶段 2 (y < 72m): 急转内切猛扑两翼机枪阵地 (x = ±67.5, y = 20)
                    phase2 = cav_adv & (a_y < 72.0)
                    if np.any(phase2):
                        tx_p2 = a_flank[phase2].astype(np.float32) * 67.5
                        ddx = tx_p2 - a_x[phase2]
                        ddy = 20.0 - a_y[phase2]
                        dn = np.maximum(np.sqrt(ddx * ddx + ddy * ddy), 1e-3)
                        vx[phase2] = ddx / dn
                        vy[phase2] = ddy / dn

            # 更新坐标与边界约束
            new_x = a_x + vx * spd * DT
            new_y = a_y + vy * spd * DT

            if cfg.canyon_mode:
                new_x = np.clip(new_x, -14.8, 14.8)
            else:
                new_x = np.clip(new_x, X_MIN + 0.5, X_MAX - 0.5)
            new_y = np.clip(new_y, 8.0, Y_MAX - 0.5)

            x[alive_ids] = new_x
            y[alive_ids] = new_y

    # ==================== 终局完整性校验 ====================
    n_charge = int(np.count_nonzero(state == STATE_CHARGE))
    n_sup = int(np.count_nonzero(state == STATE_SUPPRESSED))
    n_flee = int(np.count_nonzero(state == STATE_FLEE))
    n_down = int(np.count_nonzero(state == STATE_DOWN))
    assert (
        n_charge + n_sup + n_flee + n_down == N_AGENTS
    ), f"总人数不守恒: {n_charge}+{n_sup}+{n_flee}+{n_down}"
    assert np.all(np.isfinite(x)) and np.all(np.isfinite(y)), "位置出现 NaN/Inf"
    assert np.all(np.isfinite(barrel_temps)) and np.all(np.isfinite(water_temp)), "温度出现 NaN/Inf"

    total_rounds = int(np.sum(mg_total_rounds))
    total_ammo_kg = total_rounds * ROUND_WEIGHT_KG
    defense_held = 1 if outcome in (OUTCOME_ROUTED, OUTCOME_ANNIHILATED) else 0

    result: Dict[str, Any] = {
        "scenario": scenario_name,
        "seed": seed,
        "outcome": outcome,
        "outcome_name": OUTCOME_NAMES[outcome],
        "defense_held": defense_held,
        "end_time": float(end_time),
        "casualties": n_down,
        "alive": N_AGENTS - n_down,
        "flee_count": n_flee,
        "flee_ratio": float(n_flee / max(1, N_AGENTS - n_down)),
        "total_rounds": total_rounds,
        "ammo_kg": float(total_ammo_kg),
        "barrel_swaps": int(np.sum(mg_barrel_swaps)),
        "relays": int(np.sum(mg_relays)),
        "jams": int(np.sum(mg_jams)),
        "mg_disabled_count": int(np.count_nonzero(downtime_reason == MG_DISABLED)),
        "max_barrel_temp": float(max_barrel_temp),
        "max_water_temp": float(max_water_temp),
        "min_enemy_dist": float(min_enemy_dist_overall),
        "first_overheat_t": float(first_overheat_t),
        "first_barrel_swap_t": float(first_barrel_swap_t),
        "first_blackout_t": float(first_blackout_t),
        "peak_blackout_s": float(peak_simultaneous_blackout_s),
        "first_water_boil_t": float(first_water_boil_t),
        "first_rout_t": float(first_rout_t),
        "first_relay_t": float(first_relay_t),
        "first_fog_fire_t": float(first_fog_fire_t),
        "first_mg_disabled_t": float(first_mg_disabled_t),
    }

    if record_hero:
        # 裁切至实际录制帧数；超过 180s 的长时局自动降采样至 5Hz 以控制 Hero Cache 单文件 <= 450 MB
        f_n = frame_ptr
        if f_n > 1801:
            idx_keep = np.arange(0, f_n, 2, dtype=np.int32)
            if idx_keep[-1] != f_n - 1:
                idx_keep = np.append(idx_keep, f_n - 1)
            dt_rec = np.float32(DT * RECORD_STRIDE * 2)
        else:
            idx_keep = np.arange(0, f_n, dtype=np.int32)
            dt_rec = np.float32(DT * RECORD_STRIDE)

        result["hero_arrays"] = {
            "dt_record": dt_rec,
            "times": rec_times[idx_keep],
            "pos_cm": rec_pos_cm[idx_keep],
            "state": rec_state[idx_keep],
            "unit_type": unit_type,
            "mg_pos": np.stack([mx, my], axis=1),
            "mg_yaw": rec_mg_yaw[idx_keep],
            "mg_firing": rec_mg_firing[idx_keep],
            "mg_barrel_temp": rec_mg_btemp[idx_keep],
            "mg_water_temp": rec_mg_wtemp[idx_keep],
            "mg_ammo_belt": rec_mg_belt[idx_keep],
            "mg_downtime": rec_mg_down[idx_keep],
            "mg_downtime_reason": rec_mg_reason[idx_keep],
            "mg_total_rounds": rec_mg_rounds[idx_keep],
            "alive": rec_alive[idx_keep],
            "down": rec_down[idx_keep],
            "flee_ratio": rec_flee_ratio[idx_keep],
            "min_dist": rec_min_dist[idx_keep],
            "ammo_kg": rec_ammo_kg[idx_keep],
        }

    return result


def _worker_run(args: Tuple[str, int]) -> Dict[str, Any]:
    """多进程工作函数"""
    sc_name, seed = args
    return run_single_simulation(sc_name, seed, record_hero=False)


def select_hero_seed(batch_results: Dict[str, List[Dict[str, Any]]]) -> int:
    """
    从 30 个随机种子 (8001~8030) 中自动锁定最具代表性的 Hero Seed：
    1) 优先全 8 组终局均贴合各场景 30 场众数 (Mode)
    2) 在此基础上最小化关键指标 (end_time, casualties, total_rounds, min_enemy_dist)
       与 30 场中位数的归一化偏差平方和。
    """
    n_seeds = len(SEEDS)
    modal_outcome: Dict[str, int] = {}
    medians: Dict[str, Dict[str, float]] = {}
    stds: Dict[str, Dict[str, float]] = {}
    metrics = ("end_time", "casualties", "total_rounds", "min_enemy_dist")

    for sc in SCENARIO_ORDER:
        rows = batch_results[sc]
        outs = [r["outcome"] for r in rows]
        modal_outcome[sc] = max(set(outs), key=outs.count)
        medians[sc] = {}
        stds[sc] = {}
        for m in metrics:
            arr = np.array([r[m] for r in rows], dtype=np.float64)
            medians[sc][m] = float(np.median(arr))
            stds[sc][m] = max(float(np.std(arr)), 1e-3)

    best_seed = SEEDS[0]
    best_score = float("inf")

    for idx, seed in enumerate(SEEDS):
        mode_mismatch = 0
        z_err = 0.0
        for sc in SCENARIO_ORDER:
            r = batch_results[sc][idx]
            if r["outcome"] != modal_outcome[sc]:
                mode_mismatch += 1
            for m in metrics:
                z = (r[m] - medians[sc][m]) / stds[sc][m]
                z_err += z * z
        # 众数不匹配施加重惩罚，确保 Hero Seed 在 8 组场景均代表主流物理结局
        score = mode_mismatch * 1000.0 + z_err
        if score < best_score:
            best_score = score
            best_seed = seed

    return best_seed


def run_assertions(summary: Dict[str, Dict[str, Any]], batch_results: Dict[str, List[Dict[str, Any]]]) -> List[Dict[str, Any]]:
    """执行 Phase 1.1 防打假强制物理自检断言"""
    checks: List[Dict[str, Any]] = []

    def add_check(name: str, passed: bool, detail: str) -> None:
        checks.append({"name": name, "passed": bool(passed), "detail": detail})

    # 1. 数值无 NaN/Inf、人数守恒、温度/弹药在物理合理边界内
    all_finite = True
    all_bounds = True
    stalemate_total = 0
    for sc in SCENARIO_ORDER:
        for r in batch_results[sc]:
            if r["outcome"] == OUTCOME_STALEMATE:
                stalemate_total += 1
            vals = [
                r["end_time"],
                r["casualties"],
                r["total_rounds"],
                r["ammo_kg"],
                r["max_barrel_temp"],
                r["max_water_temp"],
                r["min_enemy_dist"],
            ]
            if not all(math.isfinite(v) for v in vals):
                all_finite = False
            if not (0 <= r["casualties"] <= N_AGENTS and 0 <= r["total_rounds"] <= 60000):
                all_bounds = False
            if not (20.0 <= r["max_barrel_temp"] <= 750.0 and 20.0 <= r["max_water_temp"] <= 105.0):
                all_bounds = False

    add_check(
        "NUMERIC_SANITY_AND_CONSERVATION",
        all_finite and all_bounds,
        f"240 场全部有限值={all_finite}, 温度/弹药/人数守恒边界={all_bounds}",
    )

    # 2. 零 STALEMATE_TIMEOUT（全部 240 场均为真实决胜物理结局，杜绝裁判哨强行判赢）
    add_check(
        "ZERO_STALEMATE_TIMEOUT",
        stalemate_total == 0,
        f"240 场中 STALEMATE_TIMEOUT 场次={stalemate_total}",
    )

    # 3. A2 / A3 撑线时长与敌军战损显著高于 A1（消除同步过热 14s 静默窗带来的真实物理增益）
    t_a1, c_a1 = summary["A1_SYNC_OVERHEAT"]["end_time_mean"], summary["A1_SYNC_OVERHEAT"]["casualties_mean"]
    t_a2, c_a2 = summary["A2_STAGGER_CROSSFIRE"]["end_time_mean"], summary["A2_STAGGER_CROSSFIRE"]["casualties_mean"]
    t_a3, c_a3 = summary["A3_MAXIM_WATERCOOLED"]["end_time_mean"], summary["A3_MAXIM_WATERCOOLED"]["casualties_mean"]
    add_check(
        "A2_A3_OUTLAST_AND_OUTKILL_A1",
        (t_a2 - t_a1 >= 40.0) and (t_a3 - t_a1 >= 50.0) and (c_a2 - c_a1 >= 1000.0) and (c_a3 - c_a1 >= 1200.0),
        f"撑线时长 A1={t_a1:.1f}s vs A2={t_a2:.1f}s(+{t_a2-t_a1:.1f}s), A3={t_a3:.1f}s(+{t_a3-t_a1:.1f}s) | "
        f"战损 A1={c_a1:.0f} vs A2={c_a2:.0f}(+{c_a2-c_a1:.0f}), A3={c_a3:.0f}(+{c_a3-c_a1:.0f})",
    )

    # 4. B1 真实人类心理崩溃节奏：40~90s 击溃、1000~3200 战损、推进至 150~260m、耗弹远低于 B2 全歼
    rout_b1 = summary["B1_MORALE_OPEN"]["rout_rate"]
    t_b1 = summary["B1_MORALE_OPEN"]["end_time_mean"]
    cas_b1 = summary["B1_MORALE_OPEN"]["casualties_mean"]
    dist_b1 = summary["B1_MORALE_OPEN"]["min_enemy_dist_mean"]
    ammo_b1 = summary["B1_MORALE_OPEN"]["total_rounds_mean"]
    ammo_b2 = summary["B2_CANYON_30M"]["total_rounds_mean"]
    ammo_save_pct = (1.0 - ammo_b1 / max(ammo_b2, 1.0)) * 100.0
    add_check(
        "B1_REALISTIC_MORALE_ROUT",
        (rout_b1 >= 0.95)
        and (40.0 <= t_b1 <= 90.0)
        and (1000.0 <= cas_b1 <= 3200.0)
        and (150.0 <= dist_b1 <= 260.0)
        and (1200.0 <= ammo_b1 <= 2600.0)
        and (ammo_b1 <= 0.35 * ammo_b2),
        f"B1 击溃率={rout_b1*100:.1f}%, 耗时={t_b1:.1f}s, 战损={cas_b1:.0f} 人, 最近={dist_b1:.1f}m, "
        f"耗弹={ammo_b1:.0f} 发 (较 B2 {ammo_b2:.0f} 发节省 {ammo_save_pct:.1f}%)",
    )

    # 5. B2 30m 峡谷在 420s 内真正打至 >= 95% 战损全歼（ARMY_ANNIHILATED）
    ann_b2 = summary["B2_CANYON_30M"]["annihilated_rate"]
    cas_b2 = summary["B2_CANYON_30M"]["casualties_mean"]
    add_check(
        "B2_CANYON_TRUE_ANNIHILATION",
        (ann_b2 >= 0.95) and (cas_b2 >= 9500.0),
        f"B2 真实全歼率={ann_b2*100:.1f}%, 均值战损={cas_b2:.0f}/10000 ({cas_b2/100.0:.2f}%)",
    )

    # 6. C1_CAVALRY_MAXIM 失守率显著高于 C1_CAVALRY_AIRCOOLED（严格保持原有机制）
    b_c1_max = summary["C1_CAVALRY_MAXIM"]["breach_rate"]
    b_c1_air = summary["C1_CAVALRY_AIRCOOLED"]["breach_rate"]
    add_check(
        "C1_MAXIM_TRAVERSE_WEAKNESS_VS_AIRCOOLED",
        (b_c1_max - b_c1_air >= 0.40) and (b_c1_max >= 0.65),
        f"两翼骑兵失守率 Maxim={b_c1_max*100:.1f}% vs 气冷={b_c1_air*100:.1f}%",
    )

    # 7. C2_NIGHT_SMOKE_ARROWS 展现极高阵地突破率（严格保持原有机制）
    b_c2 = summary["C2_NIGHT_SMOKE_ARROWS"]["breach_rate"]
    add_check(
        "C2_NIGHT_SMOKE_ARROWS_HIGH_BREACH",
        b_c2 >= 0.85,
        f"夜雾散兵+箭雨突破率 C2={b_c2*100:.1f}%",
    )

    # 8. 水冷马克沁 A3 全程 0 次强制换管且水套沸腾
    swaps_a3 = summary["A3_MAXIM_WATERCOOLED"]["barrel_swaps_mean"]
    wtemp_a3 = summary["A3_MAXIM_WATERCOOLED"]["max_water_temp_mean"]
    add_check(
        "A3_MAXIM_ZERO_BARREL_SWAPS_AND_BOIL",
        (swaps_a3 == 0.0) and (wtemp_a3 >= 99.5),
        f"A3 马克沁换管={swaps_a3:.1f} 次, 水套峰值={wtemp_a3:.1f}°C",
    )

    return checks


def main() -> None:
    t0 = time.perf_counter()
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    print("=" * 78)
    print("EP08《4 挺重机枪 vs 10000 古代大军》Phase 1 物理仿真引擎启动")
    print(f"工程目录: {BASE_DIR}")
    print(f"推演规模: 8 组场景 x {len(SEEDS)} 种子 = {8 * len(SEEDS)} 场 (N={N_AGENTS}, dt={DT}s, T_max=180s/420s)")
    print("=" * 78)

    # 1. 并行执行 240 场批量仿真
    tasks = [(sc, s) for sc in SCENARIO_ORDER for s in SEEDS]
    max_workers = min(12, max(1, (os.cpu_count() or 4) - 2))
    print(f"[Step 1/4] 启动 {max_workers} 进程并行运行 240 场蒙特卡洛物理仿真...")

    raw_by_key: Dict[Tuple[str, int], Dict[str, Any]] = {}
    done_cnt = 0
    with ProcessPoolExecutor(max_workers=max_workers) as pool:
        futs = {pool.submit(_worker_run, task): task for task in tasks}
        for fut in as_completed(futs):
            res = fut.result()
            raw_by_key[(res["scenario"], res["seed"])] = res
            done_cnt += 1
            if done_cnt % 40 == 0 or done_cnt == len(tasks):
                elapsed = time.perf_counter() - t0
                print(f"  -> 进度: {done_cnt}/{len(tasks)} 场完成 ({elapsed:.1f}s)")

    # 整理按场景与种子有序的二维结构
    batch_results: Dict[str, List[Dict[str, Any]]] = {
        sc: [raw_by_key[(sc, s)] for s in SEEDS] for sc in SCENARIO_ORDER
    }

    # 2. 保存 240 场完整批量统计 ep08_mg_batch_stats.npz
    print("[Step 2/4] 汇总 240 场统计并保存 ep08_mg_batch_stats.npz ...")
    n_sc = len(SCENARIO_ORDER)
    n_sd = len(SEEDS)
    scalar_keys = [
        "outcome",
        "defense_held",
        "end_time",
        "casualties",
        "alive",
        "flee_count",
        "flee_ratio",
        "total_rounds",
        "ammo_kg",
        "barrel_swaps",
        "relays",
        "jams",
        "mg_disabled_count",
        "max_barrel_temp",
        "max_water_temp",
        "min_enemy_dist",
        "first_overheat_t",
        "first_barrel_swap_t",
        "first_blackout_t",
        "peak_blackout_s",
        "first_water_boil_t",
        "first_rout_t",
        "first_relay_t",
        "first_fog_fire_t",
        "first_mg_disabled_t",
    ]
    batch_npz_dict: Dict[str, Any] = {
        "model_ref": np.array(MODEL_REF),
        "scenarios": np.array(SCENARIO_ORDER),
        "seeds": np.array(SEEDS, dtype=np.int32),
    }
    for k in scalar_keys:
        dtype = np.int32 if k in (
            "outcome", "defense_held", "casualties", "alive", "flee_count",
            "total_rounds", "barrel_swaps", "relays", "jams", "mg_disabled_count"
        ) else np.float32
        mat = np.zeros((n_sc, n_sd), dtype=dtype)
        for i, sc in enumerate(SCENARIO_ORDER):
            for j in range(n_sd):
                mat[i, j] = batch_results[sc][j][k]
        batch_npz_dict[k] = mat

    batch_npz_path = OUT_DIR / "ep08_mg_batch_stats.npz"
    np.savez_compressed(batch_npz_path, **batch_npz_dict)

    # 构建 8 组均值汇总字典
    summary: Dict[str, Dict[str, Any]] = {}
    for sc in SCENARIO_ORDER:
        rows = batch_results[sc]
        outcomes = np.array([r["outcome"] for r in rows])
        summary[sc] = {
            "act": SCENARIOS[sc].act,
            "n_runs": len(rows),
            "defense_hold_rate": float(np.mean([r["defense_held"] for r in rows])),
            "breach_rate": float(np.mean(outcomes == OUTCOME_BREACHED)),
            "rout_rate": float(np.mean(outcomes == OUTCOME_ROUTED)),
            "annihilated_rate": float(np.mean(outcomes == OUTCOME_ANNIHILATED)),
            "stalemate_rate": float(np.mean(outcomes == OUTCOME_STALEMATE)),
            "end_time_mean": float(np.mean([r["end_time"] for r in rows])),
            "end_time_std": float(np.std([r["end_time"] for r in rows])),
            "casualties_mean": float(np.mean([r["casualties"] for r in rows])),
            "casualties_std": float(np.std([r["casualties"] for r in rows])),
            "flee_count_mean": float(np.mean([r["flee_count"] for r in rows])),
            "total_rounds_mean": float(np.mean([r["total_rounds"] for r in rows])),
            "ammo_kg_mean": float(np.mean([r["ammo_kg"] for r in rows])),
            "ammo_tons_mean": float(np.mean([r["ammo_kg"] for r in rows]) / 1000.0),
            "barrel_swaps_mean": float(np.mean([r["barrel_swaps"] for r in rows])),
            "relays_mean": float(np.mean([r["relays"] for r in rows])),
            "jams_mean": float(np.mean([r["jams"] for r in rows])),
            "mg_disabled_mean": float(np.mean([r["mg_disabled_count"] for r in rows])),
            "max_barrel_temp_mean": float(np.mean([r["max_barrel_temp"] for r in rows])),
            "max_water_temp_mean": float(np.mean([r["max_water_temp"] for r in rows])),
            "min_enemy_dist_mean": float(np.mean([r["min_enemy_dist"] for r in rows])),
            "peak_blackout_s_mean": float(np.mean([r["peak_blackout_s"] for r in rows])),
        }

    # 3. 锁定 Hero Seed 并导出 10Hz 轻量化轨迹缓存
    hero_seed = select_hero_seed(batch_results)
    print(f"[Step 3/4] 锁定代表性 Hero Seed = {hero_seed}，正在重放并导出 8 组 10Hz 轨迹缓存...")

    hero_npz_dict: Dict[str, Any] = {
        "model_ref": np.array(MODEL_REF),
        "hero_seed": np.int32(hero_seed),
        "scenarios": np.array(SCENARIO_ORDER),
        "dt_record": np.float32(DT * RECORD_STRIDE),
        "pos_cm_offset": np.array([POS_CM_OFFSET_X, POS_CM_OFFSET_Y], dtype=np.int32),
        "grid_bounds": np.array([X_MIN, X_MAX, Y_MIN, Y_MAX, CELL_SIZE], dtype=np.float32),
    }
    hero_milestones: Dict[str, Dict[str, Any]] = {}

    for sc in SCENARIO_ORDER:
        h_res = run_single_simulation(sc, hero_seed, record_hero=True)
        h_arr = h_res.pop("hero_arrays")
        dt_rec_val = float(h_arr["dt_record"])
        for k, v in h_arr.items():
            hero_npz_dict[f"{sc}__{k}"] = v
        hero_milestones[sc] = {
            **h_res,
            "n_frames_recorded": int(h_arr["times"].shape[0]),
            "record_hz": round(1.0 / dt_rec_val, 1),
        }

    hero_npz_path = OUT_DIR / "ep08_mg_hero_cache.npz"
    np.savez_compressed(hero_npz_path, **hero_npz_dict)

    # 4. 物理自检断言与 JSON 数据槽导出
    print("[Step 4/4] 执行物理自检断言并导出 ep08_data_slots.json ...")
    assertions = run_assertions(summary, batch_results)
    all_passed = all(c["passed"] for c in assertions)

    data_slots = {
        "episode": "EP08",
        "title_zh": "4 挺重机枪 vs 10000 古代大军",
        "model_ref": MODEL_REF,
        "sim_config": {
            "n_agents": N_AGENTS,
            "dt_s": DT,
            "t_max_by_scenario": {sc: SCENARIOS[sc].t_max_s for sc in SCENARIO_ORDER},
            "record_hz_default": int(round(1.0 / (DT * RECORD_STRIDE))),
            "record_hz_long_run": int(round(1.0 / (DT * RECORD_STRIDE * 2))),
            "n_scenarios": len(SCENARIO_ORDER),
            "n_seeds": len(SEEDS),
            "total_runs": len(SCENARIO_ORDER) * len(SEEDS),
            "seeds_range": [SEEDS[0], SEEDS[-1]],
            "pos_cm_offset": [POS_CM_OFFSET_X, POS_CM_OFFSET_Y],
        },
        "hero_seed": hero_seed,
        "batch_summary": summary,
        "hero_milestones": hero_milestones,
        "assertions": assertions,
        "all_assertions_passed": all_passed,
        "files": {
            "batch_stats_npz": str(batch_npz_path.name),
            "batch_stats_mb": round(batch_npz_path.stat().st_size / (1024 * 1024), 3),
            "hero_cache_npz": str(hero_npz_path.name),
            "hero_cache_mb": round(hero_npz_path.stat().st_size / (1024 * 1024), 3),
        },
    }

    slots_path = OUT_DIR / "ep08_data_slots.json"
    with open(slots_path, "w", encoding="utf-8") as f:
        json.dump(data_slots, f, ensure_ascii=False, indent=2)

    # ==================== 打印简洁验收报告 ====================
    total_elapsed = time.perf_counter() - t0
    print("\n" + "=" * 112)
    print(f"EP08 Phase 1 物理仿真验收报告 (总耗时: {total_elapsed:.1f}s | Hero Seed: {hero_seed})")
    print("=" * 112)
    header = (
        f"{'场景名称':<22} {'守住率':>7} {'终局耗时':>9} {'战损人数':>9} "
        f"{'总耗弹(发)':>10} {'弹药重(kg)':>10} {'换管(次)':>8} {'转架(次)':>8} {'最近距离(m)':>10}"
    )
    print(header)
    print("-" * 112)
    for sc in SCENARIO_ORDER:
        s = summary[sc]
        print(
            f"{sc:<22} {s['defense_hold_rate']*100:>6.1f}% "
            f"{s['end_time_mean']:>8.1f}s {s['casualties_mean']:>9.0f} "
            f"{s['total_rounds_mean']:>10.0f} {s['ammo_kg_mean']:>10.1f} "
            f"{s['barrel_swaps_mean']:>8.1f} {s['relays_mean']:>8.1f} "
            f"{s['min_enemy_dist_mean']:>10.1f}"
        )

    print("\n" + "-" * 112)
    print(f"锁定 Hero Seed = {hero_seed} 逐幕关键时间节点:")
    print("-" * 112)
    for sc in SCENARIO_ORDER:
        h = hero_milestones[sc]
        notes = []
        if h["first_overheat_t"] >= 0:
            notes.append(f"首次过热={h['first_overheat_t']:.1f}s")
        if h["first_barrel_swap_t"] >= 0:
            notes.append(f"首次换管={h['first_barrel_swap_t']:.1f}s")
        if h["first_blackout_t"] >= 0:
            notes.append(f"集体静默={h['first_blackout_t']:.1f}s(最长{h['peak_blackout_s']:.1f}s)")
        if h["first_water_boil_t"] >= 0:
            notes.append(f"水套沸腾={h['first_water_boil_t']:.1f}s")
        if h["first_rout_t"] >= 0:
            notes.append(f"首波溃逃={h['first_rout_t']:.1f}s")
        if h["first_relay_t"] >= 0:
            notes.append(f"首次转架={h['first_relay_t']:.1f}s")
        if h["first_fog_fire_t"] >= 0:
            notes.append(f"60m雾中接火={h['first_fog_fire_t']:.1f}s")
        if h["first_mg_disabled_t"] >= 0:
            notes.append(f"首挺失能={h['first_mg_disabled_t']:.1f}s(共{h['mg_disabled_count']}挺)")
        note_str = " | ".join(notes) if notes else "持续压制"
        print(
            f"  {sc:<22} -> {h['outcome_name']:<17} @ {h['end_time']:>5.1f}s | "
            f"战损={h['casualties']:>4d} 耗弹={h['total_rounds']:>5d}({h['ammo_kg']:>5.1f}kg) "
            f"最近={h['min_enemy_dist']:>5.1f}m | {note_str}"
        )

    print("\n" + "-" * 112)
    print("物理自检断言结果:")
    print("-" * 112)
    for c in assertions:
        tag = "PASS" if c["passed"] else "FAIL"
        print(f"  [{tag}] {c['name']}: {c['detail']}")

    print("\n" + "-" * 112)
    print(
        f"产物文件体积: "
        f"{batch_npz_path.name} = {data_slots['files']['batch_stats_mb']:.3f} MB | "
        f"{hero_npz_path.name} = {data_slots['files']['hero_cache_mb']:.3f} MB | "
        f"{slots_path.name} = {slots_path.stat().st_size / 1024:.1f} KB"
    )
    print("=" * 112)

    if not all_passed:
        raise SystemExit("存在未通过的物理自检断言，请检查物理参数与日志！")


if __name__ == "__main__":
    main()
