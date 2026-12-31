# -*- coding: utf-8 -*-
"""
EP07《密闭电梯锂电池热失控（Elevator E-Bike Battery Thermal Runaway）》
Phase 1 纯物理仿真引擎与 210 场蒙特卡洛对照实验

物理依据：
1. UL FSRI (Fire Safety Research Institute) 电动自行车锂电池热失控 HRR 与有毒烟气实测曲线
2. FDNY (纽约消防局) 密闭空间锂离子电池爆燃时间线与射流火焰特征
3. ISO 13571:2012 火灾生命威胁评估（热辐射/热对流 FED_thermal 与 CO/HF 毒气 FED_toxic）
4. 双区烟层沉降模型（Two-Zone Model，5.52 m³ 标准住宅电梯轿厢）与真实电梯制动运动学

交付产物：
- cache/ep07_elevator_fire_hero_cache.npz （Hero Case 60fps 全量逐帧轨迹 + 210场蒙特卡洛汇总数组）
- cache/data_slots.json （四组指标、烟层时间差、Hero Case 精确时间戳、1s/3s/5s 反应延迟断崖数据）
"""

from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

import numpy as np

# ==============================================================================
# 1. 场景几何与物理常量（标准住宅乘客电梯）
# ==============================================================================
CAR_W = 1.60          # 轿厢宽度 (m)，x ∈ [0, 1.60]
CAR_D = 1.50          # 轿厢深度 (m)，y ∈ [0, 1.50]，y=0 为前侧门墙，y=1.50 为后墙
CAR_H = 2.30          # 轿厢净高 (m)，z ∈ [0, 2.30]
CAR_AREA = CAR_W * CAR_D       # 2.40 m²
CAR_VOL = CAR_AREA * CAR_H     # 5.52 m³

DOOR_W = 0.90         # 前侧中分电梯门净宽 (m)，x ∈ [0.35, 1.25]
DOOR_PASSABLE_GAP = 0.45  # 可供成人快速冲出的最小门缝宽度 (m)
DOOR_CENTER_X = 0.80

FLOOR_H = 3.00        # 住宅标准层高 (m)
ELEV_V_MAX = 1.75     # 电梯额定运行速度 (m/s)
ELEV_A_ACC = 0.90     # 平顺启动加速度 (m/s²)
ELEV_A_DEC = 0.85     # 平顺制动减速度 (m/s²)

# 关键点位坐标 (x, y)
EBIKE_XY = np.array([1.25, 0.45], dtype=np.float64)    # 前右角 E-Bike 锂电池包
COP_XY = np.array([0.22, 0.08], dtype=np.float64)      # 前左门旁楼层操纵盘 (COP) 墙面位置
COP_REACH_XY = np.array([0.28, 0.24], dtype=np.float64)  # 伸手拍键时的身体中心站位（合法轿厢内）
TARGET_INIT_XY = np.array([0.55, 1.05], dtype=np.float64)  # 主角 Target #01 初始位置
PEER2_INIT_XY = np.array([0.32, 0.72], dtype=np.float64)   # 背景乘客 #02
PEER3_INIT_XY = np.array([0.98, 1.18], dtype=np.float64)   # 背景乘客 #03

CORNER_A_XY = np.array([0.25, 1.30], dtype=np.float64)     # Group A 缩角落位置
FIGHT_B_XY = np.array([1.02, 0.56], dtype=np.float64)      # Group B 上前推车/扑救位置
WAIT_C_XY = np.array([0.35, 0.96], dtype=np.float64)       # Group C 拍键后直立门左前等待位（与 D 站位几乎同源对照）
WAIT_D_XY = np.array([0.32, 0.96], dtype=np.float64)       # Group D 拍键后左中靠门背对贴地预备位
EXIT_GOAL_XY = np.array([0.80, -0.35], dtype=np.float64)   # 轿厢门外走廊安全目标点

Z_HEAD_STAND = 1.55   # 直立呼吸/头部高度 (m)
Z_HEAD_FIGHT = 1.30   # 弯腰推车/扑救头部高度 (m)
Z_HEAD_LOW = 0.55     # 贴地低姿蜷缩呼吸高度 (m)

FPS = 60
DT = 1.0 / FPS
T_MAX = 35.0
N_STEPS = int(round(T_MAX * FPS)) + 1  # 2101 帧（0.0s ~ 35.0s）

SIGMA_SB = 5.670374419e-11  # Stefan-Boltzmann 常数 [kW / (m²·K⁴)]
T_AMB_C = 25.0              # 初始环境温度 (°C)
T_AMB_K = T_AMB_C + 273.15
RHO_AMB = 1.184             # 25°C 空气密度 (kg/m³)
CP_AIR = 1.005              # 空气定压比热 (kJ/(kg·K))

FED_INCAP_THRESH = 1.0      # ISO 13571 失能阈值
FED_SAFE_CLEAN_THRESH = 0.35  # 安全无重伤阈值
JET_CONTACT_INCAP_S = 1.20  # 直触高温射流核心超过 1.2s 判定失能/重伤

BASE_MASTER_SEED = 20260707
N_SEEDS = 30

# 姿态编码（供 Phase 2 动画渲染读取）
POSTURE_STAND = 0
POSTURE_MOVE_COP = 1
POSTURE_FIGHT = 2
POSTURE_LOW_CROUCH = 3
POSTURE_SPRINT_EXIT = 4
POSTURE_INCAP = 5
POSTURE_ESCAPED = 6

# 状态码
STATUS_ALIVE = 0
STATUS_ESCAPED = 1
STATUS_INCAP = 2


# ==============================================================================
# 2. 环境随机场景定义（同源平行宇宙共享）
# ==============================================================================
@dataclass
class ScenarioEnv:
    seed_idx: int
    seed_val: int
    target_floor: int       # 初始目标楼层 U(8, 15)
    t_ign: float            # 射流爆燃点燃时刻 U(2.5, 4.5) s
    q_vent_0: float         # 泄压初期 HRR (kW)
    q_vent_1: float         # 泄压末期 HRR (kW)
    q_peak: float           # 爆燃峰值 HRR U(180, 320) kW
    t_ramp: float           # 爆燃攀升至峰值时间 U(4.0, 7.0) s
    r_jet_max: float        # 有效致命射流最大半径 U(0.85, 1.25) m
    t_brake_release: float  # 1楼起步抱闸释放时间 (s)
    t_leveling: float       # 平层解锁停稳时间 (s)
    door_open_speed: float  # 中分门双侧总开缝速度 (m/s)
    door_lock_delay: float  # 到层平层后门锁脱扣延迟 (s)
    wall_loss_coeff: float  # 轿厢壁等效综合散热系数 (kW/(m²·K))
    hf_yield_mult: float    # 电解液 HF/CO 毒性波动系数 (0.90~1.12)
    # 反应时间随机样本（每组在各自指定区间抽取，固定于同一 seed）
    t_react_a: float        # Group A 发觉退角落反应时间
    t_react_b: float        # Group B 冲去推车/扑救反应时间
    t_fight_b: float        # Group B 推车/扑救耗时 U(2.0, 4.0) s
    b_door_jam_prob_u: float  # Group B 车体卡门均匀随机数
    t_react_c: float        # Group C 拍近层键反应时间 U(0.8, 1.6) s
    t_react_d: float        # Group D 拍近层键+低姿反应时间 U(0.6, 1.4) s


def generate_scenarios(n_seeds: int = N_SEEDS, master_seed: int = BASE_MASTER_SEED) -> List[ScenarioEnv]:
    """生成 30 组固定随机种子的环境场景，确保 100% 可复现。"""
    master_rng = np.random.default_rng(master_seed)
    seed_vals = master_rng.integers(100000, 9999999, size=n_seeds)
    scenarios: List[ScenarioEnv] = []
    for idx, sval in enumerate(seed_vals):
        rng = np.random.default_rng(int(sval))
        env = ScenarioEnv(
            seed_idx=idx,
            seed_val=int(sval),
            target_floor=int(rng.integers(8, 16)),       # 8~15 楼
            t_ign=float(rng.uniform(2.5, 4.5)),          # 2.5~4.5 s
            q_vent_0=float(rng.uniform(5.0, 7.5)),       # 5~7.5 kW
            q_vent_1=float(rng.uniform(12.0, 15.0)),     # 12~15 kW
            q_peak=float(rng.uniform(180.0, 320.0)),     # 180~320 kW
            t_ramp=float(rng.uniform(4.0, 7.0)),         # 4~7 s
            r_jet_max=float(rng.uniform(0.85, 1.25)),    # 0.85~1.25 m
            t_brake_release=float(rng.uniform(0.05, 0.18)),
            t_leveling=float(rng.uniform(0.75, 1.05)),
            door_open_speed=float(rng.uniform(0.40, 0.52)),  # 0.45m 需 0.87~1.12s
            door_lock_delay=float(rng.uniform(0.48, 0.68)),
            wall_loss_coeff=float(rng.uniform(0.018, 0.028)),
            hf_yield_mult=float(rng.uniform(0.90, 1.12)),
            t_react_a=float(rng.uniform(0.8, 1.6)),
            t_react_b=float(rng.uniform(0.7, 1.5)),
            t_fight_b=float(rng.uniform(2.0, 4.0)),
            b_door_jam_prob_u=float(rng.uniform(0.0, 1.0)),
            t_react_c=float(rng.uniform(0.8, 1.6)),
            t_react_d=float(rng.uniform(0.6, 1.4)),
        )
        scenarios.append(env)
    return scenarios


