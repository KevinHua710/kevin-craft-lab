# -*- coding: utf-8 -*-
"""
EP02《180人客机迫降起火 90 秒极限撤离》核心物理仿真引擎
基准机型：Airbus A320-200（180 座单过道构型） / 适航基准：FAA 14 CFR § 25.803

输出目录：exports_phase2/
1. ep02_plane_batch_stats.npz  - 全部 180 场实验统计、30 组矩阵墙数据与 1Hz 存活曲线
2. ep02_plane_hero_cache.npz   - 7 场精选演示的 20Hz 逐帧状态缓存
3. ep02_data_slots.json        - 核心指标与 Hero Seed 追踪人物细节汇总
"""

from __future__ import annotations

import json
import os
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np


# =============================================================================
# 1. 权威几何与保守物理常量（严格对齐 A320-200 与 FAA 25.803）
# =============================================================================

CABIN_LENGTH = 27.50       # 客舱内长 (m), x ∈ [0.0, 27.5]
CABIN_WIDTH = 3.70         # 客舱内宽 (m), y ∈ [-1.85, +1.85]
CABIN_HALF_W = 1.85

FWD_GALLEY_END = 2.20      # 前服务区 0 ~ 2.20m
SEAT_PITCH = 0.76          # 排距 0.76m, 30 排总长 22.80m (2.20 ~ 25.00m)
NUM_ROWS = 30
SEATS_PER_ROW = 6
NUM_PAX = NUM_ROWS * SEATS_PER_ROW  # 180 人

AISLE_HALF_W = 0.25        # 单过道宽 0.50m (y ∈ [-0.25, +0.25])
MIN_GAP = 0.45             # 过道同向最小跟驰间距 (m)

# 座椅横向坐标：A/B/C 在左侧 (y < 0)，D/E/F 在右侧 (y > 0)
SEAT_LETTERS = ["A", "B", "C", "D", "E", "F"]
SEAT_Y = np.array([-1.56, -1.04, -0.52, +0.52, +1.04, +1.56], dtype=np.float64)

# 每排中心 x 坐标（1-based 排号 r=1..30 对应索引 0..29）
ROW_X = FWD_GALLEY_END + (np.arange(NUM_ROWS, dtype=np.float64) + 0.5) * SEAT_PITCH
# 第 12 排 (idx=11): x=10.94m；第 13 排 (idx=12): x=11.70m

# 右侧 4 个可用出口（左侧 1L/2L/3L/4L 因左发/机翼起火锁死）
EXIT_NAMES = ["1R", "2R", "3R", "4R"]
EXIT_TYPES = ["Type C", "Type III", "Type III", "Type C"]
EXIT_X = np.array([1.20, ROW_X[11], ROW_X[12], 26.20], dtype=np.float64)
EXIT_Y = np.array([CABIN_HALF_W] * 4, dtype=np.float64)
EXIT_OPEN_TIME = np.array([8.0, 10.0, 10.0, 8.0], dtype=np.float64)
EXIT_FLOW_MIN = np.array([0.95, 0.55, 0.55, 0.95], dtype=np.float64)
EXIT_FLOW_MAX = np.array([1.05, 0.65, 0.65, 1.05], dtype=np.float64)
EXIT_BAG_DWELL = np.array([2.0, 4.0, 4.0, 2.0], dtype=np.float64)

# 左侧锁死出口几何坐标（供元数据与实验 C 误开 2L 参照）
LEFT_EXIT_COORDS = {
    "1L": (1.20, -CABIN_HALF_W),
    "2L": (float(ROW_X[11]), -CABIN_HALF_W),
    "3L": (float(ROW_X[12]), -CABIN_HALF_W),
    "4L": (26.20, -CABIN_HALF_W),
}

# 仿真时间步长与考核窗口
DT = 0.05                  # 20Hz
T_EXAM = 90.0              # FAA 适航 90s 红线
T_MAX = 180.0              # 最长仿真 180s
MAX_STEPS = int(round(T_MAX / DT))  # 3600 步
EXAM_STEP = int(round(T_EXAM / DT)) # 1800 步

# 浓烟网格（55 格 × 0.50m = 27.50m）
SMOKE_CELLS = 55
SMOKE_DX = CABIN_LENGTH / SMOKE_CELLS  # 0.50m
SMOKE_CELL_X = (np.arange(SMOKE_CELLS, dtype=np.float64) + 0.5) * SMOKE_DX

# 乘客微物理常量
REACT_MIN, REACT_MAX = 1.5, 4.0        # 解安全带/起身反应延迟 (s)
UNSEAT_MIN, UNSEAT_MAX = 0.8, 1.2      # 出座耗时 (s)
SPEED_MIN, SPEED_MAX = 1.15, 1.35      # 无阻步速 (m/s)
BAG_PAUSE_MIN, BAG_PAUSE_MAX = 5.0, 10.0  # 拿包原地停顿 (s)
BAG_SPEED_MULT = 0.75                  # 拿包后步速下降 25%
SMOKE_SPEED_MULT = 0.65                # 常规烟区步速衰减 35%
COUNTERFLOW_SPEED_MULT = 0.28          # 0.5m 单过道逆向擦肩速度衰减

# 乘客状态枚举
ST_SEATED = 0
ST_UNSEATING = 1
ST_GRABBING_BAG = 2
ST_MOVING = 3
ST_EXITING = 4
ST_ESCAPED = 5
ST_INCAPACITATED = 6

STATE_LABELS = {
    ST_SEATED: "SEATED",
    ST_UNSEATING: "UNSEATING",
    ST_GRABBING_BAG: "GRABBING_BAG",
    ST_MOVING: "MOVING",
    ST_EXITING: "EXITING",
    ST_ESCAPED: "ESCAPED",
    ST_INCAPACITATED: "INCAPACITATED",
}

# 实验种子配置
SEEDS = np.arange(3001, 3031, dtype=np.int32)
EXP_A_BAG_RATIOS = [0.0, 0.05, 0.10, 0.20]
EXP_A_BAG_COUNTS = [0, 9, 18, 36]


# =============================================================================
# 2. 容量均衡分区策略与乘客静态布局
# =============================================================================

def build_passenger_static_layout() -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """构建 180 名乘客的固定座位几何与同排出座依赖关系。"""
    rows = np.repeat(np.arange(NUM_ROWS, dtype=np.int32), SEATS_PER_ROW)
    cols = np.tile(np.arange(SEATS_PER_ROW, dtype=np.int32), NUM_ROWS)
    seat_x = ROW_X[rows]
    seat_y = SEAT_Y[cols]

    # 内侧阻挡者索引：C(2)/D(3) 无阻挡(-1)；B(1)等C(2)；A(0)等B(1)；E(4)等D(3)；F(5)等E(4)
    inner_blocker = np.full(NUM_PAX, -1, dtype=np.int32)
    for r in range(NUM_ROWS):
        base = r * SEATS_PER_ROW
        inner_blocker[base + 1] = base + 2
        inner_blocker[base + 0] = base + 1
        inner_blocker[base + 4] = base + 3
        inner_blocker[base + 5] = base + 4

    return rows, cols, seat_x, seat_y, inner_blocker


def default_balanced_exit_by_row(rows: np.ndarray) -> np.ndarray:
    """
    容量均衡分区（严格遵循 A320 实测几何距离与通道吞吐配比，零逆流）：
    - 1R (Type C, ~1.0人/s): 第 1~9 排（54 人，x=2.58~8.66m）
    - 2R (Type III, ~0.6人/s): 第 10~12 排（18 人，x=9.42~10.94m；清空后自动承接 3R 溢流）
    - 3R (Type III, ~0.6人/s): 第 13~22 排（60 人，x=11.70~18.54m；与 2R 协同形成 1.2人/s 翼上双窗区）
    - 4R (Type C, ~1.0人/s): 第 23~30 排（48 人，x=19.30~24.62m）
    说明：第 22 排距 3R(6.84m) < 距 4R(7.66m)，第 23 排距 4R(6.90m) < 距 3R(7.60m)，
    自然几何分水岭与容量均衡完美重合；0% 拿包组全员清空均值落于 ~79~82s（实测 A320 适航区间 68~86s 核心段）。
    """
    exits = np.zeros_like(rows, dtype=np.int8)
    for i, r0 in enumerate(rows):
        row_num = int(r0) + 1  # 1..30
        if row_num <= 9:
            exits[i] = 0  # 1R
        elif row_num <= 12:
            exits[i] = 1  # 2R
        elif row_num <= 22:
            exits[i] = 2  # 3R
        else:
            exits[i] = 3  # 4R
    return exits


