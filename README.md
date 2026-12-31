# kevin-craft-lab

「Kevin造物局」开源项目合集：零广告纯本地离线小工具、硬核物理推演核心仿真源码，以及可 360° 自由交互的 3D 战术蓝图演示网页。  
Open-source collection of **Kevin Craft Lab (Kevin造物局)**: zero-ad offline tools, standalone Python/NumPy physics simulations, and interactive 3D tactical blueprint web demos.

---

## 目录索引 / Episode Index

| 期次 / EP | 目录 / Directory | 主题 / Topic | 开源内容 / Open-Source Contents |
|---|---|---|---|
| **EP01** | [`EP01-classroom-dashboard`](./EP01-classroom-dashboard) | 高颜值课堂大屏 | `index.html`（76.5KB 零依赖离线 HTML 工具） |
| **EP02** | [`EP02-plane-evac`](./EP02-plane-evac) | 客机 90 秒极限撤离推演 | `sim_plane_evac.py`（纯 Python + NumPy 物理仿真核心） |
| **EP03** | [`EP03-car-submersion`](./EP03-car-submersion) | 汽车落水自救流体与水压推演 | `sim_car_submersion.py` + `car_blueprint_gfx.py`（仿真核心 + 2D 蓝图绘制） |
| **EP04** | [`EP04-highway-jam`](./EP04-highway-jam) | 高速幽灵堵车与变道博弈推演 | `sim_highway_jam.py`（IDM/MOBIL 交通流仿真核心） |
| **EP05** | [`EP05-mall-outbreak`](./EP05-mall-outbreak) | 大型商场突发危机疏散推演 | `sim_mall_ep05.py`（复杂建筑寻路与疏散动力学仿真） |
| **EP06** | [`EP06-tire-blowout`](./EP06-tire-blowout) | 高速爆胎避险动力学推演 | `sim_blowout_phase1.py` + 3D 场景源码 + 离线交互网页 [`EP06_Blowout_3D_Interactive.html`](./EP06-tire-blowout/web_demo/EP06_Blowout_3D_Interactive.html) |
| **EP07** | [`EP07-elevator-battery-fire`](./EP07-elevator-battery-fire) | 电梯电动车电池爆燃逃生推演 | `elevator_battery_sim_ep07.py` + 3D 场景源码 + 离线交互网页 [`EP07_ElevatorFire_3D_Interactive.html`](./EP07-elevator-battery-fire/web_demo/EP07_ElevatorFire_3D_Interactive.html) |
| **EP08** | [`EP08-machine-guns-vs-army`](./EP08-machine-guns-vs-army) | 现代重机枪阵地 vs 古代大军推演 | `sim_mg_vs_army_phase1.py` + 3D 场景源码 + 离线交互网页 [`EP08_MachineGunsVsArmy_3D_Interactive.html`](./EP08-machine-guns-vs-army/web_demo/EP08_MachineGunsVsArmy_3D_Interactive.html) |

---

## 快速体验 / Quick Start

### 1. 直接浏览器打开离线工具与 3D 交互推演（无需任何环境）
下载本仓库后，直接双击以下任意单文件 HTML 即可离线运行：
- **EP01 课堂大屏**：`EP01-classroom-dashboard/index.html`
- **EP06 高速爆胎 3D 交互推演**：`EP06-tire-blowout/web_demo/EP06_Blowout_3D_Interactive.html`
- **EP07 电梯电池爆燃 3D 交互推演**：`EP07-elevator-battery-fire/web_demo/EP07_ElevatorFire_3D_Interactive.html`
- **EP08 现代机枪阵地 vs 古代大军 3D 交互推演**：`EP08-machine-guns-vs-army/web_demo/EP08_MachineGunsVsArmy_3D_Interactive.html`

### 2. 运行 Python 物理仿真核心（复现每期实验数据）
EP02～EP08 的所有物理仿真脚本均为零外部框架依赖的纯 **Python 3.10+ & NumPy** 实现：

```bash
pip install numpy
cd EP02-plane-evac
python sim_plane_evac.py
```

其余期次同理，进入对应目录运行 `sim_*.py`（EP07 为 `elevator_battery_sim_ep07.py`）即可复现各组对照实验的完整统计指标与轨迹数据。

---

## 免责声明与许可 / Disclaimer & License

- 本仓库中的应急避险与战术推演代码均基于公开文献与简化物理模型，仅用于科普可视化与算法交流；真实紧急情况请严格遵守官方安全指引与现场救援人员指令。
- 本项目基于 [MIT License](./LICENSE) 开源（内嵌的 Three.js 组件遵循其原有 MIT 许可）。
