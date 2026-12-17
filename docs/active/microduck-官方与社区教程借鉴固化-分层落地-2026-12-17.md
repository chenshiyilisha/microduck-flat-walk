# 官方与社区教程 · 可借鉴项分层固化（2026-12-17）

> 用户指令：「把能借鉴的都借过来」。本文把 OpenMD 官方教程 + JoyandAI 组织仓库 + 社区三仓
> 的一手做法逐条核对，映射到本地 HD-1910/fanhao 栈，标注**已承接 / 真缺口 / 不可搬**三层。
> 目的：后续 AI 不必重复抓这些链接，直接查本文 + 本地承接文件。
> 边界：本次全程只读联网抓页/查本地文件，**零连板、零配对、零 intent、零 torque、零训练改动**；
> `ship_verdict=NOT_SHIPPABLE` 不变。

## 0. 来源清单（本地已收藏，勿重复抓）

| 来源 | 本地收藏位置 | 状态 |
|---|---|---|
| makerobots OpenMD v2 教程 train/run/calibration/image/gamepad | 本轮联网抓取，要点入本文 §2 | 已消化 |
| `JoyandAI/OpenMicroDuck`（整机主仓 340★，9 ONNX） | 本轮抓取 README | 已消化 |
| `JoyandAI/microduck`（Rust 固件）pair-a-gamepad.md / architecture.md | 本轮抓取两份一手文档 | 已消化 |
| `JoyandAI/microduck_rl` | `.upstream/microduck_rl-develop`、`official-microduck_rl-20261216` | 已收藏 |
| `kissqy/Microduck-build-tutorial` | `microduck-software/.upstream/build-tutorial` + 5 份深挖文档 | 早已消化，无新增 |
| `LuwuDynamics/xgoduck_rl`（HLS1910 BAM） | `.upstream/xgoduck_rl_src`、`xgoduck_rl_ssh` | 早已收藏 |
| `LuwuDynamics/xgoduck_runtime_arduino` | `.upstream/xgoduck_runtime_arduino_ssh` | 早已收藏 |
| `DuckBuddy/training/r16_skills`（HD1910 M6 同源技能配方） | `.upstream/DuckBuddy/training/r16_skills` + `training/policies/` | **11:43 深挖，见 §3 G4** |
| `JoyandAI/lerobot` / XLeRobot / bambot | 本轮组织页列出 | 与本机无关，不借鉴 |

**关键判断**：用户给的 7 个链接里，kissqy、xgoduck×2、microduck_rl 本地早有克隆/深挖，
无新增可搬；真正有增量的是官方教程的校准防呆、手柄配对路径、health 门禁契约三条。

## 1. 分层总表

| 层 | 含义 | 条目数 |
|---|---|---|
| ① 已承接 | 本地判据/SOP 已覆盖，只需指向 | 6 |
| ② 真缺口·可落地 | 官方一手做法本地没有，本文补入执行链 | 3（+G4 技能库资产 1） |
| ③ 不可搬 | 栈/板/镜像不同，仅作知识 | 5 |

## 2. ① 已承接（后续 AI 直接查本地，别再抓）

| 官方做法 | 本地承接文件 | 判据/工具 |
|---|---|---|
| 走路速度只能手柄给、无 stop 键、松摇杆停 | `站立行走现场速查卡-2026-12-16.md` §4/§6、一页执行单 §手柄 | `md_stand_walk.py`、`md_gamepad_link_judge.py`(9/9) |
| 手柄未配对 = padd active 但 none paired | 一页执行单门 0、调整清单 §10 A7 | `gamepad-link-verdict.json` 真判 `GAMEPAD_NONE_PAIRED` |
| 零位已校好、不要再跑 0x0B / 写 EEPROM | 速查卡 §0、零位重校命令卡 | `md_rezero_offset_math_judge`、`calib-pose-verify-20261216` |
| IMU 安装方向 / 零点漂移导致接管即摔 | 速查卡 §6「接管即摔先查 IMU 零点」 | `md_calib_forensics.py`、`imu_mount_quat` 一线 |
| 健康门禁：healthy/50Hz/bus/imu/电压≥7.2V | 速查卡 §2、一页执行单门 0 | `md_cli_health_probe_board`、`md_system_health_judge` |
| 换舵机必须重训、ONNX 不能即插即用 | 本文 §4、调整清单 A1/A2 | 头颈 direction 翻案文档 |

