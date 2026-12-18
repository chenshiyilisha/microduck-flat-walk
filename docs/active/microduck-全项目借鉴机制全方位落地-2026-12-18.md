# 全项目借鉴机制 · 全方位挖掘与落地（2026-12-18）

> 用户要求：不只 App、全方位挖掘、能借鉴的都落到本项目。
> 本轮在前两轮（7 仓 4 机制 + 状态页 14 条）基础上，把视角铺到**全项目**：
> App 的终端/配网/OTA/遥操作、训练侧的选点/课程/统计、部署侧判据。
> **调研 + 落地同时完成**：新增参考模型、判据、自检、门禁，全部真跑通过。

---

## 0. 结论先行

- 又找到 **15 条能借鉴的机制**，分五类：遥操作输入安全(4) / OTA 升级治理(3) / 终端凭证与仿真(2) / 配网与 Noise 握手(2) / 训练与部署证据纪律(4)。
- 全部落成 `FullStackBorrows.kt`（纯 JVM 参考模型，零拷贝、阈值调用方传入 + REF_ 前缀）。
- 核心真编译真自检：**971 passed, 0 failed**（上轮 908，+63）；门禁 `check_full_stack_borrows.py` **11/11**，含 10 条篡改负对照；全量门禁 `VERDICT = ALL_PASS`（新脚本被动态发现，共 31 项门禁）。
- `ship_verdict` 保持 **NOT_SHIPPABLE**——参考模型不是真机验收，无实体机器人/无板写。

---

## 1. 一手来源与许可

| 来源 | 许可 | 取用方式 |
|---|---|---|
| ROS `teleop_twist_joy` / 4ws_robot / watonomous / Veerobot | Apache-2.0 / 社区文档 | 遥操作安全模式，零代码拷贝 |
| Android SDV Update Manager / AOSP | Apache-2.0 | 状态机语义，零代码拷贝 |
| RAUC | LGPL-2.1 | 兼容闸门/幂等语义，零代码拷贝 |
| Mender / SWUpdate | Apache-2.0 / GPL-2.0 | state script 幂等/授权超时默认 fail，只借思想 |
| Electron autoUpdater | MIT | ETag+Range 续传前提，零代码拷贝 |
| Android Keystore / ConnectBot | Apache-2.0 | 私钥不可导出/passphrase≠Keystore，零代码拷贝 |
| xterm / Termux / ConnectBot termlib | MIT / GPL-3.0（Termux） | 回滚/OSC52/CSI 结构，GPL 只借思想 |
| Nordic Wi-Fi Provisioning / ESP-IDF | BSD 兼容 / Apache-2.0 | 双回执/失败重发，零代码拷贝 |
| Noise spec rev34 | CC0/公有领域 | 握手销毁/临时密钥/nonce 规则，规范原文 |
| rsl_rl / robomimic / rliable / Rudin2021 / Isaac Lab | MIT / 学术 | checkpoint 选点/IQM/课程边界，零代码拷贝 |

一手证据：`.workbuddy/evidence/full-stack-borrows-20261218.json`（15 条带 file:line 的证据）。

---

## 2. 最值钱的三条

1. **单一权限仲裁 + latch 急停**（A2/A3）：任意时刻只有一个 authority 拥有速度输出权，非 owner 命令直接丢弃不排队；急停触发后恒零直到显式 reset。一手文档同时警告「软件急停非 ISO 13849 安全额定」——本项目无实体机器人，只借结构。
2. **已安装 ≠ 已确认成功**（B1）：Android SDV / RAUC 都是写备用槽后必须显式 COMMIT/mark-good，否则按启动次数自动回退。这与本项目「UNVERIFIED != PASS」「写操作二次确认」纪律同构，是最容易复用的语义骨架。
3. **checkpoint 必须外层闭环 sweep**（E1）：robomimic Table 29 量化证明——按验证损失选点比最优差 57–100%、按最后一步差 11.9–34.7%，且验证损失与成功率**方向相反**。这从一手上印证了项目长期记忆 §7 已有的纪律，本轮把它编码成可测模型。

---

## 3. 落地清单

### 3.1 已写入文件

| 文件 | 变化 |
|---|---|
| `core/.../FullStackBorrows.kt` | 新建，5 个 object（TeleopSafety / OtaGovernance / TerminalSafety / HandshakeDiscipline / TrainingEvidence）+ selftest 60+ 断言 |
| `core/.../ResearchCriteria.kt` | +5 条 `SOURCE_ONLY` 判据 |
| `core/src/test/.../CoreSelfTest.kt` | +`testFullStackBorrows()`，含来源标注/五类存在性/恒真占位负对照 |
| `tools/check_full_stack_borrows.py` | 新建门禁，11/11（10 条篡改负对照） |
| `.workbuddy/evidence/full-stack-borrows-20261218.json` | 15 条一手证据 |

### 3.2 五类机制与 App 现状的关系

- **遥操作**：`DriveController` 已有 100ms heartbeat + deadman 主动发零帧；本轮补的是 watchdog 判定、单一权限、latch 急停、模式切换零速锁的**结构**，不是替换现有心跳。
- **OTA**：`UpdatePolicy` 已有 versionCode 单调 + sha256 + GitHub 域白名单，`UpdateInstaller` 已有签名比对，`FirmwarePanel` 已有二次确认 + rollback；本轮补「兼容闸门/幂等/授权超时默认 fail」语义，不改现有判定。
- **终端**：`SshCredentialStore`/`BlePairingStore` 已用 EncryptedSharedPreferences（Keystore 主密钥）；本轮补的是「软件密钥不得冒充硬件保护」以及回滚/OSC52/CSI 判据。
- **配网**：`NetProvisioning` 已有 secure transport notice + IP 回填序号幂等；`NoiseNnPsk0Session` 是 NNpsk0 有序链路（隐式 nonce 已够），本轮**明确不误报**当前有重放漏洞，只把「若走乱序链路」的规则备份成模型。
- **训练/部署**：与项目已有的「外层 sweep / 部署侧判决 / 课程线已关闭」一致，是把纪律编码成可测骨架，**不重启任何训练干预**。

### 3.3 明确不重复（已在项目里）

DriveController 心跳+主动发零帧 / EncryptedSharedPreferences / versionCode+sha256+域名白名单 / 签名比对+二次确认+rollback / NoiseNnPsk0Session 有序链路 / 已关闭的课程线与外层 sweep。

---

## 4. 验证结果

```
check_full_stack_borrows.py            FULL_STACK_BORROWS_LINK_OK
check_full_stack_borrows.py --selftest  SELFTEST 11/11 passed
tools/selftest.sh (core JVM)            RESULT: 971 passed, 0 failed
tools/check_all_app_gates.py            VERDICT = ALL_PASS  (31 项门禁，新脚本已动态发现)
```

---

## 5. 边界

- 所有外部阈值（150ms 零速锁 / 400ms watchdog / 7 次启动 / 8192 OSC 上限 / 9999 CSI / 0.5 降级系数等）都是**他机工程值**，落地必须由调用方传入并现场标定。
- Betaflight/Termux/SWUpdate 等 GPL 来源只借设计思想，零代码拷贝。
- 同源 ≠ 同机：外部仓的遥控器、IMU、固件代与本项目不同，禁止直接替换数值。
- 软件急停非安全额定；本项目无实体机器人，参考模型 ≠ 真机验收。
- 本轮无 Gradle APK 重编（仅改纯 JVM core + Python 门禁 + 文档）；如需 APK 产物可另跑 assembleDebug/lintDebug。