def seat_code(pax_id: int) -> str:
    """将乘客索引 0..179 转为标准航空座位号，如 12C、22F。"""
    r = pax_id // SEATS_PER_ROW + 1
    c = pax_id % SEATS_PER_ROW
    return f"{r}{SEAT_LETTERS[c]}"


@dataclass
class SimResult:
    seed: int
    mode: str
    bag_count: int
    escaped_90: int
    trapped_90: int
    incap_90: int
    t100: float
    bagger_surv_90: float
    nonbagger_surv_90: float
    curve_1hz: np.ndarray            # (181,)
    incap_curve_1hz: np.ndarray      # (181,)
    exit_counts_90: np.ndarray       # (4,)
    front_baggers: int
    has_bag: np.ndarray              # (180,) bool
    init_exit: np.ndarray            # (180,) int8
    final_exit: np.ndarray           # (180,) int8
    bag_pause_dur: np.ndarray        # (180,) float64
    escape_time: np.ndarray          # (180,) float64 (未逃出为 -1)
    state_at_90: np.ndarray          # (180,) uint8
    pos_at_90: np.ndarray            # (180, 2) float64
    # 可选 20Hz 逐帧记录（仅 Hero 7 场开启）
    pos_hist: Optional[np.ndarray] = None
    state_hist: Optional[np.ndarray] = None
    target_exit_hist: Optional[np.ndarray] = None
    smoke_hist: Optional[np.ndarray] = None
    escaped_hist: Optional[np.ndarray] = None
    extra_meta: Optional[dict] = None


# =============================================================================
# 3. 核心单场仿真器（20Hz 精确推进）
# =============================================================================

PAX_ROWS, PAX_COLS, SEAT_X, SEAT_Y_ALL, INNER_BLOCKER = build_passenger_static_layout()
BALANCED_EXIT = default_balanced_exit_by_row(PAX_ROWS)


def compute_smoke_field(t: float, mode: str) -> np.ndarray:
    """
    计算 t 时刻沿客舱纵向 55 格（每格 0.50m）的浓烟浓度 [0.0, 1.0]。
    - 常规模式（expA / expB）：t=25s 后从机尾左侧 (x=27.5m) 缓慢渗入向前推进。
    - 实验 C（expC）：t=12s 强行打开火侧翼上窗 2L (x=10.94m)，高温浓烟以 2.0 m/s 双向迅猛倒灌。
    """
    grid = np.zeros(SMOKE_CELLS, dtype=np.float64)

    if mode == "expC":
        if t < 12.0:
            return grid
        dt_open = t - 12.0
        x_src = EXIT_X[1]  # 2L 与 2R 同 x=10.94m
        front_dist = 2.0 * dt_open  # 双向 2.0 m/s 推进
        dist = np.abs(SMOKE_CELL_X - x_src)
        inside = dist <= front_dist
        if np.any(inside):
            penetration = np.clip((front_dist - dist[inside]) / 2.5, 0.0, 1.0)
            spatial_decay = np.clip(1.0 - 0.016 * dist[inside], 0.62, 1.0)
            time_buildup = np.clip(0.55 + 0.020 * dt_open, 0.55, 1.0)
            grid[inside] = np.clip(penetration * spatial_decay * time_buildup, 0.0, 1.0)
        return grid

    # 常规模式（火侧门紧闭）：t=25s 后机尾火源热烟以 0.22 m/s 缓慢前移
    if t < 25.0:
        return grid
    dt_smoke = t - 25.0
    front_x = CABIN_LENGTH - 0.22 * dt_smoke
    mask = SMOKE_CELL_X >= front_x
    if np.any(mask):
        depth = SMOKE_CELL_X[mask] - front_x
        grid[mask] = np.clip(0.22 + 0.43 * (1.0 - np.exp(-depth / 3.0)), 0.0, 0.68)
    return grid