# ==============================================================================
# 3. 电梯运动学子系统
# ==============================================================================
class ElevatorKinematics:
    """精确 1D 梯形速度曲线电梯运动学，支持动态拍下近层楼层键重规划停靠层。"""

    def __init__(self, env: ScenarioEnv):
        self.env = env
        self.z = 0.0             # 当前轿厢底板高度 (m)，1 楼 = 0.0m
        self.v = 0.0             # 当前上升速度 (m/s)
        self.stop_floor = env.target_floor
        self.phase = "HOLD_START"  # HOLD_START -> MOVING -> LEVELING -> DOOR_DELAY -> DOOR_OPENING -> DOOR_OPEN
        self.phase_timer = 0.0
        self.door_gap = 0.0
        self.door_jammed = False
        self.door_jam_max_gap = DOOR_W
        self.door_passable_time: Optional[float] = None
        self.stopped_time: Optional[float] = None
        self.near_call_registered = False

    def register_nearest_floors(self) -> int:
        """按下所有临近楼层键：依据当前高度与制动距离，锁定物理可达的最近停靠楼层。"""
        if self.near_call_registered or self.phase in ("LEVELING", "DOOR_DELAY", "DOOR_OPENING", "DOOR_OPEN"):
            return self.stop_floor
        self.near_call_registered = True
        # 最小安全制动距离（含 S 曲线加加速 Jerk 过渡与平层换速余量 0.35m）
        d_stop = (self.v * self.v) / (2.0 * ELEV_A_DEC) + 0.35
        min_z = self.z + d_stop
        # 楼层 f 对应高度 (f - 1) * FLOOR_H，最低可停 2 楼
        nearest_f = max(2, int(math.ceil(min_z / FLOOR_H)) + 1)
        if nearest_f < self.stop_floor:
            self.stop_floor = nearest_f
        return self.stop_floor

    def apply_bike_door_jam(self) -> None:
        """模拟 Group B 将着火电瓶车推向门洞导致的车体卡门/光幕受阻。"""
        self.door_jammed = True
        # 车把/车轮卡死中分门在 0.26~0.36m（小于 0.45m 成人快速逃生通道）
        self.door_jam_max_gap = 0.30

    def step(self, t: float, dt: float) -> None:
        target_z = (self.stop_floor - 1) * FLOOR_H

        if self.phase == "HOLD_START":
            self.phase_timer += dt
            if self.phase_timer >= self.env.t_brake_release:
                self.phase = "MOVING"
                self.phase_timer = 0.0

        elif self.phase == "MOVING":
            dist_rem = target_z - self.z
            d_brake = (self.v * self.v) / (2.0 * ELEV_A_DEC)
            if dist_rem <= 0.005:
                self.z = target_z
                self.v = 0.0
                self.phase = "LEVELING"
                self.phase_timer = 0.0
                self.stopped_time = t
            elif dist_rem <= d_brake + 0.02:
                # 精确平顺减速至目标楼层
                req_dec = (self.v * self.v) / max(2.0 * dist_rem, 1e-4)
                req_dec = min(max(req_dec, ELEV_A_DEC * 0.8), ELEV_A_DEC * 1.35)
                self.v = max(0.0, self.v - req_dec * dt)
                self.z = min(target_z, self.z + self.v * dt)
                if self.v <= 0.01 and (target_z - self.z) <= 0.03:
                    self.z = target_z
                    self.v = 0.0
                    self.phase = "LEVELING"
                    self.phase_timer = 0.0
                    self.stopped_time = t
            else:
                # 加速至额定速度并匀速巡航
                self.v = min(ELEV_V_MAX, self.v + ELEV_A_ACC * dt)
                self.z = min(target_z, self.z + self.v * dt)

        elif self.phase == "LEVELING":
            self.phase_timer += dt
            if self.phase_timer >= self.env.t_leveling:
                self.phase = "DOOR_DELAY"
                self.phase_timer = 0.0

        elif self.phase == "DOOR_DELAY":
            self.phase_timer += dt
            if self.phase_timer >= self.env.door_lock_delay:
                self.phase = "DOOR_OPENING"
                self.phase_timer = 0.0

        elif self.phase == "DOOR_OPENING":
            max_gap = self.door_jam_max_gap if self.door_jammed else DOOR_W
            self.door_gap = min(max_gap, self.door_gap + self.env.door_open_speed * dt)
            if self.door_passable_time is None and self.door_gap >= DOOR_PASSABLE_GAP:
                self.door_passable_time = t
            if self.door_gap >= max_gap - 1e-6:
                self.phase = "DOOR_OPEN"

        elif self.phase == "DOOR_OPEN":
            pass

    @property
    def current_floor_float(self) -> float:
        return 1.0 + self.z / FLOOR_H


# ==============================================================================
# 4. 锂电池热失控 + 双区烟层沉降 + ISO 13571 FED 物理内核
# ==============================================================================
def compute_hrr_and_jet(t: float, env: ScenarioEnv) -> Tuple[float, float]:
    """计算 t 时刻热释放速率 HRR(kW) 与射流有效最大水平半径 R_jet(m)。"""
    if t <= env.t_ign:
        # 阶段 1：泄压白烟期，HRR 维持 5~15 kW，尚无明火射流
        frac = max(0.0, t / max(env.t_ign, 1e-6))
        hrr = env.q_vent_0 + (env.q_vent_1 - env.q_vent_0) * (frac ** 1.4)
        return hrr, 0.0
    else:
        # 阶段 2：射流爆燃期，超快 S 型曲线在 t_ramp (4~7s) 内攀升至 Q_peak (180~320 kW)
        dt_ign = t - env.t_ign
        tau = dt_ign / env.t_ramp
        # 归一化 S 型增长：点火后前 1.5~3s 电解液预混气云轰燃爆发（对齐 UL FSRI / FDNY 实测前沿）
        raw_sig = 1.0 / (1.0 + math.exp(-7.5 * (tau - 0.25)))
        sig_0 = 1.0 / (1.0 + math.exp(-7.5 * (0.0 - 0.25)))
        s_norm = max(0.0, (raw_sig - sig_0) / (1.0 - sig_0))
        # 预混气云瞬燃冲量
        flash_boost = 0.28 * (1.0 - math.exp(-dt_ign / 0.30)) * math.exp(-dt_ign / 2.6)
        curve = min(1.0, s_norm + flash_boost)

        # 氧气消耗后轻微平台缓降（锂电正极自产氧，密闭下仍维持 82%~100% 高位）
        if dt_ign > env.t_ramp + 6.0:
            decay = max(0.80, 1.0 - 0.012 * (dt_ign - env.t_ramp - 6.0))
        else:
            decay = 1.0

        hrr = env.q_vent_1 + (env.q_peak - env.q_vent_1) * curve * decay
        # 射流火焰半径随热释放率迅速展开
        jet_scale = min(1.0, (max(0.0, hrr - env.q_vent_1) / max(0.55 * env.q_peak, 1.0)) ** 0.42)
        r_jet = env.r_jet_max * jet_scale
        return hrr, r_jet


@dataclass
class RunResult:
    group_id: str
    seed_idx: int
    seed_val: int
    outcome: str            # "ESCAPED" or "INCAPACITATED"
    safe_clean: bool        # ESCAPED 且最终 FED < 0.35
    outcome_time: float     # 失能时刻或冲出轿厢时刻 (s)
    stop_floor: int
    door_passable_time: Optional[float]
    fed_at_door_open: Optional[float]
    final_fed: float
    final_fed_thermal: float
    final_fed_toxic: float
    incap_cause: str        # "NONE", "THERMAL", "TOXIC", "JET_CORE"
    door_jammed: bool
    t_smoke_engulf_stand: float   # 烟层界面 z_int 首次降至 1.55m 的时刻 (s)
    t_smoke_engulf_low: float     # 烟层界面 z_int 首次降至 0.55m 的时刻 (s)
    peak_t_upper: float           # 本场最高上层烟气温度 (°C)
    mean_t_lower_6_9s: float      # 6~9s 下层温度均值 (°C)
    # 若 record_frames=True 则保存 60fps 全量数组（用于 Hero Case 缓存）
    frames: Dict[str, np.ndarray] = field(default_factory=dict)


def _move_towards(pos: np.ndarray, goal: np.ndarray, speed: float, dt: float) -> Tuple[np.ndarray, bool]:
    """2D 匀速朝目标点移动，返回 (新位置, 是否到达)。"""
    diff = goal - pos
    dist = float(np.linalg.norm(diff))
    step_d = speed * dt
    if dist <= step_d + 1e-6:
        return goal.copy(), True
    return pos + (diff / dist) * step_d, False


