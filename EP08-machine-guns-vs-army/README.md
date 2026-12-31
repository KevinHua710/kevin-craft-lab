# EP08 · 4 挺重机枪 vs 10,000 古代大军推演（物理仿真 + 3D 交互）

100% NumPy 向量化万人规模战场推演引擎（20Hz 步进、8 组战术方案 × 30 随机种子 = 240 场蒙特卡洛实验）与可 360° 自由环绕的 3D 战术蓝图交互网页。

## 在线体验
- **3D 交互演示网页**：https://kevinhua710.github.io/kevin-craft-lab/EP08-machine-guns-vs-army/web_demo/EP08_MachineGunsVsArmy_3D_Interactive.html
- 本地离线可直接双击 `web_demo/EP08_MachineGunsVsArmy_3D_Interactive.html` 打开。

## 物理模型要点
- `5m × 5m` 空间网格哈希全向量化演算 `N = 10,000` 个古代步兵/骑兵/弓箭手智能体
- 真实耦合弹道杀伤带（Beaten Zone）、枪管温升过热与换管/换弹间隙、阵地交叉火力与古代方阵士气传染崩溃机制

## 包含内容
- `sim_mg_vs_army_phase1.py`：万人规模纯 NumPy 物理仿真与 240 场蒙特卡洛源码
- `web_demo/EP08_MachineGunsVsArmy_3D_Interactive.html`：单文件离线 3D 战场交互演示网页
- `scene_3d/`：Three.js 3D 场景、HUD 与轻量化轨迹导出源码

## 运行物理仿真
```bash
pip install numpy
python sim_mg_vs_army_phase1.py
```
