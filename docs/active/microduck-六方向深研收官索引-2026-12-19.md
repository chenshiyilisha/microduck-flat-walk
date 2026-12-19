# MicroDuck 六方向深研收官索引（2026-12-19）

> 用户「还有什么可以展开研究的」→ 列 6 个可离线方向 + 3 类卡真机门 → 用户「都做」。
> 本文件是六个方向 + 真机门现状的一次性收官索引。全程**只读/离线**，零训练启停、
> 零写板、零 intent/torque，`ship_verdict=NOT_SHIPPABLE` 不变。

## 0. 一句话结论

六个可离线方向**全部闭合**（有脚本 + 自检 + 一手证据）；三个卡真机门方向**确认无遗漏**，
其中 2 项（T5、寄存器语义）已从"pending"转为"离线定论/可执行判据"，剩余 5 项
（T7 热、过流、空载速、线阻、多舵机一致性）**本质是现场测量**，AI 只给"测什么/怎么判"，
不伪造脚本、不替人下结论。

## 1. 六个可离线方向（全部完成）

| 方向 | 一手依据 | 交付 | 自检 |
|---|---|---|---|
| ① P6d 落地冲击离线量化 | `chenp9527/.../docs/final-report.zh-CN.md` §4：mean 48.4N / max 128.3N vs 40N 门；20mm 行程→31N、128N→5mm | `tools/bam_identify/hop_impact_offline.py`（quant/plan：40N 门 margin、能量法行程代理、髋膝 UNMEASURED 缺席标注） | **14/14** |
| ② SSOT 口径冲突清理 | `docs/archive/05-flat-walk.md` §19.3/19.4：`~170ms` 是 4.5V 域外数，部署域 11–18ms 落训练带内；现场状态卡顶部：0x0B 已校好无需再跑 | SSOT 三处订正（§4.6 门槛2、§1 物理门表、§2 P3 前置） | 6/6 一致性断言 |
| ③ 寄存器语义一手挖 | `community-kit/docs/飞特通讯协议说明.md` §5.4/§6.1；characterization `factory_eFk_reg82` | `tools/bam_identify/reg_semantics.py`（reg82=eFk、reg77-79=vFk/vKgI/pFk、reg19 位序定死；SCS 1/8 vs HD1910 kp/6.1 口径差异；reg81 未证实 fail-closed） | **12/12** |
| ④ T5 分析器扩展 | characterization `d_scale.note`：kd=0.74/5/160↔D系数0.03/0.20/1.63/6.52，72 条 MAE 极差 0.0014rad 分不出 D | `t5_d_step.py` 增阻尼特征（rise_time/crossings/tail_spread）与 `compare` 可判定判据（超调极差≥5pp 且上升时间相对极差≥10%→DISTINGUISHABLE） | 8→**14/14** |
| ⑤ P4b 遥操作 reward 防漂移 | `microduck_joy_env_cfg.py`：joy_drift=100(-2*pos)、joy_balance=5、joy_feet=12；`eval_joy_in_sim.py` GATES feet_peak>8mm；6.16mm FAIL | `tools/bam_identify/joy_antidrift.py`（diagnose 三信号同真判"站着不动退化"+权重调整建议；weights 一手权重表） | **8/8** |
| ⑥ P4a VelStand 自训就绪 | LIVE site-packages `tasks/__init__.py:99` 注册 `Mjlab-VelStand-Flat-MicroDuck`；`load_env_cfg` 只读 OK | `tools/training_ready/train_p4a_velstand.sh`（与 P6 同标准，默认不 warm，XL330/异构禁 warm）；sim_queue 追加第 4 顺位 | dry-run **rc=0**（plant门/CUDA/task 全绿） |

### 方向①重要澄清
SSOT 原写"落地峰值 128.3N>40N"经一手核对**正确**：chenp9527 `final-report.zh-CN.md` 第33行
落地峰值足底力 mean 48.4N/max 128.3N、阈值 40N。**不是** archive `03-training-log.md`
beakforce 的 KE 128.3 mJ（峰值力 73.6N）——两者仅数字撞车，单位/来源不同，勿混。

## 2. 三类卡真机门（现状核验，无遗漏）

| 真机门项 | pending_tests 编号 | 准备态 | 现状 |
|---|---|---|---|
| 72 条重采 + deploy 域扫频 | （辨识缺口，非 pending_tests） | `recapture_72.py` 19/19 + `hd1910_bam_id.py` 21/21 | 方案/命令齐；venv 缺 optuna/pypot、串口驱动 HD1910 未确认 → 门未开 |
| T5 D 项阶跃 | [0] | `t5_d_step.py` compare 判据 | **离线判据已就绪**；kd=16/40/100 阶跃采集仍需真机 |
| T7 热/降额 | [1] | 无脚本（模型无热参数） | 纯现场长跑预算测量；AI 不伪造脚本 |
| 过流保护(reg28=3.25A/reg44 不钳模) | [2] | 无脚本 | 需机械挡住 + 电源实测，纯现场 |
| 空载最高速(max_velocity 8.03 vs 实测 8.62) | [3] | 无脚本 | 空载+电源实测，纯现场 |
| 5V 线阻(vin_drop_resistance_range 上限) | [4] | 无脚本 | 5V 供电实测，纯现场 |
| 多舵机一致性 / 关节零位↔URDF | [5][8] | 无脚本 | 机器人侧实测，纯现场 |
| reg82/reg19,20/reg77-79 语义 | [7][9] | `reg_semantics.py` 12/12 | **已离线定死语义**（HLS 口径标注）；eFk 物理换算仍待 HLS 型号手册 |

⇒ pending_tests 9 条已全部归类：2 条语义项离线定死、1 条 T5 有判据、6 条纯真机门（无脚本是正确状态，非遗漏）。

## 3. 本批全部脚本自检（2026-12-19 收官）

```
hop_impact_offline   14/14        t5_d_step         14/14
reg_semantics        12/12        joy_antidrift      8/8
recapture_72         19/19        hd1910_bam_id     21/21
md_toolbox CLI      119/119       mcp_server        66/66
train_p4a_velstand   dry-run rc=0（plant门/CUDA/task loadable）
```

## 4. 边界与不变项

- 所有脚本默认只读/dry-run，零硬件 I/O、零写板、零训练启停、零 intent/torque。
- 落地冲击 PASS / D 可区分 / 防漂移诊断 **都不等于真机可用**；真机另走物理门 + 现场实测。
- 心智纪律：说"行不通"必须一手证据 + 深入查证；本批所有否定结论（如 reg81 未证实、
  HLS 寄存器布局不同于 SCS、髋膝峰值 UNMEASURED）均给出一手出处或 fail-closed 标注。
- `ship_verdict=NOT_SHIPPABLE` 不变。