def run_single_simulation(
    seed: int,
    bag_count: int,
    mode: str = "expA",
    record_frames: bool = False,
) -> SimResult:
    """
    运行单场 180 人客机撤离仿真。
    mode:
      - 'expA'        : 容量均衡分区，常规火侧门紧闭
      - 'expB_worldA' : 熟悉路径偏见（65% 中后区乘客冲向前门 1R）
      - 'expB_worldB' : 空乘 15m 声波引导（被声波扫过的偏见乘客 90% 改道最近可用出口）
      - 'expC'        : 彩蛋演示，t=12s 误开火侧翼上窗 2L 导致浓烟倒灌
    """
    rng = np.random.default_rng(int(seed))

    # --- 1) 公共随机数生成个体基础属性 ---
    react_time = rng.uniform(REACT_MIN, REACT_MAX, size=NUM_PAX)
    unseat_dur = rng.uniform(UNSEAT_MIN, UNSEAT_MAX, size=NUM_PAX)
    base_speed = rng.uniform(SPEED_MIN, SPEED_MAX, size=NUM_PAX)
    bag_pause_pool = rng.uniform(BAG_PAUSE_MIN, BAG_PAUSE_MAX, size=NUM_PAX)
    exit_rate_u = rng.uniform(0.0, 1.0, size=NUM_PAX)

    # 拿包人员采用同一随机置换的前 bag_count 名，确保 0/5/10/20% 嵌套可比
    bag_perm = rng.permutation(NUM_PAX)
    has_bag = np.zeros(NUM_PAX, dtype=bool)
    if bag_count > 0:
        has_bag[bag_perm[:bag_count]] = True
    bag_pause_dur = np.where(has_bag, bag_pause_pool, 0.0)

    # 实验 B 独立子随机流（偏见与听从声波引导）
    rng_b = np.random.default_rng(int(seed) + 100000)
    bias_u = rng_b.uniform(0.0, 1.0, size=NUM_PAX)
    comply_u = rng_b.uniform(0.0, 1.0, size=NUM_PAX)

    # 初始目标出口分配
    target_exit = BALANCED_EXIT.copy()
    init_exit = target_exit.copy()

    # 实验 B：原属中后区（第 10~30 排，共 126 人）有 65% 受熟悉路径偏见错误冲向前门 1R
    biased_mask = np.zeros(NUM_PAX, dtype=bool)
    if mode in ("expB_worldA", "expB_worldB"):
        mid_aft = PAX_ROWS >= 9  # 第 10~30 排
        biased_mask = mid_aft & (bias_u < 0.65)
        target_exit[biased_mask] = 0  # 误冲 1R
        init_exit = target_exit.copy()

    # World B 声波引导参数：t=11.0s（后门 4R 开门充气后 3s）由机尾 4R 空乘站 (x=26.20m) 触发 15.0m 应急喊话声波（覆盖 x ∈ [11.20, 27.50]）
    voice_origin_x = float(EXIT_X[3])
    voice_range = 15.0
    voice_trigger_t = 11.0
    voice_wave_speed = 18.0
    voice_rerouted = np.zeros(NUM_PAX, dtype=bool)
    voice_heard = np.zeros(NUM_PAX, dtype=bool)

    # 统计位于各出口队列前半段的拿包人数（1R: 1~5排; 2R/3R: 10~16排; 4R: 26~30排）
    front_queue_mask = (
        ((PAX_ROWS <= 4) & (BALANCED_EXIT == 0))
        | ((PAX_ROWS >= 9) & (PAX_ROWS <= 15) & ((BALANCED_EXIT == 1) | (BALANCED_EXIT == 2)))
        | ((PAX_ROWS >= 25) & (BALANCED_EXIT == 3))
    )
    front_baggers = int(np.sum(has_bag & front_queue_mask))

    # --- 2) 动态状态数组 ---
    pos_x = SEAT_X.copy()
    pos_y = SEAT_Y_ALL.copy()
    state = np.full(NUM_PAX, ST_SEATED, dtype=np.uint8)

    unseat_prog = np.zeros(NUM_PAX, dtype=np.float64)
    merge_wait = np.zeros(NUM_PAX, dtype=np.float64)
    bag_timer = np.zeros(NUM_PAX, dtype=np.float64)
    exit_timer = np.zeros(NUM_PAX, dtype=np.float64)
    exit_dur = np.zeros(NUM_PAX, dtype=np.float64)
    escape_time = np.full(NUM_PAX, -1.0, dtype=np.float64)
    fed_dose = np.zeros(NUM_PAX, dtype=np.float64)
    rng_c = np.random.default_rng(int(seed) + 200000)
    fed_thresh = rng_c.uniform(0.85, 1.15, size=NUM_PAX)

    # 4 个出口当前占用者 (-1 表示空闲)
    exit_occupant = np.full(4, -1, dtype=np.int32)
    exit_counts_total = np.zeros(4, dtype=np.int32)
    exit_counts_90 = np.zeros(4, dtype=np.int32)

    # 有限时长的防死锁拉链让行计时器
    row_zipper_active = np.zeros(NUM_ROWS, dtype=np.float64)  # 剩余激活时长 (<=1.0s)
    row_zipper_cd = np.zeros(NUM_ROWS, dtype=np.float64)      # 冷却时长

    # 1Hz 存活曲线与失能曲线
    curve_1hz = np.zeros(181, dtype=np.int32)
    incap_curve_1hz = np.zeros(181, dtype=np.int32)

    # 90s 快照
    escaped_90 = 0
    incap_90 = 0
    state_at_90 = np.zeros(NUM_PAX, dtype=np.uint8)
    pos_at_90 = np.zeros((NUM_PAX, 2), dtype=np.float64)
    captured_90 = False

    # 20Hz 帧缓存
    if record_frames:
        pos_hist = np.zeros((MAX_STEPS + 1, NUM_PAX, 2), dtype=np.float32)
        state_hist = np.zeros((MAX_STEPS + 1, NUM_PAX), dtype=np.uint8)
        target_exit_hist = np.zeros((MAX_STEPS + 1, NUM_PAX), dtype=np.int8)
        smoke_hist = np.zeros((MAX_STEPS + 1, SMOKE_CELLS), dtype=np.float32)
        escaped_hist = np.zeros((MAX_STEPS + 1,), dtype=np.int16)

        pos_hist[0, :, 0] = pos_x
        pos_hist[0, :, 1] = pos_y
        state_hist[0] = state
        target_exit_hist[0] = target_exit
        smoke_hist[0] = 0.0
        escaped_hist[0] = 0

    t100 = T_MAX
    final_step = MAX_STEPS
    total_escaped = 0
    total_incap = 0

    # 预取常驻 Python 列表视图以加速热循环
    exit_x_l = EXIT_X.tolist()
    exit_open_l = EXIT_OPEN_TIME.tolist()
    exit_fmin_l = EXIT_FLOW_MIN.tolist()
    exit_fmax_l = EXIT_FLOW_MAX.tolist()
    exit_bdwell_l = EXIT_BAG_DWELL.tolist()
    row_x_l = ROW_X.tolist()
    pax_rows_l = PAX_ROWS.tolist()
    seat_x_l = SEAT_X.tolist()
    seat_y_l = SEAT_Y_ALL.tolist()
    inner_blk_l = INNER_BLOCKER.tolist()
    has_bag_l = has_bag.tolist()
    base_spd_l = base_speed.tolist()
    react_l = react_time.tolist()
    unseat_dur_l = unseat_dur.tolist()
    bag_pause_l = bag_pause_dur.tolist()
    exit_ru_l = exit_rate_u.tolist()

    # --- 3) 主时间步推进 ---
    for step in range(1, MAX_STEPS + 1):
        t = step * DT
        smoke = compute_smoke_field(t, mode)
        smoke_l = smoke.tolist()

        # 更新拉链让行计时器（超时自动进入冷却，杜绝死锁）
        for r in range(NUM_ROWS):
            if row_zipper_active[r] > 0.0:
                row_zipper_active[r] -= DT
                if row_zipper_active[r] <= 0.0:
                    row_zipper_active[r] = 0.0
                    row_zipper_cd[r] = 2.2
            elif row_zipper_cd[r] > 0.0:
                row_zipper_cd[r] = max(0.0, row_zipper_cd[r] - DT)

        # (A) World B: 15m 空乘声波引导触发
        if mode == "expB_worldB" and t >= voice_trigger_t:
            cur_radius = min(voice_range, (t - voice_trigger_t) * voice_wave_speed)
            dist_to_voice = np.abs(pos_x - voice_origin_x)
            newly_swept = (
                (~voice_heard)
                & (dist_to_voice <= cur_radius)
                & (state != ST_ESCAPED)
                & (state != ST_EXITING)
                & (state != ST_INCAPACITATED)
            )
            if np.any(newly_swept):
                voice_heard[newly_swept] = True
                to_reroute = newly_swept & biased_mask & (comply_u < 0.90)
                if np.any(to_reroute):
                    for i in np.where(to_reroute)[0]:
                        xi = pos_x[i]
                        if xi < 6.0:
                            target_exit[i] = 0  # 已逼近 1R 不再折返
                        elif xi <= 11.32:
                            target_exit[i] = 1  # 2R
                        elif xi <= 18.95:
                            target_exit[i] = 2  # 3R
                        else:
                            target_exit[i] = 3  # 4R
                        voice_rerouted[i] = True

        # (B) 实验 C：高温毒烟累积剂量 (FED) 与失能判定
        if mode == "expC" and t >= 12.0:
            active_idx = np.where((state != ST_ESCAPED) & (state != ST_INCAPACITATED))[0]
            if active_idx.size > 0:
                cells = np.clip((pos_x[active_idx] / SMOKE_DX).astype(np.int32), 0, SMOKE_CELLS - 1)
                local_s = smoke[cells]
                toxic = np.maximum(0.0, local_s - 0.42)
                dist_2l = np.abs(pos_x[active_idx] - EXIT_X[1])
                heat_boost = 1.0 + 2.2 * np.exp(-dist_2l / 4.5)
                fed_dose[active_idx] += DT * (0.055 * (toxic ** 1.35) * heat_boost)

                newly_incap = active_idx[fed_dose[active_idx] >= fed_thresh[active_idx]]
                for i in newly_incap:
                    if state[i] == ST_EXITING:
                        for e in range(4):
                            if exit_occupant[e] == i:
                                exit_occupant[e] = -1
                    state[i] = ST_INCAPACITATED
                    total_incap += 1

        # (C) 更新正在通过出口的乘客 (ST_EXITING)
        for e in range(4):
            occ = int(exit_occupant[e])
            if occ != -1:
                exit_timer[occ] += DT
                frac = min(1.0, exit_timer[occ] / max(exit_dur[occ], 1e-6))
                pos_x[occ] = pos_x[occ] + (exit_x_l[e] - pos_x[occ]) * min(1.0, DT * 8.0)
                pos_y[occ] = frac * CABIN_HALF_W
                if exit_timer[occ] >= exit_dur[occ]:
                    state[occ] = ST_ESCAPED
                    pos_x[occ] = exit_x_l[e]
                    pos_y[occ] = CABIN_HALF_W + 0.35
                    escape_time[occ] = t
                    exit_occupant[e] = -1
                    total_escaped += 1
                    exit_counts_total[e] += 1

        # (D) 更新原地拿包停顿的乘客 (ST_GRABBING_BAG)
        bag_blockers_x: List[float] = []
        for i in range(NUM_PAX):
            if state[i] == ST_GRABBING_BAG:
                bag_timer[i] -= DT
                if bag_timer[i] <= 0.0:
                    state[i] = ST_MOVING
                else:
                    bag_blockers_x.append(float(pos_x[i]))

        # (E) 翼上双窗 3R -> 2R 动态协同分流（当 2R 前侧清空且空闲时，3R 队首跨前 0.76m 使用 2R）
        if t >= exit_open_l[1] and exit_occupant[1] == -1 and exit_occupant[2] != -1:
            front_2r_pending = False
            for i in range(NUM_PAX):
                st_i = state[i]
                if target_exit[i] == 1 and st_i != ST_ESCAPED and st_i != ST_INCAPACITATED and st_i != ST_EXITING:
                    if pos_x[i] <= exit_x_l[1] + 0.85:
                        front_2r_pending = True
                        break
            if not front_2r_pending:
                best_i = -1
                best_x = 1e9
                for i in range(NUM_PAX):
                    if state[i] == ST_MOVING and target_exit[i] == 2:
                        xi = float(pos_x[i])
                        if abs(xi - exit_x_l[2]) <= 0.65 and xi < best_x:
                            best_x = xi
                            best_i = i
                if best_i != -1:
                    target_exit[best_i] = 1

        # (F) 出口准入判定：门前就位乘客进入空闲且已开启的出口
        for e in range(4):
            if t < exit_open_l[e] or exit_occupant[e] != -1:
                continue
            ex_e = exit_x_l[e]
            best_i = -1
            best_d = 0.481
            for i in range(NUM_PAX):
                if state[i] == ST_MOVING and target_exit[i] == e:
                    dist_e = abs(float(pos_x[i]) - ex_e)
                    if dist_e < best_d:
                        best_d = dist_e
                        best_i = i
            if best_i != -1:
                exit_occupant[e] = best_i
                state[best_i] = ST_EXITING
                exit_timer[best_i] = 0.0
                rate_i = exit_fmin_l[e] + exit_ru_l[best_i] * (exit_fmax_l[e] - exit_fmin_l[e])
                exit_dur[best_i] = (1.0 / rate_i) + (exit_bdwell_l[e] if has_bag_l[best_i] else 0.0)

        # (G) 过道单列不可超车运动更新 (ST_MOVING)
        incap_blockers_x: List[float] = []
        if mode == "expC" and total_incap > 0:
            for i in range(NUM_PAX):
                if state[i] == ST_INCAPACITATED and abs(pos_y[i]) < 0.35:
                    incap_blockers_x.append(float(pos_x[i]))

        # 触发有限时长拉链让行请求（记录每排请求让行时的目标方向，避免干扰对向流）
        yield_neg_x: List[float] = []
        yield_pos_x: List[float] = []
        for i in range(NUM_PAX):
            if state[i] == ST_UNSEATING and unseat_prog[i] >= 1.0 and merge_wait[i] >= 0.85:
                r = pax_rows_l[i]
                if row_zipper_active[r] <= 0.0 and row_zipper_cd[r] <= 0.0:
                    row_zipper_active[r] = 0.90  # 最多让行 0.9s，超时自动放行
                if row_zipper_active[r] > 0.0:
                    tx_i = exit_x_l[int(target_exit[i])]
                    if tx_i < seat_x_l[i]:
                        yield_neg_x.append(row_x_l[r])
                    else:
                        yield_pos_x.append(row_x_l[r])

        # 分方向收集正在移动的过道乘客
        neg_list: List[Tuple[float, int]] = []
        pos_list: List[Tuple[float, int]] = []
        for i in range(NUM_PAX):
            if state[i] == ST_MOVING:
                xi = float(pos_x[i])
                tx = exit_x_l[int(target_exit[i])]
                diff = tx - xi
                if diff < -0.04:
                    neg_list.append((xi, i))
                elif diff > 0.04:
                    pos_list.append((xi, i))

        neg_x_snap = [p[0] for p in neg_list]
        pos_x_snap = [p[0] for p in pos_list]

        # 排序：d=-1 按 x 升序（前排先走）；d=+1 按 x 降序（后排先走）
        neg_list.sort(key=lambda p: p[0])
        pos_list.sort(key=lambda p: -p[0])

        for d, grp, opp_x, y_rows in (
            (-1, neg_list, pos_x_snap, yield_neg_x),
            (1, pos_list, neg_x_snap, yield_pos_x),
        ):
            prev_updated_x: Optional[float] = None
            for xi, i in grp:
                e = int(target_exit[i])
                tx = exit_x_l[e]

                # 计算当前有效步速
                v = base_spd_l[i]
                if has_bag_l[i]:
                    v *= BAG_SPEED_MULT

                # 浓烟减速
                cell_i = int(xi / SMOKE_DX)
                if cell_i < 0:
                    cell_i = 0
                elif cell_i >= SMOKE_CELLS:
                    cell_i = SMOKE_CELLS - 1
                s_i = smoke_l[cell_i]
                if mode == "expC":
                    if s_i >= 0.20:
                        pen = 1.0 - 0.35 * min(s_i / 0.5, 1.0) - 0.33 * max(0.0, (s_i - 0.5) / 0.5)
                        v *= max(0.32, pen)
                else:
                    if s_i >= 0.20:
                        v *= SMOKE_SPEED_MULT  # 严格 35% 步速衰减

                # 0.50m 单过道逆向擦肩摩擦衰减
                in_counterflow = False
                if opp_x:
                    for ox in opp_x:
                        rel = (ox - xi) * d
                        if -0.45 <= rel <= 1.15:
                            v *= COUNTERFLOW_SPEED_MULT
                            in_counterflow = True
                            break

                # 实验 C 跨越过道失能乘客减速
                if incap_blockers_x:
                    for ix in incap_blockers_x:
                        rel_inc = (ix - xi) * d
                        if 0.0 < rel_inc <= 0.65:
                            v *= 0.15
                            break

                # 有限时长同向拉链让行
                if y_rows:
                    for yrx in y_rows:
                        gap_r = (yrx - xi) * d
                        if 0.45 <= gap_r <= 0.90:
                            v = 0.0
                            break

                x_new = xi + d * v * DT
                if d == -1:
                    if x_new < tx:
                        x_new = tx
                else:
                    if x_new > tx:
                        x_new = tx

                # 硬约束 1：严格同向单列不可超车（最小跟驰间距 0.45m）
                if prev_updated_x is not None:
                    if d == -1:
                        lim = prev_updated_x + MIN_GAP
                        if x_new < lim:
                            x_new = lim if lim <= xi else xi
                    else:
                        lim = prev_updated_x - MIN_GAP
                        if x_new > lim:
                            x_new = lim if lim >= xi else xi

                # 硬约束 2：前方正在原地拿包者彻底卡死单过道
                if bag_blockers_x:
                    if d == -1:
                        nearest_b = -1e9
                        for bx in bag_blockers_x:
                            if bx < xi and bx > nearest_b:
                                nearest_b = bx
                        if nearest_b > -1e8:
                            lim_b = nearest_b + MIN_GAP
                            if x_new < lim_b:
                                x_new = lim_b if lim_b <= xi else xi
                    else:
                        nearest_b = 1e9
                        for bx in bag_blockers_x:
                            if bx > xi and bx < nearest_b:
                                nearest_b = bx
                        if nearest_b < 1e8:
                            lim_b = nearest_b - MIN_GAP
                            if x_new > lim_b:
                                x_new = lim_b if lim_b >= xi else xi

                pos_x[i] = x_new
                target_y = (0.11 * d) if in_counterflow else 0.0
                pos_y[i] += (target_y - pos_y[i]) * min(1.0, DT * 10.0)
                prev_updated_x = x_new

        # (H) 座位区反应与按 C/D -> B/E -> A/F 顺序出座汇入过道
        # 1) SEATED -> UNSEATING
        for i in range(NUM_PAX):
            if state[i] == ST_SEATED and t >= react_l[i]:
                blk = inner_blk_l[i]
                if blk == -1 or state[blk] >= ST_GRABBING_BAG:
                    state[i] = ST_UNSEATING
                    unseat_prog[i] = 0.0
                    merge_wait[i] = 0.0

        # 2) UNSEATING 推进与过道并线（同向过道占位 + 拿包停顿者阻塞；对向流可侧身挤入逆流摩擦）
        aisle_neg_x: List[float] = []
        aisle_pos_x: List[float] = []
        aisle_bag_x: List[float] = []
        unseat_cands: List[Tuple[float, float, float, int]] = []

        for i in range(NUM_PAX):
            st_i = state[i]
            if st_i == ST_GRABBING_BAG:
                aisle_bag_x.append(float(pos_x[i]))
            elif st_i == ST_MOVING:
                xi = float(pos_x[i])
                if exit_x_l[int(target_exit[i])] < xi:
                    aisle_neg_x.append(xi)
                else:
                    aisle_pos_x.append(xi)
            elif st_i == ST_UNSEATING:
                unseat_cands.append((-unseat_prog[i], -merge_wait[i], react_l[i], i))

        if unseat_cands:
            unseat_cands.sort()
            for _, _, _, i in unseat_cands:
                if unseat_prog[i] < 1.0:
                    p_new = unseat_prog[i] + DT / unseat_dur_l[i]
                    if p_new > 1.0:
                        p_new = 1.0
                    unseat_prog[i] = p_new
                    sy = seat_y_l[i]
                    edge_y = -0.30 if sy < 0.0 else 0.30
                    pos_y[i] = sy + (edge_y - sy) * p_new

                if unseat_prog[i] >= 1.0:
                    xi = seat_x_l[i]
                    d_i = -1 if exit_x_l[int(target_exit[i])] < xi else 1
                    same_dir_list = aisle_neg_x if d_i == -1 else aisle_pos_x

                    blocked = False
                    # 被原地拿包者堵住时绝对无法出座进入该点
                    for bx in aisle_bag_x:
                        if abs(bx - xi) < (MIN_GAP - 0.01):
                            blocked = True
                            break
                    # 被同向队列占据时需等出 0.45m 间距
                    if not blocked:
                        for ax in same_dir_list:
                            if abs(ax - xi) < (MIN_GAP - 0.01):
                                blocked = True
                                break

                    if not blocked:
                        pos_x[i] = xi
                        pos_y[i] = 0.0
                        r = pax_rows_l[i]
                        row_zipper_active[r] = 0.0
                        row_zipper_cd[r] = 1.6
                        if has_bag_l[i]:
                            state[i] = ST_GRABBING_BAG
                            bag_timer[i] = bag_pause_l[i]
                            aisle_bag_x.append(xi)
                        else:
                            state[i] = ST_MOVING
                            same_dir_list.append(xi)
                    else:
                        merge_wait[i] += DT

        # (I) 记录 1Hz 曲线与 90s 考核快照
        if step % 20 == 0:
            sec = step // 20
            if sec <= 180:
                curve_1hz[sec] = total_escaped
                incap_curve_1hz[sec] = total_incap

        if step == EXAM_STEP:
            escaped_90 = total_escaped
            incap_90 = total_incap
            exit_counts_90 = exit_counts_total.copy()
            state_at_90 = state.copy()
            pos_at_90[:, 0] = pos_x
            pos_at_90[:, 1] = pos_y
            captured_90 = True

        # 记录 20Hz 帧缓存
        if record_frames:
            pos_hist[step, :, 0] = pos_x
            pos_hist[step, :, 1] = pos_y
            state_hist[step] = state
            target_exit_hist[step] = target_exit
            smoke_hist[step] = smoke
            escaped_hist[step] = total_escaped

        # 全员清空或全部终止时提前结束
        if (total_escaped + total_incap) >= NUM_PAX:
            if total_escaped == NUM_PAX:
                t100 = t
            final_step = step
            if not captured_90:
                escaped_90 = total_escaped
                incap_90 = total_incap
                exit_counts_90 = exit_counts_total.copy()
                state_at_90 = state.copy()
                pos_at_90[:, 0] = pos_x
                pos_at_90[:, 1] = pos_y
                captured_90 = True
            cur_sec = step // 20
            for s_fill in range(cur_sec + 1, 181):
                curve_1hz[s_fill] = total_escaped
                incap_curve_1hz[s_fill] = total_incap
            break

    # 拿包者 vs 未拿包者 90s 存活率
    esc_mask_90 = state_at_90 == ST_ESCAPED
    bagger_surv_90 = float(np.mean(esc_mask_90[has_bag])) if bag_count > 0 else float("nan")
    nonbagger_surv_90 = float(np.mean(esc_mask_90[~has_bag]))

    extra_meta = None
    if record_frames:
        keep_steps = max(final_step + 1, min(MAX_STEPS + 1, EXAM_STEP + 101))
        if keep_steps > final_step + 1:
            pos_hist[final_step + 1 : keep_steps] = pos_hist[final_step]
            state_hist[final_step + 1 : keep_steps] = state_hist[final_step]
            target_exit_hist[final_step + 1 : keep_steps] = target_exit_hist[final_step]
            smoke_hist[final_step + 1 : keep_steps] = smoke_hist[final_step]
            escaped_hist[final_step + 1 : keep_steps] = escaped_hist[final_step]
        pos_hist = pos_hist[:keep_steps]
        state_hist = state_hist[:keep_steps]
        target_exit_hist = target_exit_hist[:keep_steps]
        smoke_hist = smoke_hist[:keep_steps]
        escaped_hist = escaped_hist[:keep_steps]
        extra_meta = {
            "seed": int(seed),
            "mode": mode,
            "bag_count": int(bag_count),
            "dt": DT,
            "fps": 20,
            "num_frames": int(keep_steps),
            "duration_sec": round((keep_steps - 1) * DT, 2),
            "escaped_90": int(escaped_90),
            "trapped_90": int(NUM_PAX - escaped_90),
            "incap_90": int(incap_90),
            "t100": round(float(t100), 2),
            "exit_counts_90": [int(x) for x in exit_counts_90],
            "voice_wave": {
                "enabled": mode == "expB_worldB",
                "origin_x": voice_origin_x,
                "range_m": voice_range,
                "trigger_t": voice_trigger_t,
                "wave_speed_mps": voice_wave_speed,
                "rerouted_count": int(np.sum(voice_rerouted)),
            },
            "door_2L_mistake": {
                "enabled": mode == "expC",
                "trigger_t": 12.0 if mode == "expC" else None,
                "x": float(EXIT_X[1]),
                "smoke_speed_mps": 2.0 if mode == "expC" else None,
            },
        }
    else:
        pos_hist = state_hist = target_exit_hist = smoke_hist = escaped_hist = None

    return SimResult(
        seed=int(seed),
        mode=mode,
        bag_count=int(bag_count),
        escaped_90=int(escaped_90),
        trapped_90=int(NUM_PAX - escaped_90),
        incap_90=int(incap_90),
        t100=float(t100),
        bagger_surv_90=bagger_surv_90,
        nonbagger_surv_90=nonbagger_surv_90,
        curve_1hz=curve_1hz,
        incap_curve_1hz=incap_curve_1hz,
        exit_counts_90=exit_counts_90,
        front_baggers=front_baggers,
        has_bag=has_bag,
        init_exit=init_exit,
        final_exit=target_exit.copy(),
        bag_pause_dur=bag_pause_dur,
        escape_time=escape_time,
        state_at_90=state_at_90,
        pos_at_90=pos_at_90,
        pos_hist=pos_hist,
        state_hist=state_hist,
        target_exit_hist=target_exit_hist,
        smoke_hist=smoke_hist,
        escaped_hist=escaped_hist,
        extra_meta=extra_meta,
    )