## 3. ② 真缺口·可落地（本文新增到执行链）

### G1 手柄配对路径：走 Xbox 兼容 + xpadneo，别依赖 PS5 原生驱动

- **一手出处**：`JoyandAI/microduck/docs/robot/pair-a-gamepad.md` 原文——Xbox Series X|S 用
  BLE，Linux 需 `xpadneo`（`scripts/setup-xpadneo.sh` 安装）；**没有 xpadneo 时蓝牙显示
  `Connected: yes` 但没有 `/dev/input/event*`，padd 无输入可驱动**；配对命令是
  `sudo robotctl pad pair`（不需 MAC，机器人自动抓配对模式手柄，配对即 trusted，重启自动重连）；
  手柄 bonding 归 `configd`（需 root+BlueZ），padd 故意是无特权 transport。
- **本地缺口**：本地 `CONFIG_HID_PLAYSTATION` 未编译、`ps5_stack` 证据 `hid_ps_verdict=disabled`（PS5
  DualSense 原生驱动没开）。一页执行单门 0 现写「按 PS5 可行性文档 §4 配对 PS5 DualSense 或兼容手柄」，
  但**没点明 Xbox BLE 必须 xpadneo，也没点明配对归 configd**。这正是 A7 `pad none paired` 最可能的
  卡点：就算配上手柄，若走 BLE 且无 xpadneo，会「连上但无输入节点」。
- **落地动作**（写进执行单门 0 的 pad 段，见 §5 改动记录）：
  1. 现场优先用 **Xbox 兼容手柄**（官方教程飞智沙漠狐 / Xbox 兼容），不赌 PS5 原生。
  2. 配对后双验：`robotctl pad status` 出现 `pad <name> paired` **且** `ls /dev/input/event*` 有新增节点
     （xpadneo 生效）；BLE 若 `Connected: yes` 但无 input node ⇒ 装 xpadneo 再配。
  3. 本地 `robotctl` 是 fanhao 版本，先 `robotctl pad --help` 核对有无 `pair` 子命令，别照搬官方 CLI。
  4. 配对归 configd：`systemctl is-active configd` 必须 active；padd active 不等于已配对。

### G2 零位校准两条防呆（官方原话，补进零位 SOP 双人复核）

- **一手出处**：makerobots calibration 页 步骤 10/08——
  - 「点『试摆站姿』看是否站稳对称；这一步按 `policy.home` 摆出站姿，**不保存任何站姿**。试摆后
    **不要按『一键设 0 位』或『设 0 位』，否则会把站姿写成新的零位**。」
  - 「点『进入标定』舵机会上力矩并走到刚设的 0 位；这一步**只上力矩，不写 0 位**。逐关节对照，
    差得明显的用滑条/编码器微调，调哪个就点该行『设 0 位』。」
- **本地缺口**：本地已有「零位已 fold 校好、别重跑 0x0B、offset 不当作物理抬头」结论，但
  速查卡/命令卡没有官方这两句**防呆原话**（试摆站姿后禁设 0 位、进入标定只上力矩不写 0 位）。
  这两句正好是历史踩坑（把站姿写成新零位）的官方印证，值得作为双人复核项。
- **落地动作**：补进速查卡 §0 与零位重校命令卡「防呆复核」段，见 §5。

### G3 `robotctl health` 退出码作脚本门禁 + 健康门控回滚设计（借鉴契约，非本地改码）