def _clamp_in_car(pos: np.ndarray, allow_exit: bool) -> np.ndarray:
    """约束乘客在轿厢物理边界内（允许逃生时可穿过门洞 x∈[0.42, 1.18]）。"""
    x = float(np.clip(pos[0], 0.16, CAR_W - 0.16))
    if allow_exit and (0.38 <= x <= 1.22):
        y = float(np.clip(pos[1], -0.45, CAR_D - 0.16))
    else:
        y = float(np.clip(pos[1], 0.16, CAR_D - 0.16))
    # 避免身体穿模进入电瓶车占用区（半径 0.20m）
    dx = x - EBIKE_XY[0]
    dy = y - EBIKE_XY[1]
    d = math.hypot(dx, dy)
    if d < 0.22 and d > 1e-6:
        x = EBIKE_XY[0] + dx / d * 0.22
        y = EBIKE_XY[1] + dy / d * 0.22
    return np.array([x, y], dtype=np.float64)


def run_single_simulation(
    env: ScenarioEnv,
    group_id: str,
    forced_delay: Optional[float] = None,
    record_frames: bool = False,
) -> RunResult:
    """
    运行单场 35.0s / 60fps 电梯锂电池热失控物理仿真。
    group_id: 'A', 'B', 'C', 'D', 或延迟断崖测试 'D_DELAY_1S', 'D_DELAY_3S', 'D_DELAY_5S'
    """
    is_delay_test = group_id.startswith("D_DELAY_")
    base_group = "D" if is_delay_test else group_id

    elev = ElevatorKinematics(env)

    # 双区烟层状态变量
    z_int = CAR_H           # 烟层界面高度 (m)
    t_upper = T_AMB_C       # 上层烟气温度 (°C)
    t_lower = T_AMB_C       # 下层相对低温区温度 (°C)
    co_mass_u = 0.0         # 上层 CO 累积质量 (g)
    hf_mass_u = 0.0         # 上层 HF 累积质量 (g)
    co_upper = 0.0          # 上层 CO 浓度 (ppm)
    hf_upper = 0.0          # 上层 HF 浓度 (ppm)

    # 主角 Target #01 状态
    pos = TARGET_INIT_XY.copy()
    z_head = Z_HEAD_STAND
    facing_rad = math.atan2(EBIKE_XY[1] - pos[1], EBIKE_XY[0] - pos[0])
    posture = POSTURE_STAND
    status = STATUS_ALIVE

    # 2 名背景乘客位置（自然向远火侧后撤，仅供可视化轨迹丰富度）
    p2_pos = PEER2_INIT_XY.copy()
    p3_pos = PEER3_INIT_XY.copy()

    # 动作状态机变量
    if base_group == "A":
        t_react = env.t_react_a
    elif base_group == "B":
        t_react = env.t_react_b
    elif base_group == "C":
        t_react = env.t_react_c
    else:
        t_react = forced_delay if forced_delay is not None else env.t_react_d

    pressed_cop = False
    b_stage = "IDLE"        # IDLE -> APPROACH -> FIGHT -> RETREAT_COP -> WAIT
    b_fight_timer = 0.0
    cd_stage = "IDLE"       # IDLE -> TO_COP -> TO_WAIT -> WAIT

    # ISO 13571 FED 累积变量
    fed_thermal = 0.0
    fed_toxic = 0.0
    fed_total = 0.0
    t_jet_contact = 0.0
    incap_cause = "NONE"
    outcome_time: Optional[float] = None
    fed_at_door_open: Optional[float] = None

    t_smoke_stand: Optional[float] = None
    t_smoke_low: Optional[float] = None
    peak_t_upper = T_AMB_C
    t_lower_6_9_samples: List[float] = []

    # 帧录制缓冲
    if record_frames:
        f_pos = np.zeros((N_STEPS, 2), dtype=np.float32)
        f_z_head = np.zeros(N_STEPS, dtype=np.float32)
        f_facing = np.zeros(N_STEPS, dtype=np.float32)
        f_posture = np.zeros(N_STEPS, dtype=np.int32)
        f_peers = np.zeros((N_STEPS, 2, 2), dtype=np.float32)
        f_car_z = np.zeros(N_STEPS, dtype=np.float32)
        f_car_floor = np.zeros(N_STEPS, dtype=np.float32)
        f_door_gap = np.zeros(N_STEPS, dtype=np.float32)
        f_hrr = np.zeros(N_STEPS, dtype=np.float32)
        f_r_jet = np.zeros(N_STEPS, dtype=np.float32)
        f_z_int = np.zeros(N_STEPS, dtype=np.float32)
        f_t_upper = np.zeros(N_STEPS, dtype=np.float32)
        f_t_lower = np.zeros(N_STEPS, dtype=np.float32)
        f_co_upper = np.zeros(N_STEPS, dtype=np.float32)
        f_hf_upper = np.zeros(N_STEPS, dtype=np.float32)
        f_q_rad = np.zeros(N_STEPS, dtype=np.float32)
        f_fed_th = np.zeros(N_STEPS, dtype=np.float32)
        f_fed_tx = np.zeros(N_STEPS, dtype=np.float32)
        f_fed_tot = np.zeros(N_STEPS, dtype=np.float32)
        f_status = np.zeros(N_STEPS, dtype=np.int32)

    for step_i in range(N_STEPS):
        t = step_i * DT

        # ----------------------------------------------------------------------
        # Step A: 火源热释放与定向射流计算
        # ----------------------------------------------------------------------
        hrr, r_jet = compute_hrr_and_jet(t, env)
        chi_r = 0.30
        q_conv = (1.0 - chi_r) * hrr

        # ----------------------------------------------------------------------
        # Step B: 双区烟层沉降与热质传递（Two-Zone Model）
        # ----------------------------------------------------------------------
        # 1) 烟层体积沉降速度：泄压高速喷射羽流 + Zukoski 浮力卷吸羽流 + 热膨胀压迫
        h_clear = max(z_int - 0.18, 0.02)
        if t <= env.t_ign:
            # 锂电泄压白烟高速喷发（高速气溶胶喷射在 2.5~4.5s 内把顶棚烟层压至 ~1.50~1.75m）
            v_dot_vent = 0.36 + 0.016 * hrr  # m³/s（含卷吸空气）
            v_dot_plume = v_dot_vent * (h_clear / 2.12) ** 0.42
        else:
            # 爆燃浮力羽流卷吸 + 密闭窄腔热气体膨胀向下压迫（z_int 约在 8.2~9.5s 压过 0.55m，最终逼近 0.20m）
            m_plume = 0.071 * (max(q_conv, 1.0) ** (1.0 / 3.0)) * (h_clear ** (5.0 / 3.0))
            rho_hot = RHO_AMB * (T_AMB_K / max(t_upper + 273.15, T_AMB_K))
            v_dot_plume = (m_plume / max(rho_hot, 0.32)) * 0.72 + 0.48 * (h_clear / 2.12) ** 0.50

        # 若电梯门已打开，门洞上部排烟抵消部分下沉速率
        if elev.door_gap > 0.05:
            vent_factor = elev.door_gap / DOOR_W
            # 门洞排烟流（孔口浮力溢出），可把烟层维持在较低平衡位而非继续压死地板
            v_dot_spill = 0.60 * vent_factor * max(0.0, 1.95 - z_int)
            v_dot_net = max(-0.14, v_dot_plume - v_dot_spill)
        else:
            v_dot_net = v_dot_plume

        dz_int = -(v_dot_net / CAR_AREA) * DT
        z_int = float(np.clip(z_int + dz_int, 0.20, CAR_H))

        if t_smoke_stand is None and z_int <= Z_HEAD_STAND:
            t_smoke_stand = t
        if t_smoke_low is None and z_int <= Z_HEAD_LOW:
            t_smoke_low = t

        # 2) 上层烟气温度 T_upper 能量守恒（真实 5.52m³ 窄腔上层低密度热气热容，爆燃后 2~4s 飙升至 350~620°C）
        h_u = max(CAR_H - z_int, 0.20)
        v_u = CAR_AREA * h_u
        rho_u = RHO_AMB * (T_AMB_K / (t_upper + 273.15))
        # 5.52 m³ 窄腔热烟气存在顶棚强分层，上层有效受热核心热容约为均质体积热容的 0.45 倍
        eff_heat_cap = max(0.45 * v_u * rho_u * CP_AIR, 0.32)  # kJ/K

        # 上层接触壁面面积（顶板 2.40 m² + 四周上层侧壁）
        a_wall_u = CAR_AREA + 2.0 * (CAR_W + CAR_D) * (CAR_H - z_int)
        q_loss_wall = env.wall_loss_coeff * a_wall_u * (t_upper - T_AMB_C)
        # 门开后向走廊散热溢出
        q_loss_door = 0.0
        if elev.door_gap > 0.05:
            q_loss_door = 0.22 * (elev.door_gap / DOOR_W) * (t_upper - T_AMB_C)
        # 卷吸冷空气升温吸热
        q_entrain = 0.09 * max(v_dot_plume, 0.0) * RHO_AMB * CP_AIR * max(0.0, t_upper - t_lower)

        dt_u = ((q_conv - q_loss_wall - q_loss_door - q_entrain) / eff_heat_cap) * DT
        t_upper = float(np.clip(t_upper + dt_u, T_AMB_C, 620.0))
        if t_upper > peak_t_upper:
            peak_t_upper = t_upper

        # 3) 下层相对低温区温度 T_lower（受上层向下辐射 + 界面微量混合加热，前 6~9s 维持 35~95°C）
        q_down_rad_floor = 0.72 * SIGMA_SB * ((t_upper + 273.15) ** 4 - (t_lower + 273.15) ** 4)
        mix_rate = 0.032 if z_int > 0.65 else (0.08 + 0.16 * max(0.0, 0.65 - z_int) / 0.45)
        cool_door = 0.45 * (elev.door_gap / DOOR_W) * (t_lower - T_AMB_C)
        t_lower_target_drive = (q_down_rad_floor * 0.42 + mix_rate * (t_upper - t_lower) - cool_door)
        t_lower_hi = max(T_AMB_C, t_upper * 0.85)
        t_lower = float(np.clip(t_lower + t_lower_target_drive * DT, T_AMB_C, t_lower_hi))
        if 6.0 <= t <= 9.0:
            t_lower_6_9_samples.append(t_lower)

        # 4) 有毒气体浓度（CO 与 HF 混合毒性代理，对齐 UL FSRI 500Wh 锂电热失控实测产率）
        if t <= env.t_ign:
            # 泄压白烟期：电解液汽化释放 HF 气溶胶与 CO
            co_gen_gs = 0.85 * (hrr / 10.0) * env.hf_yield_mult
            hf_gen_gs = 0.10 * (hrr / 10.0) * env.hf_yield_mult
        else:
            # 爆燃期：每 100 kW 产生约 3.2 g/s CO 及 0.30 g/s 氟化氢 HF
            co_gen_gs = 3.20 * (hrr / 100.0) * env.hf_yield_mult
            hf_gen_gs = 0.30 * (hrr / 100.0) * env.hf_yield_mult

        # 门开后部分毒气外泄稀释
        spill_decay = 0.38 * (elev.door_gap / DOOR_W) if elev.door_gap > 0.05 else 0.02
        co_mass_u = max(0.0, co_mass_u + (co_gen_gs - spill_decay * co_mass_u) * DT)
        hf_mass_u = max(0.0, hf_mass_u + (hf_gen_gs - spill_decay * hf_mass_u) * DT)

        # 质量浓度 (g/m³) 换算为体积 ppm（标准摩尔体积按局部温度折算，CO=28g/mol, HF=20g/mol）
        v_gas_eff = max(v_u, 0.90)
        molar_vol_l = 24.45 * ((t_upper + 273.15) / T_AMB_K)
        # ppm = (mass_g / v_m3) * (molar_vol_l / M_g_mol) * 1000
        co_upper = min(45000.0, (co_mass_u / v_gas_eff) * (molar_vol_l / 28.01) * 1000.0)
        hf_upper = min(4000.0, (hf_mass_u / v_gas_eff) * (molar_vol_l / 20.01) * 1000.0)

        # 下层清气区仅含微量渗漏混合（7%~14%）
        lower_leak = 0.07 if z_int > 0.65 else (0.07 + 0.25 * max(0.0, 0.65 - z_int) / 0.45)
        co_lower = co_upper * lower_leak
        hf_lower = hf_upper * lower_leak

        # ----------------------------------------------------------------------
        # Step C: 电梯运动学更新与主角/背景乘客行为状态机
        # ----------------------------------------------------------------------
        elev.step(t, DT)

        # 记录开门可通行瞬间的 FED（门缝刚达到 0.45m 时刻）
        if fed_at_door_open is None and elev.door_passable_time is not None:
            fed_at_door_open = fed_total

        door_passable = elev.door_gap >= DOOR_PASSABLE_GAP

        # 背景乘客简单避火行为（供后续可视化）
        if t >= 0.9:
            p2_goal = np.array([0.24, 0.55]) if not door_passable else np.array([0.65, -0.35])
            p3_goal = np.array([0.45, 1.32]) if not door_passable else np.array([0.85, -0.35])
            p2_pos, _ = _move_towards(p2_pos, p2_goal, 1.1, DT)
            p3_pos, _ = _move_towards(p3_pos, p3_goal, 1.0, DT)
            p2_pos = _clamp_in_car(p2_pos, door_passable)
            p3_pos = _clamp_in_car(p3_pos, door_passable)

        rad_shield_coeff = 1.0  # 默认无背对护头辐射衰减

        if status == STATUS_ALIVE:
            if base_group == "A":
                # Group A：本能退缩角落，直立捂嘴干等目标楼层
                if door_passable:
                    posture = POSTURE_SPRINT_EXIT
                    z_head = Z_HEAD_STAND
                    pos, _ = _move_towards(pos, EXIT_GOAL_XY, 1.50, DT)
                    facing_rad = math.atan2(EXIT_GOAL_XY[1] - pos[1], EXIT_GOAL_XY[0] - pos[0])
                elif t >= t_react:
                    posture = POSTURE_STAND
                    z_head = Z_HEAD_STAND
                    pos, _ = _move_towards(pos, CORNER_A_XY, 1.35, DT)
                    facing_rad = math.atan2(EBIKE_XY[1] - pos[1], EBIKE_XY[0] - pos[0])
                else:
                    posture = POSTURE_STAND
                    z_head = Z_HEAD_STAND

            elif base_group == "B":
                # Group B：盲区① 试图推车/扑救
                if door_passable and b_stage in ("RETREAT_COP", "WAIT"):
                    posture = POSTURE_SPRINT_EXIT
                    z_head = Z_HEAD_STAND
                    pos, _ = _move_towards(pos, EXIT_GOAL_XY, 1.45, DT)
                    facing_rad = math.atan2(EXIT_GOAL_XY[1] - pos[1], EXIT_GOAL_XY[0] - pos[0])
                elif t < t_react:
                    posture = POSTURE_STAND
                    z_head = Z_HEAD_STAND
                else:
                    if b_stage == "IDLE":
                        b_stage = "APPROACH"
                    if b_stage == "APPROACH":
                        posture = POSTURE_FIGHT
                        z_head = Z_HEAD_FIGHT
                        pos, arrived = _move_towards(pos, FIGHT_B_XY, 1.45, DT)
                        facing_rad = math.atan2(EBIKE_XY[1] - pos[1], EBIKE_XY[0] - pos[0])
                        if arrived:
                            b_stage = "FIGHT"
                            b_fight_timer = 0.0
                    elif b_stage == "FIGHT":
                        posture = POSTURE_FIGHT
                        z_head = Z_HEAD_FIGHT
                        facing_rad = math.atan2(EBIKE_XY[1] - pos[1], EBIKE_XY[0] - pos[0])
                        b_fight_timer += DT
                        # 试图拖拽电瓶车向门边，若超过 1.2s 有 65% 概率造成车体卡门
                        if b_fight_timer >= 1.2 and (not elev.door_jammed) and (env.b_door_jam_prob_u < 0.65):
                            elev.apply_bike_door_jam()
                        if b_fight_timer >= env.t_fight_b:
                            b_stage = "RETREAT_COP"
                    elif b_stage == "RETREAT_COP":
                        posture = POSTURE_MOVE_COP
                        z_head = Z_HEAD_STAND
                        pos, arrived = _move_towards(pos, COP_REACH_XY, 1.50, DT)
                        facing_rad = math.atan2(COP_XY[1] - pos[1], COP_XY[0] - pos[0])
                        if arrived:
                            elev.register_nearest_floors()
                            pressed_cop = True
                            b_stage = "WAIT"
                    elif b_stage == "WAIT":
                        posture = POSTURE_STAND
                        z_head = Z_HEAD_STAND
                        pos, _ = _move_towards(pos, WAIT_C_XY, 1.35, DT)
                        facing_rad = math.atan2(EBIKE_XY[1] - pos[1], EBIKE_XY[0] - pos[0])

            elif base_group == "C":
                # Group C：盲区② 拍近层键但直立面朝火源硬扛
                if door_passable and pressed_cop:
                    posture = POSTURE_SPRINT_EXIT
                    z_head = Z_HEAD_STAND
                    pos, _ = _move_towards(pos, EXIT_GOAL_XY, 1.60, DT)
                    facing_rad = math.atan2(EXIT_GOAL_XY[1] - pos[1], EXIT_GOAL_XY[0] - pos[0])
                elif t < t_react:
                    posture = POSTURE_STAND
                    z_head = Z_HEAD_STAND
                else:
                    if cd_stage == "IDLE":
                        cd_stage = "TO_COP"
                    if cd_stage == "TO_COP":
                        posture = POSTURE_MOVE_COP
                        z_head = Z_HEAD_STAND
                        pos, arrived = _move_towards(pos, COP_REACH_XY, 1.55, DT)
                        facing_rad = math.atan2(COP_XY[1] - pos[1], COP_XY[0] - pos[0])
                        if arrived:
                            elev.register_nearest_floors()
                            pressed_cop = True
                            cd_stage = "TO_WAIT"
                    elif cd_stage == "TO_WAIT":
                        posture = POSTURE_STAND
                        z_head = Z_HEAD_STAND
                        pos, arrived = _move_towards(pos, WAIT_C_XY, 1.45, DT)
                        facing_rad = math.atan2(EBIKE_XY[1] - pos[1], EBIKE_XY[0] - pos[0])
                        if arrived:
                            cd_stage = "WAIT"
                    elif cd_stage == "WAIT":
                        posture = POSTURE_STAND
                        z_head = Z_HEAD_STAND
                        facing_rad = math.atan2(EBIKE_XY[1] - pos[1], EBIKE_XY[0] - pos[0])

            elif base_group == "D":
                # Group D（及 1s/3s/5s 反应延迟断崖测试）：拍全临近键 + 背对贴地低姿 0.55m + 门缝>=0.45m 贴地冲出
                if door_passable and pressed_cop:
                    posture = POSTURE_SPRINT_EXIT
                    z_head = Z_HEAD_LOW + 0.10  # 低姿屈身冲刺（0.65m）
                    rad_shield_coeff = 0.72
                    pos, _ = _move_towards(pos, EXIT_GOAL_XY, 1.40, DT)
                    facing_rad = math.atan2(EXIT_GOAL_XY[1] - pos[1], EXIT_GOAL_XY[0] - pos[0])
                elif t < t_react:
                    posture = POSTURE_STAND
                    z_head = Z_HEAD_STAND
                else:
                    if cd_stage == "IDLE":
                        cd_stage = "TO_COP"
                    if cd_stage == "TO_COP":
                        posture = POSTURE_MOVE_COP
                        # 冲向面板时快速屈身拍键（1.10m）
                        z_head = max(1.05, z_head - 1.5 * DT)
                        pos, arrived = _move_towards(pos, COP_REACH_XY, 1.75, DT)
                        facing_rad = math.atan2(COP_XY[1] - pos[1], COP_XY[0] - pos[0])
                        if arrived:
                            elev.register_nearest_floors()
                            pressed_cop = True
                            cd_stage = "TO_WAIT"
                    elif cd_stage == "TO_WAIT":
                        posture = POSTURE_LOW_CROUCH
                        # 拍完键立刻压低身体并退向门左前低姿预备位
                        z_head = max(Z_HEAD_LOW, z_head - 2.4 * DT)
                        rad_shield_coeff = 0.65
                        pos, arrived = _move_towards(pos, WAIT_D_XY, 1.45, DT)
                        # 背对电池方向
                        facing_rad = math.atan2(pos[1] - EBIKE_XY[1], pos[0] - EBIKE_XY[0])
                        if arrived:
                            cd_stage = "WAIT"
                    elif cd_stage == "WAIT":
                        posture = POSTURE_LOW_CROUCH
                        z_head = Z_HEAD_LOW
                        rad_shield_coeff = 0.65  # 严格落实 0.65x 背对火源/护头辐射衰减系数
                        facing_rad = math.atan2(pos[1] - EBIKE_XY[1], pos[0] - EBIKE_XY[0])

            pos = _clamp_in_car(pos, door_passable)

            # ------------------------------------------------------------------
            # Step D: ISO 13571 FED 积分与射流核心接触判定
            # ------------------------------------------------------------------
            # 检查是否已经成功冲出轿厢门线
            if pos[1] <= -0.15 and door_passable:
                status = STATUS_ESCAPED
                posture = POSTURE_ESCAPED
                outcome_time = t
                q_rad_eff = 0.0
            else:
                # 1) 呼吸/头部所处烟层比例（8cm 界面过渡带）
                alpha_smoke = float(np.clip((z_head - (z_int - 0.08)) / 0.16, 0.0, 1.0))
                t_exp = alpha_smoke * t_upper + (1.0 - alpha_smoke) * t_lower
                co_exp = alpha_smoke * co_upper + (1.0 - alpha_smoke) * co_lower
                hf_exp = alpha_smoke * hf_upper + (1.0 - alpha_smoke) * hf_lower

                # 2) 火源点源辐射 + 上层热烟层向下辐射
                r_xy = float(np.linalg.norm(pos - EBIKE_XY))
                # 火焰核心中心高度约 0.65m，三维距离
                r_3d = math.hypot(r_xy, max(0.0, z_head - 0.65))
                q_flame = (chi_r * hrr) / (4.0 * math.pi * max(r_3d, 0.28) ** 2)

                # 上层热烟向下黑体辐射（视角系数：浸入上层 0.85，低姿下层随净空距离衰减至 0.25~0.42）
                f_view = 0.85 * alpha_smoke + (1.0 - alpha_smoke) * float(
                    np.clip(0.24 + 0.28 * (1.0 - max(0.0, z_int - z_head) / 1.50), 0.22, 0.50)
                )
                q_layer = 0.85 * SIGMA_SB * ((t_upper + 273.15) ** 4 - T_AMB_K ** 4) * f_view

                # 3) 定向射流核心直触判定（浮力导致贴地低姿 z=0.55m 处于射流柱下方，水平侵入半径为 0.62x）
                jet_height_factor = 1.0 if z_head >= 1.05 else 0.62
                r_jet_eff = r_jet * jet_height_factor
                in_jet_core = (t > env.t_ign) and (r_xy <= r_jet_eff)
                if in_jet_core:
                    t_jet_contact += DT
                    q_jet_extra = 28.0 * (1.0 - 0.4 * (r_xy / max(r_jet_eff, 0.1)))
                else:
                    q_jet_extra = 0.0

                q_rad_eff = (q_flame + q_layer) * rad_shield_coeff + q_jet_extra

                # 4) ISO 13571 热剂量 FED_thermal（式 8 辐射 + 式 9 对流）
                if q_rad_eff >= 2.2:
                    t_irad_s = 414.0 / (q_rad_eff ** 1.33)
                    dfed_rad = DT / t_irad_s
                else:
                    dfed_rad = 0.0

                if t_exp > 60.0:
                    # ISO 13571 对流高温空气失能时间 t_Iconv [s] = 3e9 * T^(-3.4)
                    t_iconv_s = 3.0e9 * (t_exp ** -3.4)
                    dfed_conv = DT / t_iconv_s
                else:
                    dfed_conv = 0.0

                fed_thermal += (dfed_rad + dfed_conv)

                # 5) ISO 13571 毒性剂量 FED_toxic（CO 窒息 + HF 急性剧毒刺激，含 CO2 换气增强）
                # 密闭热失控 CO2 体积分数约与 CO 成正比，换气加速因子 v_CO2 ∈ [1.0, 2.2]
                v_co2 = min(2.2, 1.0 + 0.000045 * co_exp)
                # 干捂嘴几乎不防 CO/HF，Group A 不获额外减免；HF 剧毒急性致失能基准 ~4200 ppm·s
                dfed_co = (co_exp / 35000.0) * v_co2 * (DT / 60.0)
                dfed_hf = (hf_exp / 4200.0) * v_co2 * DT
                fed_toxic += (dfed_co + dfed_hf)

                fed_total = max(fed_thermal, fed_toxic)

                # 6) 致失能/重伤判据
                if t_jet_contact >= JET_CONTACT_INCAP_S:
                    status = STATUS_INCAP
                    posture = POSTURE_INCAP
                    z_head = 0.28
                    outcome_time = t
                    incap_cause = "JET_CORE"
                elif fed_total >= FED_INCAP_THRESH:
                    status = STATUS_INCAP
                    posture = POSTURE_INCAP
                    z_head = 0.28
                    outcome_time = t
                    incap_cause = "THERMAL" if fed_thermal >= fed_toxic else "TOXIC"
        else:
            q_rad_eff = 0.0

        # ----------------------------------------------------------------------
        # Step E: 帧记录（仅 Hero Case）
        # ----------------------------------------------------------------------
        if record_frames:
            f_pos[step_i] = pos
            f_z_head[step_i] = z_head
            f_facing[step_i] = facing_rad
            f_posture[step_i] = posture
            f_peers[step_i, 0] = p2_pos
            f_peers[step_i, 1] = p3_pos
            f_car_z[step_i] = elev.z
            f_car_floor[step_i] = elev.current_floor_float
            f_door_gap[step_i] = elev.door_gap
            f_hrr[step_i] = hrr
            f_r_jet[step_i] = r_jet
            f_z_int[step_i] = z_int
            f_t_upper[step_i] = t_upper
            f_t_lower[step_i] = t_lower
            f_co_upper[step_i] = co_upper
            f_hf_upper[step_i] = hf_upper
            f_q_rad[step_i] = q_rad_eff
            f_fed_th[step_i] = fed_thermal
            f_fed_tx[step_i] = fed_toxic
            f_fed_tot[step_i] = fed_total
            f_status[step_i] = status

    # 35s 结束时仍未冲出则判定未能逃生（失能）
    if status == STATUS_ALIVE:
        status = STATUS_INCAP
        outcome_time = T_MAX
        incap_cause = "TIMEOUT_TRAPPED"

    outcome_str = "ESCAPED" if status == STATUS_ESCAPED else "INCAPACITATED"
    safe_clean = (status == STATUS_ESCAPED) and (fed_total < FED_SAFE_CLEAN_THRESH)

    frames_dict: Dict[str, np.ndarray] = {}
    if record_frames:
        frames_dict = {
            "pos_xy": f_pos,
            "z_head": f_z_head,
            "facing_rad": f_facing,
            "posture": f_posture,
            "peers_xy": f_peers,
            "car_z": f_car_z,
            "car_floor": f_car_floor,
            "door_gap": f_door_gap,
            "hrr_kw": f_hrr,
            "r_jet": f_r_jet,
            "z_int": f_z_int,
            "t_upper": f_t_upper,
            "t_lower": f_t_lower,
            "co_upper": f_co_upper,
            "hf_upper": f_hf_upper,
            "q_rad_target": f_q_rad,
            "fed_thermal": f_fed_th,
            "fed_toxic": f_fed_tx,
            "fed_total": f_fed_tot,
            "status_code": f_status,
        }

    return RunResult(
        group_id=group_id,
        seed_idx=env.seed_idx,
        seed_val=env.seed_val,
        outcome=outcome_str,
        safe_clean=safe_clean,
        outcome_time=float(outcome_time if outcome_time is not None else T_MAX),
        stop_floor=int(elev.stop_floor),
        door_passable_time=float(elev.door_passable_time) if elev.door_passable_time is not None else None,
        fed_at_door_open=float(fed_at_door_open) if fed_at_door_open is not None else None,
        final_fed=float(fed_total),
        final_fed_thermal=float(fed_thermal),
        final_fed_toxic=float(fed_toxic),
        incap_cause=incap_cause,
        door_jammed=bool(elev.door_jammed),
        t_smoke_engulf_stand=float(t_smoke_stand if t_smoke_stand is not None else T_MAX),
        t_smoke_engulf_low=float(t_smoke_low if t_smoke_low is not None else T_MAX),
        peak_t_upper=float(peak_t_upper),
        mean_t_lower_6_9s=float(np.mean(t_lower_6_9_samples)) if t_lower_6_9_samples else T_AMB_C,
        frames=frames_dict,
    )


