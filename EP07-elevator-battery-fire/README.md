# EP07 · 密闭电梯锂电池热失控爆燃逃生推演（物理仿真 + 3D 交互）

基于 **UL FSRI 锂电池热失控曲线**、**FDNY 实测时间线** 与 **ISO 13571:2012 火灾生命威胁评估（FED）** 构建的密闭电梯逃生仿真引擎（210 场蒙特卡洛对照）与 3D 透明轿厢交互网页。

## 在线体验
- **3D 交互演示网页**：https://kevinhua710.github.io/kevin-craft-lab/EP07-elevator-battery-fire/web_demo/EP07_ElevatorFire_3D_Interactive.html
- 本地离线可直接双击 `web_demo/EP07_ElevatorFire_3D_Interactive.html` 打开。

## 物理模型要点
- 标准住宅乘客电梯轿厢（`1.60m × 1.50m × 2.30m = 5.52 m³`）双区烟层沉降模型（Two-Zone Model）
- 耦合热辐射/热对流 `FED_thermal` 与 CO/HF 毒气 `FED_toxic` 累积阈值，定量对比站立与低姿贴地呼吸层的存活时间差，以及 `1s / 3s / 5s` 反应延迟断崖

## 包含内容
- `elevator_battery_sim_ep07.py`：核心物理仿真与 210 场蒙特卡洛实验源码
- `web_demo/EP07_ElevatorFire_3D_Interactive.html`：单文件离线 3D 透明轿厢交互网页
- `scene_3d/`：Three.js 3D 场景、HUD 与轨迹导出源码

## 运行物理仿真
```bash
pip install numpy
python elevator_battery_sim_ep07.py
```