- **一手出处**：`JoyandAI/microduck/docs/design/architecture.md` §8 原文——
  `robotctl health` 一次回答硬件+软件；**不健康/不可达时非零退出码，用于 gate 脚本**；
  更新走「验签→切 `current` symlink→重启→问 `robot.health`→不健康自动回滚」，但全程保留
  SSH/重刷手动退路；三个 daemon（configd/updaterd/btd）在 robotd 挂掉时仍存活作恢复路径。
- **本地缺口**：本地门 0 用 `robotctl health --json` 但只读 JSON 判 healthy，**没把退出码当 gate**；
  自动回滚/健康门控本地未实现（也不该在无 signing 的 fanhao 栈硬搬）。
- **落地动作**：
  - 执行单门 0 补一句「`robotctl health --json` 退出码非 0 直接 BLOCKED，不看 JSON 内容」。
  - 「健康门控回滚 + 保留手动退路」作为**设计参考**记入本文，不在本地实现（本地无 updaterd/signing）。

### G4 r16_skills：HD-1910 M6 同源技能配方库（补训/技能评估资产，非即插即用）

> 本节为 2026-12-17 11:43 后台查询回来后的新增。**纠正上一轮一句话判断**：此前说
> 「真机 walk 长任务 ID 只在一份文档记录出现、当前源码未注册」——**该说法不准确**。
> 实为 `.upstream/DuckBuddy/training/r16_skills/__init__.py` 用字符串 `replace()` **动态拼出并注册**，
> 静态 grep 搜字面量当然搜不到，但运行时确实注册。别再据此判"未注册"。

- **一手出处**：`.upstream/DuckBuddy/training/r16_skills/`（14 个 py + 2 个 json），
  是 DuckBuddy 针对 **HD-1910（2S，Luwu M6 BAM 参数）与 HL-2915（3S）** 的双模型训练配方。
  - `__init__.py`：`TASK = PARENT.replace("Kp16-HD1910","M6-P5-HD1910")`、
    `LATERAL_TASK = TASK.replace("-LinMid-","-LinMid-LateralWindow-")`——那个长 walk 任务 ID
    `…LinMid-LateralWindow-M6-P5-HD1910-MicroDuck` 就是这么拼出来并在 `register()` 里
    `register_mjlab_task(task_id=LATERAL_TASK,…)` 注册的。
  - `hd1910_m6.json` + `hd1910_actuator.py`：**同源执行器参数**（kp_fw=5.0、vin 7.4–8.0、delay 3–6、
    14 轴 target_names 含 neck/head_pitch）。`hd1910_actuator.py` 注明 goal-state reset 遵循
    `fanhao375/microduck-replica` commit `25791f0` —— **与本地真机固件同源的强证据**。
- **覆盖官方技能清单**（`skills.py` 的 JOBS）：`standup`(9997)、`sitstand`(6998)、`roulade`(8998)、
  `ground-pick`(5998) 四类 HD1910/HL2915 配方；另有 `recovery_clearance.py`（跌倒后脚-头间距
  clearance 微调）、`roulade_from_rest.py` / `roulade_leg_drive.py`（前滚翻）、`tissue_pick/contact`
  （捡拾）、`stride_style.py`（步态）。**这正好接住用户给的官方七项能力清单**。
- **本地已有对应 ONNX**（`training/policies/`，均 ~793 KB，12-07 入库）：
  `hd1910_stand_noise10_9997`、`hd1910_sitstand_kp16_6998`、`hd1910_m6_sitstand_8997`、
  `hd1910_m6_roulade_11497`、`hd1910_m6_ground-pick_8497`、`hd1910_standup_clearance_13995`、
  `hd1910_walk_m6_lateral_9497`、`hd1910_walk_kissqy_m6_p5_8498`、`hd1910_walk_kp16_6500` 等。