# ==============================================================================
# 5. 210 场蒙特卡洛实验主调度、Hero Case 选取与缓存锁死
# ==============================================================================
def summarize_group(results: List[RunResult]) -> Dict:
    n = len(results)
    escaped_list = [r for r in results if r.outcome == "ESCAPED"]
    safe_list = [r for r in results if r.safe_clean]
    incap_list = [r for r in results if r.outcome == "INCAPACITATED"]

    incap_times = [r.outcome_time for r in incap_list]
    esc_times = [r.outcome_time for r in escaped_list]
    door_feds = [r.fed_at_door_open for r in results if r.fed_at_door_open is not None]
    door_times = [r.door_passable_time for r in results if r.door_passable_time is not None]
    final_feds = [r.final_fed for r in results]

    floor_dist: Dict[str, int] = {}
    for r in results:
        k = f"{r.stop_floor}F"
        floor_dist[k] = floor_dist.get(k, 0) + 1

    cause_dist: Dict[str, int] = {}
    for r in incap_list:
        cause_dist[r.incap_cause] = cause_dist.get(r.incap_cause, 0) + 1

    return {
        "n_runs": n,
        "escaped_count": len(escaped_list),
        "escape_rate_pct": round(100.0 * len(escaped_list) / n, 2),
        "safe_clean_count": len(safe_list),
        "safe_clean_rate_pct": round(100.0 * len(safe_list) / n, 2),
        "incap_count": len(incap_list),
        "incap_rate_pct": round(100.0 * len(incap_list) / n, 2),
        "mean_incap_time_s": round(float(np.mean(incap_times)), 2) if incap_times else None,
        "median_incap_time_s": round(float(np.median(incap_times)), 2) if incap_times else None,
        "mean_escape_time_s": round(float(np.mean(esc_times)), 2) if esc_times else None,
        "median_escape_time_s": round(float(np.median(esc_times)), 2) if esc_times else None,
        "mean_fed_at_door_open": round(float(np.mean(door_feds)), 3) if door_feds else None,
        "median_fed_at_door_open": round(float(np.median(door_feds)), 3) if door_feds else None,
        "mean_final_fed": round(float(np.mean(final_feds)), 3),
        "median_final_fed": round(float(np.median(final_feds)), 3),
        "mean_door_passable_time_s": round(float(np.mean(door_times)), 2) if door_times else None,
        "door_jam_count": sum(1 for r in results if r.door_jammed),
        "incap_causes": cause_dist,
        "stop_floor_distribution": dict(sorted(floor_dist.items(), key=lambda kv: int(kv[0][:-1]))),
    }


