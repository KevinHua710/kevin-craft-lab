# -*- coding: utf-8 -*-
"""
EP08《4 挺重机枪 vs 10000 古代大军》Phase 1 -> L2 3D 零失真二进制缓存拆包器
只读读取 exports_phase1/ep08_mg_hero_cache.npz 与 ep08_data_slots.json（绝不修改 Phase 1 封板产物），
向 exports_phase2/ep08_3d_cache/ 导出：
  - ep08_3d_manifest.json : 8 组场景遥测曲线、机枪逐帧数据、240 场矩阵统计与元信息
  - <SCENARIO>.bin        : 紧凑二进制帧文件 [Int16 pos_cm (F*10000*2) | Uint8 state (F*10000) | Uint8 unit_type (10000)]
供 Three.js 万人 InstancedMesh 以 <30ms 极速按场景按需加载并做 60fps 线性插值！
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict

import numpy as np

BASE_DIR = Path(__file__).resolve().parent.parent
PHASE1_DIR = BASE_DIR / "exports_phase1"
OUT_CACHE_DIR = BASE_DIR / "exports_phase2" / "ep08_3d_cache"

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


def main() -> None:
    OUT_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    hero_npz = PHASE1_DIR / "ep08_mg_hero_cache.npz"
    slots_json = PHASE1_DIR / "ep08_data_slots.json"

    data = np.load(hero_npz)
    slots = json.loads(slots_json.read_text(encoding="utf-8"))

    pos_offset = data["pos_cm_offset"].astype(np.int32).tolist()
    hero_seed = int(data["hero_seed"])

    manifest: Dict[str, Any] = {
        "episode": "EP08",
        "model_ref": str(data["model_ref"]),
        "hero_seed": hero_seed,
        "n_agents": 10000,
        "pos_cm_offset": pos_offset,
        "batch_summary": slots["batch_summary"],
        "hero_milestones": slots["hero_milestones"],
        "scenarios": {},
    }

    for sc in SCENARIO_ORDER:
        pos_cm = np.ascontiguousarray(data[f"{sc}__pos_cm"], dtype="<i2")  # (F, 10000, 2)
        state = np.ascontiguousarray(data[f"{sc}__state"], dtype="u1")     # (F, 10000)
        utype = np.ascontiguousarray(data[f"{sc}__unit_type"], dtype="u1") # (10000,)
        times = data[f"{sc}__times"].astype(np.float32)
        dt_rec = float(data[f"{sc}__dt_record"])
        n_frames = int(pos_cm.shape[0])

        # 计算逐帧累计换管次数（监测 mg_downtime_reason 从非 2 切入 2 的上升沿）
        reasons = data[f"{sc}__mg_downtime_reason"].astype(np.uint8)  # (F, 4)
        cum_swaps = np.zeros(n_frames, dtype=np.int32)
        sw = 0
        for fi in range(n_frames):
            if fi > 0:
                sw += int(np.count_nonzero((reasons[fi] == 2) & (reasons[fi - 1] != 2)))
            cum_swaps[fi] = sw

        bin_path = OUT_CACHE_DIR / f"{sc}.bin"
        with open(bin_path, "wb") as bf:
            bf.write(pos_cm.tobytes())
            bf.write(state.tobytes())
            bf.write(utype.tobytes())

        manifest["scenarios"][sc] = {
            "bin_file": bin_path.name,
            "n_frames": n_frames,
            "dt_record": round(dt_rec, 4),
            "end_time": round(float(times[-1]), 3),
            "mg_pos": np.round(data[f"{sc}__mg_pos"].astype(np.float32), 2).tolist(),
            "times": np.round(times, 3).tolist(),
            "mg_yaw": np.round(data[f"{sc}__mg_yaw"].astype(np.float32), 1).tolist(),
            "mg_firing": data[f"{sc}__mg_firing"].astype(np.uint8).tolist(),
            "mg_barrel_temp": np.round(data[f"{sc}__mg_barrel_temp"].astype(np.float32), 1).tolist(),
            "mg_water_temp": np.round(data[f"{sc}__mg_water_temp"].astype(np.float32), 1).tolist(),
            "mg_ammo_belt": data[f"{sc}__mg_ammo_belt"].astype(np.int16).tolist(),
            "mg_downtime": np.round(data[f"{sc}__mg_downtime"].astype(np.float32), 1).tolist(),
            "mg_downtime_reason": reasons.tolist(),
            "mg_total_rounds": data[f"{sc}__mg_total_rounds"].astype(np.int32).tolist(),
            "alive": data[f"{sc}__alive"].astype(np.int32).tolist(),
            "down": data[f"{sc}__down"].astype(np.int32).tolist(),
            "flee_ratio": np.round(data[f"{sc}__flee_ratio"].astype(np.float32), 4).tolist(),
            "min_dist": np.round(data[f"{sc}__min_dist"].astype(np.float32), 2).tolist(),
            "ammo_kg": np.round(data[f"{sc}__ammo_kg"].astype(np.float32), 2).tolist(),
            "cum_swaps": cum_swaps.tolist(),
        }
        print(
            f"[3D-Cache] {sc:<22} -> {bin_path.name} ({bin_path.stat().st_size/(1024*1024):.1f} MB, "
            f"{n_frames}f @ {1.0/dt_rec:.0f}Hz)"
        )

    manifest_path = OUT_CACHE_DIR / "ep08_3d_manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    print(f"[3D-Cache] 清单导出完成 -> {manifest_path} ({manifest_path.stat().st_size/(1024*1024):.2f} MB)")


if __name__ == "__main__":
    main()