- **为什么归"可借鉴资产"而非"即用模型"**：
  - 配方引用的训练 checkpoint 目录（4 个时间戳目录）**本地不存在** ⇒ 不能续训，只有配方+导出 ONNX。
  - ONNX **无 manifest / SHA256SUMS**（policies/ 下无校验文件），与官方发布纪律（§4）不符。
  - 同执行器 ≠ 整机：`hd1910_actuator.py` 同源仅证执行器；质量/HOME/几何（recovery 用 121 g 电池、
    standup 用真机 LimitedAction 限位）是否等于本机 fanhao 板，仍需真机契约核对。
- **落地动作（只登记，不加载）**：作为"补训/技能评估的候选资产索引"记入本文 + Skill，
  后续若要补训某项技能，先按 §5/排期方案确认同源栈再决定是否复用配方或 ONNX；
  **本次不导入任何 ONNX、不跑 play、不连板**。

## 4. ③ 不可搬（栈/板/镜像不同，仅作知识）

| 官方/社区做法 | 为什么不能搬到本机 |
|---|---|
| OpenMD 任务 ID（`-OpenMD`）+ Python 3.12 / PyTorch 2.9.1 / mjlab 1.3 栈 | 本地是 `-MicroDuck` 老栈 + `.venv-mjlab`；OpenMD 任务装不了（前轮已证 5 个必需文件全无） |
| 镜像账号 `joyandai/joyandai`、8090/calibrate 网页标定、Radxa Zero 3W | 本地 fanhao robotd + `Hejihai@1234`；两套镜像/板，8090 路径不存在 |
| kissqy 栈：Pi Zero 2W + OpenRB-150 + XL330/BNO08x + `bluetoothctl pair/trust` | 本地 HD-1910 恒力舵机 + fanhao + i2c IMU；手柄配对走 configd/`robotctl pad pair`，不是裸 bluetoothctl |
| xgoduck_rl：HLS1910 BAM `1910_m6.json` + ±24° HOME + XgoDuck MJCF | 同款执行器但**整机质量/HOME/几何不同**，ONNX 不能跨机即插即用；仅作同执行器训练参数参考 |
| 官方 9 个 OpenMD ONNX / manifest + SHA256SUMS | 与本地 fanhao 策略槽/契约不同，不混用；本地 sha 核验沿用既有刷板流程 |

## 5. 本次落盘改动

1. 新建本文（`docs/active/microduck-官方与社区教程借鉴固化-分层落地-2026-12-17.md`）。
2. 速查卡 §0 零位段追加 G2 两句防呆原话（试摆站姿后禁设 0 位 / 进入标定只上力矩不写 0 位）。
3. 零位重校命令卡追加 G2 防呆双人复核项。
4. 一页执行单门 0 的 pad 段追加 G1（xpadneo/Xbox 路径）与 G3（health 退出码 gate）。
5. Skill `official-fetch` 段追加「借鉴固化文档入口」一行，指向本文。
6. 当日记忆追加本轮结论。
7. （11:43 补）新增 §3 G4：r16_skills 同源技能配方库登记，纠正"长任务 ID 未注册"误判；
   修 §3 G1/G2 两处笔误（BLU→蓝牙、Boltzmann 红线→防呆复核段）。**只登记、不导入 ONNX**。

## 6. 诚实边界

- 本文是**知识固化**，不是能力解锁：手柄是否配对、零位物理、health 退出码行为仍需真机在场确认。
- 所有 G1/G2/G3/G4 落地都是文档/流程层，**零板写**；未连板、未配对、未训练、未刷机。
- G4 的 ONNX/配方是**候选资产索引**，不是已部署技能：无 checkpoint、无 manifest/SHA、整机契约未核，
  复用前必须先定同源栈（见补训排期）。
- `ship_verdict=NOT_SHIPPABLE` 不变；走路阶段 C 仍因 `pad none paired` BLOCKED。