def select_hero_seed(
    scenarios: List[ScenarioEnv],
    main_results: Dict[str, List[RunResult]],
) -> int:
    """
    从 30 组同源种子中选出最具戏剧反差且各项指标贴近各组中位数的 Hero Seed：
    优先条件：Group A 失能、Group B 失能（早于 A）、Group C 失能（开门前后惜败更佳）、Group D 安全无重伤逃生。
    """
    med_t_ign = float(np.median([s.t_ign for s in scenarios]))
    med_q_peak = float(np.median([s.q_peak for s in scenarios]))

    med_incap_a = float(np.median([r.outcome_time for r in main_results["A"] if r.outcome == "INCAPACITATED"] or [10.0]))
    med_incap_b = float(np.median([r.outcome_time for r in main_results["B"] if r.outcome == "INCAPACITATED"] or [6.0]))
    med_incap_c = float(np.median([r.outcome_time for r in main_results["C"] if r.outcome == "INCAPACITATED"] or [8.0]))
    med_esc_d = float(np.median([r.outcome_time for r in main_results["D"] if r.outcome == "ESCAPED"] or [7.0]))
    med_fed_d = float(np.median([r.final_fed for r in main_results["D"] if r.outcome == "ESCAPED"] or [0.20]))

    best_idx = 0
    best_score = 1e9

    for i, env in enumerate(scenarios):
        ra = main_results["A"][i]
        rb = main_results["B"][i]
        rc = main_results["C"][i]
        rd = main_results["D"][i]

        # 戏剧反差硬/软罚分
        penalty = 0.0
        if ra.outcome != "INCAPACITATED":
            penalty += 50.0
        if rb.outcome != "INCAPACITATED":
            penalty += 50.0
        if rc.outcome != "INCAPACITATED":
            penalty += 30.0
        if not rd.safe_clean:
            penalty += 60.0 if rd.outcome != "ESCAPED" else 20.0
        if rb.outcome_time >= ra.outcome_time:
            penalty += 15.0
        # C 组在接近开门时倒下更具悲剧反差（体现“只差一步却因直立硬扛倒下”）
        if rc.outcome == "INCAPACITATED" and rc.door_passable_time is not None:
            if rc.outcome_time > rc.door_passable_time:
                penalty += 2.0

        # 中位数贴合度距离
        dist = (
            abs(env.t_ign - med_t_ign) / 1.0
            + abs(env.q_peak - med_q_peak) / 60.0
            + abs(ra.outcome_time - med_incap_a) / 2.0
            + abs(rb.outcome_time - med_incap_b) / 1.5
            + abs(rc.outcome_time - med_incap_c) / 1.5
            + abs(rd.outcome_time - med_esc_d) / 1.0
            + abs(rd.final_fed - med_fed_d) / 0.15
        )
        total_score = penalty + dist
        if total_score < best_score:
            best_score = total_score
            best_idx = i

    return best_idx


