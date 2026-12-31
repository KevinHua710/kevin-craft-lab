# EP06 · 高速 120 km/h 突发爆胎 3 秒生死线（物理仿真 + 3D 交互）

参考 **NHTSA TireWise / 四轮偏航-侧倾非线性动力学模型** 构建的 120Hz 爆胎动力学引擎（210 场蒙特卡洛实验）与可 360° 自由交互的 Three.js 3D 蓝图网页。

## 在线体验
- **3D 交互演示网页**：https://kevinhua710.github.io/kevin-craft-lab/EP06-tire-blowout/web_demo/EP06_Blowout_3D_Interactive.html
- 本地离线可直接双击 `web_demo/EP06_Blowout_3D_Interactive.html` 打开。

## 物理模型要点
- 120Hz 四轮载荷转移与非线性轮胎侧偏刚度塌陷方程，全部失控现象由物理方程自然涌现
- 平行对照「一脚重刹前倾甩尾」「猛打方向诱发 Snap Oversteer」「后轮爆胎失稳」与「双手稳盘轻点降速靠边」

## 包含内容
- `sim_blowout_phase1.py`：120Hz 四轮动力学与 210 场蒙特卡洛仿真源码
- `web_demo/EP06_Blowout_3D_Interactive.html`：单文件离线 3D 交互演示网页
- `scene_3d/`：Three.js 3D 战术蓝图模块化场景与 HUD 源码

## 运行物理仿真
```bash
pip install numpy
python sim_blowout_phase1.py
```