def _worker_run(args: Tuple[int, int, str]) -> SimResult:
    """多进程并行包装函数。"""
    seed, bag_count, mode = args
    return run_single_simulation(seed, bag_count, mode=mode, record_frames=False)


# =============================================================================
# 4. Hero Seed 自动挖掘（严格满足三条筛选准则）
# =============================================================================

def find_hero_seed(exp_a_10_results: List[SimResult]) -> dict:
    """
    在实验 A 的 10% 组 30 个种子中挑选 1 个 HERO_SEED，同时满足：
      a. 90s 脱险人数与 30 组均值误差 <= ±5 人；
      b. 存在 1 名中前排拿包者（第 8~14 排，记为 BAG_SUBJECT），原地停顿 7~9s 后仍在 t < 75s 安全脱险；
      c. 存在 1 名受其所在队列堵车波连累的守规矩空手乘客（第 20~28 排，记为 VICTIM_SUBJECT），
         全程未拿包且动作正常，却在 90.0s 时被卡在机舱内（记录其 t=90s 距目标出口剩余米数）。
    """
    mean_esc_10 = float(np.mean([r.escaped_90 for r in exp_a_10_results]))
    candidates = []

    for res in exp_a_10_results:
        err = abs(res.escaped_90 - mean_esc_10)
        if err > 5.0:
            continue

        bag_cands = []
        for i in range(NUM_PAX):
            row_num = int(PAX_ROWS[i]) + 1
            if not res.has_bag[i]:
                continue
            if not (8 <= row_num <= 14):
                continue
            if not (7.0 <= res.bag_pause_dur[i] <= 9.0):
                continue
            if res.escape_time[i] < 0 or res.escape_time[i] >= 75.0:
                continue
            bag_cands.append(i)

        if not bag_cands:
            continue

        for b_id in bag_cands:
            b_exit = int(res.init_exit[b_id])
            b_dist_exit = abs(float(SEAT_X[b_id]) - float(EXIT_X[b_exit]))

            for v_id in range(NUM_PAX):
                v_row = int(PAX_ROWS[v_id]) + 1
                if res.has_bag[v_id]:
                    continue
                if not (20 <= v_row <= 28):
                    continue
                if res.state_at_90[v_id] == ST_ESCAPED:
                    continue
                # 严格要求两者初始属于完全同一方向过道队列，且 BAG_SUBJECT 位于 VICTIM_SUBJECT 通往出口的正前方下游
                if int(res.init_exit[v_id]) != b_exit:
                    continue
                v_dist_exit = abs(float(SEAT_X[v_id]) - float(EXIT_X[b_exit]))
                if b_dist_exit >= v_dist_exit:
                    continue

                e_v = int(res.final_exit[v_id])
                dist_90 = float(abs(res.pos_at_90[v_id, 0] - EXIT_X[e_v]))
                # 综合评分：最贴近均值、停顿接近 8s、且 90s 时刻距出口仅差 1.5~6m 视觉张力最佳
                score = (
                    err * 2.0
                    + abs(res.bag_pause_dur[b_id] - 8.0) * 1.5
                    + abs(dist_90 - 3.5) * 0.8
                )
                candidates.append(
                    {
                        "score": score,
                        "seed": res.seed,
                        "escaped_90": res.escaped_90,
                        "mean_diff": round(res.escaped_90 - mean_esc_10, 2),
                        "bag_subject": {
                            "pax_id": int(b_id),
                            "seat": seat_code(b_id),
                            "row": int(PAX_ROWS[b_id]) + 1,
                            "init_exit": EXIT_NAMES[int(res.init_exit[b_id])],
                            "final_exit": EXIT_NAMES[int(res.final_exit[b_id])],
                            "pause_sec": round(float(res.bag_pause_dur[b_id]), 2),
                            "escape_time_sec": round(float(res.escape_time[b_id]), 2),
                        },
                        "victim_subject": {
                            "pax_id": int(v_id),
                            "seat": seat_code(v_id),
                            "row": int(PAX_ROWS[v_id]) + 1,
                            "target_exit": EXIT_NAMES[int(res.final_exit[v_id])],
                            "pos_at_90s_m": [
                                round(float(res.pos_at_90[v_id, 0]), 2),
                                round(float(res.pos_at_90[v_id, 1]), 2),
                            ],
                            "dist_to_exit_at_90s_m": round(dist_90, 2),
                            "state_at_90s": STATE_LABELS[int(res.state_at_90[v_id])],
                            "final_escape_time_sec": (
                                round(float(res.escape_time[v_id]), 2)
                                if res.escape_time[v_id] > 0
                                else None
                            ),
                        },
                    }
                )

    if not candidates:
        raise RuntimeError("未能找到同时满足全部 Hero Seed 筛选条件的种子，请检查分区或参数！")

    candidates.sort(key=lambda x: x["score"])
    best = candidates[0]
    best.pop("score", None)
    return best