def main() -> None:
    base_dir = os.path.dirname(os.path.abspath(__file__))
    cache_dir = os.path.join(base_dir, "cache")
    os.makedirs(cache_dir, exist_ok=True)

    scenarios = generate_scenarios(N_SEEDS, BASE_MASTER_SEED)

    # 1. 运行主实验 4 组 × 30 种子 = 120 场
    main_groups = ["A", "B", "C", "D"]
    main_results: Dict[str, List[RunResult]] = {g: [] for g in main_groups}
    for env in scenarios:
        for g in main_groups:
            main_results[g].append(run_single_simulation(env, g, record_frames=False))

    # 2. 运行反应延迟断崖附加测试 3 档 × 30 种子 = 90 场
    delay_specs = [("D_DELAY_1S", 1.0), ("D_DELAY_3S", 3.0), ("D_DELAY_5S", 5.0)]
    delay_results: Dict[str, List[RunResult]] = {k: [] for k, _ in delay_specs}
    for env in scenarios:
        for k, delay_s in delay_specs:
            delay_results[k].append(run_single_simulation(env, k, forced_delay=delay_s, record_frames=False))

    # 3. 选出 Hero Case 并重跑 60fps 全量逐帧录制（严格同源随机种子）
    hero_idx = select_hero_seed(scenarios, main_results)
    hero_env = scenarios[hero_idx]
    hero_runs: Dict[str, RunResult] = {}
    for g in main_groups:
        hero_runs[g] = run_single_simulation(hero_env, g, record_frames=True)

    # 4. 统计烟层吞没时间差（以 Group A 全程闭门至高楼层的无干扰双区沉降作为基准测量）
    stand_engulf_times = [r.t_smoke_engulf_stand for r in main_results["A"]]
    low_engulf_times = [r.t_smoke_engulf_low for r in main_results["A"]]
    engulf_diffs = [lo - st for st, lo in zip(stand_engulf_times, low_engulf_times)]
    peak_t_uppers = [r.peak_t_upper for r in main_results["A"]]
    t_lower_6_9s = [r.mean_t_lower_6_9s for r in main_results["A"]]

    # 5. 写入 cache/ep07_elevator_fire_hero_cache.npz
    t_arr = np.arange(N_STEPS, dtype=np.float32) * np.float32(DT)
    npz_payload: Dict[str, np.ndarray] = {
        "fps": np.int32(FPS),
        "dt": np.float32(DT),
        "t": t_arr,
        "hero_seed_idx": np.int32(hero_idx),
        "hero_seed_val": np.int32(hero_env.seed_val),
        "car_w": np.float32(CAR_W),
        "car_d": np.float32(CAR_D),
        "car_h": np.float32(CAR_H),
        "door_w": np.float32(DOOR_W),
        "ebike_xy": EBIKE_XY.astype(np.float32),
        "cop_xy": COP_XY.astype(np.float32),
        "hero_target_floor": np.int32(hero_env.target_floor),
        "hero_t_ign": np.float32(hero_env.t_ign),
        "hero_q_peak": np.float32(hero_env.q_peak),
        "hero_t_ramp": np.float32(hero_env.t_ramp),
        "hero_r_jet_max": np.float32(hero_env.r_jet_max),
    }

    for g in main_groups:
        hr = hero_runs[g]
        for fk, farr in hr.frames.items():
            npz_payload[f"{g}_{fk}"] = farr
        npz_payload[f"{g}_outcome_code"] = np.int32(STATUS_ESCAPED if hr.outcome == "ESCAPED" else STATUS_INCAP)
        npz_payload[f"{g}_safe_clean"] = np.int32(1 if hr.safe_clean else 0)
        npz_payload[f"{g}_outcome_time"] = np.float32(hr.outcome_time)
        npz_payload[f"{g}_stop_floor"] = np.int32(hr.stop_floor)
        npz_payload[f"{g}_door_passable_t"] = np.float32(hr.door_passable_time if hr.door_passable_time is not None else -1.0)
        npz_payload[f"{g}_final_fed"] = np.float32(hr.final_fed)

    # 同步保存 120 场主实验 + 90 场延迟实验的矩阵结果数组（供矩阵墙与小红书数据卡片直读）
    npz_payload["mc_seeds"] = np.array([s.seed_val for s in scenarios], dtype=np.int32)
    npz_payload["mc_t_ign"] = np.array([s.t_ign for s in scenarios], dtype=np.float32)
    npz_payload["mc_q_peak"] = np.array([s.q_peak for s in scenarios], dtype=np.float32)
    npz_payload["mc_target_floor"] = np.array([s.target_floor for s in scenarios], dtype=np.int32)
    npz_payload["mc_t_smoke_stand"] = np.array(stand_engulf_times, dtype=np.float32)
    npz_payload["mc_t_smoke_low"] = np.array(low_engulf_times, dtype=np.float32)

    for g in main_groups:
        res_g = main_results[g]
        npz_payload[f"mc_{g}_escaped"] = np.array([1 if r.outcome == "ESCAPED" else 0 for r in res_g], dtype=np.int32)
        npz_payload[f"mc_{g}_safe_clean"] = np.array([1 if r.safe_clean else 0 for r in res_g], dtype=np.int32)
        npz_payload[f"mc_{g}_outcome_time"] = np.array([r.outcome_time for r in res_g], dtype=np.float32)
        npz_payload[f"mc_{g}_final_fed"] = np.array([r.final_fed for r in res_g], dtype=np.float32)
        npz_payload[f"mc_{g}_fed_at_door"] = np.array(
            [r.fed_at_door_open if r.fed_at_door_open is not None else -1.0 for r in res_g], dtype=np.float32
        )
        npz_payload[f"mc_{g}_stop_floor"] = np.array([r.stop_floor for r in res_g], dtype=np.int32)

    for k, _ in delay_specs:
        res_k = delay_results[k]
        npz_payload[f"mc_{k}_escaped"] = np.array([1 if r.outcome == "ESCAPED" else 0 for r in res_k], dtype=np.int32)
        npz_payload[f"mc_{k}_safe_clean"] = np.array([1 if r.safe_clean else 0 for r in res_k], dtype=np.int32)
        npz_payload[f"mc_{k}_outcome_time"] = np.array([r.outcome_time for r in res_k], dtype=np.float32)
        npz_payload[f"mc_{k}_final_fed"] = np.array([r.final_fed for r in res_k], dtype=np.float32)
        npz_payload[f"mc_{k}_stop_floor"] = np.array([r.stop_floor for r in res_k], dtype=np.int32)

    npz_path = os.path.join(cache_dir, "ep07_elevator_fire_hero_cache.npz")
    np.savez_compressed(npz_path, **npz_payload)

    # 6. 构建并写入 cache/data_slots.json
    group_summaries = {g: summarize_group(main_results[g]) for g in main_groups}
    delay_summaries = {k: summarize_group(delay_results[k]) for k, _ in delay_specs}

    d1_rate = delay_summaries["D_DELAY_1S"]["escape_rate_pct"]
    d3_rate = delay_summaries["D_DELAY_3S"]["escape_rate_pct"]
    d5_rate = delay_summaries["D_DELAY_5S"]["escape_rate_pct"]

    hero_groups_json = {}
    for g in main_groups:
        hr = hero_runs[g]
        hero_groups_json[g] = {
            "outcome": hr.outcome,
            "safe_clean": hr.safe_clean,
            "outcome_time_s": round(hr.outcome_time, 2),
            "incap_cause": hr.incap_cause,
            "stop_floor": hr.stop_floor,
            "door_passable_time_s": round(hr.door_passable_time, 2) if hr.door_passable_time is not None else None,
            "fed_at_door_open": round(hr.fed_at_door_open, 3) if hr.fed_at_door_open is not None else None,
            "final_fed": round(hr.final_fed, 3),
            "final_fed_thermal": round(hr.final_fed_thermal, 3),
            "final_fed_toxic": round(hr.final_fed_toxic, 3),
            "door_jammed": hr.door_jammed,
        }

    data_slots = {
        "meta": {
            "episode": "EP07",
            "title_zh": "密闭电梯锂电池热失控",
            "title_en": "Elevator E-Bike Battery Thermal Runaway",
            "total_runs": N_SEEDS * (len(main_groups) + len(delay_specs)),
            "main_runs": N_SEEDS * len(main_groups),
            "delay_cliff_runs": N_SEEDS * len(delay_specs),
            "n_seeds_per_group": N_SEEDS,
            "master_seed": BASE_MASTER_SEED,
            "fps": FPS,
            "t_max_s": T_MAX,
            "car_geometry_m": {"W": CAR_W, "D": CAR_D, "H": CAR_H, "volume_m3": round(CAR_VOL, 2), "door_w": DOOR_W},
            "standards": ["UL FSRI E-Bike Thermal Runaway", "FDNY Lithium-Ion Fire Timeline", "ISO 13571:2012 FED"],
        },
        "groups": {
            "A_corner_wait": group_summaries["A"],
            "B_push_or_fight": group_summaries["B"],
            "C_near_floor_stand": group_summaries["C"],
            "D_near_floor_low_crouch": group_summaries["D"],
        },
        "smoke_layer_dynamics": {
            "stand_head_height_m": Z_HEAD_STAND,
            "low_head_height_m": Z_HEAD_LOW,
            "mean_t_smoke_engulf_stand_s": round(float(np.mean(stand_engulf_times)), 2),
            "median_t_smoke_engulf_stand_s": round(float(np.median(stand_engulf_times)), 2),
            "mean_t_smoke_engulf_low_s": round(float(np.mean(low_engulf_times)), 2),
            "median_t_smoke_engulf_low_s": round(float(np.median(low_engulf_times)), 2),
            "mean_golden_breathing_diff_s": round(float(np.mean(engulf_diffs)), 2),
            "median_golden_breathing_diff_s": round(float(np.median(engulf_diffs)), 2),
            "mean_peak_t_upper_c": round(float(np.mean(peak_t_uppers)), 1),
            "range_peak_t_upper_c": [round(float(np.min(peak_t_uppers)), 1), round(float(np.max(peak_t_uppers)), 1)],
            "mean_t_lower_6_9s_c": round(float(np.mean(t_lower_6_9s)), 1),
        },
        "hero_case": {
            "seed_idx": int(hero_idx),
            "seed_val": int(hero_env.seed_val),
            "target_floor": int(hero_env.target_floor),
            "t_smoke_start_s": 0.00,
            "t_ignition_s": round(hero_env.t_ign, 2),
            "q_peak_kw": round(hero_env.q_peak, 1),
            "t_ramp_s": round(hero_env.t_ramp, 2),
            "r_jet_max_m": round(hero_env.r_jet_max, 2),
            "t_smoke_engulf_stand_s": round(hero_runs["A"].t_smoke_engulf_stand, 2),
            "t_smoke_engulf_low_s": round(hero_runs["A"].t_smoke_engulf_low, 2),
            "golden_breathing_diff_s": round(
                hero_runs["A"].t_smoke_engulf_low - hero_runs["A"].t_smoke_engulf_stand, 2
            ),
            "peak_t_upper_c": round(hero_runs["A"].peak_t_upper, 1),
            "groups": hero_groups_json,
        },
        "reaction_delay_cliff": {
            "delay_1s": delay_summaries["D_DELAY_1S"],
            "delay_3s": delay_summaries["D_DELAY_3S"],
            "delay_5s": delay_summaries["D_DELAY_5S"],
            "drop_1s_to_3s_pct_pts": round(d1_rate - d3_rate, 2),
            "drop_1s_to_5s_pct_pts": round(d1_rate - d5_rate, 2),
        },
    }

    json_path = os.path.join(cache_dir, "data_slots.json")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(data_slots, f, ensure_ascii=False, indent=2)

    # 7. 打印清晰可读的终端统计汇总表
    print("=" * 92)
    print("  EP07《密闭电梯锂电池热失控》210 场纯物理蒙特卡洛仿真汇总报告")
    print(f"  轿厢: {CAR_W:.2f}m x {CAR_D:.2f}m x {CAR_H:.2f}m ({CAR_VOL:.2f} m³) | 门宽: {DOOR_W:.2f}m | 60fps | Master Seed: {BASE_MASTER_SEED}")
    print("=" * 92)

    print("\n【一、主对照实验统计（4 组 × 30 同源种子 = 120 场）】")
    header = f"{'组别':<24} {'逃生率':>8} {'安全无重伤':>10} {'均失能秒':>9} {'均逃生秒':>9} {'开门均FED':>10} {'开门均秒':>9}"
    print(header)
    print("-" * 92)
    labels = {
        "A": "Group A 角落干等目标层",
        "B": "Group B 盲区1推车/扑救",
        "C": "Group C 盲区2拍键直立",
        "D": "Group D 官方拍键+低姿",
    }
    for g in main_groups:
        s = group_summaries[g]
        esc_str = f"{s['escape_rate_pct']:5.1f}%({s['escaped_count']:2d})"
        safe_str = f"{s['safe_clean_rate_pct']:5.1f}%({s['safe_clean_count']:2d})"
        inc_t = f"{s['mean_incap_time_s']:.2f}s" if s["mean_incap_time_s"] is not None else "   -  "
        esc_t = f"{s['mean_escape_time_s']:.2f}s" if s["mean_escape_time_s"] is not None else "   -  "
        d_fed = f"{s['mean_fed_at_door_open']:.3f}" if s["mean_fed_at_door_open"] is not None else "   -  "
        d_t = f"{s['mean_door_passable_time_s']:.2f}s" if s["mean_door_passable_time_s"] is not None else "   -  "
        print(f"{labels[g]:<20} {esc_str:>10} {safe_str:>11} {inc_t:>9} {esc_t:>9} {d_fed:>10} {d_t:>9}")

    print("\n  * 失能归因与停靠楼层分布：")
    for g in main_groups:
        s = group_summaries[g]
        print(f"    - {g} 组: 失能归因={s['incap_causes']} | 停靠楼层={s['stop_floor_distribution']} | 车体卡门={s['door_jam_count']}场")

    sm = data_slots["smoke_layer_dynamics"]
    print("\n【二、双区烟层沉降与热力学校验（基于 30 组基准环境）】")
    print(f"  - 直立高度 (1.55m) 被毒烟吞没: 均值 {sm['mean_t_smoke_engulf_stand_s']:.2f}s (中位数 {sm['median_t_smoke_engulf_stand_s']:.2f}s)")
    print(f"  - 低姿高度 (0.55m) 被毒烟吞没: 均值 {sm['mean_t_smoke_engulf_low_s']:.2f}s (中位数 {sm['median_t_smoke_engulf_low_s']:.2f}s)")
    print(f"  - 直立 vs 低姿黄金呼吸时间差 : 均值 +{sm['mean_golden_breathing_diff_s']:.2f}s (中位数 +{sm['median_golden_breathing_diff_s']:.2f}s)")
    print(f"  - 上层烟气峰值温度 T_upper   : 均值 {sm['mean_peak_t_upper_c']:.1f}°C (范围 {sm['range_peak_t_upper_c'][0]:.1f}~{sm['range_peak_t_upper_c'][1]:.1f}°C)")
    print(f"  - 6~9s 下层低温区均值 T_lower: {sm['mean_t_lower_6_9s_c']:.1f}°C")

    print("\n【三、反应延迟断崖附加测试（固定 Group D 动作，3 档 × 30 种子 = 90 场）】")
    print(f"{'反应延迟档位':<22} {'逃生率':>11} {'安全无重伤':>11} {'开门均秒':>9} {'均失能秒':>9} {'停靠楼层分布'}")
    print("-" * 92)
    delay_labels = {"D_DELAY_1S": "延迟 1.0s (秒反应)", "D_DELAY_3S": "延迟 3.0s (犹豫3秒)", "D_DELAY_5S": "延迟 5.0s (错失窗口)"}
    for k, _ in delay_specs:
        s = delay_summaries[k]
        esc_str = f"{s['escape_rate_pct']:5.1f}%({s['escaped_count']:2d})"
        safe_str = f"{s['safe_clean_rate_pct']:5.1f}%({s['safe_clean_count']:2d})"
        d_t = f"{s['mean_door_passable_time_s']:.2f}s" if s["mean_door_passable_time_s"] is not None else "   -  "
        inc_t = f"{s['mean_incap_time_s']:.2f}s" if s["mean_incap_time_s"] is not None else "   -  "
        print(f"{delay_labels[k]:<18} {esc_str:>11} {safe_str:>11} {d_t:>9} {inc_t:>9}   {s['stop_floor_distribution']}")
    print(f"  => 犹豫 3 秒逃生率断崖下降: -{data_slots['reaction_delay_cliff']['drop_1s_to_3s_pct_pts']:.1f} 个百分点；延迟 5 秒下降: -{data_slots['reaction_delay_cliff']['drop_1s_to_5s_pct_pts']:.1f} 个百分点")

    hc = data_slots["hero_case"]
    print("\n【四、Hero Case 锁定详情（最具戏剧反差 & 贴近各组中位数）】")
    print(
        f"  - 种子索引: #{hc['seed_idx']:02d} (seed={hc['seed_val']}) | 目标楼层: {hc['target_floor']}F | "
        f"起烟: 0.00s | 爆燃点燃: {hc['t_ignition_s']:.2f}s | Q_peak: {hc['q_peak_kw']:.1f} kW | R_jet_max: {hc['r_jet_max_m']:.2f}m"
    )
    print(
        f"  - 烟层吞没直立(1.55m): {hc['t_smoke_engulf_stand_s']:.2f}s | 吞没低姿(0.55m): {hc['t_smoke_engulf_low_s']:.2f}s "
        f"(差值 +{hc['golden_breathing_diff_s']:.2f}s) | 峰值顶烟温: {hc['peak_t_upper_c']:.1f}°C"
    )
    for g in main_groups:
        hg = hc["groups"][g]
        dp = f"{hg['door_passable_time_s']:.2f}s" if hg["door_passable_time_s"] is not None else "未开/卡死"
        dfed = f"{hg['fed_at_door_open']:.3f}" if hg["fed_at_door_open"] is not None else "-"
        tag = "SAFE_CLEAN" if hg["safe_clean"] else hg["outcome"]
        print(
            f"    * Group {g}: [{tag:<13}] 精确时刻={hg['outcome_time_s']:5.2f}s | 停靠={hg['stop_floor']:2d}F | "
            f"门可通={dp:<8} | 开门FED={dfed:<6} | 终值FED={hg['final_fed']:.3f} (热{hg['final_fed_thermal']:.2f}/毒{hg['final_fed_toxic']:.2f}) | 归因={hg['incap_cause']}"
        )

    npz_mb = os.path.getsize(npz_path) / (1024 * 1024)
    print("\n【五、交付文件校验】")
    print(f"  - 缓存文件: {npz_path} ({npz_mb:.2f} MB)")
    print(f"  - 数据槽位: {json_path}")
    print("=" * 92)


if __name__ == "__main__":
    main()
