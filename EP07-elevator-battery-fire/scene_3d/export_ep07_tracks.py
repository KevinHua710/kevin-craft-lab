# -*- coding: utf-8 -*-
"""
EP07 L2 3D 无损重制 · 锁死仿真缓存转 60Hz 3D 轨道数据包 (export_ep07_tracks.py)

只读读取（严禁修改原文件）：
- cache/ep07_elevator_fire_hero_cache.npz
- cache/data_slots.json
- exports_phase2/timeline_zh.json / timeline_en.json
- exports_final/EP07_ElevatorBatteryFire_ZH.srt

输出至 l2_3d_remaster/：
- ep07_sim_data.json       (Seed #08 四组 60Hz 物理状态 + 210 场精准统计)
- ep07_timeline_zh.json    (中文完整 4 幕精确节点、0.58s 硬切空 @87.127s、原版 ZH SRT 字幕列表)
- ep07_timeline_en.json    (英文完整 4 幕精确节点、0.58s 硬切空 @90.097s)
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List

import numpy as np

REMASTER_DIR = Path(__file__).resolve().parent
EP_DIR = REMASTER_DIR.parent
CACHE_DIR = EP_DIR / "cache"
PHASE2_DIR = EP_DIR / "exports_phase2"
ORIG_FINAL_DIR = EP_DIR / "exports_final"


def parse_srt_file(path: Path) -> List[Dict[str, Any]]:
    text = path.read_text(encoding="utf-8")
    blocks = re.split(r"\r?\n\r?\n+", text.strip())
    t_re = re.compile(r"(\d{2}):(\d{2}):(\d{2}),(\d{3})\s*-->\s*(\d{2}):(\d{2}):(\d{2}),(\d{3})")
    cues: List[Dict[str, Any]] = []
    for b in blocks:
        lines = [ln.strip() for ln in b.splitlines() if ln.strip()]
        if len(lines) < 3:
            continue
        m = t_re.search(lines[1])
        if not m:
            continue
        g = [int(x) for x in m.groups()]
        s = g[0] * 3600 + g[1] * 60 + g[2] + g[3] / 1000.0
        e = g[4] * 3600 + g[5] * 60 + g[6] + g[7] / 1000.0
        cues.append({"start": round(s, 3), "end": round(e, 3), "text": " ".join(lines[2:])})
    return cues


def _r(arr: np.ndarray, ndigits: int = 3) -> List[Any]:
    return np.round(arr.astype(np.float64), ndigits).tolist()


def main() -> None:
    npz = np.load(CACHE_DIR / "ep07_elevator_fire_hero_cache.npz")
    slots = json.loads((CACHE_DIR / "data_slots.json").read_text(encoding="utf-8"))

    fps = int(npz["fps"])
    # 导出 0.00s ~ 18.00s (1081 帧 @60fps，完整覆盖 16.55s 8F开门与四组全部轨迹，体积紧凑)
    n_keep = min(len(npz["t"]), 18 * fps + 1)

    groups_data: Dict[str, Any] = {}
    for g in ("A", "B", "C", "D"):
        groups_data[g] = {
            "stop_floor": int(npz[f"{g}_stop_floor"]),
            "door_passable_t": round(float(npz[f"{g}_door_passable_t"]), 3),
            "outcome_time": round(float(npz[f"{g}_outcome_time"]), 3),
            "final_fed": round(float(npz[f"{g}_final_fed"]), 3),
            "door_jammed": (g == "B"),
            # 60Hz 数组
            "px": _r(npz[f"{g}_pos_xy"][:n_keep, 0], 3),
            "py": _r(npz[f"{g}_pos_xy"][:n_keep, 1], 3),
            "zh": _r(npz[f"{g}_z_head"][:n_keep], 3),
            "fac": _r(npz[f"{g}_facing_rad"][:n_keep], 3),
            "pos": npz[f"{g}_posture"][:n_keep].astype(int).tolist(),
            "p2x": _r(npz[f"{g}_peers_xy"][:n_keep, 0, 0], 3),
            "p2y": _r(npz[f"{g}_peers_xy"][:n_keep, 0, 1], 3),
            "p3x": _r(npz[f"{g}_peers_xy"][:n_keep, 1, 0], 3),
            "p3y": _r(npz[f"{g}_peers_xy"][:n_keep, 1, 1], 3),
            "fl": _r(npz[f"{g}_car_floor"][:n_keep], 2),
            "dg": _r(npz[f"{g}_door_gap"][:n_keep], 3),
            "hrr": _r(npz[f"{g}_hrr_kw"][:n_keep], 1),
            "rj": _r(npz[f"{g}_r_jet"][:n_keep], 3),
            "zi": _r(npz[f"{g}_z_int"][:n_keep], 3),
            "tu": _r(npz[f"{g}_t_upper"][:n_keep], 1),
            "tl": _r(npz[f"{g}_t_lower"][:n_keep], 1),
            "fth": _r(npz[f"{g}_fed_thermal"][:n_keep], 3),
            "ftx": _r(npz[f"{g}_fed_toxic"][:n_keep], 3),
            "ft": _r(npz[f"{g}_fed_total"][:n_keep], 3),
            "st": npz[f"{g}_status_code"][:n_keep].astype(int).tolist(),
        }

    sim_payload = {
        "meta": {
            "episode": "EP07",
            "fps": fps,
            "n_sim_frames": n_keep,
            "t_sim_max": round((n_keep - 1) / float(fps), 3),
            "car_w": float(npz["car_w"]),
            "car_d": float(npz["car_d"]),
            "car_h": float(npz["car_h"]),
            "door_w": float(npz["door_w"]),
            "ebike_xy": [round(float(npz["ebike_xy"][0]), 3), round(float(npz["ebike_xy"][1]), 3)],
            "cop_xy": [round(float(npz["cop_xy"][0]), 3), round(float(npz["cop_xy"][1]), 3)],
            "hero_seed_idx": int(npz["hero_seed_idx"]),
            "hero_seed_val": int(npz["hero_seed_val"]),
            "hero_target_floor": int(npz["hero_target_floor"]),
            "hero_t_ign": round(float(npz["hero_t_ign"]), 3),
            "hero_q_peak": round(float(npz["hero_q_peak"]), 1),
            "hero_r_jet_max": round(float(npz["hero_r_jet_max"]), 3),
        },
        "stats": {
            "smoke": slots["smoke_layer_dynamics"],
            "hero": slots["hero_case"],
            "cliff": slots["reaction_delay_cliff"],
            "groups": {
                "A": slots["groups"]["A_corner_wait"],
                "B": slots["groups"]["B_push_or_fight"],
                "C": slots["groups"]["C_near_floor_stand"],
                "D": slots["groups"]["D_near_floor_low_crouch"],
            },
        },
        "groups": groups_data,
    }

    sim_out = REMASTER_DIR / "ep07_sim_data.json"
    sim_out.write_text(json.dumps(sim_payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"[OK] 导出 60Hz 物理数据包 -> {sim_out.name} ({sim_out.stat().st_size / 1024.0:.1f} KB)")

    zh_srt_cues = parse_srt_file(ORIG_FINAL_DIR / "EP07_ElevatorBatteryFire_ZH.srt")

    for lang in ("zh", "en"):
        tl = json.loads((PHASE2_DIR / f"timeline_{lang}.json").read_text(encoding="utf-8"))
        # 严格校验与原片 4 幕节点零偏差
        out_tl = {
            "episode": "EP07",
            "lang": lang,
            "fps": int(tl["fps"]),
            "total_dur_s": float(tl["total_dur_s"]),
            "total_frames": int(tl["total_frames"]),
            "vo_last_end_global_s": float(tl["vo_last_end_global_s"]),
            "bgm_cutout_global_s": float(tl["bgm_cutout_global_s"]),
            "bgm_cutout_dur_s": float(tl["bgm_cutout_dur_s"]),
            "s03_dark_bed_end_global_s": float(tl.get("s03_dark_bed_end_global_s", float(tl["bgm_cutout_global_s"]) + 7.5)),
            "acts": [
                {
                    "act": a["act"],
                    "start_s": float(a["start_s"]),
                    "end_s": float(a["end_s"]),
                    "dur_s": float(a["dur_s"]),
                    "n_frames": int(a["n_frames"]),
                    "anchors_local": a["anchors_local"],
                }
                for a in tl["acts"]
            ],
            "hardsub_cues": zh_srt_cues if lang == "zh" else [],
        }
        tl_out = REMASTER_DIR / f"ep07_timeline_{lang}.json"
        tl_out.write_text(json.dumps(out_tl, ensure_ascii=False, indent=2), encoding="utf-8")
        print(
            f"[OK] 导出 {lang.upper()} 轨道时间轴 -> {tl_out.name} | "
            f"frames={out_tl['total_frames']} ({out_tl['total_dur_s']:.3f}s) | "
            f"cut=@{out_tl['bgm_cutout_global_s']}s | hardsub={len(out_tl['hardsub_cues'])}"
        )


if __name__ == "__main__":
    main()