# =============================================================================
# 5. 批量实验主流程、红线自检、缓存落盘与战报输出
# =============================================================================

def main() -> None:
    t_start = time.perf_counter()
    # 锁定写入脚本所在独立项目目录下的 exports_phase2/，严禁依赖外部工作目录
    out_dir = Path(__file__).resolve().parent / "exports_phase2"
    out_dir.mkdir(parents=True, exist_ok=True)

    n_seeds = len(SEEDS)
    n_levels = len(EXP_A_BAG_RATIOS)
    max_workers = min(12, max(1, (os.cpu_count() or 4) - 2))

    # --- 1) 并行跑满实验 A（120 场）+ 实验 B（60 场）= 180 场 ---
    tasks_a = [(int(sd), bcnt, "expA") for bcnt in EXP_A_BAG_COUNTS for sd in SEEDS]
    tasks_b_wa = [(int(sd), 18, "expB_worldA") for sd in SEEDS]
    tasks_b_wb = [(int(sd), 18, "expB_worldB") for sd in SEEDS]
    all_tasks = tasks_a + tasks_b_wa + tasks_b_wb

    with ProcessPoolExecutor(max_workers=max_workers) as pool:
        all_results = list(pool.map(_worker_run, all_tasks, chunksize=4))

    res_a_flat = all_results[: n_levels * n_seeds]
    res_b_wa = all_results[n_levels * n_seeds : n_levels * n_seeds + n_seeds]
    res_b_wb = all_results[n_levels * n_seeds + n_seeds :]

    # 整理实验 A 统计矩阵
    exp_a_escaped_90 = np.zeros((n_levels, n_seeds), dtype=np.int32)
    exp_a_trapped_90 = np.zeros((n_levels, n_seeds), dtype=np.int32)
    exp_a_t100 = np.zeros((n_levels, n_seeds), dtype=np.float32)
    exp_a_bagger_surv_90 = np.full((n_levels, n_seeds), np.nan, dtype=np.float32)
    exp_a_nonbagger_surv_90 = np.zeros((n_levels, n_seeds), dtype=np.float32)
    exp_a_curve_1hz = np.zeros((n_levels, n_seeds, 181), dtype=np.int32)
    exp_a_exit_counts_90 = np.zeros((n_levels, n_seeds, 4), dtype=np.int32)
    exp_a_front_baggers = np.zeros((n_levels, n_seeds), dtype=np.int32)
    exp_a_10_results: List[SimResult] = []

    for li in range(n_levels):
        for si in range(n_seeds):
            res = res_a_flat[li * n_seeds + si]
            exp_a_escaped_90[li, si] = res.escaped_90
            exp_a_trapped_90[li, si] = res.trapped_90
            exp_a_t100[li, si] = res.t100
            exp_a_bagger_surv_90[li, si] = res.bagger_surv_90
            exp_a_nonbagger_surv_90[li, si] = res.nonbagger_surv_90
            exp_a_curve_1hz[li, si] = res.curve_1hz
            exp_a_exit_counts_90[li, si] = res.exit_counts_90
            exp_a_front_baggers[li, si] = res.front_baggers
            if EXP_A_BAG_COUNTS[li] == 18:
                exp_a_10_results.append(res)

    # --- 2) 基准合理性自检红线（0% 拿包组） ---
    base_surv_rate = float(np.mean(exp_a_escaped_90[0]) / NUM_PAX)
    base_t100_mean = float(np.mean(exp_a_t100[0]))
    if base_surv_rate < 0.98 or not (68.0 <= base_t100_mean <= 86.0):
        raise RuntimeError(
            f"基准自检未通过！0% 拿包组 90s 脱险率={base_surv_rate*100:.2f}% (要求>=98%)，"
            f"T_100% 均值={base_t100_mean:.2f}s (要求 68~86s)。请校准参数！"
        )

    # 整理实验 B 统计矩阵
    exp_b_wa_escaped_90 = np.array([r.escaped_90 for r in res_b_wa], dtype=np.int32)
    exp_b_wb_escaped_90 = np.array([r.escaped_90 for r in res_b_wb], dtype=np.int32)
    exp_b_wa_trapped_90 = np.array([r.trapped_90 for r in res_b_wa], dtype=np.int32)
    exp_b_wb_trapped_90 = np.array([r.trapped_90 for r in res_b_wb], dtype=np.int32)
    exp_b_wa_t100 = np.array([r.t100 for r in res_b_wa], dtype=np.float32)
    exp_b_wb_t100 = np.array([r.t100 for r in res_b_wb], dtype=np.float32)
    exp_b_wa_curve_1hz = np.stack([r.curve_1hz for r in res_b_wa], axis=0)
    exp_b_wb_curve_1hz = np.stack([r.curve_1hz for r in res_b_wb], axis=0)
    exp_b_wa_exit_counts_90 = np.stack([r.exit_counts_90 for r in res_b_wa], axis=0)
    exp_b_wb_exit_counts_90 = np.stack([r.exit_counts_90 for r in res_b_wb], axis=0)
    exp_b_delta_90 = exp_b_wb_escaped_90 - exp_b_wa_escaped_90

    # --- 3) 自动挖掘 Hero Seed ---
    hero_info = find_hero_seed(exp_a_10_results)
    hero_seed = int(hero_info["seed"])

    # --- 4) 录制 7 场 Hero 精选演示的 20Hz 逐帧缓存（含 1 场独立实验 C） ---
    hero_specs = [
        ("expA_0pct", hero_seed, 0, "expA"),
        ("expA_5pct", hero_seed, 9, "expA"),
        ("expA_10pct", hero_seed, 18, "expA"),
        ("expA_20pct", hero_seed, 36, "expA"),
        ("expB_worldA", hero_seed, 18, "expB_worldA"),
        ("expB_worldB", hero_seed, 18, "expB_worldB"),
        ("expC_door2L", hero_seed, 18, "expC"),
    ]

    hero_npz_dict: Dict[str, object] = {}
    hero_scenario_summaries: Dict[str, dict] = {}
    exp_c_res: Optional[SimResult] = None

    for key, sd, bcnt, md in hero_specs:
        r = run_single_simulation(sd, bcnt, mode=md, record_frames=True)
        if key == "expC_door2L":
            exp_c_res = r
        hero_npz_dict[f"{key}_pos"] = r.pos_hist
        hero_npz_dict[f"{key}_state"] = r.state_hist
        hero_npz_dict[f"{key}_has_bag"] = r.has_bag
        hero_npz_dict[f"{key}_target_exit"] = r.final_exit
        hero_npz_dict[f"{key}_target_exit_t"] = r.target_exit_hist
        hero_npz_dict[f"{key}_smoke_grid"] = r.smoke_hist
        hero_npz_dict[f"{key}_escaped_count"] = r.escaped_hist
        hero_npz_dict[f"{key}_meta_json"] = json.dumps(r.extra_meta, ensure_ascii=False)
        hero_scenario_summaries[key] = r.extra_meta

    assert exp_c_res is not None

    # --- 5) 核心统计与拿包外部性回归 ---
    exp_a_summary = []
    base_trapped_mean = float(np.mean(exp_a_trapped_90[0]))
    for li, (ratio, cnt) in enumerate(zip(EXP_A_BAG_RATIOS, EXP_A_BAG_COUNTS)):
        esc_m = float(np.mean(exp_a_escaped_90[li]))
        trap_m = float(np.mean(exp_a_trapped_90[li]))
        t100_m = float(np.mean(exp_a_t100[li]))
        t100_std = float(np.std(exp_a_t100[li]))
        nonbag_m = float(np.mean(exp_a_nonbagger_surv_90[li]))
        bag_m = float(np.nanmean(exp_a_bagger_surv_90[li])) if cnt > 0 else None
        extra_per_bag = (trap_m - base_trapped_mean) / cnt if cnt > 0 else 0.0
        exp_a_summary.append(
            {
                "label": f"{int(ratio * 100)}%",
                "bag_ratio": ratio,
                "bag_count": cnt,
                "mean_escaped_90": round(esc_m, 2),
                "mean_surv_rate_90_pct": round(esc_m / NUM_PAX * 100.0, 2),
                "mean_trapped_90": round(trap_m, 2),
                "mean_t100_sec": round(t100_m, 2),
                "std_t100_sec": round(t100_std, 2),
                "bagger_surv_rate_90_pct": round(bag_m * 100.0, 2) if bag_m is not None else None,
                "nonbagger_surv_rate_90_pct": round(nonbag_m * 100.0, 2),
                "extra_trapped_per_bagger": round(extra_per_bag, 3),
                "mean_exit_counts_90": [round(float(x), 2) for x in np.mean(exp_a_exit_counts_90[li], axis=0)],
            }
        )

    all_bag_x = np.repeat(np.array(EXP_A_BAG_COUNTS, dtype=np.float64), n_seeds)
    all_front_x = exp_a_front_baggers.reshape(-1).astype(np.float64)
    all_rear_x = all_bag_x - all_front_x
    all_trapped_y = exp_a_trapped_90.reshape(-1).astype(np.float64)

    X_simple = np.column_stack([np.ones_like(all_bag_x), all_bag_x])
    beta_simple, _, _, _ = np.linalg.lstsq(X_simple, all_trapped_y, rcond=None)
    overall_trapped_per_bagger_slope = float(beta_simple[1])

    X_multi = np.column_stack([np.ones_like(all_front_x), all_front_x, all_rear_x])
    beta_multi, _, _, _ = np.linalg.lstsq(X_multi, all_trapped_y, rcond=None)
    front_trapped_per_bagger_slope = float(beta_multi[1])
    rear_trapped_per_bagger_slope = float(beta_multi[2])

    wa_mean = float(np.mean(exp_b_wa_escaped_90))
    wb_mean = float(np.mean(exp_b_wb_escaped_90))
    delta_mean = float(np.mean(exp_b_delta_90))
    delta_min = int(np.min(exp_b_delta_90))
    delta_max = int(np.max(exp_b_delta_90))
    wb_wins = int(np.sum(exp_b_delta_90 > 0))

    # --- 6) 写入 3 个锁死产物 ---
    master_meta = {
        "project": "EP02_A320_90s_Evacuation",
        "aircraft": "Airbus A320-200 (180 pax, 30 rows x 6 seats)",
        "standard": "FAA 14 CFR § 25.803",
        "cabin": {
            "length_m": CABIN_LENGTH,
            "width_m": CABIN_WIDTH,
            "fwd_galley_end_m": FWD_GALLEY_END,
            "seat_pitch_m": SEAT_PITCH,
            "aisle_width_m": AISLE_HALF_W * 2.0,
            "min_gap_m": MIN_GAP,
        },
        "exits_available": [
            {
                "id": idx,
                "name": EXIT_NAMES[idx],
                "type": EXIT_TYPES[idx],
                "x": float(EXIT_X[idx]),
                "y": float(EXIT_Y[idx]),
                "open_time_s": float(EXIT_OPEN_TIME[idx]),
                "flow_range_pps": [float(EXIT_FLOW_MIN[idx]), float(EXIT_FLOW_MAX[idx])],
                "bag_dwell_s": float(EXIT_BAG_DWELL[idx]),
            }
            for idx in range(4)
        ],
        "exits_locked_fire_side": LEFT_EXIT_COORDS,
        "state_labels": {str(k): v for k, v in STATE_LABELS.items()},
        "hero_seed": hero_seed,
        "hero_subjects": hero_info,
        "scenarios": [spec[0] for spec in hero_specs],
    }

    batch_path = out_dir / "ep02_plane_batch_stats.npz"
    np.savez_compressed(
        batch_path,
        seeds=SEEDS,
        exp_a_bag_ratios=np.array(EXP_A_BAG_RATIOS, dtype=np.float32),
        exp_a_bag_counts=np.array(EXP_A_BAG_COUNTS, dtype=np.int32),
        exp_a_escaped_90=exp_a_escaped_90,
        exp_a_trapped_90=exp_a_trapped_90,
        exp_a_t100=exp_a_t100,
        exp_a_bagger_surv_90=exp_a_bagger_surv_90,
        exp_a_nonbagger_surv_90=exp_a_nonbagger_surv_90,
        exp_a_curve_1hz=exp_a_curve_1hz,
        exp_a_exit_counts_90=exp_a_exit_counts_90,
        exp_a_front_baggers=exp_a_front_baggers,
        exp_b_world_a_escaped_90=exp_b_wa_escaped_90,
        exp_b_world_b_escaped_90=exp_b_wb_escaped_90,
        exp_b_world_a_trapped_90=exp_b_wa_trapped_90,
        exp_b_world_b_trapped_90=exp_b_wb_trapped_90,
        exp_b_world_a_t100=exp_b_wa_t100,
        exp_b_world_b_t100=exp_b_wb_t100,
        exp_b_world_a_curve_1hz=exp_b_wa_curve_1hz,
        exp_b_world_b_curve_1hz=exp_b_wb_curve_1hz,
        exp_b_world_a_exit_counts_90=exp_b_wa_exit_counts_90,
        exp_b_world_b_exit_counts_90=exp_b_wb_exit_counts_90,
        exp_b_delta_escaped_90=exp_b_delta_90,
        exp_c_escaped_90=np.int32(exp_c_res.escaped_90),
        exp_c_incap_90=np.int32(exp_c_res.incap_90),
        exp_c_curve_1hz=exp_c_res.curve_1hz,
        exp_c_incap_curve_1hz=exp_c_res.incap_curve_1hz,
        hero_seed=np.int32(hero_seed),
        meta_json=json.dumps(master_meta, ensure_ascii=False),
    )

    hero_path = out_dir / "ep02_plane_hero_cache.npz"
    hero_npz_dict["scenario_keys"] = np.array([spec[0] for spec in hero_specs])
    hero_npz_dict["meta_json"] = json.dumps(master_meta, ensure_ascii=False)
    np.savez_compressed(hero_path, **hero_npz_dict)

    slots_path = out_dir / "ep02_data_slots.json"
    data_slots = {
        "meta": master_meta,
        "sanity_check": {
            "passed": True,
            "baseline_0pct_surv_90_pct": round(base_surv_rate * 100.0, 2),
            "baseline_0pct_t100_mean_sec": round(base_t100_mean, 2),
            "criteria": {"min_surv_90_pct": 98.0, "t100_range_sec": [68.0, 86.0]},
        },
        "exp_a_summary": exp_a_summary,
        "exp_a_bagger_impact_metrics": {
            "overall_ols_extra_trapped_per_bagger": round(overall_trapped_per_bagger_slope, 3),
            "front_queue_extra_trapped_per_bagger": round(front_trapped_per_bagger_slope, 3),
            "rear_queue_extra_trapped_per_bagger": round(rear_trapped_per_bagger_slope, 3),
            "ratio_at_10pct_extra_trapped_per_bagger": exp_a_summary[2]["extra_trapped_per_bagger"],
        },
        "hero_seed_details": hero_info,
        "hero_scenarios": hero_scenario_summaries,
        "exp_b_summary": {
            "bag_ratio": 0.10,
            "bag_count": 18,
            "world_a_mean_escaped_90": round(wa_mean, 2),
            "world_a_mean_surv_rate_90_pct": round(wa_mean / NUM_PAX * 100.0, 2),
            "world_a_mean_trapped_90": round(float(np.mean(exp_b_wa_trapped_90)), 2),
            "world_a_mean_t100_sec": round(float(np.mean(exp_b_wa_t100)), 2),
            "world_b_mean_escaped_90": round(wb_mean, 2),
            "world_b_mean_surv_rate_90_pct": round(wb_mean / NUM_PAX * 100.0, 2),
            "world_b_mean_trapped_90": round(float(np.mean(exp_b_wb_trapped_90)), 2),
            "world_b_mean_t100_sec": round(float(np.mean(exp_b_wb_t100)), 2),
            "net_saved_mean": round(delta_mean, 2),
            "net_saved_min": delta_min,
            "net_saved_max": delta_max,
            "world_b_win_count": wb_wins,
            "total_pairs": n_seeds,
            "matrix_30_pairs": [
                {
                    "seed": int(SEEDS[i]),
                    "world_a_escaped_90": int(exp_b_wa_escaped_90[i]),
                    "world_b_escaped_90": int(exp_b_wb_escaped_90[i]),
                    "delta_saved": int(exp_b_delta_90[i]),
                }
                for i in range(n_seeds)
            ],
        },
        "exp_c_summary": {
            "seed": hero_seed,
            "bag_count": 18,
            "door_opened": "2L",
            "open_time_sec": 12.0,
            "escaped_90": int(exp_c_res.escaped_90),
            "surv_rate_90_pct": round(exp_c_res.escaped_90 / NUM_PAX * 100.0, 2),
            "incapacitated_90": int(exp_c_res.incap_90),
            "trapped_alive_90": int(NUM_PAX - exp_c_res.escaped_90 - exp_c_res.incap_90),
            "exit_counts_90": [int(x) for x in exp_c_res.exit_counts_90],
        },
        "runtime_sec": round(time.perf_counter() - t_start, 2),
    }

    with open(slots_path, "w", encoding="utf-8") as f:
        json.dump(data_slots, f, ensure_ascii=False, indent=2)

    # --- 7) 控制台输出完整 Markdown 数据战报 ---
    elapsed = time.perf_counter() - t_start
    size_batch = batch_path.stat().st_size / (1024 * 1024)
    size_hero = hero_path.stat().st_size / (1024 * 1024)
    size_slots = slots_path.stat().st_size / 1024.0

    print("\n" + "=" * 78)
    print("# EP02《180人客机迫降起火 90 秒极限撤离》物理仿真数据战报")
    print("=" * 78)
    print(f"- **总计运行场次**：180 场批量实验 + 7 场 20Hz Hero 缓存录制（含实验 C 彩蛋，耗时 `{elapsed:.2f}s`）")
    print(
        f"- **基准自检红线（0% 拿包组）**：90s 脱险率 `{base_surv_rate*100:.2f}%`（>=98% ✓），"
        f"全员清空均值 `T_100% = {base_t100_mean:.2f}s`（68~86s ✓）\n"
    )

    print("## 一、实验 A：拿包比例四档对照（每档 30 组，Seed 3001~3030，共 120 场）")
    print(
        "| 拿包档位 | 拿包人数 | 90s 平均脱险人数 | 90s 平均存活率 | 90s 平均滞留人数 | "
        "全员清空均值 T_100% | 拿包者自身存活率 | 未拿包者存活率 | 平均每多1名拿包者致滞留增量 |"
    )
    print("|---|---:|---:|---:|---:|---:|---:|---:|---:|")
    for row in exp_a_summary:
        b_surv = f"{row['bagger_surv_rate_90_pct']:.2f}%" if row["bagger_surv_rate_90_pct"] is not None else "—"
        per_bag = f"+{row['extra_trapped_per_bagger']:.2f} 人" if row["bag_count"] > 0 else "基准"
        print(
            f"| {row['label']} | {row['bag_count']} | {row['mean_escaped_90']:.2f} | "
            f"{row['mean_surv_rate_90_pct']:.2f}% | {row['mean_trapped_90']:.2f} | "
            f"{row['mean_t100_sec']:.2f}s (±{row['std_t100_sec']:.2f}s) | {b_surv} | "
            f"{row['nonbagger_surv_rate_90_pct']:.2f}% | {per_bag} |"
        )

    print("\n### 核心换算指标（拿包外部性回归）")
    print(
        f"- **全舱平均线性斜率**：每多 1 名拿包者，平均导致额外 **`+{overall_trapped_per_bagger_slope:.2f}` 人** 错过 90s 红线。"
    )
    print(
        f"- **前排队列拿包者边际代价（多元回归）**：前排每多 1 名拿包者，平均导致额外 **`+{front_trapped_per_bagger_slope:.2f}` 人** 错过 90s 红线"
        f"（后排拿包者边际代价为 `+{rear_trapped_per_bagger_slope:.2f}` 人）。"
    )

    print("\n## 二、Hero Seed 自动挖掘与微观追踪人物（10% 拿包组）")
    bs = hero_info["bag_subject"]
    vs = hero_info["victim_subject"]
    print(
        f"- **Hero Seed 编号**：`{hero_seed}`（90s 脱险 `{hero_info['escaped_90']}` 人，与 30 组均值误差 `{hero_info['mean_diff']:+.2f}` 人，满足 <= ±5 人 ✓）"
    )
    print(
        f"- **BAG_SUBJECT（中前排拿包者）**：座位 **`{bs['seat']}`**（第 {bs['row']} 排，出口 `{bs['final_exit']}`），"
        f"原地拿包停顿 **`{bs['pause_sec']:.2f}s`**，最终在 **`t = {bs['escape_time_sec']:.2f}s`** 安全脱险（< 75s ✓）。"
    )
    print(
        f"- **VICTIM_SUBJECT（受连累空手乘客）**：座位 **`{vs['seat']}`**（第 {vs['row']} 排，全程空手，目标出口 `{vs['target_exit']}`），"
        f"90.0s 红线时刻仍被卡在机舱内（状态 `{vs['state_at_90s']}`），距目标出口仅剩 **`{vs['dist_to_exit_at_90s_m']:.2f} m`**"
        + (f"（最终于 `t = {vs['final_escape_time_sec']:.2f}s` 才撤出）。" if vs["final_escape_time_sec"] else "。")
    )

    print("\n## 三、实验 B：熟悉路径偏见 vs 空乘 15m 声波引导（10% 拿包，30 组双世界共 60 场）")
    print(
        f"- **World A（盲冲前门 1R 偏见）**：90s 平均脱险 **`{wa_mean:.2f}` 人**（存活率 `{wa_mean/NUM_PAX*100:.2f}%`），平均滞留 `{np.mean(exp_b_wa_trapped_90):.2f}` 人。"
    )
    print(
        f"- **World B（空乘 15m 声波引导）**：90s 平均脱险 **`{wb_mean:.2f}` 人**（存活率 `{wb_mean/NUM_PAX*100:.2f}%`），平均滞留 `{np.mean(exp_b_wb_trapped_90):.2f}` 人。"
    )
    print(
        f"- **净救回增量**：**`+{delta_mean:.2f}` 人**（30 组区间 `[+{delta_min}, +{delta_max}]` 人，World B 胜率 `{wb_wins}/{n_seeds}`）。"
    )

    print("\n## 四、实验 C：误开火侧翼上窗 2L 彩蛋演示（Hero Seed `{0}`，10% 拿包，t=12s 强开 2L）".format(hero_seed))
    print(f"- **90s 脱险人数**：**`{exp_c_res.escaped_90}` 人**（存活率 `{exp_c_res.escaped_90/NUM_PAX*100:.2f}%`）")
    print(f"- **90s 失能人数**：**`{exp_c_res.incap_90}` 人**（中段过道被 2.0 m/s 双向浓烟倒灌迅速失能）")
    print(f"- **90s 滞留未失能人数**：`{NUM_PAX - exp_c_res.escaped_90 - exp_c_res.incap_90}` 人")

    print("\n## 五、缓存与统计产物落盘确认")
    print(f"1. `{batch_path}` — `{size_batch:.2f} MB`")
    print(f"2. `{hero_path}` — `{size_hero:.2f} MB`")
    print(f"3. `{slots_path}` — `{size_slots:.2f} KB`")
    print("=" * 78)


if __name__ == "__main__":
    main()
