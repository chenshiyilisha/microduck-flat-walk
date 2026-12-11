# OpenMV 借鉴固化：一手原文判据与许可证边界（2026-12-08）

## 0 结论先行

OpenMV（`openmv/openmv`，STM32 单片机 + MicroPython 视觉模块）与 MicroDuck（Radxa Linux + Rust 守护 + Python 工具链）**不在同一层**，整搬固件/算法无意义。本轮把「值得借鉴」固化为三条**分层结论 + 可证伪判据**，而不是把 OpenMV 代码落到板子。

`ship_verdict=NOT_SHIPPABLE` 不变；本轮零板写、零寄存器、零 git 提交。

## 1 一手源锚（2026-12-08 查证，逐字落盘）

| 源 | URL / 位置 | sha256 |
|---|---|---|
| OpenMV README.md | `https://raw.githubusercontent.com/openmv/openmv/master/README.md` | `c13775bfc834cbb72e805de4dee45b8c9b630179e50ad3e676a2191c1024a41f` |
| zxing-cpp LICENSE | `https://raw.githubusercontent.com/zxing-cpp/zxing-cpp/master/LICENSE` | `c6596eb7be8581c18be736c846fb9173b69eccf6ef94c5135893ec56bd92ba08` |
| 己方架构原文 | `.upstream/firmware-deep-dive-20261202/pollen-v0.15.1-full/docs/design/architecture.md:465` | 本地 blob 锚 |
| 己方扫码解码 | `.workbuddy/scripts/microduck-wifi-qr/md_wifi_qr_decode.py` | 本地源码锚 |
| 己方 ToF | `.workbuddy/scripts/microduck-tof-wire/md_tof_calib.py` | 本地源码锚 |

落盘目录：`.workbuddy/evidence/openmv-contrast-20261208/`。
⚠️ 文档站 `docs.openmv.io/library/omv.image.html` 直连取到的是 GitHub Pages 重定向桩（不含 API 正文），**已删除、不作锚**——遵守「WebFetch/重定向摘要不可冒充逐字原文」。

## 2 三条借鉴结论（分层）

### 2.1 OUR_STRENGTH：许可证边界 —— 印证 zxingcpp 选择正确

- OpenMV README 原文：`Some image library code is licensed under the GPL. This includes AGAST, LSD, and ZBAR. GPL code can be completely disabled in a build by defining OMV_NO_GPL in the imlib_config.h files.`
- 己方扫码解码 `md_wifi_qr_decode.py` 用 `zxingcpp`（`read_barcode`），zxing-cpp LICENSE 为 **Apache License Version 2.0**。
- 判定：我们避开了 GPL 传染，且**不需要** `OMV_NO_GPL` 那样的编译期开关。这是己方亮点，不是「缺了 OpenMV 的 GPL 解码器」。后续若引入 OpenMV 任何 imlib 算法，先查它是否在 AGAST/LSD/ZBAR 名单。

### 2.2 SAME：RPC 分层 —— 与官方 intent 分层核心同构

- OpenMV README：`have the OpenMV Cam control another Microcontroller for lower-level hardware control like driving motors` —— 视觉模块只吐识别结果，电机控制留给主控。
- 官方 upstream `architecture.md:465`：`Intents, not motor writes.` / `never raw joint commands.` / `robotd remains authoritative on fall ...`
- 判定：同构。可引用为「为什么我们 plan-only / safety 独占写句柄」的行业先例，**不改现有架构**。

### 2.3 DIFFERENT：AE3 一体化 —— 仅作选型参考，不构成移植

- OpenMV README：AE3 有 `dual Ethos-U55 NPUs`、`an 8×8 distance sensor`、`powered by the STM32N6 microcontroller`（N6）/ `programmable in Python3`，0.25W 跑 30FPS YOLO。
- 己方 `md_tof_calib.py`：`"sensor": "VL53L5CX"`（独立 8×8 ToF 传感器）；己方栈是 Linux + Python venv（`microduck-software/.venv-mjlab`）。
- 判定：能力同层（都是 8×8 距离 + IMU + 视觉），**拓扑不同**（一体化 MCU vs 分布式 SBC+守护）。AE3 的 8×8 传感器具体型号**未在源码树核实 ⇒ UNVERIFIED**，不得写成「同款 VL53L5CX」。只作未来专用视觉子板的选型信号。

## 3 判定器与门禁

- 工具：`.workbuddy/scripts/microduck-openmv-contrast/md_openmv_contrast_judge.py`
- 分层计数：`AUDIT 3 + OUR_STRENGTH 1 + SAME 2 + DIFFERENT 3 = 9` 判据。
- 自检：**13/13**（base + 10 组负对照 + sha 篡改 + 分层计数精确），改坏真源锚必红。
- 真证据：`VERDICT OPENMV_CONTRAST_OK PASS 9 FAIL 0`，证据 `openmv-contrast-judge.json`。
- 接入：统一门禁 `selftest_all.sh` §4.59（+22 判据 = selftest 13 + 真证据 9）。
- 复用命令（一句话）：

```bash
PY="E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15/microduck-software/.venv-mjlab/Scripts/python.exe"
J="E:/WorkBuddyData/WorkBuddy/2026-10-23-08-26-15/.workbuddy/scripts/microduck-openmv-contrast/md_openmv_contrast_judge.py"
"$PY" -u "$J"              # 真证据判定 + 落盘（默认精简输出）
"$PY" -u "$J" --selftest   # 13/13 脱板负对照
```

## 4 踩坑记录（供 later 复用）

1. **路径退层假红**：初版 `ROOT_DEFAULT=HERE.parents[3]` 多退一层指到 `WorkBuddyData/.workbuddy`，真证据 9 判据全 FAIL、证据写到错目录；改 `parents[2]` 后 9/9。判据本身没错时先查根路径。
2. **文档站重定向桩不是锚**：3KB 的 `omv.image.html` 实为 GitHub Pages 路由说明页，无 API 正文；删掉不落盘，避免把重定向摘要当逐字原文。
3. **「重点借鉴」里已有关闭的别重复造**：许可证/RPC 分层两条都是印证我们已做对，归 OUR_STRENGTH/SAME，不新增板上动作。

## 5 边界

- 本轮未移植 OpenMV 代码、未写板、未改配置/寄存器/固件、未提交 git。
- AE3 ToF 型号 UNVERIFIED；家庭暴露面（8080/8443/BLE）与 `usermod -aG robot btd` 仍待用户拍板，不在本轮范围。
